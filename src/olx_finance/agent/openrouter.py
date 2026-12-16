"""OpenRouter fixado para a missão v1.1. Transporte real só pela CLI sintética."""

import hashlib
import http.client
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .impediment import Cause, OperationalImpediment, ProviderGuard
from .inference import ChatReply, InferenceError

MODEL = "deepseek/deepseek-v4.1-flash-1214"
ENDPOINT = "deepinfra/fp8"
HOST = "openrouter.ai"
CONTEXT = 1_048_576
OUTPUT = 1_024
INVESTIGATION_OUTPUT = 8_192
REQUEST_DEADLINE_S = 110
# Preço cheio (sem a promoção de 51%), em USD/milhão de tokens.
INPUT_CAP = Decimal("0.20")
OUTPUT_CAP = Decimal("0.60")
NANO = 1_000_000_000
TOTAL = 5 * NANO  # teto interno inicial do livro
AUTHORIZED_CEILING = 7 * NANO  # maior teto interno que o candidato autorizou (v1.3)
KEY_LIMITS = (TOTAL, 10 * NANO)  # limites externos aceitos para a chave dedicada
BLOCKED_FLOOR = 100 * NANO  # piso sentinela: livro bloqueado por incoerência, nunca desbloqueável
AUDIT_RESERVE = NANO // 2
MAX_BODY = 64 * 1024


class BudgetError(InferenceError):
    """Custo, chave ou reserva sem confirmação suficiente."""


class BudgetExhausted(BudgetError):
    """Saldo seguro insuficiente para reservar a próxima chamada."""


class DuplicateCall(BudgetError):
    """Identificador de chamada já registrado: o desfecho anterior é desconhecido para esta sessão."""


class ProviderFault(InferenceError):
    """Falha do provedor classificada na origem (``kind``); sem conteúdo do pedido.

    auth/credito/roteamento: impedimento sistêmico imediato. indisponivel/rejeitado: falha
    com entrega conhecida como não concluída. incerto: a requisição saiu e o desfecho é
    desconhecido (timeout, conexão cortada, corpo ilegível), logo a cobrança é incerta.
    """

    def __init__(self, message: str, kind: str) -> None:
        super().__init__(message)
        self.kind = kind


def fault_kind(status: int) -> str:
    if status in (401, 403):
        return "auth"
    if status == 402:
        return "credito"
    if status == 404:
        return "roteamento"
    return "indisponivel" if status in (408, 425, 429) or status >= 500 else "rejeitado"


def call_id(
    request_id: str, phase: str, turn: int, epoch: int = 0, *, execution_id: str | None = None
) -> str:
    if execution_id is None:
        suffix = f":r{epoch}" if epoch else ""
        identity = f"{request_id}:{phase}:{turn}{suffix}"
    else:
        identity = json.dumps([execution_id, request_id, phase, turn, epoch], separators=(",", ":"))
    return hashlib.sha256(identity.encode()).hexdigest()


def request_call_ids(
    request_id: str,
    attempts: int,
    turns: int = 8,
    first_epoch: int = 0,
    *,
    execution_id: str | None = None,
) -> list[str]:
    """Identificadores de chamada possíveis do pedido nas tentativas (épocas) já iniciadas."""
    return [
        call_id(request_id, phase, turn, epoch, execution_id=execution_id)
        for epoch in range(first_epoch, max(attempts, 1))
        for phase in ("interpretacao", "investigacao")
        for turn in range(turns)
    ]


def nanos(value: Any) -> int:
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0 or number > 100:
            raise ValueError
        return int((number * NANO).to_integral_value(rounding=ROUND_CEILING))
    except InvalidOperation, ValueError, TypeError:
        raise BudgetError("valor monetário ausente ou inválido") from None


def worst_case(max_output: int = OUTPUT) -> int:
    """Tarifa cheia, sem cache, todo o contexto e toda a saída, incluindo raciocínio."""
    if type(max_output) is not int or not 1 <= max_output <= INVESTIGATION_OUTPUT:
        raise BudgetError("limite de saída inválido")
    return nanos((CONTEXT * INPUT_CAP + max_output * OUTPUT_CAP) / 1_000_000)


