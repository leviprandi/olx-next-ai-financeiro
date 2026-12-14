"""Adaptadores de pedidos. O texto do pedido não participa da resolução de identidade."""

import csv
import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from io import StringIO
from pathlib import Path

from olx_finance.contracts.request import Channel, Request

from .normalize import name
from .store import FinancialStore

ALIASES = {
    "id": ("id pedido", "pedido id", "id", "request id"),
    "text": ("texto", "mensagem", "text", "solicitacao", "pedido"),
    "email": ("email", "e mail", "email solicitante", "remetente", "from"),
    "date": ("data hora", "data", "timestamp", "created at", "data solicitacao", "date"),
}


def choose(row, field):
    values = {row.get(alias, "").strip() for alias in ALIASES[field]} - {""}
    if len(values) != 1:
        raise ValueError(f"atributo_pedido_{field}")
    return values.pop()


def reference(value: str) -> datetime:
    date = datetime.fromisoformat(value)
    if date.utcoffset() is None:
        raise ValueError("referencia_sem_fuso")
    return date


def csv_requests(data: bytes, store: FinancialStore, *, delimiter=",") -> Iterator[Request]:
    with StringIO(data.decode("utf-8-sig"), newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter, strict=True)
        keys = tuple(name(column) for column in reader.fieldnames or ())
        if not keys or len(keys) != len(set(keys)):
            raise ValueError("cabecalho_pedidos")
        reader.fieldnames = keys
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("linha_pedido_malformada")
            emails = [row[key].strip() for key in ALIASES["email"] if row.get(key, "").strip()]
            conflict = len({email.casefold() for email in emails}) > 1
            requester = store.requester(
                Channel.CSV,
                emails[0] if emails else None,
                reference(choose(row, "date")),
                conflicting=conflict,
            )
            text_keys = [key for key in ALIASES["text"] if row.get(key, "").strip()]
            if len(text_keys) != 1:
                raise ValueError("texto_pedido_ambiguo")
            yield Request(request_id=choose(row, "id"), text=row[text_keys[0]], requester=requester)


def slack_reference(ts: str) -> datetime:
    match = re.fullmatch(r"([0-9]{1,12})(?:\.([0-9]{1,6}))?", ts)
    if not match:
        raise ValueError("timestamp_slack")
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(
        seconds=int(match[1]), microseconds=int((match[2] or "").ljust(6, "0"))
    )


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("metadados_slack_duplicados")
    return result


def slack_requests(data: bytes, store: FinancialStore) -> Iterator[Request]:
    payload = json.loads(data, parse_float=str, object_pairs_hook=unique_keys)
    messages = payload.get("messages") if isinstance(payload, dict) else payload
    if not isinstance(messages, list):
        raise ValueError("estrutura_slack")
    for item in messages:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise ValueError("mensagem_slack")
        ts = item.get("ts")
        if not isinstance(ts, str):
            raise ValueError("timestamp_slack")
        sender = item.get("user")
        other = item.get("user_id")
        conflict = (
            sender is not None
            and other is not None
            and sender != other
            or bool(item.get("bot_id"))
            and bool(sender or other)
        )
        sender = sender or other
        if sender is not None and not isinstance(sender, str):
            raise ValueError("remetente_slack")
        requester = store.requester(
            Channel.SLACK, sender, slack_reference(ts), conflicting=conflict
        )
        ids = {item[key] for key in ("id_pedido", "Id_pedido") if key in item}
        if len(ids) > 1:
            raise ValueError("identificador_slack_ambiguo")
        request_id = next(iter(ids), ts)
        yield Request(request_id=request_id, text=item["text"], requester=requester)


def eml_request(data: bytes, filename: str, store: FinancialStore) -> Request:
    message = BytesParser(policy=policy.default).parsebytes(data)
    dates = message.get_all("Date", ())
    if len(dates) != 1:
        raise ValueError("referencia_eml")
    sent = parsedate_to_datetime(str(dates[0]))
    if sent.utcoffset() is None:
        raise ValueError("referencia_sem_fuso")
    from_headers = message.get_all("From", ())
    addresses = [item.addr_spec for header in from_headers for item in header.addresses]
    conflict = (
        len(from_headers) > 1
        or len(addresses) > 1
        or any(header.defects for header in from_headers)
    )
    ids = message.get_all("X-Id-Pedido", ())
    if len(ids) > 1:
        raise ValueError("identificador_eml_ambiguo")
    request_id = str(ids[0]).strip() if ids else Path(filename).stem
    body = message.get_body(preferencelist=("plain",))
    if body is None or body.defects or message.defects:
        raise ValueError("corpo_eml_indisponivel")
    text = body.get_payload(decode=True).decode(body.get_content_charset() or "ascii")
    subjects = message.get_all("Subject", ())
    if len(subjects) > 1:
        raise ValueError("assunto_eml_ambiguo")
    if subjects and str(subjects[0]).strip():
        text = f"{subjects[0]}\n\n{text}"
    requester = store.requester(
        Channel.EMAIL, addresses[0] if addresses else None, sent, conflicting=conflict
    )
    return Request(request_id=request_id, text=text, requester=requester)
