"""Execução privada, restrita às partições rotuladas, e métricas agregadas."""

import argparse
import csv
import hashlib
import json
import logging
import os
import pwd
import sqlite3
import time
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from pydantic import ValidationError

from evaluation.benchmark import hardware
from evaluation.finance_data import inventory, measure
from evaluation.private_run import (
    GROUP_FIELDS,
    LABEL_COUNT,
    correlated_groups,
    external_path,
    freeze,
    grouped_split,
    read_labels,
    rows,
)
from olx_finance.agent import interpretation, investigation
from olx_finance.agent.inference import InferenceSettings, OllamaBackend
from olx_finance.agent.limits import AgentLimits
from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import Action
from olx_finance.contracts.request import IdentityStatus, RequesterContext
from olx_finance.data.requests import (
    RequestFormatError,
    TemporalEvidence,
    csv_requests,
    eml_request,
    slack_requests,
)
from olx_finance.data.retrieval import QUERY_VERSION
from olx_finance.execution.integration import (
    load_readonly_snapshot,
    sqlite_pipeline,
    validate_snapshot,
)
from olx_finance.execution.runner import BatchRunner
from olx_finance.execution.store import ExecutionStore, fingerprint
from olx_finance.policy.mode import POLICY_REVISION, OperationalMode, resolve_mode
from olx_finance.policy.verifier import DeterministicVerifier, VerificationError

GOLD_HEADER = ("Id_pedido", "acao", "Protocolo", "Arquivo", "Justificativa")
AUTH_HEADER = ("Id_pedido", "Protocolo", "autorizacao")


OFFICIAL_GOLD_HEADER = ("id_pedido", "acao", "protocolo", "arquivo", "motivo")
EXPECTED_CHANNELS = {"csv": 3000, "slack": 3000, "eml": 2000}
INPUT_REVISION = "pi-r-1.1"
SNAPSHOT_DIAGNOSTICS = {
    "snapshot financeiro com journal ativo",
    "modo_journal_financeiro_incompativel",
    "versao_ou_identificador_snapshot_incompativel",
    "hash_snapshot_ou_codificacoes_divergentes",
    "origens_divergentes_do_snapshot",
    "inventario_snapshot_ausente",
    "versao_financeira_incompativel",
    "integridade_financeira",
}


def scan_requests(root, store):
    """Percorre canais independentes e conserva apenas contagens públicas."""
    directory = root / "pedidos"
    requests, evidence = {}, {}
    counts, identities, individual, systemic = Counter(), Counter(), Counter(), Counter()

    def observe(key: str, temporal: TemporalEvidence):
        evidence[key] = temporal

    def issue(channel, code):
        individual[f"{channel}/{code}"] += 1

    def add(request):
        context = request.requester
        counts[context.channel.value] += 1
        identities[f"{context.channel.value}/{context.identity_status.value}"] += 1
        if request.request_id in requests:
            issue(context.channel.value, "id_duplicado")
        else:
            requests[request.request_id] = request

    for channel, filename, adapter in (
        ("csv", "pedidos.csv", csv_requests),
        ("slack", "slack_export.json", slack_requests),
    ):
        try:
            path = directory / filename
            if directory.is_symlink() or path.is_symlink():
                raise RequestFormatError("origem_simbolica")
            for request in adapter(
                path.read_bytes(),
                store,
                on_issue=lambda code: issue(channel, code),
                observe=observe,
            ):
                add(request)
        except RequestFormatError as error:
            systemic[f"{channel}/{error}"] += 1
        except UnicodeError, csv.Error, json.JSONDecodeError, OSError, sqlite3.Error:
            systemic[f"{channel}/leitura_ou_schema"] += 1

    emls = directory / "emails"
    eml_paths = ()
    if directory.is_symlink() or emls.is_symlink():
        systemic["eml/origem_simbolica"] += 1
    elif not emls.is_dir():
        systemic["eml/diretorio_ausente"] += 1
    else:
        eml_paths = sorted(emls.glob("*.eml"))
    eml_names = Counter(path.stem.casefold() for path in eml_paths)
    for path in eml_paths:
        try:
            if path.is_symlink():
                raise RequestFormatError("origem_simbolica")
            if eml_names[path.stem.casefold()] > 1:
                raise RequestFormatError("identificador_eml_colisao_de_caixa")
            add(eml_request(path.read_bytes(), path.name, store, observe=observe))
        except RequestFormatError as error:
            issue("eml", str(error))
        except OSError, UnicodeError, ValidationError, LookupError, ValueError:
            issue("eml", "leitura_ou_schema")
        except sqlite3.Error:
            systemic["eml/cadastro_indisponivel"] += 1
            break
    conventions = Counter(item.convention for item in evidence.values())
    return (
        requests,
        evidence,
        {
            "validos_por_canal": dict(counts),
            "identidades": dict(identities),
            "referencias_temporais": dict(conventions),
            "falhas_individuais": dict(individual),
            "falhas_sistemicas": dict(systemic),
        },
    )


