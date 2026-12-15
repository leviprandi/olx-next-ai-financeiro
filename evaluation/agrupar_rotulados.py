"""Sugestões locais de agrupamento para a partição interna dos 200 rótulos."""

import argparse
import csv
import hashlib
import json
import os
import pwd
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from rapidfuzz.fuzz import ratio

from evaluation.pacote2 import load_requests, read_gold, selected_ids
from evaluation.private_run import (
    GROUP_FIELDS,
    SEED,
    Label,
    correlated_groups,
    external_path,
    freeze,
    grouped_split,
    read_labels,
    rows,
    write_private,
)
from olx_finance.contracts.policy import Action
from olx_finance.data.normalize import PROTO, amount, payment_date, protocol, tax_id
from olx_finance.execution.integration import load_readonly_snapshot

VERSION = "olx-agrupamento-1"
MIN_RATIO = 94
MAX_REVIEW = 200
MAX_PRECAUTION = 12
CONFLICT = "indicios_conflitantes_ou_qualificadores_distintos"
PROTOCOL = re.compile(rf"(?<!\w){PROTO.pattern}(?!\w)", PROTO.flags)
TAX = re.compile(r"(?<!\d)(?:\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{14})(?!\d)")
DATE = re.compile(r"(?<![\d/])(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})(?![\d/])")
AMOUNT = re.compile(r"r\$\s*([+-]?\d[\d.,]*\d|[+-]?\d)(?![\d/])", re.I)
SUPPLIER = re.compile(r"\bfornecedor(?:a)?\s*[: ]\s*([^,;\n.!?]+)")
QUALIFIER = re.compile(
    r"\b(?:não|sem|exceto|menos|negado|cancelado|ou|mas|corrig\w*|retific\w*|"
    r"correção|corrij\w*|na verdade|em vez de|desconsider\w*|enganei|por volta de|cerca de|aprox\w*)\b"
)
HEADER = (
    "id_a",
    "id_b",
    "canal_a",
    "canal_b",
    "indicios",
    "bloco",
    "tamanho_bloco",
    "estrutura_bloco",
    "protocolos_a",
    "protocolos_b",
    "texto_a",
    "texto_b",
    "decisao",
)
SPLIT_FILES = ("split.json", "amostra-desenvolvimento.json", "concluido.json")


class Pending(ValueError):
    """Impedimento expresso por código fixo, sem dados individuais."""


@dataclass(frozen=True)
class Case:
    id: str
    text: str
    action: Action
    references: str
    channel: str


@dataclass(frozen=True)
class Clues:
    text: str
    mentioned: frozenset[str]
    gold: frozenset[str]
    exact: str | None
    taxes: frozenset[str]
    dates: frozenset
    amounts: frozenset
    supplier: str | None
    qualifiers: tuple[str, ...]

    @property
    def has_anchor(self):
        return bool(self.mentioned or self.taxes or (self.dates and self.amounts))


def matches(values, normalize):
    result = set()
    for value in values:
        try:
            result.add(normalize(value))
        except ValueError:
            continue
    return frozenset(result)


def clues(case):
    # Mantém acentos, sinais, pontuação, ordem e palavras de negação.
    text = " ".join(unicodedata.normalize("NFC", case.text).casefold().split())
    references = case.references.split("|")
    gold = matches(references, protocol)
    exact = (
        next(iter(gold))
        if case.action == Action.SEND and len(references) == len(gold) == 1
        else None
    )
    supplier = SUPPLIER.search(text)
    return Clues(
        text,
        matches((item[0] for item in PROTOCOL.finditer(text)), protocol),
        gold,
        exact,
        matches(TAX.findall(text), tax_id),
        matches(DATE.findall(text), payment_date),
        matches(AMOUNT.findall(text), amount),
        supplier[1].strip() if supplier else None,
        tuple(QUALIFIER.findall(text)),
    )


