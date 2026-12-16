"""Conferência independente das autorizações dos envios (regras de folha e da área dona).

Relê ``centros_de_custo.xlsx`` com openpyxl e reaplica as regras sem usar
``olx_finance.policy``. Do agente usa só o remetente assertado pelo canal e o centro efetivo
registrado na auditoria, limitação declarada no resumo. Grava o CSV privado
``Id_pedido,Protocolo,autorizacao`` e imprime apenas agregados.

Uso: python scripts/conferir_autorizacoes.py ROOT SNAPSHOT EXECUCAO_DB SAIDA_CSV
"""

import csv
import json
import sqlite3
import sys
import unicodedata
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook

PAYROLL_CENTER = "CCRH02"
PAYROLL_AREAS = {"rh", "financas"}


def text(value) -> str:
    value = unicodedata.normalize("NFKD", str(value or "")).strip()
    return "".join(ch for ch in value if not unicodedata.combining(ch)).casefold()


def center_key(value) -> str:
    return "".join(ch for ch in text(value) if ch.isalnum()).upper()


def label(value) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in text(value)).split())


ALIASES = {
    "c": {"centro de custo", "centro", "cc", "c custo", "codigo centro"},
    "a": {"area dona", "area", "area proprietaria", "departamento", "area solicitante"},
    "e": {"e mail", "email", "email solicitante"},
    "s": {"id slack", "slack", "slack id", "usuario slack", "slack user id", "id usuario slack"},
}


def sheet_rows(workbook, required: set[str], optional: set[str] = frozenset()) -> list[dict]:
    """Escolhe a única planilha cujo cabeçalho tem as colunas exigidas; ambiguidade aborta."""
    found = []
    for sheet in workbook.worksheets:
        rows = sheet.iter_rows(values_only=True)
        header = [label(cell) for cell in next(rows, ())]
        index = {}
        for key in required | optional:
            hits = [pos for pos, name in enumerate(header) if name in ALIASES[key]]
            if len(hits) == 1:
                index[key] = hits[0]
        if required <= index.keys() and (not optional or optional & index.keys()):
            found.append([{k: row[p] for k, p in index.items()} for row in rows if any(row)])
    if len(found) != 1:
        raise SystemExit(f"planilha não identificada sem ambiguidade: {sorted(required)}")
    return found[0]


def main(root: Path, snapshot: Path, execution: Path, out: Path) -> None:
    from evaluation.pacote2 import scan_requests
    from olx_finance.execution.integration import load_readonly_snapshot

    workbook = load_workbook(root / "centros_de_custo.xlsx", read_only=True, data_only=True)
    owners: dict[str, set[str]] = {}
    for row in sheet_rows(workbook, {"c", "a"}):
        owners.setdefault(center_key(row["c"]), set()).add(text(row["a"]))
    areas: dict[str, set[str]] = {}
    people = sheet_rows(workbook, {"a"}, {"e", "s"})
    for row in people:
        for ident in (row.get("e"), row.get("s")):
            if text(ident):
                areas.setdefault(text(ident), set()).add(text(row["a"]))

    requests, _, _ = scan_requests(root, load_readonly_snapshot(snapshot))
    db = sqlite3.connect(f"file:{execution}?mode=ro", uri=True)
    verdicts, reasons, origins = [], Counter(), Counter()
    for request_id, protocol, raw in db.execute(
        "SELECT request_id, protocolo, audit FROM results WHERE acao='enviar' ORDER BY request_id"
    ):
        center = (json.loads(raw).get("evidence") or {}).get("effective_center") or {}
        origins[str(center.get("origin"))] += 1
        request = requests.get(request_id)
        sender = request.requester.sender_id if request else None
        found = areas.get(text(sender), set()) if text(sender) else set()
        key = center_key(center.get("center_id"))
        if len(found) != 1:
            status, reason = "indeterminada", "solicitante_sem_area_unica"
        elif not key:
            status, reason = "indeterminada", "centro_ausente"
        elif key == PAYROLL_CENTER:
            status = "permitida" if found <= PAYROLL_AREAS else "negada"
            reason = "folha"
        elif len(owners.get(key, set())) != 1:
            status, reason = "indeterminada", "centro_sem_dona_unica"
        else:
            status = "permitida" if owners[key] == found else "negada"
            reason = "area_dona"
        reasons[(status, reason)] += 1
        verdicts.append((request_id, protocol, status))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Id_pedido", "Protocolo", "autorizacao"])
        writer.writerows(verdicts)
    print(
        json.dumps(
            {
                "envios_conferidos": len(verdicts),
                "por_parecer": dict(Counter(v[2] for v in verdicts)),
                "por_regra": {f"{s}/{r}": n for (s, r), n in sorted(reasons.items())},
                "origem_do_centro": dict(origins),
                "limitacao": "centro efetivo e remetente vêm da auditoria e do canal",
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:5]))
