"""Fronteira dos pedidos. Metadados do canal precedem a resolução cadastral."""

import csv
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from io import StringIO
from pathlib import Path

from pydantic import ValidationError

from olx_finance.contracts.request import SAO_PAULO, Channel, Request

from .normalize import name
from .store import FinancialStore

ALIASES = {
    "id": ("id pedido", "pedido id", "id", "request id"),
    "text": ("texto", "mensagem", "text", "solicitacao", "pedido"),
    "email": ("email", "e mail", "email solicitante", "remetente", "from"),
    "date": ("data hora", "data", "timestamp", "created at", "data solicitacao", "date"),
}


class RequestFormatError(ValueError):
    """Código fixo, seguro para contagem fora da conta pessoal."""


@dataclass(frozen=True)
class TemporalEvidence:
    original: str
    source: str
    convention: str


EvidenceObserver = Callable[[str, TemporalEvidence], None]
IssueObserver = Callable[[str], None]


def choose(row, field):
    values = {row.get(alias, "").strip() for alias in ALIASES[field]} - {""}
    if len(values) != 1:
        code = (
            "referencia_ausente" if field == "date" and not values else f"atributo_pedido_{field}"
        )
        raise RequestFormatError(code)
    return values.pop()


def reference(value: str) -> datetime:
    if not value.strip():
        raise RequestFormatError("referencia_ausente")
    if not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
        raise RequestFormatError("referencia_invalida")
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is not None:
            return parsed.astimezone(SAO_PAULO)
        valid = {}
        for fold in (0, 1):
            local = parsed.replace(tzinfo=SAO_PAULO, fold=fold)
            as_utc = local.astimezone(UTC)
            if as_utc.astimezone(SAO_PAULO).replace(tzinfo=None) == parsed:
                valid[as_utc] = as_utc.astimezone(SAO_PAULO)
    except ValueError, OverflowError:
        raise RequestFormatError("referencia_invalida") from None
    if not valid:
        raise RequestFormatError("horario_local_inexistente")
    if len(valid) != 1:
        raise RequestFormatError("horario_local_ambiguo")
    return next(iter(valid.values()))


def _csv_request(row, store, source, observe):
    if None in row or None in row.values():
        raise RequestFormatError("linha_pedido_malformada")
    key = choose(row, "id")
    reference_at = choose(row, "date")
    timestamp = reference(reference_at)
    emails = [row[key].strip() for key in ALIASES["email"] if row.get(key, "").strip()]
    requester = store.requester(
        Channel.CSV,
        emails[0] if emails else None,
        timestamp,
        conflicting=len({email.casefold() for email in emails}) > 1,
    )
    text_keys = [key for key in ALIASES["text"] if row.get(key, "").strip()]
    if len(text_keys) != 1:
        raise RequestFormatError("texto_pedido_ausente_ou_ambiguo")
    request = Request(request_id=key, text=row[text_keys[0]], requester=requester)
    if observe:
        convention = (
            "csv_sao_paulo_premissa"
            if datetime.fromisoformat(reference_at).tzinfo is None
            else "csv_offset_explicito"
        )
        raw = next(row[k] for k in ALIASES["date"] if row.get(k, "").strip() == reference_at)
        observe(key, TemporalEvidence(raw, source, convention))
    return request


def csv_requests(
    data: bytes,
    store: FinancialStore,
    *,
    delimiter=",",
    on_issue: IssueObserver | None = None,
    observe: EvidenceObserver | None = None,
) -> Iterator[Request]:
    with StringIO(data.decode("utf-8-sig"), newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter, strict=True)
        keys = tuple(name(column) for column in reader.fieldnames or ())
        if len(keys) != len(set(keys)) or any(
            not set(keys).intersection(ALIASES[field]) for field in ("id", "text", "email", "date")
        ):
            raise RequestFormatError("cabecalho_pedidos")
        reader.fieldnames = keys
        for row in reader:
            try:
                yield _csv_request(row, store, f"pedidos.csv:{reader.line_num}", observe)
            except RequestFormatError as error:
                if on_issue is None:
                    raise
                on_issue(str(error))
            except ValidationError:
                if on_issue is None:
                    raise
                on_issue("contrato_pedido")


def slack_reference(ts: str) -> datetime:
    if not ts:
        raise RequestFormatError("referencia_ausente")
    match = re.fullmatch(r"([0-9]{1,12})(?:\.([0-9]{1,6})0*)?", ts)
    if not match:
        raise RequestFormatError("referencia_invalida")
    try:
        return (
            datetime(1970, 1, 1, tzinfo=UTC)
            + timedelta(seconds=int(match[1]), microseconds=int((match[2] or "").ljust(6, "0")))
        ).astimezone(SAO_PAULO)
    except OverflowError:
        raise RequestFormatError("referencia_invalida") from None


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise RequestFormatError("metadados_slack_duplicados")
    return result


def _slack_request(item, store, legacy, source, observe):
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("text"), str)
        or not item["text"].strip()
    ):
        raise RequestFormatError("mensagem_slack")
    ts = item.get("ts")
    if ts is None or ts == "":
        raise RequestFormatError("referencia_ausente")
    if isinstance(ts, bool) or not isinstance(ts, (int, str)):
        raise RequestFormatError("referencia_invalida")
    ts = str(ts)
    ids = [item[key] for key in ("pedido_id", "id_pedido", "Id_pedido") if key in item]
    if any(not isinstance(value, str) or not value.strip() for value in ids):
        raise RequestFormatError("identificador_slack_invalido")
    if len(set(ids)) > 1:
        raise RequestFormatError("identificador_slack_ambiguo")
    if not ids and not legacy:
        raise RequestFormatError("identificador_slack_ausente")
    sender, other = item.get("user"), item.get("user_id")
    conflict = (
        sender is not None
        and other is not None
        and sender != other
        or bool(item.get("bot_id"))
        and bool(sender or other)
    )
    if sender is not None and not isinstance(sender, str):
        raise RequestFormatError("remetente_slack")
    requester = store.requester(
        Channel.SLACK, sender or None, slack_reference(ts), conflicting=conflict
    )
    key = ids[0] if ids else ts
    request = Request(request_id=key, text=item["text"], requester=requester)
    if observe:
        convention = "slack_unix" if ids else "slack_unix_id_legado"
        observe(key, TemporalEvidence(ts, source, convention))
    return request


