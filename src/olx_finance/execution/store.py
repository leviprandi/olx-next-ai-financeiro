"""SQLite de execução (D13/D25): fila persistente, checkpoints transacionais e retomada.

Banco separado do financeiro, escrita controlada por uma conexão. Estados: pendente,
processando, concluido, falha. Impedimentos operacionais (v1.3) ficam fora da fila de
decisões: ``suspensao`` (run_meta) trava o despacho e ``holds`` retém pedidos que exigem
conciliação ou deliberação do operador; nenhum dos dois vira linha de resultado. A conclusão grava resultado e estado na mesma transação,
então reexecutar ou retomar não duplica nem perde linhas.
"""

import fcntl
import hashlib
import json
import os
import sqlite3
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from olx_finance.policy.mode import POLICY_REVISION, resolve_mode

SCHEMA = """
CREATE TABLE IF NOT EXISTS run_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT;
CREATE TABLE IF NOT EXISTS requests (
  request_id TEXT PRIMARY KEY,
  state TEXT NOT NULL CHECK (state IN ('pendente','processando','concluido','falha')),
  attempts INTEGER NOT NULL DEFAULT 0,
  error_kind TEXT,
  updated_at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS checkpoints (
  request_id TEXT NOT NULL REFERENCES requests(request_id),
  stage TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (request_id, stage)
) STRICT;
CREATE TABLE IF NOT EXISTS holds (
  request_id TEXT NOT NULL REFERENCES requests(request_id),
  kind TEXT NOT NULL CHECK (kind IN ('conciliacao','deliberacao')),
  cause TEXT NOT NULL,
  detail TEXT NOT NULL,
  created_at TEXT NOT NULL,
  resolved_at TEXT,
  resolution TEXT,
  cleared_attempts INTEGER
) STRICT;
CREATE TABLE IF NOT EXISTS results (
  request_id TEXT PRIMARY KEY REFERENCES requests(request_id),
  acao TEXT NOT NULL,
  protocolo TEXT NOT NULL,
  arquivo TEXT NOT NULL,
  justificativa TEXT NOT NULL,
  resposta_rascunho TEXT NOT NULL,
  audit TEXT NOT NULL,
  created_at TEXT NOT NULL
) STRICT;
"""


class ConfigurationMismatch(RuntimeError):
    """A configuração congelada difere da registrada no banco (reprocessamento controlado)."""


def fingerprint(config: dict) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class StoredResult:
    request_id: str
    acao: str
    protocolo: str
    arquivo: str
    justificativa: str
    resposta_rascunho: str


