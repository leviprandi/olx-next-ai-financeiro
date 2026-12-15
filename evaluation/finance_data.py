"""Entrada manual do candidato para ingestão e diagnóstico agregado do Pacote 1A."""

import argparse
import hashlib
import json
import os
import pwd
import time
from collections import Counter
from pathlib import Path

from evaluation.private_run import external_path
from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import AuthorizationStatus
from olx_finance.contracts.request import Request
from olx_finance.contracts.retrieval import CoverageStatus, IssueKind
from olx_finance.contracts.verification import IdentificationStatus, InvestigationReason
from olx_finance.data.directory import SQLiteOrgDirectory
from olx_finance.data.retrieval import QUERY_VERSION, SQLiteRetrieval
from olx_finance.data.store import FinancialStore, build, check_integrity, snapshot_id
from olx_finance.policy.authorization import CandidateAuthorizer
from olx_finance.policy.verifier import DeterministicVerifier, VerificationError

SYSTEMIC_SHARE = 0.5


def inventory(store: FinancialStore) -> dict:
    with store.read() as db:
        check_integrity(db)
        return {
            "fontes": dict(db.execute("SELECT kind,count(*) FROM sources GROUP BY kind")),
            "fontes_indisponiveis": dict(
                db.execute(
                    "SELECT s.kind,count(DISTINCT s.file_id) FROM sources s JOIN issues i "
                    "ON i.file_id=s.file_id WHERE json_extract(i.payload,'$.kind')='fonte_indisponivel' "
                    "GROUP BY s.kind"
                )
            ),
            "ocorrencias_por_layout": dict(
                db.execute("SELECT layout,count(*) FROM occurrences GROUP BY layout")
            ),
            "ocorrencias": dict(
                db.execute("SELECT state,count(*) FROM occurrences GROUP BY state")
            ),
            "pagamentos_logicos": db.execute(
                "SELECT count(*) FROM payments WHERE protocol IS NOT NULL"
            ).fetchone()[0],
            "auxiliares_sem_protocolo": db.execute(
                "SELECT count(*) FROM payments WHERE protocol IS NULL"
            ).fetchone()[0],
            "defeitos": dict(db.execute("SELECT code,count(*) FROM issues GROUP BY code")),
            # A9: reconciliação das populações do snapshot.
            "ocorrencias_fisicas": db.execute("SELECT count(*) FROM occurrences").fetchone()[0],
            "ocorrencias_por_relevancia": dict(
                db.execute("SELECT relevance,count(*) FROM occurrences GROUP BY 1")
            ),
            "ocorrencias_por_estado": dict(
                db.execute("SELECT state,count(*) FROM occurrences GROUP BY 1")
            ),
            "protocolos_verificados": db.execute(
                "SELECT count(*) FROM payments WHERE protocol IS NOT NULL"
            ).fetchone()[0],
            "pagamentos_com_via_valida": db.execute(
                "SELECT count(DISTINCT candidate_id) FROM occurrences WHERE protocol IS NOT NULL "
                "AND state!='quarentena' AND copy_number IS NOT NULL AND payment_date IS NOT NULL "
                "AND amount_cents IS NOT NULL AND supplier_id IS NOT NULL"
            ).fetchone()[0],
            "lacunas_por_relevancia": dict(
                db.execute(
                    "SELECT relevance,count(*) FROM occurrences "
                    "WHERE parsing IN ('gap','truncated') GROUP BY 1"
                )
            ),
            "lacunas_delimitadas_com_protocolo_verificado": db.execute(
                "SELECT count(*) FROM occurrences WHERE bounded=1 AND parsing='gap' "
                "AND protocol IS NOT NULL"
            ).fetchone()[0],
            "cadastros": dict(db.execute("SELECT kind,count(*) FROM catalog GROUP BY kind")),
            "qualidade": {
                field: dict(
                    db.execute(
                        "SELECT json_extract(facts,?),count(*) FROM occurrences GROUP BY 1",
                        (f"$.{field}.quality",),
                    )
                )
                for field in (
                    "protocol",
                    "supplier_id",
                    "supplier_name",
                    "payment_date",
                    "amount_cents",
                    "cost_center",
                    "copy_number",
                )
            },
        }