def review_reason(a, b):
    shared = a.gold & b.gold
    reasons = []
    if len(shared) >= 2 and 2 * len(shared) >= len(a.gold | b.gold):
        reasons.append("listas_de_protocolos_sobrepostas")
    if a.mentioned & b.mentioned:
        reasons.append("protocolo_literal_compartilhado")
    elif shared and shared & (a.mentioned | b.mentioned):
        reasons.append("protocolo_do_gabarito_ancorado_em_texto")
    compatible = (
        a.qualifiers == b.qualifiers
        and all(
            not (left and right) or left == right
            for left, right in (
                (a.mentioned, b.mentioned),
                (a.taxes, b.taxes),
                (a.dates, b.dates),
                (a.amounts, b.amounts),
            )
        )
        and not (a.exact and b.exact and a.exact != b.exact)
    )
    same_values = bool(a.dates & b.dates and a.amounts & b.amounts)
    if (
        compatible
        and same_values
        and (a.taxes & b.taxes or a.supplier and a.supplier == b.supplier)
    ):
        reasons.append("fornecedor_data_valor")
    if (
        compatible
        and (shared or a.mentioned & b.mentioned or same_values)
        and min(len(a.text), len(b.text)) >= 40
        and ratio(a.text, b.text) >= MIN_RATIO
    ):
        reasons.append("texto_proximo_com_indicios")
    if reasons and not compatible:
        reasons.append(CONFLICT)
    return tuple(reasons)


def components(nodes, edges):
    neighbors = {node: set() for node in nodes}
    for a, b in edges:
        neighbors[a].add(b)
        neighbors[b].add(a)
    seen = set()
    groups = []
    for node in sorted(neighbors):
        if node in seen:
            continue
        stack = [node]
        seen.add(node)
        group = []
        while stack:
            current = stack.pop()
            group.append(current)
            unseen = neighbors[current] - seen
            seen.update(unseen)
            stack.extend(unseen)
        groups.append(tuple(sorted(group)))
    return groups


def auto_groups(cases, evidence):
    anchors = {}
    normalized = {}
    links = []
    counts = Counter()
    for case in sorted(cases, key=lambda item: item.id):
        item = evidence[case.id]
        if item.exact:
            previous = anchors.setdefault(item.exact, case.id)
            if previous != case.id:
                links.append((previous, case.id))
                counts["vinculos_protocolo_unico_envio"] += 1
        # Reproduz a proteção do congelador existente contra duplicatas de texto.
        legacy = " ".join(unicodedata.normalize("NFKC", case.text).casefold().split())
        previous = normalized.setdefault(legacy, case.id)
        if previous != case.id:
            links.append((previous, case.id))
            if item.has_anchor and item.text == evidence[previous].text:
                counts["vinculos_texto_util_identico"] += 1
            else:
                counts["co_lotacoes_preventivas_congelador"] += 1
    return components(evidence, links), counts


def plan(cases):
    evidence = {case.id: clues(case) for case in cases}
    initial, statistics = auto_groups(cases, evidence)
    group_ids = {key: group[0] for group in initial for key in group}
    candidates = {}
    pair_count = 0
    insufficient = 0
    for a, b in combinations(sorted(evidence), 2):
        x, y = group_ids[a], group_ids[b]
        if x == y:
            continue
        reasons = review_reason(evidence[a], evidence[b])
        if not reasons:
            insufficient += 1
            continue
        pair_count += 1
        key = tuple(sorted((x, y)))
        score = (CONFLICT not in reasons, len(reasons), ratio(evidence[a].text, evidence[b].text))
        if key not in candidates or score > candidates[key][0]:
            candidates[key] = (score, a, b, reasons)
    return (
        initial,
        candidates,
        {
            **statistics,
            "pares_entre_grupos_com_evidencia_insuficiente": insufficient,
            "pares_plausiveis": pair_count,
            "relacoes_para_revisao": len(candidates),
        },
    )


def structure(groups, links):
    return (
        "todos_os_pares_ligados"
        if all(pair in links for pair in combinations(groups, 2))
        else "cadeia_transitiva"
    )


def spreadsheet_cell(value):
    # IDs e texto do corpus são dados não confiáveis também ao abrir o CSV.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def review_table(cases, initial, candidates):
    by_id = {item.id: item for item in cases}
    sizes = {group[0]: len(group) for group in initial}
    blocks = {}
    for index, group in enumerate(components(sizes, candidates), 1):
        size = sum(sizes[node] for node in group)
        shape = structure(group, candidates)
        for node in group:
            blocks[node] = (str(index), str(size), shape)
    for (x, _), (_, a, b, reasons) in sorted(candidates.items()):
        left, right = by_id[a], by_id[b]
        yield dict(
            zip(
                HEADER,
                map(
                    spreadsheet_cell,
                    (
                        json.dumps(a, ensure_ascii=False),
                        json.dumps(b, ensure_ascii=False),
                        left.channel,
                        right.channel,
                        " | ".join(reasons),
                        *blocks[x],
                        left.references,
                        right.references,
                        left.text,
                        right.text,
                        "",
                    ),
                ),
                strict=True,
            )
        )