def slack_requests(
    data: bytes,
    store: FinancialStore,
    *,
    on_issue: IssueObserver | None = None,
    observe: EvidenceObserver | None = None,
) -> Iterator[Request]:
    payload = json.loads(data, parse_float=str, object_pairs_hook=unique_keys)
    legacy = isinstance(payload, list)
    messages = payload if legacy else payload.get("messages") if isinstance(payload, dict) else None
    if not isinstance(messages, list) or (
        not legacy and not isinstance(payload.get("channel"), str)
    ):
        raise RequestFormatError("estrutura_slack")
    for index, item in enumerate(messages):
        try:
            yield _slack_request(
                item, store, legacy, f"slack_export.json:messages[{index}]", observe
            )
        except RequestFormatError as error:
            if on_issue is None:
                raise
            on_issue(str(error))
        except ValidationError:
            if on_issue is None:
                raise
            on_issue("contrato_pedido")


def _eml_id(message, filename):
    stem = Path(filename).stem
    headers = message.get_all("Message-ID", ())
    custom = message.get_all("X-Id-Pedido", ())
    if len(headers) > 1 or len(custom) > 1:
        raise RequestFormatError("identificador_eml_ambiguo")
    if headers:
        match = re.fullmatch(r"<([^<>@\s]+)@[^<>@\s]+>", str(headers[0]).strip())
        if not match or headers[0].defects:
            raise RequestFormatError("message_id_invalido")
        if match[1].casefold() != stem.casefold():
            raise RequestFormatError("identificador_eml_sem_correspondencia")
    if custom and str(custom[0]).strip() != stem:
        raise RequestFormatError("identificador_eml_sem_correspondencia")
    return stem, bool(headers)


def _from_identity(message) -> tuple[list[str], bool]:
    """Remetente único e inequívoco. O nome de exibição, a assinatura e o corpo não têm autoridade.

    O parser registra ``UndecodableBytesDefect`` para qualquer byte não ASCII, inclusive UTF-8
    válido. O cabeçalho é relido somente se os bytes decodificarem estritamente como UTF-8; o
    parser RFC reavalia o texto e qualquer outro defeito, cabeçalho repetido, múltiplos
    endereços, endereço não ASCII ou bytes inválidos mantêm o conflito.
    """
    raw = [value for key, value in message.raw_items() if key.casefold() == "from"]
    if not raw:
        return [], False
    if len(raw) > 1:
        return [], True
    try:
        text = "".join(re.split(r"\r|\n", str(raw[0]).encode("ascii", "surrogateescape").decode()))
    except UnicodeError:
        try:
            text = "".join(
                re.split(r"\r|\n", str(raw[0]).encode("ascii", "surrogateescape").decode("utf-8"))
            )
        except UnicodeError:
            return [], True
    header = policy.default.header_factory("From", text)
    addresses = [item.addr_spec for item in header.addresses]
    if header.defects or len(addresses) != 1 or not addresses[0].isascii():
        return [], True
    return addresses, False


def eml_request(
    data: bytes,
    filename: str,
    store: FinancialStore,
    *,
    observe: EvidenceObserver | None = None,
) -> Request:
    message = BytesParser(policy=policy.default).parsebytes(data)
    dates = [value for key, value in message.raw_items() if key.casefold() == "date"]
    if not dates or len(dates) == 1 and not dates[0].strip():
        raise RequestFormatError("referencia_ausente")
    if len(dates) != 1:
        raise RequestFormatError("referencia_eml_duplicada")
    try:
        sent = parsedate_to_datetime(dates[0])
        if sent.utcoffset() is None:
            raise RequestFormatError("referencia_eml_offset_desconhecido")
        sent = sent.astimezone(SAO_PAULO)
    except RequestFormatError:
        raise
    except ValueError, TypeError, OverflowError:
        raise RequestFormatError("referencia_invalida") from None
    addresses, conflict = _from_identity(message)
    request_id, message_id = _eml_id(message, filename)
    body = message.get_body(preferencelist=("plain",))
    if body is None or body.defects or message.defects:
        raise RequestFormatError("corpo_eml_indisponivel")
    text = body.get_payload(decode=True).decode(body.get_content_charset() or "ascii")
    if body.defects:
        raise RequestFormatError("corpo_eml_indisponivel")
    subjects = message.get_all("Subject", ())
    if len(subjects) > 1:
        raise RequestFormatError("assunto_eml_ambiguo")
    if subjects and str(subjects[0]).strip():
        text = f"{subjects[0]}\n\n{text}"
    if not text.strip():
        raise RequestFormatError("texto_eml_ausente")
    requester = store.requester(
        Channel.EMAIL, addresses[0] if addresses else None, sent, conflicting=conflict
    )
    request = Request(request_id=request_id, text=text, requester=requester)
    if observe:
        convention = (
            "eml_offset_explicito" if message_id else "eml_offset_explicitado_sem_message_id"
        )
        observe(request_id, TemporalEvidence(dates[0], filename, convention))
    return request