def compare_snapshots(args):
    """Variação agregada entre o diagnóstico do snapshot anterior e o novo, só com contagens."""
    before = json.loads(external_path(args.before).read_text())
    after = inventory(FinancialStore(external_path(args.db)))

    def delta(old, new):
        if isinstance(old, int | float) and isinstance(new, int | float):
            return {"antes": old, "depois": new, "variacao": new - old}
        if isinstance(old, dict) and isinstance(new, dict):
            return {
                key: delta(old.get(key), new.get(key)) for key in sorted(old.keys() | new.keys())
            }
        return {"antes": old, "depois": new}

    return {"comparacao": delta(before, after)}


def ingest(args):
    started = time.perf_counter_ns()
    root, output = external_path(args.root), external_path(args.db)
    encoding = json.loads(external_path(args.encodings).read_text()) if args.encodings else None
    build(root, output, encodings=encoding)
    return inventory(FinancialStore(output)) | {
        "tempo_ms": (time.perf_counter_ns() - started) // 1_000_000
    }


def measure(store, cases):
    """Mede lacunas recuperadas, relevantes e impedimentos efetivos após o verificador.

    Só o impedimento efetivo (busca inconclusiva por defeito ou verificação impossível)
    compõe o alarme. Escalonamentos por autorização ou ambiguidade legítima não contam.
    """
    retrieval = SQLiteRetrieval(store)
    directory = SQLiteOrgDirectory(store)
    verifier = DeterministicVerifier(directory)
    authorizer = CandidateAuthorizer(directory, verifier)
    metrics = Counter()
    por_classe = {strength: Counter() for strength in ("A", "B", "C")}
    with store.read() as db:
        snapshot_gaps = {
            ident
            for (ident,) in db.execute(
                "SELECT issue_id FROM issues WHERE occurrence_id IS NOT NULL "
                "OR (file_id IN (SELECT file_id FROM sources WHERE kind!='catalog'))"
            )
        }
        all_fragments = len(snapshot_gaps)
        t4 = db.execute(
            "SELECT count(*) FROM occurrences WHERE relevance='nao_financeiro'"
        ).fetchone()[0]
        for request, interpretation in cases:
            found = retrieval.retrieve_in_snapshot(db, request, interpretation)
            try:
                identification = verifier.verify(request, interpretation, found)
            except VerificationError:
                identification = None
            outcome = identification.status.value if identification else "verificacao_impossivel"
            strength = (
                identification.initial_class
                if identification
                else verifier.initial_class(request, interpretation)
            )
            por_classe[strength]["pedidos"] += 1
            if identification:
                historico = any(i.kind == IssueKind.HISTORICAL_UNCERTAINTY for i in found.issues)
                indicators = {
                    "pedidos_t1": bool(identification.gap_ids or identification.conflict_ids),
                    "pedidos_t2": bool(identification.leads),
                    "pedidos_com_risco_historico": historico,
                    "pedidos_com_t3_elegivel_na_identificacao": bool(identification.residual_ids),
                }
                if identification.residual_ids:
                    selected = next(
                        c
                        for c in found.candidates
                        if c.candidate_id == identification.selected_candidate_id
                    )
                    auth = authorizer.authorize(request, selected, found)
                    indicators["pedidos_com_t3_e_autorizacao_deterministica"] = (
                        auth.status == AuthorizationStatus.ALLOWED
                        and not any(
                            lead.reason == InvestigationReason.OCCURRENCE_DISAGREEMENT
                            for lead in identification.leads
                        )
                    )
                metrics.update(indicators)
                por_classe[strength].update(indicators)
            metrics[f"identificacao_{outcome}"] += 1
            metrics["impedimentos_efetivos"] += outcome in (
                IdentificationStatus.INCONCLUSIVE_DEFECT.value,
                "verificacao_impossivel",
            )
            metrics["lacunas_recuperadas"] += len(
                {
                    i.issue_id
                    for i in found.issues
                    if i.kind not in (IssueKind.MATERIAL_CONFLICT, IssueKind.HISTORICAL_UNCERTAINTY)
                }
            )
            scoped = next(item for item in found.coverage if item.query == "lacunas")
            metrics["pedidos"] += 1
            metrics["consultas_pendentes_ou_falhas"] += sum(
                item.status in (CoverageStatus.PENDING, CoverageStatus.FAILED)
                for item in found.coverage
            )
            if scoped.status != CoverageStatus.EXECUTED:
                continue
            metrics["pedidos_com_consulta_de_lacunas"] += 1
            with_scope = len(scoped.issue_ids)
            metrics["pedidos_com_lacuna_relevante"] += bool(with_scope)
            metrics["pedidos_com_lacuna_sem_escopo"] += any(
                issue.issue_id in scoped.issue_ids and issue.scope is None for issue in found.issues
            )
            scoped_snapshot_gaps = len(snapshot_gaps.intersection(scoped.issue_ids))
            metrics["pedidos_em_que_escopo_excluiu_lacunas"] += scoped_snapshot_gaps < all_fragments
            metrics["pedidos_sem_lacuna_relevante_com_lacuna_global"] += (
                with_scope == 0 < all_fragments
            )
            metrics["lacunas_excluidas_por_pedido_somadas"] += all_fragments - scoped_snapshot_gaps
            metrics["duracao_consulta_lacunas_ms"] += scoped.duration_ms
    total = metrics["pedidos"]
    relevant = metrics["pedidos_com_lacuna_relevante"] / total if total else None
    share = metrics["impedimentos_efetivos"] / total if total else None
    with store.read() as db:
        versions = {
            "ingestao": dict(db.execute("SELECT key,value FROM metadata")).get("ingestion"),
            "esquema": dict(db.execute("SELECT key,value FROM metadata")).get("schema"),
            "snapshot": snapshot_id(db),
        }
    return dict(metrics) | {
        "lacunas_no_snapshot": all_fragments,
        "ocorrencias_t4_metadados_snapshot": t4,
        "classes_iniciais": {key: dict(value) for key, value in por_classe.items()},
        "fracao_pedidos_com_lacuna_relevante": relevant,
        "fracao_pedidos_com_impedimento_efetivo": share,
        "consulta": QUERY_VERSION,
        **versions,
        # Limiar operacional de alarme, não autorização nem prova de qualidade.
        "bloqueio_generalizado": None if share is None else share > SYSTEMIC_SHARE,
    }