class ExecutionStore:
    def __init__(self, path: str | Path, config: dict, *, allow_config_change: bool = False):
        self.mode = resolve_mode(config.get("modo_operacional"))
        if config.get("revisao_politica", POLICY_REVISION) != POLICY_REVISION:
            raise ConfigurationMismatch("revisao_politica_incompativel")
        config = config | {"modo_operacional": self.mode.value, "revisao_politica": POLICY_REVISION}
        self._lease = None
        if str(path) != ":memory:":
            path = Path(path).resolve()
            guard = path.with_name(path.name + ".worker.lock")
            self._lease = os.open(guard, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if self._lease is not None:
                fcntl.flock(self._lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.db = sqlite3.connect(str(path), isolation_level=None)
            try:
                self._initialize(config, allow_config_change=allow_config_change)
            except BaseException:
                self.db.close()
                raise
        except BaseException:
            if self._lease is not None:
                os.close(self._lease)
            raise

    def _initialize(self, config, *, allow_config_change):
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        digest = fingerprint(config)
        with self._tx():
            row = self.db.execute("SELECT value FROM run_meta WHERE key='config'").fetchone()
            if row is None:
                execution_id = uuid4().hex
                self.db.execute(
                    "INSERT INTO run_meta VALUES ('config', ?), ('config_json', ?), ('execution_id', ?)",
                    (digest, json.dumps(config, sort_keys=True, default=str), execution_id),
                )
            elif row[0] != digest:
                if (
                    not allow_config_change
                    or self.db.execute("SELECT 1 FROM requests LIMIT 1").fetchone()
                ):
                    raise ConfigurationMismatch("configuração congelada divergente")
                self.db.executemany(
                    "UPDATE run_meta SET value=? WHERE key=?",
                    [
                        (digest, "config"),
                        (json.dumps(config, sort_keys=True, default=str), "config_json"),
                    ],
                )
            identity = self.db.execute(
                "SELECT value FROM run_meta WHERE key='execution_id'"
            ).fetchone()
            # Um banco histórico precisa continuar localizando as chamadas da fórmula antiga.
            self.execution_id = identity[0] if identity is not None else None
        self.recover_interrupted()

    @contextmanager
    def _tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def enqueue(self, request_ids: Iterable[str]) -> int:
        with self._tx():
            before = self.db.total_changes
            self.db.executemany(
                "INSERT OR IGNORE INTO requests(request_id,state,updated_at) VALUES (?,'pendente',?)",
                [(i, _now()) for i in request_ids],
            )
            return self.db.total_changes - before

    def recover_interrupted(self) -> int:
        """Pedidos que ficaram 'processando' voltam à fila; concluídos nunca são tocados."""
        with self._tx():
            cursor = self.db.execute(
                "UPDATE requests SET state='pendente', updated_at=? WHERE state='processando'"
                " AND request_id NOT IN (SELECT request_id FROM holds WHERE resolved_at IS NULL)",
                (_now(),),
            )
            return cursor.rowcount

    def claim(self) -> str | None:
        with self._tx():
            if self._meta("suspensao") is not None:
                return None
            row = self.db.execute(
                "SELECT request_id FROM requests WHERE state='pendente'"
                " AND request_id NOT IN (SELECT request_id FROM holds WHERE resolved_at IS NULL)"
                " ORDER BY request_id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            self.db.execute(
                "UPDATE requests SET state='processando', attempts=attempts+1, updated_at=?"
                " WHERE request_id=?",
                (_now(), row[0]),
            )
            return row[0]

    def checkpoint(self, request_id: str, stage: str, payload: str) -> None:
        with self._tx():
            self.db.execute(
                "INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?)",
                (request_id, stage, payload, _now()),
            )

    def get_checkpoint(self, request_id: str, stage: str) -> str | None:
        row = self.db.execute(
            "SELECT payload FROM checkpoints WHERE request_id=? AND stage=?", (request_id, stage)
        ).fetchone()
        return None if row is None else row[0]

    def complete(self, result: StoredResult, audit: dict, *, failed: str | None = None) -> None:
        with self._tx():
            inserted = self.db.execute(
                "INSERT OR IGNORE INTO results VALUES (?,?,?,?,?,?,?,?)",
                (
                    result.request_id,
                    result.acao,
                    result.protocolo,
                    result.arquivo,
                    result.justificativa,
                    result.resposta_rascunho,
                    json.dumps(audit, default=str, ensure_ascii=False),
                    _now(),
                ),
            )
            if not inserted.rowcount:
                return
            self.db.execute(
                "UPDATE requests SET state=?, error_kind=?, updated_at=? WHERE request_id=?",
                ("falha" if failed else "concluido", failed, _now(), result.request_id),
            )

    # --- impedimentos operacionais -----------------------------------------------------
    def _meta(self, key: str) -> dict | None:
        row = self.db.execute("SELECT value FROM run_meta WHERE key=?", (key,)).fetchone()
        return None if row is None else json.loads(row[0])

    def suspend(self, cause: str, detail: str) -> None:
        """Registra a suspensão; a primeira causa prevalece e nenhum pedido é despachado."""
        with self._tx():
            self.db.execute(
                "INSERT OR IGNORE INTO run_meta VALUES ('suspensao', ?)",
                (json.dumps({"causa": cause, "detalhe": detail, "em": _now()}),),
            )

    def suspension(self) -> dict | None:
        return self._meta("suspensao")

    def lift_suspension(self, evidence: str) -> dict:
        """Retomada explícita: exige evidência textual da resolução e a preserva no histórico."""
        if not evidence.strip():
            raise ValueError("a retomada exige evidência da resolução do impedimento")
        with self._tx():
            current = self._meta("suspensao")
            if current is None:
                raise ValueError("o lote não está suspenso")
            history = self._meta("suspensoes_anteriores") or []
            history.append(current | {"resolvida_em": _now(), "evidencia": evidence.strip()})
            self.db.execute(
                "INSERT OR REPLACE INTO run_meta VALUES ('suspensoes_anteriores', ?)",
                (json.dumps(history),),
            )
            self.db.execute("DELETE FROM run_meta WHERE key='suspensao'")
            return current

    def hold(self, request_id: str, kind: str, cause: str, detail: str) -> None:
        """Retém o pedido fora da fila (estado 'processando' preservado, sem resultado)."""
        with self._tx():
            self.db.execute(
                "INSERT INTO holds VALUES (?,?,?,?,?,NULL,NULL,NULL)",
                (request_id, kind, cause, detail, _now()),
            )

    def open_holds(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT request_id,kind,cause,detail FROM holds WHERE resolved_at IS NULL"
            " ORDER BY request_id"
        ).fetchall()
        return [dict(zip(("pedido", "tipo", "causa", "detalhe"), row, strict=True)) for row in rows]

    def resolve_hold(self, request_id: str, resolution: str) -> None:
        """Decisão do operador: o pedido volta à fila (época nova); reservas permanecem abertas."""
        if not resolution.strip():
            raise ValueError("a resolução do operador deve ser registrada")
        with self._tx():
            cursor = self.db.execute(
                "UPDATE holds SET resolved_at=?, resolution=?, cleared_attempts="
                "(SELECT attempts FROM requests WHERE request_id=?) WHERE request_id=?"
                " AND resolved_at IS NULL",
                (_now(), resolution.strip(), request_id, request_id),
            )
            if cursor.rowcount:
                self.db.execute(
                    "UPDATE requests SET state='pendente', updated_at=? WHERE request_id=?"
                    " AND state='processando'",
                    (_now(), request_id),
                )

    def attempts(self, request_id: str) -> int:
        row = self.db.execute(
            "SELECT attempts FROM requests WHERE request_id=?", (request_id,)
        ).fetchone()
        return 0 if row is None else row[0]

    def screening_candidates(self) -> list[tuple[str, int, int]]:
        """Pedidos já despachados, sem resultado e sem retenção aberta: exigem triagem.

        Devolve (pedido, tentativas, tentativas já conciliadas pelo operador).
        """
        return self.db.execute(
            "SELECT request_id, attempts, coalesce((SELECT max(cleared_attempts) FROM holds h"
            " WHERE h.request_id=requests.request_id), 0) FROM requests"
            " WHERE state='pendente' AND attempts>0"
            " AND request_id NOT IN (SELECT request_id FROM holds WHERE resolved_at IS NULL)"
        ).fetchall()

    def status(self) -> dict:
        return {
            "contagens": self.counts(),
            "suspensao": self.suspension(),
            "retencoes_abertas": self.open_holds(),
            "completo": self.suspension() is None
            and not self.open_holds()
            and set(self.counts()) <= {"concluido", "falha"},
        }

    def release(self, request_id: str) -> None:
        with self._tx():
            self.db.execute(
                "UPDATE requests SET state='pendente', updated_at=? WHERE request_id=?"
                " AND state='processando'",
                (_now(), request_id),
            )

    def counts(self) -> dict[str, int]:
        rows = self.db.execute("SELECT state, COUNT(*) FROM requests GROUP BY state").fetchall()
        return dict(rows)

    def results(self) -> list[StoredResult]:
        rows = self.db.execute(
            "SELECT request_id,acao,protocolo,arquivo,justificativa,resposta_rascunho"
            " FROM results ORDER BY request_id"
        ).fetchall()
        return [StoredResult(*row) for row in rows]

    def close(self) -> None:
        self.db.close()
        if self._lease is not None:
            os.close(self._lease)
            self._lease = None