def selected_groups(initial, decisions, conservative, conflicts=()):
    seeds = {group[0]: group for group in initial}
    pending = {edge for edge, vote in decisions.items() if not vote}
    included = {edge for edge, vote in decisions.items() if vote == "juntar"}
    if pending and not conservative:
        raise Pending("revisao_pendente")
    if pending.intersection(conflicts):
        raise Pending("revisao_indispensavel_em_indicios_conflitantes")
    proposed = included | pending
    final = components(seeds, proposed)
    for group in final:
        members = set(group)
        if any(
            a in members and b in members and vote == "separar"
            for (a, b), vote in decisions.items()
        ):
            raise Pending("revisao_transitiva_contradiz_separacao")
        if any(a in members and b in members for a, b in pending):
            size = sum(len(seeds[node]) for node in group)
            if size > MAX_PRECAUTION or structure(group, proposed) == "cadeia_transitiva":
                raise Pending("revisao_indispensavel_em_bloco_transitivo_ou_grande")
    return [tuple(sorted(key for node in group for key in seeds[node])) for group in final], len(
        pending
    )


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def private_path(path):
    path = external_path(path)
    if path.is_relative_to(Path("/Users/Shared")):
        raise Pending("artefato_privado_em_area_compartilhada")
    return path


def identity(cases):
    data = [
        (item.id, item.text, item.references, item.action.value, item.channel) for item in cases
    ]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def load_cases(args, gold):
    if not args.root or not args.db:
        raise Pending("raiz_e_snapshot_necessarios")
    requests = load_requests(private_path(args.root), load_readonly_snapshot(private_path(args.db)))
    if not gold.keys() <= requests.keys():
        raise Pending("ids_rotulados_ausentes")
    # O mecanismo estrutural local encontra IDs; só estes 200 objetos entram no agrupamento.
    return [
        Case(
            key,
            requests[key].text,
            gold[key][0],
            gold[key][1],
            requests[key].requester.channel.value,
        )
        for key in sorted(gold)
    ]


def split_report(split, gold, labels_path):
    sample, manifest = selected_ids(split, "amostra")
    development, holdout = (set(manifest[key]) for key in ("development", "holdout"))
    if development | holdout != gold.keys():
        raise Pending("split_diverge_dos_rotulados")
    actions = {}
    for name, keys in (("desenvolvimento", development), ("reserva", holdout)):
        count = Counter(gold[key][0].value for key in keys)
        if set(count) != {item.value for item in Action}:
            raise Pending("particao_sem_tres_classes")
        actions[name] = {"n": len(keys), "acoes": dict(count)}
    audit = "rotulos_do_congelamento_ausentes"
    if labels_path is not None and labels_path.exists():
        if manifest.get("labeled_sha256") != digest(labels_path):
            raise Pending("hash_de_rotulos_diverge_do_split")
        labels = read_labels(labels_path)
        if {item.request_id for item in labels} != gold.keys() or any(
            item.action != gold[item.request_id][0] for item in labels
        ):
            raise Pending("rotulos_divergem_do_gabarito")
        if any(
            (keys := {item.request_id for item in group}) & development and keys & holdout
            for group in correlated_groups(labels)
        ):
            raise Pending("grupo_dividido")
        sample_file = json.loads((split / "amostra-desenvolvimento.json").read_text())
        by_id = {item.request_id: item for item in labels}
        if any(
            row.get("action") != by_id[row["id"]].action.value
            or row.get("text") != by_id[row["id"]].text
            for row in sample_file["rows"]
        ):
            raise Pending("amostra_diverge_dos_rotulos")
        audit = "nenhum_grupo_dividido"
    return {
        **actions,
        "amostra_somente_desenvolvimento": len(sample),
        "intersecao": 0,
        "grupos_na_particao": audit,
        "sha256_artefatos": {name: digest(split / name) for name in SPLIT_FILES},
    }


def write_csv(path, fields, records):
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)