def profile(phase: str = "interpretacao") -> dict:
    return {
        "model": MODEL,
        "provider": {
            "only": [ENDPOINT],
            "allow_fallbacks": False,
            "require_parameters": True,
            "data_collection": "deny",
            "zdr": True,
            "max_price": {
                "prompt": float(INPUT_CAP),
                "completion": float(OUTPUT_CAP),
                "request": 0,
            },
        },
        "temperature": 0,
        "reasoning": {"effort": "low"},
        "max_tokens": INVESTIGATION_OUTPUT if phase == "investigacao" else OUTPUT,
        "stream": False,
    }


class BudgetLedger:
    """Um SQLite persistente por missão e chave, compartilhado com a auditoria."""

    def __init__(self, path: Path, *, key_id: str, remote_usage: int):
        if not 0 <= remote_usage <= KEY_LIMITS[-1] or path.is_symlink():
            raise BudgetError("saldo ou caminho do livro inválido")
        self.path = path
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS scope(id TEXT PRIMARY KEY, baseline INTEGER, floor INTEGER)"
                " STRICT"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS calls("
                "id TEXT PRIMARY KEY, reserved INTEGER NOT NULL, charged INTEGER, "
                "CHECK(reserved>0), CHECK(charged>=0)) STRICT"
            )
            db.execute("CREATE TABLE IF NOT EXISTS preflight(skill TEXT PRIMARY KEY) STRICT")
            db.execute(
                "CREATE TABLE IF NOT EXISTS ceiling_log(seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                "value INTEGER NOT NULL, evidence TEXT NOT NULL, at TEXT NOT NULL) STRICT"
            )
            row = db.execute("SELECT id FROM scope").fetchone()
            if row is None:
                db.execute("INSERT INTO scope VALUES (?,?,?)", (key_id, remote_usage, remote_usage))
            elif row[0] != key_id:
                raise BudgetError("livro pertence a outra chave ou perfil")
            db.execute("UPDATE scope SET floor=max(floor,?)", (remote_usage,))

    def reconcile(self, remote_usage: int) -> None:
        with self.transaction() as db:
            db.execute("UPDATE scope SET floor=max(floor,?)", (remote_usage,))

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    @staticmethod
    def ceiling(db) -> int:
        row = db.execute("SELECT value FROM ceiling_log ORDER BY seq DESC LIMIT 1").fetchone()
        return TOTAL if row is None else row[0]

    @staticmethod
    def totals(db) -> tuple[int, int, int]:
        baseline, floor = db.execute("SELECT baseline,floor FROM scope").fetchone()
        spent, reserved = db.execute(
            "SELECT coalesce(sum(charged),0), "
            "coalesce(sum(CASE WHEN charged IS NULL THEN reserved ELSE 0 END),0) FROM calls"
        ).fetchone()
        return max(baseline + spent, floor), reserved, spent

    def reserve(self, call_id: str, amount: int, *, audit: bool = False) -> None:
        if type(amount) is not int or not 0 < amount <= TOTAL:
            raise BudgetError("reserva inválida")
        with self.transaction() as db:
            accounted, pending, _ = self.totals(db)
            ceiling = self.ceiling(db)
            limit = ceiling if audit else ceiling - AUDIT_RESERVE
            if db.execute("SELECT 1 FROM calls WHERE id=?", (call_id,)).fetchone():
                raise DuplicateCall("chamada já registrada, sem reenvio")
            if accounted + pending + amount > limit:
                raise BudgetExhausted("saldo seguro insuficiente")
            db.execute("INSERT INTO calls VALUES (?,?,NULL)", (call_id, amount))

    def settle(self, call_id: str, amount: int) -> None:
        with self.transaction() as db:
            cursor = db.execute(
                "UPDATE calls SET charged=? WHERE id=? AND charged IS NULL AND ? BETWEEN 0 AND reserved",
                (amount, call_id, amount),
            )
            if cursor.rowcount != 1:
                # Em caso de incoerência o processo deve encerrar e a reserva é conservada.
                db.execute("UPDATE scope SET floor=?", (BLOCKED_FLOOR,))
        if cursor.rowcount != 1:
            raise BudgetError("cobrança diverge da reserva; livro bloqueado")

    def raise_ceiling(
        self, new: int, *, evidence: str, remote_limit: int, remote_usage: int
    ) -> dict[str, int]:
        """Eleva o teto interno sem tocar gastos, reservas ou histórico (só cresce e é auditado)."""
        if type(new) is not int or not evidence.strip():
            raise BudgetError("o novo teto exige valor inteiro e evidência registrada")
        if remote_limit not in KEY_LIMITS or not 0 <= remote_usage <= remote_limit:
            raise BudgetError("limite externo da chave fora do perfil dedicado")
        with self.transaction() as db:
            current = self.ceiling(db)
            accounted, pending, _ = self.totals(db)
            floor = db.execute("SELECT floor FROM scope").fetchone()[0]
            if floor >= BLOCKED_FLOOR:
                raise BudgetError("livro bloqueado por incoerência: teto não pode ser elevado")
            if not current < new <= min(AUTHORIZED_CEILING, remote_limit):
                raise BudgetError("novo teto deve superar o atual, caber na autorização e na chave")
            if max(accounted, remote_usage) + pending + AUDIT_RESERVE > new:
                raise BudgetError("gasto e reservas já superam o novo teto")
            db.execute("UPDATE scope SET floor=max(floor,?)", (remote_usage,))
            db.execute(
                "INSERT INTO ceiling_log(value,evidence,at) VALUES (?,?,datetime('now'))",
                (new, evidence.strip()),
            )
        return self.summary()

    @staticmethod
    def inspect(path: Path) -> dict:
        """Leitura somente leitura do livro: teto, gasto, reservas abertas e histórico."""
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
            accounted, pending, settled = BudgetLedger.totals(db)
            return {
                "teto_nano_usd": BudgetLedger.ceiling(db),
                "uso_contabilizado_nano_usd": accounted,
                "reservas_em_aberto_nano_usd": pending,
                "custo_liquidado_nano_usd": settled,
                "chamadas_com_reserva_aberta": db.execute(
                    "SELECT count(*) FROM calls WHERE charged IS NULL"
                ).fetchone()[0],
                "chamadas_registradas": db.execute("SELECT count(*) FROM calls").fetchone()[0],
                "bloqueado": db.execute("SELECT floor FROM scope").fetchone()[0] >= BLOCKED_FLOOR,
                "historico_do_teto": db.execute(
                    "SELECT value,evidence,at FROM ceiling_log ORDER BY seq"
                ).fetchall(),
            }

    def open_reservations(self, call_ids: list[str]) -> int:
        """Reservas sem liquidação entre os identificadores (somente leitura; nunca libera)."""
        marks = ",".join("?" * len(call_ids))
        with self.transaction() as db:
            return db.execute(
                f"SELECT count(*) FROM calls WHERE charged IS NULL AND id IN ({marks})",  # noqa: S608
                call_ids,
            ).fetchone()[0]

    def mark_preflight(self, sha256: str) -> None:
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO preflight VALUES (?)", (sha256,))

    def preflight_ready(self, sha256: str) -> bool:
        with self.transaction() as db:
            return bool(db.execute("SELECT 1 FROM preflight WHERE skill=?", (sha256,)).fetchone())

    def summary(self) -> dict[str, int]:
        with self.transaction() as db:
            accounted, pending, settled = self.totals(db)
            return {
                "uso_contabilizado_nano_usd": accounted,
                "reservas_em_aberto_nano_usd": pending,
                "custo_liquidado_nano_usd": settled,
                "teto_nano_usd": self.ceiling(db),
            }