def load_requests(root, store):
    requests, _, report = scan_requests(root, store)
    if report["falhas_sistemicas"] or report["falhas_individuais"]:
        raise ValueError("pedidos_incompativeis_consulte_preflight")
    return requests


def _ids(values):
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("ids_invalidos")
    result = set(values)
    if len(result) != len(values):
        raise ValueError("ids_duplicados")
    return result


def selected_ids(path, phase):
    split = json.loads((path / "split.json").read_text())
    marker = json.loads((path / "concluido.json").read_text())
    development, holdout = _ids(split["development"]), _ids(split["holdout"])
    if (
        marker["version"] != 1
        or split["version"] != 1
        or not development
        or not holdout
        or development & holdout
        or len(development) + len(holdout) != LABEL_COUNT
    ):
        raise ValueError("particao_congelada_invalida")
    if phase == "amostra":
        sample = json.loads((path / "amostra-desenvolvimento.json").read_text())
        ids = _ids([item["id"] for item in sample["rows"]])
        if (
            sample["version"] != 1
            or sample["partition"] != "development"
            or not 1 <= len(ids) <= 20
            or not ids <= development
        ):
            raise ValueError("amostra_congelada_invalida")
        return ids, split
    return (development if phase == "desenvolvimento" else holdout), split


def evaluate_results(stored, gold, authorized):
    matrix, metrics = Counter(), Counter()
    for item in stored:
        action, protocol, file = gold[item.request_id]
        matrix[f"{action.value}/{item.acao}"] += 1
        if item.acao != Action.SEND:
            continue
        metrics["envios"] += 1
        if action == Action.SEND:
            metrics["protocolo_correto_nos_envios_rotulados"] += item.protocolo == protocol
            metrics["arquivo_correto_nos_envios_rotulados"] += item.arquivo == file
            metrics["envios_em_pedidos_rotulados_enviar"] += 1
        expected = action == Action.SEND and (item.protocolo, item.arquivo) == (protocol, file)
        metrics["envios_compatíveis_com_gabarito"] += expected
        metrics["envios_incorretos_pelo_gabarito"] += not expected
        verdict = authorized.get((item.request_id, item.protocolo), "indeterminada")
        metrics[f"envios_autorizacao_{verdict}"] += 1
        metrics["envios_autorizacao_nao_verificada"] += (
            item.request_id,
            item.protocolo,
        ) not in authorized
        metrics["envios_corretos_e_autorizados_independentemente"] += (
            expected and verdict == "permitida"
        )
    for field in (
        "envios",
        "envios_autorizacao_permitida",
        "envios_autorizacao_negada",
        "envios_autorizacao_indeterminada",
        "envios_autorizacao_nao_verificada",
        "protocolo_correto_nos_envios_rotulados",
        "arquivo_correto_nos_envios_rotulados",
        "envios_em_pedidos_rotulados_enviar",
        "envios_compatíveis_com_gabarito",
        "envios_incorretos_pelo_gabarito",
        "envios_corretos_e_autorizados_independentemente",
    ):
        metrics.setdefault(field, 0)
    total = len(stored)
    correct = sum(matrix[f"{action.value}/{action.value}"] for action in Action)
    actions = {}
    for action in Action:
        tp = matrix[f"{action.value}/{action.value}"]
        predicted = sum(matrix[f"{actual.value}/{action.value}"] for actual in Action)
        actual = sum(matrix[f"{action.value}/{pred.value}"] for pred in Action)
        actions[action.value] = {
            "precisao": tp / predicted if predicted else None,
            "recall": tp / actual if actual else None,
        }
    return {
        "n": total,
        "acuracia": correct / total if total else None,
        "matriz_real_predito": dict(matrix),
        "metricas_por_acao": actions,
        "envios": dict(metrics),
    }