def partition_identity(directory) -> str:
    """Identidade da partição congelada: split, marcador e fingerprint dos rótulos agrupados."""
    digest = hashlib.sha256()
    for name in ("split.json", "concluido.json"):
        digest.update(hashlib.sha256((directory / name).read_bytes()).digest())
    return digest.hexdigest()


def load_cases(content: bytes, directory):
    """Casos lidos do conteúdo informado, só da partição de desenvolvimento congelada."""
    from evaluation.pacote2 import selected_ids

    development, _ = selected_ids(directory, "desenvolvimento")
    cases = {}
    for line in content.decode("utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        request = Request.model_validate_json(json.dumps(row["request"]))
        if request.request_id not in development or request.request_id in cases:
            raise ValueError("pedido_fora_do_desenvolvimento_ou_repetido")
        interpretation = InterpretedRequest.model_validate_json(json.dumps(row["interpretation"]))
        interpretation.verify_evidence(request.text)
        cases[request.request_id] = request, interpretation
    if not cases:
        raise ValueError("amostra_vazia")
    return cases


def bind(content: bytes, directory, cases) -> dict:
    return {
        "casos_sha256": hashlib.sha256(content).hexdigest(),
        "ids_sha256": hashlib.sha256("\n".join(sorted(cases)).encode()).hexdigest(),
        "particao_sha256": partition_identity(directory),
    }


def require_full_development(args, cases):
    if getattr(args, "desenvolvimento_completo", False) and len(cases) != 120:
        raise ValueError("gate_exige_os_120_pedidos_de_desenvolvimento")


def compare(args):
    directory = external_path(args.split)
    # Um único acesso ao conteúdo: o que é medido é exatamente o que recebe o hash.
    content = external_path(args.cases).read_bytes()
    cases = load_cases(content, directory)
    require_full_development(args, cases)
    store = FinancialStore(external_path(args.db))
    return measure(store, cases.values()) | bind(content, directory, cases)


VOLATILE = {"duracao_consulta_lacunas_ms"}


def verify_measurement(args):
    """Confere o vínculo da medição com o conteúdo atual antes de qualquer inferência.

    Refaz a medição determinística (sem inferência) sobre os casos atuais e exige que o
    relatório coincida: snapshot, versões, casos, partição e resultado. Rejeita medição
    ausente, casos alterados ou trocados, reserva e relatório de outro snapshot ou partição.
    """
    directory = external_path(args.split)
    report = json.loads(external_path(args.report).read_text())
    content = external_path(args.cases).read_bytes()
    cases = load_cases(content, directory)
    require_full_development(args, cases)
    current = measure(FinancialStore(external_path(args.db)), cases.values()) | bind(
        content, directory, cases
    )
    comparable = {key: value for key, value in current.items() if key not in VOLATILE}
    if {key: report.get(key) for key in comparable} != comparable:
        raise ValueError("medicao_incompativel_com_casos_particao_ou_snapshot")
    if current["bloqueio_generalizado"] is not False or not current["pedidos"]:
        raise ValueError("medicao_inconclusiva_ou_bloqueante")
    return {"medicao": "valida", "pedidos": current["pedidos"], **bind(content, directory, cases)}


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True)
    ingest_parser = commands.add_parser("ingerir")
    ingest_parser.add_argument("--root", type=Path, required=True)
    ingest_parser.add_argument("--db", type=Path, required=True)
    ingest_parser.add_argument("--encodings", type=Path)
    ingest_parser.set_defaults(run=ingest)
    inspect_parser = commands.add_parser("diagnosticar")
    inspect_parser.add_argument("--db", type=Path, required=True)
    inspect_parser.set_defaults(run=lambda args: inventory(FinancialStore(external_path(args.db))))
    delta_parser = commands.add_parser("comparar-snapshots")
    delta_parser.add_argument("--db", type=Path, required=True)
    delta_parser.add_argument("--before", type=Path, required=True)
    delta_parser.set_defaults(run=compare_snapshots)
    verify_parser = commands.add_parser("verificar-medicao")
    for name in ("db", "split", "cases", "report"):
        verify_parser.add_argument(f"--{name}", type=Path, required=True)
    verify_parser.add_argument("--desenvolvimento-completo", action="store_true")
    verify_parser.set_defaults(run=verify_measurement)
    compare_parser = commands.add_parser("medir-lacunas")
    compare_parser.add_argument("--db", type=Path, required=True)
    compare_parser.add_argument("--split", type=Path, required=True)
    compare_parser.add_argument("--cases", type=Path, required=True)
    compare_parser.add_argument("--desenvolvimento-completo", action="store_true")
    compare_parser.set_defaults(run=compare)
    args = parser.parse_args()
    if pwd.getpwuid(os.getuid()).pw_name == "devprojeto":
        raise SystemExit("Execução privada reservada ao candidato fora da conta DEV.")
    try:
        print(json.dumps(args.run(args), ensure_ascii=False, sort_keys=True))
    except Exception as error:
        raise SystemExit(
            json.dumps({"estado": "falhou", "excecao": type(error).__name__})
        ) from None


if __name__ == "__main__":
    main()
