"""M4 (v1.3): conferência somente leitura da segunda via no banco sintético da v1.2.

Não executa inferência nem altera o banco: abre o SQLite em ``mode=ro&immutable=1``,
reconstrói o fixture determinístico e usa as expectativas já existentes (``sample``).
"""

import argparse
import json
import sqlite3
import tempfile
from pathlib import Path

from evaluation.evidencias_v11 import fixture, sample


def verify(db_path: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="olx-m4-") as root:
        store = fixture(Path(root), include_novel=True)
        expected = {
            f"olx-v12-{index}-{label}": (action.value, req)
            for index in (0, 1)
            for label, req, _, action in [
                (label, req, r, a)
                for label, req, r, a in sample(store, include_novel=True)
                if req.request_id.startswith(f"olx-v12-{index}-")
            ]
        }
        with sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True) as run:
            meta = dict(run.execute("SELECT key,value FROM run_meta"))
            rows = run.execute(
                "SELECT request_id,acao,protocolo,arquivo,audit FROM results ORDER BY request_id"
            ).fetchall()
        config = json.loads(meta["config_json"])
        report = {
            "banco": db_path.name,
            "snapshot_do_banco": config["snapshot"],
            "snapshot_reconstruido": store.snapshot(),
            "skill_sha256_do_banco": config["skill_sha256"],
            "casos": [],
            "divergencias": [],
        }
        if config["snapshot"] != store.snapshot():
            report["divergencias"].append("snapshot_reconstruido_difere_do_registrado")
        with store.read() as db:
            for request_id, action, protocol, file, audit_json in rows:
                audit = json.loads(audit_json)
                wanted, _ = next(
                    (
                        v
                        for k, v in expected.items()
                        if k.endswith(request_id.split("-", 3)[3]) and k == request_id
                    ),
                    (None, None),
                )
                occurrence = audit["evidence"].get("selected_occurrence")
                authorizations = sorted(
                    {
                        item["status"]
                        for item in audit["evidence"].get("authorizations", {}).values()
                    }
                )
                found = {}
                if occurrence:
                    row = db.execute(
                        "SELECT o.protocol, o.copy_number, s.path, o.candidate_id FROM occurrences o"
                        " JOIN sources s USING(file_id) WHERE o.occurrence_id=?",
                        (occurrence,),
                    ).fetchone()
                    siblings = db.execute(
                        "SELECT max(copy_number) FROM occurrences WHERE candidate_id=?"
                        " AND state!='quarentena'",
                        (row[3],),
                    ).fetchone()[0]
                    found = {
                        "protocolo_da_ocorrencia": row[0],
                        "via": row[1],
                        "maior_via_valida_do_candidato": siblings,
                        "arquivo_da_ocorrencia": Path(row[2]).name,
                    }
                case = {
                    "pedido": request_id,
                    "acao": action,
                    "esperada": wanted,
                    "protocolo": protocol,
                    "arquivo": file,
                    "autorizacoes": authorizations,
                    "falha_registrada": audit.get("failure"),
                    **found,
                }
                report["casos"].append(case)
                problems = []
                if wanted != action:
                    problems.append("acao_diverge_da_expectativa")
                if action == "enviar":
                    if not found or found["protocolo_da_ocorrencia"] != protocol:
                        problems.append("protocolo_diverge_da_ocorrencia")
                    if found and found["arquivo_da_ocorrencia"] != file:
                        problems.append("arquivo_diverge_da_ocorrencia")
                    if found and found["via"] != found["maior_via_valida_do_candidato"]:
                        problems.append("via_selecionada_nao_e_a_mais_recente_valida")
                    if authorizations != ["permitida"]:
                        problems.append("autorizacao_nao_registrada_como_permitida")
                if action != "enviar" and (protocol or file) and "negada" not in authorizations:
                    problems.append("referencia_sem_negativa_registrada")
                if problems:
                    report["divergencias"].append({"pedido": request_id, "problemas": problems})
        segunda_via = [c for c in report["casos"] if c["pedido"].endswith("envio-segunda-via")]
        report["segunda_via"] = [
            {k: c.get(k) for k in ("pedido", "protocolo", "arquivo", "via", "autorizacoes")}
            for c in segunda_via
        ]
        report["resumo"] = {
            "pedidos": len(rows),
            "envios": sum(c["acao"] == "enviar" for c in report["casos"]),
            "divergencias": len(report["divergencias"]),
            "pedidos_com_falha_tecnica_registrada": [
                c["pedido"] for c in report["casos"] if c["falha_registrada"]
            ],
        }
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("banco", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.banco), ensure_ascii=False, indent=2))