def execute(args):
    gold = read_gold(private_path(args.gold))
    split, work = private_path(args.split), private_path(args.work)
    labels_path = (
        private_path(args.labels_existentes)
        if args.labels_existentes
        else work / "rotulos-agrupados.csv"
    )
    if split.exists():
        return {"estado": "particao_existente_preservada", **split_report(split, gold, labels_path)}
    if args.labels_existentes:
        raise Pending("rotulos_existentes_servem_apenas_para_auditar_split_previo")
    cases = sorted(load_cases(args, gold), key=lambda item: item.id)
    if {item.action for item in cases} != set(Action):
        raise Pending("gabarito_sem_tres_classes")
    initial, candidates, statistics = plan(cases)
    summary = {
        "criterios": VERSION,
        "metodo": "protocolos_e_texto_com_revisao_de_componentes",
        "rapidfuzz_minimo": MIN_RATIO,
        "limite_revisao": MAX_REVIEW,
        "maximo_bloco_preventivo": MAX_PRECAUTION,
        "seed": SEED,
        "estatisticas": dict(statistics),
        "grupos_iniciais_por_tamanho": dict(Counter(map(len, initial))),
    }
    if len(candidates) > MAX_REVIEW:
        return {"estado": "limite_revisao_excedido", **summary}
    sheet = work / "revisao.csv"
    metadata = work / "plano.json"
    table = list(review_table(cases, initial, candidates))
    bound = {
        "criterios": VERSION,
        "entrada_sha256": identity(cases),
        "seed": SEED,
        "rapidfuzz_minimo": MIN_RATIO,
        "limite_revisao": MAX_REVIEW,
        "maximo_bloco_preventivo": MAX_PRECAUTION,
    }
    if args.operacao == "sugerir":
        work.mkdir(mode=0o700)
        write_csv(sheet, HEADER, table)
        write_private(metadata, bound)
        return {"estado": "proposto", **summary}
    if json.loads(metadata.read_text()) != bound:
        raise Pending("dados_ou_criterios_divergem_da_revisao")
    expected = {
        (row["id_a"], row["id_b"]): (key, row)
        for key, row in zip(sorted(candidates), table, strict=True)
    }
    decisions = {}
    for row in rows(sheet, HEADER):
        vote = row["decisao"].strip().casefold()
        row["decisao"] = ""
        reference = expected.get((row["id_a"], row["id_b"]))
        if (
            not reference
            or reference[0] in decisions
            or reference[1] != row
            or vote not in ("", "juntar", "separar")
        ):
            raise Pending("folha_de_revisao_modificada_ou_decisao_invalida")
        decisions[reference[0]] = vote
    if decisions.keys() != candidates.keys():
        raise Pending("relacoes_ausentes_na_folha_de_revisao")
    conflicts = {pair for pair, (_, _, _, reasons) in candidates.items() if CONFLICT in reasons}
    groups, precaution = selected_groups(initial, decisions, args.conservador, conflicts)
    assigned = {key: group[0] for group in groups for key in group}
    labels = [Label(item.id, item.action, assigned[item.id], item.text) for item in cases]
    try:
        grouped_split(labels)  # valide viabilidade antes de publicar os artefatos
    except ValueError:
        raise Pending("grupos_impedem_particao_com_tres_classes") from None
    records = [
        {
            "Id_pedido": item.request_id,
            "acao": item.action.value,
            "grupo": item.group,
            "texto": item.text,
        }
        for item in labels
    ]
    if labels_path.exists():
        if list(rows(labels_path, GROUP_FIELDS)) != records:
            raise Pending("rotulos_preparados_divergem_da_revisao")
    else:
        write_csv(labels_path, GROUP_FIELDS, records)
    result = freeze(argparse.Namespace(labels=labels_path, output=split))
    report = {
        "estado": "congelado",
        **summary,
        **result,
        **split_report(split, gold, labels_path),
        "grupos_finais_por_tamanho": dict(Counter(map(len, groups))),
        "decisoes_humanas": dict(Counter(v for v in decisions.values() if v)),
        "relacoes_co_lotadas_por_precaucao": precaution,
        "sha256_rotulos": digest(labels_path),
    }
    write_private(work / "relatorio-congelamento.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operacao", choices=("sugerir", "congelar"))
    for name in ("root", "db", "gold", "split", "work", "labels-existentes"):
        parser.add_argument(f"--{name}", type=Path, required=name in {"gold", "split", "work"})
    parser.add_argument("--conservador", action="store_true")
    args = parser.parse_args()
    if pwd.getpwuid(os.getuid()).pw_name == "devprojeto":
        raise SystemExit("Agrupamento dos rótulos reservado à conta pessoal.")
    os.umask(0o077)
    try:
        report = execute(args)
    except Pending as error:
        report = {"estado": "bloqueado", "motivo": str(error)}
    except Exception as error:
        report = {"estado": "bloqueado", "tipo": type(error).__name__}
    print(json.dumps(report, ensure_ascii=False))
    if report["estado"] in ("bloqueado", "limite_revisao_excedido"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
