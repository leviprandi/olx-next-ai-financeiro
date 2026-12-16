"""Inspeciona o CSV de predições do lote oficial e o copia para ``entrega/``, se aprovado.

Confere o contrato (seis colunas, células seguras, IDs únicos), o conjunto (só pedidos
oficiais, nenhum dos 200 rotulados) e o conteúdo público. São recusados e-mails, sequências
longas de dígitos fora de protocolo ou CNPJ, termos bancários e nomes de solicitantes. Imprime
apenas agregados. Um CSV ``.PARCIAL`` exige o manifesto ao lado, e a contagem do manifesto
precisa bater.

Uso: python scripts/preparar_entrega.py CSV ROOT SNAPSHOT GOLD
"""

import csv
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

from evaluation.pacote2 import read_gold, scan_requests
from olx_finance.contracts.policy import CSV_HEADER, PredictionRow
from olx_finance.data.catalog import catalog
from olx_finance.execution.integration import load_readonly_snapshot

DESTINATION = Path(__file__).resolve().parents[1] / "entrega"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PROTOCOL = re.compile(r"PAG-\d{4}-\d{6}")
CNPJ = re.compile(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")
LONG_DIGITS = re.compile(r"\d[\d .-]{9,}\d")
BANKING = re.compile(r"\b(ag[eê]ncia|conta corrente|c/c|c[oó]digo de barras|linha digit)", re.I)


def fail(reason: str) -> None:
    raise SystemExit(f"CSV recusado: {reason}")


def requester_names(root: Path) -> set[str]:
    names = set()
    for row in catalog((root / "centros_de_custo.xlsx").read_bytes()):
        if row.kind == "requesters" and row.values:
            for key in ("name", "requester"):
                value = (row.values.get(key) or "").strip()
                if len(value) >= 5 and not value.isdigit():
                    names.add(value.casefold())
    return names


def main(path: Path, root: Path, snapshot: Path, gold_path: Path) -> None:
    partial = path.name.endswith(".PARCIAL.csv")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        header = next(reader)
        rows = list(reader)
    if tuple(header) != tuple(CSV_HEADER):
        fail("cabeçalho diverge das seis colunas oficiais")
    for row in rows:
        try:
            PredictionRow.model_validate(dict(zip(CSV_HEADER, row, strict=True)), strict=False)
        except Exception:
            fail("linha fora do contrato")
    ids = [row[0] for row in rows]
    if len(ids) != len(set(ids)):
        fail("IDs duplicados")
    requests, _, _ = scan_requests(root, load_readonly_snapshot(snapshot))
    labeled = set(read_gold(gold_path))
    official = set(requests) - labeled
    if set(ids) & labeled:
        fail("contém pedidos rotulados")
    if not set(ids) <= official:
        fail("contém IDs fora do lote oficial")
    if not partial and set(ids) != official:
        fail("lote completo sem todos os pedidos oficiais")
    names = requester_names(root)
    findings = Counter()
    for row in rows:
        public = " ".join(row[4:])
        scrubbed = CNPJ.sub(" ", PROTOCOL.sub(" ", public))
        findings["email"] += bool(EMAIL.search(public))
        findings["digitos_longos"] += bool(LONG_DIGITS.search(scrubbed))
        findings["termo_bancario"] += bool(BANKING.search(public))
        findings["nome_de_solicitante"] += any(name in public.casefold() for name in names)
    if any(findings.values()):
        fail(f"conteúdo público sensível {dict(findings)}")
    manifest_path = path.with_name(path.name + ".manifesto.json")
    manifest = None
    if partial:
        if not manifest_path.exists():
            fail("arquivo parcial sem manifesto")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("linhas_concluidas") != len(rows):
            fail("manifesto não confere com o número de linhas")
    DESTINATION.mkdir(exist_ok=True)
    target = DESTINATION / ("predicoes-oficial.PARCIAL.csv" if partial else "predicoes.csv")
    shutil.copyfile(path, target)
    if manifest is not None:
        shutil.copyfile(manifest_path, target.with_name(target.name + ".manifesto.json"))
    print(
        json.dumps(
            {
                "arquivo": target.name,
                "parcial": partial,
                "linhas": len(rows),
                "lote_oficial": len(official),
                "nao_processados": len(official) - len(rows),
                "acoes": dict(Counter(row[1] for row in rows)),
                "contagens_do_manifesto": manifest and manifest.get("contagens"),
                "retencoes_abertas": manifest and manifest.get("retencoes_abertas"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:5]))
