import csv
import json
from argparse import Namespace

import pytest

from evaluation import agrupar_rotulados as grouping
from evaluation.pacote2 import OFFICIAL_GOLD_HEADER
from evaluation.private_run import read_labels
from olx_finance.contracts.policy import Action

P1 = "PAG-2026-000111"
P2 = "PAG-2026-000222"
P3 = "PAG-2026-000333"


def case(key, text, protocol="", action=Action.ESCALATE, channel="csv"):
    return grouping.Case(key, text, action, protocol, channel)


def test_same_payment_and_exact_text_group_across_channels_and_actions():
    items = [
        case("a", "Preciso do comprovante.", P1, Action.SEND),
        case("b", "Pode mandar o recibo?", "PAG2026000111", Action.SEND, "slack"),
        case("c", "Pode mandar o recibo?", "", Action.ESCALATE, "eml"),
        case("d", f"Envie o recibo {P2}.", P2, Action.SEND),
        case("e", f"ENVIE o recibo {P2}.", "", Action.ESCALATE, "slack"),
    ]
    initial, candidates, stats = grouping.plan(items)
    assert initial == [("a", "b", "c"), ("d", "e")]
    assert not candidates
    assert stats["vinculos_protocolo_unico_envio"] == 1
    assert stats["vinculos_texto_util_identico"] == 1
    assert stats["co_lotacoes_preventivas_congelador"] == 1


def test_textual_similarity_requires_compatible_financial_evidence():
    text = "Fornecedor: Oficina Sintética, pagamento em 10/11/2026 por R$ 100,00."
    base = case("a", text)
    reformulated = case("b", text.replace("pagamento", "pagamnto"), channel="slack")
    changed = case("c", text.replace("100,00", "100,01"))
    misleading = case("d", text.replace("10/11/2026", "11/11/2026"))
    negative = case("e", f"Não é este pagamento. {text}")
    corrected = case("f", f"Corrigindo o valor. {text}")
    supplier_only = case("g", "Fornecedor: Oficina Sintética, outro pedido sem dados.")
    initial, candidates, _ = grouping.plan(
        [
            base,
            reformulated,
            changed,
            misleading,
            negative,
            corrected,
            supplier_only,
        ]
    )
    assert all(len(group) == 1 for group in initial)
    assert set(candidates) == {("a", "b")}
    assert {"fornecedor_data_valor", "texto_proximo_com_indicios"} <= set(candidates["a", "b"][3])


def test_list_overlap_and_conflicting_mentions_require_review():
    items = [
        case("a", f"Recibo {P1} ou {P2}.", f"{P1} | {P2}", Action.CLARIFY),
        case("b", f"Não é {P1}, corrigindo para {P3}.", f"{P1} | {P2} | {P3}", Action.CLARIFY),
        case("c", f"Recibo {P3}?", P3, Action.SEND),
    ]
    initial, candidates, _ = grouping.plan(items)
    assert initial == [("a",), ("b",), ("c",)]
    assert set(candidates) == {("a", "b"), ("b", "c")}
    assert "listas_de_protocolos_sobrepostas" in candidates["a", "b"][3]
    assert "indicios_conflitantes_ou_qualificadores_distintos" in candidates["a", "b"][3]
    assert {
        row["estrutura_bloco"] for row in grouping.review_table(items, initial, candidates)
    } == {"cadeia_transitiva"}


def test_precaution_does_not_close_weak_chains_or_override_rejection():
    initial = [("a",), ("b",), ("c",)]
    with pytest.raises(grouping.Pending, match="bloco_transitivo"):
        grouping.selected_groups(initial, {("a", "b"): "", ("b", "c"): ""}, True)
    with pytest.raises(grouping.Pending, match="contradiz_separacao"):
        grouping.selected_groups(
            initial, {("a", "b"): "juntar", ("b", "c"): "juntar", ("a", "c"): "separar"}, False
        )
    assert grouping.selected_groups(initial, {("a", "b"): "", ("b", "c"): "separar"}, True) == (
        [("a", "b"), ("c",)],
        1,
    )