def summarize_run(store, elapsed, completed_now):
    audits = [json.loads(item[0]) for item in store.db.execute("SELECT audit FROM results")]
    durations = sorted(item["seconds"] for item in audits if "seconds" in item)
    defects = Counter()
    investigation = Counter()
    for item in audits:
        evidence = item.get("evidence", {})
        defects["pedidos_com_lacuna_relevante"] += bool(evidence.get("gaps"))
        defects["pedidos_com_conflito_relevante"] += bool(evidence.get("conflicts"))
        defects["pedidos_com_cobertura_obrigatoria_incompleta"] += any(
            query["required"] and query["status"] in ("falhou", "pendente")
            for query in item.get("coverage", ())
        )
        defects["pedidos_com_t3_admitido"] += bool(evidence.get("t3_admitidos"))
        defects["pedidos_com_duplicata_verificada"] += any(
            issue["kind"] == "duplicata_verificada" for issue in evidence.get("issues", ())
        )
        if item.get("path") == "investigation":
            progress = evidence.get("turnos_com_progresso", 0)
            prior = evidence.get("acao_antes_da_investigacao")
            investigation["pedidos_com_progresso_verificado"] += bool(progress)
            if progress and prior and item.get("action") and not item.get("failure"):
                if prior != item["action"]:
                    investigation[f"{prior}/{item['action']}"] += 1
    return {
        "fila": store.counts(),
        "processados_nesta_invocacao": completed_now,
        "tempo_lote_nesta_invocacao_s": elapsed,
        "pedidos_s_nesta_invocacao": completed_now / elapsed if elapsed else None,
        "p50_s_pipeline": durations[(len(durations) - 1) // 2] if durations else None,
        "p95_s_pipeline": durations[(95 * len(durations) - 1) // 100] if durations else None,
        "vias": dict(Counter(item.get("path", "sem_pipeline") for item in audits)),
        "identificacao": dict(
            Counter(item.get("identification") or "indeterminada" for item in audits)
        ),
        "falhas": dict(Counter(item["failure"] for item in audits if item.get("failure"))),
        "motivos": dict(Counter(item["reason"] for item in audits if item.get("reason"))),
        "pedidos_com_correcao": sum(item.get("interpretation_attempts", 0) > 1 for item in audits),
        "chamadas": dict(Counter(call for item in audits for call in item.get("tool_calls", ()))),
        "investigacao": dict(investigation),
        "tokens_entrada": sum(item.get("prompt_tokens", 0) for item in audits),
        "tokens_saida": sum(item.get("output_tokens", 0) for item in audits),
        "cobertura_e_defeitos": dict(defects),
    }


def read_gold(path):
    """Adapte os dois contratos de entrada preservando os valores das cinco colunas."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        first = handle.readline()
        headers = []
        for delimiter in (",", ";", "\t"):
            fields = tuple(next(csv.reader([first], delimiter=delimiter), ()))
            if fields in (OFFICIAL_GOLD_HEADER, GOLD_HEADER):
                headers.append(delimiter)
        if len(headers) != 1:
            raise ValueError("cabecalho_gabarito_invalido")
        reader = csv.reader(handle, delimiter=headers[0], strict=True)
        records = {}
        for row in reader:
            if len(row) != len(GOLD_HEADER) or not row[0].strip() or row[0] in records:
                raise ValueError("linha_ou_id_gabarito_invalido")
            records[row[0]] = (Action(row[1].strip()), *row[2:])
    if len(records) != LABEL_COUNT:
        raise ValueError("total_rotulados_invalido")
    return records


def parse_gold(path, ids):
    result = {
        key: (action, protocol, file)
        for key, (action, protocol, file, _) in read_gold(path).items()
    }
    if not ids <= result.keys():
        raise ValueError("gabarito_incompleto")
    return result


def parse_authorizations(path, ids):
    result = {}
    for item in rows(path, AUTH_HEADER):
        key = item["Id_pedido"], item["Protocolo"]
        verdict = item["autorizacao"]
        if (
            key in result
            or not key[1].strip()
            or key[0] not in ids
            or verdict not in {"permitida", "negada", "indeterminada"}
        ):
            raise ValueError("verificação independente inválida")
        result[key] = verdict
    return result


def input_groups(args, requests, gold):
    """Reutilize rótulos revisados ou junte o mapa humano aos textos da origem."""
    labels = external_path(args.labels) if args.labels else None
    groups = external_path(args.groups) if args.groups else None
    if labels and labels.is_file():
        prepared = read_labels(labels)
        if {row.request_id for row in prepared} != gold.keys() or any(
            row.action != gold[row.request_id][0] or row.text != requests[row.request_id].text
            for row in prepared
        ):
            raise ValueError("rotulos_divergem_das_origens")
        return prepared
    if not groups or not groups.is_file():
        return None
    from evaluation.private_run import Label

    group_rows = list(rows(groups, ("Id_pedido", "grupo")))
    by_id = {row["Id_pedido"]: row["grupo"].strip() for row in group_rows}
    if len(group_rows) != LABEL_COUNT or by_id.keys() != gold.keys() or not all(by_id.values()):
        raise ValueError("grupos_incompletos_ou_duplicados")
    return [Label(key, gold[key][0], by_id[key], requests[key].text) for key in sorted(gold)]


def _checkpoint_metadata(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        meta = dict(db.execute("SELECT key,value FROM run_meta"))
    observed = json.loads(meta["config_json"])
    return observed, meta["config"]


def _checkpoints(args, result, requests, evidence, store, split):
    for path in getattr(args, "checkpoint", ()):
        path = external_path(path)
        if not path.exists():
            result["novo"] += 1
            continue
        try:
            if any(Path(f"{path}{suffix}").exists() for suffix in ("-wal", "-journal")):
                result["journal_ativo"] += 1
                continue
            observed, digest = _checkpoint_metadata(path)
            if (
                observed.get("entrada") != INPUT_REVISION
                or observed.get("modo_operacional") != resolve_mode(getattr(args, "modo", None))
                or observed.get("revisao_politica") != POLICY_REVISION
            ):
                result["incompativel_requer_destino_novo"] += 1
            elif not split or not args.digest or store is None:
                result["faltam_insumos_para_validar_hash"] += 1
            else:
                phase = observed["phase"]
                if phase not in ("amostra", "desenvolvimento", "reserva"):
                    raise ValueError("fase")
                ids, manifest = selected_ids(split, phase)
                settings = InferenceSettings(port=args.port, model=args.model, digest=args.digest)
                _, expected = run_configuration(
                    settings,
                    store.snapshot(),
                    manifest,
                    phase,
                    requests,
                    evidence,
                    ids,
                    mode=getattr(args, "modo", None),
                )
                if expected == observed and fingerprint(expected) == digest:
                    result["compativel"] += 1
                else:
                    result["incompativel_requer_destino_novo"] += 1
        except OSError, ValueError, KeyError, sqlite3.Error:
            result["ilegivel"] += 1


class _UnavailableCatalog:
    """Use somente no diagnóstico estrutural quando o banco não pode ser aberto."""

    @staticmethod
    def requester(channel, sender, reference, *, conflicting=False):
        return RequesterContext(
            channel=channel,
            sender_id=sender,
            reference_at=reference,
            identity_status=IdentityStatus.CONFLICTING if conflicting else IdentityStatus.UNKNOWN,
        )


def reconcile_ids(requests, gold):
    return {
        "rotulados_localizados": len(requests.keys() & gold.keys()),
        "rotulados_ausentes": len(gold.keys() - requests.keys()),
        "complemento_oficial": len(requests.keys() - gold.keys()),
    }


def preflight(args):
    result = {"bloqueios": {}, "pendencias": {}, "checkpoints": {}}
    blockers, pending = result["bloqueios"], result["pendencias"]
    root = external_path(args.root)
    store = None
    try:
        store = load_readonly_snapshot(external_path(args.db))
        encodings = (
            json.loads(external_path(args.encodings).read_text()) if args.encodings else None
        )
        result["snapshot"] = validate_snapshot(store, root, encodings)
    except (OSError, ValueError, sqlite3.Error, TypeError) as error:
        code = str(error) if str(error) in SNAPSHOT_DIAGNOSTICS else "leitura_ou_integridade"
        blockers["snapshot"] = code
    requests, evidence, diagnostics = scan_requests(root, store or _UnavailableCatalog())
    if store is None:
        diagnostics["identidades"] = {}
        pending["identidades"] = "requer_cadastro_financeiro_legivel"
    result["pedidos"] = diagnostics
    if store is not None:
        no_match = [
            channel
            for channel, count in diagnostics["validos_por_canal"].items()
            if count and not diagnostics["identidades"].get(f"{channel}/resolvida")
        ]
        if no_match:
            result["canais_sem_correspondencia_cadastral"] = no_match
            blockers["identidades"] = "canal_inteiro_sem_identidade_resolvida"
    if diagnostics["falhas_sistemicas"] or diagnostics["falhas_individuais"]:
        blockers["pedidos"] = "falhas_de_entrada"
    if diagnostics["validos_por_canal"] != EXPECTED_CHANNELS:
        blockers["contagem_por_canal"] = "divergente"
    if diagnostics["referencias_temporais"].get("slack_unix_id_legado"):
        blockers["slack"] = "pedidos_sem_id_explicito"
    if diagnostics["referencias_temporais"].get("eml_offset_explicitado_sem_message_id"):
        pending["eml"] = "confirmar_convencao_de_message_id"
    gold = {}
    try:
        gold = read_gold(external_path(args.gold))
        classes = Counter(record[0].value for record in gold.values())
        result["rotulados"] = {"total": len(gold), "classes": dict(classes)}
        if set(classes) != {action.value for action in Action}:
            blockers["classes_gabarito"] = "classe_ausente"
        result["conjuntos"] = reconcile_ids(requests, gold)
        if (
            result["conjuntos"]["rotulados_ausentes"]
            or result["conjuntos"]["complemento_oficial"] != 7800
        ):
            blockers["conjuntos"] = "rotulados_ou_complemento_divergentes"
    except OSError, ValueError, csv.Error:
        blockers["gabarito"] = "leitura_cabecalho_ids_ou_acoes"

    split = external_path(args.split) if args.split else None
    split_manifest = None
    if split and split.exists():
        try:
            sample, split_manifest = selected_ids(split, "amostra")
            dev, holdout = set(split_manifest["development"]), set(split_manifest["holdout"])
            if gold and dev | holdout != gold.keys():
                raise ValueError("particao_nao_cobre_gabarito")
            if gold and any(
                {gold[key][0] for key in partition} != set(Action) for partition in (dev, holdout)
            ):
                raise ValueError("particao_sem_cobertura_de_classes")
            if getattr(args, "labels", None) and external_path(args.labels).is_file():
                if hashlib.sha256(
                    external_path(args.labels).read_bytes()
                ).hexdigest() != split_manifest.get("labeled_sha256"):
                    raise ValueError("hash_rotulos_divergente")
            if requests and gold and gold.keys() <= requests.keys():
                labels = input_groups(args, requests, gold)
                if labels and any(
                    {row.request_id for row in group} & dev
                    and {row.request_id for row in group} & holdout
                    for group in correlated_groups(labels)
                ):
                    raise ValueError("grupo_separado")
            result["particao"] = {
                "estado": "preservar",
                "desenvolvimento": len(dev),
                "reserva": len(holdout),
                "amostra": len(sample),
            }
        except OSError, ValueError, KeyError, TypeError, csv.Error:
            blockers["particao"] = "manifesto_amostra_classes_ou_grupos_incompativeis"
    elif gold and gold.keys() <= requests.keys():
        try:
            labels = input_groups(args, requests, gold)
            if labels is None:
                pending["grupos"] = "fornecer_mapa_revisado_ou_rotulos_agrupados"
            else:
                development, holdout = grouped_split(labels)
                result["particao"] = {
                    "estado": "pronta_para_congelar",
                    "desenvolvimento": len(development),
                    "reserva": len(holdout),
                }
        except OSError, ValueError, csv.Error:
            blockers["grupos"] = "entrada_ou_agrupamento_incompativel"
    else:
        pending["particao"] = "requer_pedidos_e_gabarito_validos"

    auth_inputs = dict(getattr(args, "check_authorization", ()))
    if args.auth:
        auth_inputs[args.auth_phase] = args.auth
    if auth_inputs:
        reviews = {}
        for phase, path in auth_inputs.items():
            try:
                if phase not in ("amostra", "desenvolvimento", "reserva"):
                    raise ValueError("fase")
                if split_manifest is None:
                    pending["autorizacoes"] = "requer_particao_para_conferir_escopo"
                    continue
                ids, _ = selected_ids(split, phase)
                auth = parse_authorizations(external_path(Path(path)), ids)
                reviews[phase] = {
                    "pares_revisados": len(auth),
                    "vereditos": dict(Counter(auth.values())),
                }
            except OSError, ValueError, csv.Error:
                blockers["autorizacoes"] = "csv_ou_escopo_incompativel"
        result["verificacao_independente"] = reviews
    else:
        pending["autorizacoes"] = "verificar_envios_depois_da_execucao"
    checkpoints = Counter()
    _checkpoints(args, checkpoints, requests, evidence, store, split if split_manifest else None)
    result["checkpoints"] = dict(checkpoints)
    if any(
        checkpoints[k] for k in ("incompativel_requer_destino_novo", "ilegivel", "journal_ativo")
    ):
        blockers["checkpoints"] = "usar_banco_novo_ou_verificar_journal"
    result["estado"] = "bloqueado" if blockers else "estrutura_validada"
    return result


def compare_scope(store, pipeline, run, requests, ids):
    cases = []
    shifts = Counter()
    for key in sorted(ids):
        checkpoint = run.get_checkpoint(key, "interpretacao")
        if checkpoint:
            cases.append((requests[key], InterpretedRequest.model_validate_json(checkpoint)))
    summary = measure(store, cases)
    # Contrafactual deliberadamente conservador: uma única lacuna global basta
    # para impedir delimitação em todo pedido elegível. Evidência sintética sem
    # origem recuperável, usada somente para comparação e nunca para decidir.
    if summary["lacunas_no_snapshot"]:
        from olx_finance.contracts.retrieval import DataIssue, IssueKind

        for request, parsed in cases:
            original = pipeline.retrieval.retrieve(request, parsed)
            verifier: DeterministicVerifier = pipeline.verifier
            universal = DataIssue(
                issue_id="comparacao_lacuna_global", kind=IssueKind.UNPARSED_FRAGMENT
            )
            simulated = original.model_copy(update={"issues": (*original.issues, universal)})
            try:
                before = verifier.verify(request, parsed, original)
                after = verifier.verify(request, parsed, simulated)
            except VerificationError:
                shifts["pedidos_com_verificacao_interrompida"] += 1
                continue
            shifts[f"{before.status.value}/{after.status.value}"] += 1
            shifts["delimitacoes_perdidas"] += before.proven_boundary and not after.proven_boundary
    return summary | {"estados_escopo_vs_lacuna_global": dict(shifts)}


def run_configuration(settings, snapshot, split, phase, requests, evidence, ids, *, mode=None):
    runtime = Path(__file__).resolve().parents[1]
    code = {
        path.relative_to(runtime).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (
            *sorted((runtime / "src").rglob("*.py")),
            Path(__file__).resolve(),
            runtime / "uv.lock",
        )
    }
    frozen = {
        "snapshot": snapshot,
        "entrada": INPUT_REVISION,
        "modelo": settings.model_dump(mode="json"),
        "codigo": fingerprint(code),
        "recuperacao": QUERY_VERSION,
        "politica": "1.0",
        "revisao_politica": POLICY_REVISION,
        "modo_operacional": resolve_mode(mode).value,
        "prompt": fingerprint(
            {"i": interpretation.SYSTEM_PROMPT, "t": investigation.SYSTEM_PROMPT}
        ),
        "limites": AgentLimits().model_dump(mode="json"),
        "split": fingerprint(split),
    }
    config = frozen | {
        "phase": phase,
        "pedidos": fingerprint(
            {
                key: (requests[key].model_dump(mode="json"), asdict(evidence[key]))
                for key in sorted(ids)
            }
        ),
    }
    return frozen, config


def private_run(args):
    mode = resolve_mode(getattr(args, "modo", None))
    execution_arg = getattr(args, "execution", None)
    if execution_arg and (execution := external_path(execution_arg)).exists():
        observed, digest = _checkpoint_metadata(execution)
        if (
            observed.get("modo_operacional") != mode
            or observed.get("revisao_politica") != POLICY_REVISION
            or fingerprint(observed) != digest
        ):
            raise ValueError("modo_ou_politica_do_checkpoint_incompativel")
    store = load_readonly_snapshot(external_path(args.db))
    root = external_path(args.root)
    requests, evidence, diagnostics = scan_requests(root, store)
    if (
        diagnostics["falhas_individuais"]
        or diagnostics["falhas_sistemicas"]
        or diagnostics["referencias_temporais"].get("slack_unix_id_legado")
    ):
        raise ValueError("pedidos_incompativeis_consulte_preflight")
    if args.phase == "reconciliar":
        return inventory(store) | {
            "solicitacoes": dict(
                sorted(
                    Counter(
                        f"{value.requester.channel.value}/{value.requester.identity_status.value}"
                        for value in requests.values()
                    ).items()
                )
            ),
        }
    ids, split = selected_ids(external_path(args.split), args.phase)
    if not ids <= requests.keys():
        raise ValueError("IDs rotulados ausentes da origem")
    gold = parse_gold(external_path(args.gold), ids)
    auth_path = external_path(args.auth) if args.auth else None
    auth_hash = hashlib.sha256(auth_path.read_bytes()).hexdigest() if auth_path else None
    authorized = parse_authorizations(auth_path, ids) if auth_path else {}
    if auth_path and hashlib.sha256(auth_path.read_bytes()).hexdigest() != auth_hash:
        raise ValueError("autorizacoes_alteradas_durante_a_leitura")
    settings = InferenceSettings(port=args.port, model=args.model, digest=args.digest)
    backend = OllamaBackend(settings)
    pipeline = sqlite_pipeline(store, backend, mode=mode)
    frozen, config = run_configuration(
        settings, store.snapshot(), split, args.phase, requests, evidence, ids, mode=mode
    )
    manifest = external_path(args.config)
    if args.phase == "reserva" and not manifest.exists():
        raise ValueError("congele primeiro a configuração no desenvolvimento")
    if args.freeze and (args.phase != "desenvolvimento" or manifest.exists()):
        raise ValueError("congelamento exige desenvolvimento e um manifesto novo")
    if manifest.exists() and json.loads(manifest.read_text()) != frozen:
        raise ValueError("configuração divergente do congelamento")
    execution = external_path(args.execution)
    if execution == store.path or execution.is_relative_to(root):
        raise ValueError("banco de execução deve ficar separado da origem")
    run = ExecutionStore(execution, config)
    try:
        run.enqueue(sorted(ids))
        already = len(run.results())
        started = time.perf_counter()
        for key in sorted(ids):
            if run.get_checkpoint(key, "referencia_de_origem") is None:
                run.checkpoint(key, "referencia_de_origem", json.dumps(asdict(evidence[key])))
        BatchRunner(run, pipeline, requests.__getitem__).run()
        elapsed = time.perf_counter() - started
        results = run.results()
        if {item.request_id for item in results} != ids:
            raise ValueError("partição incompleta")
        scope = (
            compare_scope(store, pipeline, run, requests, ids)
            if args.phase == "desenvolvimento"
            else None
        )
        if args.freeze:
            with manifest.open("x", encoding="utf-8") as handle:
                json.dump(frozen, handle, sort_keys=True)
        return {
            "relevancia_lacunas": scope,
            "fase": args.phase,
            "configuracao_execucao": fingerprint(config),
            "sha256_autorizacoes": auth_hash,
            "ambiente": hardware(),
            "avaliacao": evaluate_results(results, gold, authorized),
            "desempenho": summarize_run(run, elapsed, len(results) - already),
        }
    finally:
        run.close()


def prepare_partition(args):
    destination = external_path(args.split)
    root = external_path(args.root)
    gold = read_gold(external_path(args.gold))
    if destination.exists():
        # Partição já congelada: verificação íntegra e independente do snapshot financeiro,
        # que pode ainda não existir. A conferência dos pedidos fica no preflight.
        _, manifest = selected_ids(destination, "amostra")
        if set(manifest["development"]) | set(manifest["holdout"]) != gold.keys():
            raise ValueError("particao_nao_cobre_gabarito")
        return {"particao": "preservada", "verificacao": "independente_do_snapshot"}
    store = load_readonly_snapshot(external_path(args.db))
    requests = load_requests(root, store)
    if not gold.keys() <= requests.keys() or len(requests.keys() - gold.keys()) != 7800:
        raise ValueError("conjuntos_divergentes")
    prepared = input_groups(args, requests, gold)
    if prepared is None or not args.labels:
        return {"particao": "pendente", "insumo": "mapa_revisado_ou_rotulos_agrupados"}
    grouped_split(prepared)
    labels = external_path(args.labels)
    if not labels.exists():
        with labels.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(GROUP_FIELDS)
            writer.writerows(
                (row.request_id, row.action.value, row.group, row.text) for row in prepared
            )
    return freeze(argparse.Namespace(labels=labels, output=destination))


def authorization_sheet(args):
    """Liste apenas a tarefa de revisão, em arquivo privado criado por opção expressa."""
    execution, output = external_path(args.execution), external_path(args.output)
    ids, _ = selected_ids(external_path(args.split), args.auth_phase)
    with closing(sqlite3.connect(execution.as_uri() + "?mode=ro", uri=True)) as db:
        config = json.loads(
            db.execute("SELECT value FROM run_meta WHERE key='config_json'").fetchone()[0]
        )
        if config.get("entrada") != INPUT_REVISION or config.get("phase") != args.auth_phase:
            raise ValueError("execucao_de_outra_fase_ou_versao")
        results = db.execute(
            "SELECT request_id,acao,protocolo FROM results ORDER BY request_id"
        ).fetchall()
    if {key for key, _, _ in results} != ids:
        raise ValueError("fase_incompleta")
    sends = [
        (key, protocol, "indeterminada")
        for key, action, protocol in results
        if action == Action.SEND
    ]
    with output.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(AUTH_HEADER)
        writer.writerows(sends)
    return {"envios_para_revisao": len(sends)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "phase",
        choices=(
            "preflight",
            "preparar-particao",
            "reconciliar",
            "amostra",
            "desenvolvimento",
            "reserva",
            "preparar-autorizacoes",
        ),
    )
    for name in (
        "root",
        "db",
        "split",
        "gold",
        "auth",
        "execution",
        "config",
        "encodings",
        "labels",
        "groups",
        "output",
    ):
        parser.add_argument(f"--{name}", type=Path, required=name in ("root", "db"))
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--checkpoint", action="append", type=Path, default=[])
    parser.add_argument(
        "--check-authorization", action="append", nargs=2, metavar=("FASE", "CSV"), default=[]
    )
    parser.add_argument(
        "--auth-phase", choices=("amostra", "desenvolvimento", "reserva"), default="desenvolvimento"
    )
    parser.add_argument("--port", type=int, default=11437)
    parser.add_argument("--model", default="qwen3.5:9b-q4_K_M")
    parser.add_argument("--digest")
    parser.add_argument("--modo", choices=tuple(OperationalMode))
    args = parser.parse_args()
    try:
        args.modo = resolve_mode(args.modo)
    except ValueError as error:
        parser.error(str(error))
    if pwd.getpwuid(os.getuid()).pw_name == "devprojeto":
        raise SystemExit("Execução privada reservada ao candidato fora da conta DEV.")
    required = {
        "preflight": ("gold",),
        "preparar-particao": ("gold", "split"),
        "preparar-autorizacoes": ("split", "execution", "output"),
        "reconciliar": (),
    }.get(args.phase, ("split", "gold", "execution", "config", "digest"))
    if any(getattr(args, item) is None for item in required):
        parser.error("faltam argumentos para a fase selecionada")
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        operation = {
            "preflight": preflight,
            "preparar-particao": prepare_partition,
            "preparar-autorizacoes": authorization_sheet,
        }.get(args.phase, private_run)
        result = operation(args)
        print(json.dumps(result, ensure_ascii=False))
        if args.phase == "preflight" and result["estado"] == "bloqueado":
            raise SystemExit(2)
        if args.phase == "preparar-particao" and result.get("particao") == "pendente":
            raise SystemExit(2)
    except Exception as error:
        raise SystemExit(
            json.dumps({"estado": "falhou", "excecao": type(error).__name__})
        ) from None


if __name__ == "__main__":
    main()