class FinancialHTTP:
    """Host e rotas fixas, TLS padrão e segredo recebido por descritor dedicado."""

    def __init__(self, key: str):
        if not re.fullmatch(r"sk-or-v1-[A-Za-z0-9_-]{20,200}", key):
            raise BudgetError("formato de credencial inválido")
        self._key = key

    def __call__(self, path: str, data: dict | None) -> dict:
        if (path, data is None) not in (("/api/v1/key", True), ("/api/v1/chat/completions", False)):
            raise InferenceError("rota fora do runtime financeiro")
        conn = http.client.HTTPSConnection(HOST, timeout=35)
        sent = False
        try:
            body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
            if body is not None and len(body) > MAX_BODY:
                raise InferenceError("payload acima do limite")
            conn.request(
                "GET" if body is None else "POST",
                path,
                body,
                {"Authorization": "Bearer " + self._key, "Content-Type": "application/json"},
            )
            sent = True
            response = conn.getresponse()
            if response.status != 200:
                raise ProviderFault(
                    f"OpenRouter HTTP {response.status}", fault_kind(response.status)
                )
            raw = response.read(1_048_577)
            if len(raw) > 1_048_576:
                raise ProviderFault("resposta acima do limite", "incerto")
            return json.loads(raw)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise ProviderFault(type(exc).__name__, "incerto" if sent else "indisponivel") from None
        finally:
            conn.close()

    def account_usage(self) -> dict[str, int]:
        account = self("/api/v1/key", None).get("data")
        if (
            not isinstance(account, dict)
            or nanos(account.get("limit")) not in KEY_LIMITS
            or account.get("limit_reset") is not None
            or account.get("is_free_tier") is not False
            or nanos(account.get("byok_usage", 0))
        ):
            raise BudgetError(
                "chave fora do perfil dedicado (US$ 5 ou US$ 10) sem reset e sem BYOK"
            )
        remaining = nanos(account.get("limit_remaining"))
        limit = nanos(account.get("limit"))
        usage = max(nanos(account.get("usage")), limit - remaining)
        return {
            "limite_nano_usd": limit,
            "uso_remoto_nano_usd": usage,
            "restante_nano_usd": remaining,
        }

    def ledger(self, path: Path) -> BudgetLedger:
        usage = self.account_usage()["uso_remoto_nano_usd"]
        key_id = hashlib.sha256(("olx-evidencias-v1.1:" + self._key).encode()).hexdigest()
        return BudgetLedger(path, key_id=key_id, remote_usage=usage)