def test_precaution_requires_explicit_review_for_conflicting_clues():
    with pytest.raises(grouping.Pending, match="indicios_conflitantes"):
        grouping.selected_groups([("a",), ("b",)], {("a", "b"): ""}, True, {("a", "b")})


def test_suggest_review_freeze_and_reproduce_200_ids(tmp_path, monkeypatch):
    gold = tmp_path / "gold.csv"
    actions = tuple(Action)
    cases = [
        case(f"P{i:03}", f"Solicitação sintética {i:03}.", action=actions[i % 3])
        for i in range(200)
    ]
    cases[0] = case("P000", f"Comprovante {P1} ou {P2}?", f"{P1} | {P2}", Action.CLARIFY)
    cases[1] = case("P001", f"Recibo, talvez {P1} ou {P2}.", f"{P1} | {P2}", Action.CLARIFY)
    with gold.open("w") as handle:
        writer = csv.writer(handle)
        writer.writerow(OFFICIAL_GOLD_HEADER)
        writer.writerows((item.id, item.action.value, item.references, "", "") for item in cases)
    monkeypatch.setattr(grouping, "load_cases", lambda *_: cases)
    args = Namespace(
        root=None,
        db=None,
        gold=gold,
        split=tmp_path / "split",
        work=tmp_path / "work",
        labels_existentes=None,
        operacao="sugerir",
        conservador=False,
    )
    proposed = grouping.execute(args)
    assert proposed["estatisticas"]["relacoes_para_revisao"] == 1
    args.operacao = "congelar"
    with pytest.raises(grouping.Pending, match="revisao_pendente"):
        grouping.execute(args)
    sheet = args.work / "revisao.csv"
    rows = list(grouping.rows(sheet, grouping.HEADER))
    original = rows[0].copy()
    rows[0]["texto_a"] = "Alteração não autorizada"
    rows[0]["decisao"] = "juntar"
    sheet.unlink()
    grouping.write_csv(sheet, grouping.HEADER, rows)
    with pytest.raises(grouping.Pending, match="folha_de_revisao_modificada"):
        grouping.execute(args)
    sheet.unlink()
    grouping.write_csv(sheet, grouping.HEADER, [original | {"decisao": "juntar"}])
    result = grouping.execute(args)
    assert result["intersecao"] == 0
    assert result["grupos_na_particao"] == "nenhum_grupo_dividido"
    assert abs(result["desenvolvimento"]["n"] - 120) <= 5
    assert result["reserva"]["n"] + result["desenvolvimento"]["n"] == 200
    assert all(result["desenvolvimento"]["acoes"].values())
    assert all(result["reserva"]["acoes"].values())
    assert "Solicitação" not in json.dumps(result, ensure_ascii=False)
    frozen = json.loads((args.split / "split.json").read_text())
    development, holdout = set(frozen["development"]), set(frozen["holdout"])
    assert development | holdout == {item.id for item in cases}
    assert {"P000", "P001"} <= development or {"P000", "P001"} <= holdout
    assert {item.id: item.action for item in cases} == {
        item.request_id: item.action for item in read_labels(args.work / "rotulos-agrupados.csv")
    }
    monkeypatch.setattr(grouping, "load_cases", lambda *_: list(reversed(cases)))
    replicated = Namespace(
        **(vars(args) | {"split": tmp_path / "split2", "work": tmp_path / "work2"})
    )
    replicated.operacao = "sugerir"
    grouping.execute(replicated)
    target_sheet = replicated.work / "revisao.csv"
    target_sheet.write_bytes(sheet.read_bytes())
    replicated.operacao = "congelar"
    again = grouping.execute(replicated)
    assert again["sha256_artefatos"] == result["sha256_artefatos"]
    assert again["sha256_rotulos"] == result["sha256_rotulos"]
    preserved = grouping.execute(args)
    assert preserved["estado"] == "particao_existente_preservada"
    assert preserved["sha256_artefatos"] == result["sha256_artefatos"]