class OpenRouterBackend:
    """Cada pedido abre histórico próprio. O transporte pode ser simulado sem credencial."""

    def __init__(
        self,
        transport,
        ledger: BudgetLedger,
        *,
        audit: bool = False,
        guard: ProviderGuard | None = None,
    ):
        self._transport, self.ledger, self.audit = transport, ledger, audit
        self.guard = guard or ProviderGuard()
        # Ligado pelo BatchRunner: só sob supervisão as falhas viram impedimentos operacionais.
        # Fora dele (sonda, preflight, uso direto) vale o contrato original de InferenceError.
        self.supervised = False
        self.epoch = 0
        self.execution_id: str | None = None
        self._request = None
        self._turns: dict[str, int] = {}
        self.metrics: list[dict] = []
        self._deadline = 0.0
        self.cancelled = lambda: False

    def independent_session(self):
        session = OpenRouterBackend(
            self._transport, self.ledger, audit=self.audit, guard=self.guard
        )
        session.supervised = self.supervised
        return session

    def reconcile_account(self) -> dict[str, int]:
        if not isinstance(self._transport, FinancialHTTP):
            raise InferenceError("reconciliação remota indisponível no transporte simulado")
        receipt = self._transport.account_usage()
        self.ledger.reconcile(receipt["uso_remoto_nano_usd"])
        return receipt

    def raise_ceiling(self, new: int, *, evidence: str) -> dict[str, int]:
        """Eleva o teto interno após conferir limite e uso reais da chave (rede somente aqui)."""
        if not isinstance(self._transport, FinancialHTTP):
            raise InferenceError("elevação do teto exige a chave real conferida")
        receipt = self._transport.account_usage()
        return self.ledger.raise_ceiling(
            new,
            evidence=evidence,
            remote_limit=receipt["limite_nano_usd"],
            remote_usage=receipt["uso_remoto_nano_usd"],
        )

    def begin_request(self, request_id: str) -> None:
        self._request, self._turns = request_id, {}
        self._deadline = time.monotonic() + REQUEST_DEADLINE_S

    def tool_turn(
        self,
        messages: list[dict],
        *,
        tools=(),
        allow_tools: bool = True,
        structured: bool = True,
    ) -> dict:
        data = dict(profile("investigacao"), messages=messages)
        if structured:
            data["response_format"] = {"type": "json_object"}
        if tools:
            data.update(tools=list(tools), tool_choice="auto" if allow_tools else "none")
        return self._complete("investigacao", data)[0]

    def probe_turn(self, messages: list[dict], *, tool: dict, final: bool = False) -> dict:
        """A sonda exige uma ferramenta e reserva o modo JSON para a conclusão."""
        data = dict(profile(), messages=messages, tools=[tool])
        if final:
            data.update(tool_choice="none", response_format={"type": "json_object"})
        else:
            data["tool_choice"] = {
                "type": "function",
                "function": {"name": tool["function"]["name"]},
            }
        return self._complete("investigacao", data, probe=True)[0]

    def chat(self, system: str, user: str, schema: dict[str, Any]) -> ChatReply:
        data = dict(
            profile(),
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
        )
        message, usage = self._complete("interpretacao", data)
        if message.get("tool_calls") or not isinstance(message.get("content"), str):
            raise InferenceError("JSON de interpretação ausente")
        return ChatReply(
            content=message["content"],
            prompt_tokens=usage["entrada"],
            output_tokens=usage["saida"],
            seconds=usage["segundos"],
        )

    def _immediate(self, cause: Cause, detail: str, legacy: BaseException) -> BaseException:
        """Impedimento determinístico: suspende o lote na primeira ocorrência."""
        if not self.supervised:
            return legacy
        impediment = OperationalImpediment(cause, detail)
        self.guard.trip(impediment)
        return impediment

    def _fault(self, kind: str, detail: str, legacy: BaseException) -> BaseException:
        if not self.supervised:
            return legacy
        immediate = {"auth": Cause.AUTH, "credito": Cause.AUTH, "roteamento": Cause.ROUTING}
        if kind in immediate:
            return self._immediate(immediate[kind], detail, legacy)
        uncertain = kind == "incerto"
        self.guard.failure()
        halt = self.guard.tripped()
        if halt is not None:
            return OperationalImpediment(halt.cause, halt.detail, uncertain=uncertain)
        cause = Cause.UNCERTAIN if uncertain else Cause.UNAVAILABLE_ONCE
        return OperationalImpediment(cause, detail, uncertain=uncertain)

    def _complete(self, phase: str, data: dict, *, probe: bool = False) -> tuple[dict, dict]:
        if self._request is None:
            raise InferenceError("sessão financeira sem pedido")
        halt = self.guard.tripped()
        if halt is not None:
            raise OperationalImpediment(halt.cause, halt.detail)
        if self.cancelled():
            raise self._immediate(
                Cause.INTERRUPTED,
                "interrupcao_antes_da_inferencia",
                InferenceError("limite acumulado de tempo do pedido"),
            )
        if time.monotonic() >= self._deadline:
            raise InferenceError("limite acumulado de tempo do pedido")
        try:
            wire_bytes = len(json.dumps(data, ensure_ascii=False).encode())
        except ValueError, TypeError:
            raise InferenceError("payload inválido") from None
        if wire_bytes > MAX_BODY:
            raise InferenceError("payload acima do limite")
        turn = self._turns.get(phase, 0)
        self._turns[phase] = turn + 1
        identifier = call_id(self._request, phase, turn, self.epoch, execution_id=self.execution_id)
        max_output = data["max_tokens"]
        try:
            self.ledger.reserve(identifier, worst_case(max_output), audit=self.audit)
        except BudgetExhausted as exc:
            raise self._immediate(Cause.BUDGET, "saldo_seguro_insuficiente", exc) from None
        except DuplicateCall as exc:
            if not self.supervised:
                raise
            raise OperationalImpediment(
                Cause.UNCERTAIN, "chamada_ja_registrada", uncertain=True
            ) from exc
        started = time.perf_counter()
        envelope = {
            "fase": phase,
            "turno": turn + 1,
            "pedido": self._request,
            "limite_saida": max_output,
        }
        try:
            raw = self._transport("/api/v1/chat/completions", data)
        except InferenceError as exc:
            self.metrics.append(
                {**envelope, "estado": str(exc), "segundos": time.perf_counter() - started}
            )
            if isinstance(exc, ProviderFault):
                raise self._fault(exc.kind, str(exc), exc) from None
            raise
        # Preserve apenas contadores, mesmo se a cobrança ou a resposta forem rejeitadas.
        usage = raw.get("usage") if isinstance(raw, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        prompt_details = usage.get("prompt_tokens_details")
        output_details = usage.get("completion_tokens_details")
        partial = {
            "entrada": usage.get("prompt_tokens"),
            "saida": usage.get("completion_tokens"),
            "cache": prompt_details.get("cached_tokens")
            if isinstance(prompt_details, dict)
            else None,
            "raciocinio": output_details.get("reasoning_tokens")
            if isinstance(output_details, dict)
            else None,
        }
        self.metrics.append(
            {
                **envelope,
                "estado": "resposta_em_validacao",
                **{
                    key: value if type(value) is int and value >= 0 else None
                    for key, value in partial.items()
                },
                "custo_nano_usd": None,
                "segundos": time.perf_counter() - started,
            }
        )
        try:
            usage = raw["usage"]
            charge = nanos(usage.get("cost") if probe else usage["cost"])
        except BudgetError:
            if probe:  # a sonda de preflight mantém o recibo e a mensagem originais
                raise
            raise self._fault(
                "incerto",
                "uso_ou_custo_ausente_ou_invalido",
                InferenceError("resposta ou uso incompatíveis"),
            ) from None
        except KeyError, AttributeError, TypeError:
            raise self._fault(
                "incerto",
                "uso_ou_custo_ausente_ou_invalido",
                InferenceError("resposta ou uso incompatíveis"),
            ) from None
        try:
            self.ledger.settle(identifier, charge)
        except BudgetError as exc:
            raise self._immediate(Cause.LEDGER, "cobranca_diverge_da_reserva", exc) from None
        self.guard.success()
        try:
            choices = raw.get("choices")
            choice = choices[0] if isinstance(choices, list) and choices else None
            finish = choice.get("finish_reason") if isinstance(choice, dict) else None
            metric = {
                **envelope,
                "estado": "respondeu",
                "finish_reason": finish
                if finish in ("stop", "tool_calls", "length", "error", "content_filter")
                else "outro",
                "entrada": int(usage["prompt_tokens"]),
                "saida": int(usage["completion_tokens"]),
                "cache": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                "raciocinio": (usage.get("completion_tokens_details") or {}).get(
                    "reasoning_tokens"
                ),
                "custo_nano_usd": charge,
                "segundos": time.perf_counter() - started,
            }
            self.metrics[-1] = metric
            if usage.get("is_byok"):
                raise self._immediate(
                    Cause.ROUTING,
                    "cobranca_byok",
                    InferenceError("uso retornado incompatível com o perfil congelado"),
                )
            if not 0 <= metric["entrada"] <= CONTEXT or not 0 <= metric["saida"] <= max_output:
                raise InferenceError("uso retornado incompatível com o perfil congelado")
            if raw["model"] != MODEL or raw["provider"].casefold() != "deepinfra":
                raise self._immediate(
                    Cause.ROUTING,
                    "modelo_ou_provedor_divergente",
                    InferenceError("modelo ou provedor divergente"),
                )
            if finish == "length":
                raise InferenceError("limite de geração atingido")
            message = choice["message"]
            if finish not in ("stop", "tool_calls") or message["role"] != "assistant":
                raise InferenceError("resposta inválida")
            calls = message.get("tool_calls")
            metric["chamadas_nativas"] = len(calls) if isinstance(calls, list) else 0
        except KeyError, AttributeError, IndexError, TypeError, ValueError:
            raise InferenceError("resposta ou uso incompatíveis") from None
        # A mensagem original, incluindo IDs, argumentos e reasoning_details, fica intacta.
        return message, metric
