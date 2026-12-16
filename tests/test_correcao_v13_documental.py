"""Regressões v1.3: coerência por pagamento na contraprova documental e defeitos não materiais."""
# ruff: noqa: F811

from datetime import date

import pytest

from olx_finance.contracts.interpretation import Clue
from olx_finance.contracts.retrieval import IssueKind, Quality, SourceRef, SourceState
from olx_finance.contracts.verification import IdentificationStatus
from olx_finance.data import documentary
from olx_finance.data.query import Range
from olx_finance.data.retrieval import Criterion, SQLiteRetrieval
from tests.p1b.helpers import by_protocol as by_protocol_clue
from tests.p1b.helpers import (
    candidate,
    fact,
    interpretation,
    issue,
    make_request,
    mention,
    occurrence,
    retrieval,
)
from tests.p1b.test_verifier import verifier
from tests.test_finance_data import (  # noqa: F401
    HEADER,
    P1,
    P2,
    TAX,
    TAX_OTHER,
    clue,
    coverage,
    dataset,
    line,
    search,
    store,
)
from tests.test_pacote2c import rebuilt

S = IdentificationStatus
ALIEN = "PAG-2026-000777"


def group(db, supplier=None, taxes=(), dates=(), amounts=()):
    return documentary.Targets(
        frozenset(),
        frozenset(supplier or ()),
        frozenset(taxes),
        frozenset(amounts),
        frozenset(dates),
    )


def source_ids(store, defects):
    return {store.origin_path(item.source.file_id) for item in defects if item.source}


def test_atributos_de_pagamentos_distintos_nao_formam_relacao(store):
    # Fornecedor de P1 e data/valor de P2 coexistem em uma linha sem protocolo.
    payment_one = group(None, {"aurora pixel"}, {TAX}, {date(2026, 9, 8)}, {64010})
    payment_two = group(None, {"bosque lunar"}, {TAX_OTHER}, {date(2026, 9, 18)}, {15000})
    pooled = documentary.Targets(
        frozenset(),
        payment_one.suppliers | payment_two.suppliers,
        payment_one.tax_ids | payment_two.tax_ids,
        payment_one.amounts | payment_two.amounts,
        payment_one.dates | payment_two.dates,
    )
    empty = group(None)
    with store.read() as db:
        _, mixed = documentary.collect(db, pooled)
        _, separated = documentary.collect(db, pooled, groups=(payment_one, payment_two, empty))
    tabela = "comprovantes/txt/tabela.txt"
    assert tabela in source_ids(store, mixed)  # comportamento anterior contaminava
    assert tabela not in source_ids(store, separated)


@pytest.mark.parametrize(
    "text,related",
    [
        ("aurora pixel v15000", True),
        ("aurora pixel\tv15000", False),
        ("aurora  pixel v15000", False),
        ("aurora pixel xv15000", False),
    ],
)
def test_indice_documental_preserva_fronteiras_literais(monkeypatch, text, related):
    lookup_row = ("f1", "linha:1", text, None, None, None, None, None, None, None, None)
    monkeypatch.setattr(documentary, "lookup", lambda *args, **kwargs: (lookup_row,))
    targets = group(None, {"aurora pixel"}, amounts={15000})
    candidates, defects = documentary.collect(None, targets, groups=(targets,))
    assert not candidates
    assert bool(defects) is related
    if related:
        assert defects[0].affected_fields == ("fornecedor", "valor")


def test_evidencia_de_outro_pagamento_nao_vira_candidato_plausivel(dataset):  # noqa: F811
    store = rebuilt(
        dataset,
        {
            "comprovantes/txt/outro.txt": HEADER
            + "\n"
            + line(ALIEN, amount="-640,10", date="08/09/2026")
        },
    )
    payment_one = group(None, {"aurora pixel"}, {TAX}, {date(2026, 9, 8)}, {64010})
    supplier_only = Criterion("supplier_name", ("aurora pixel",), (TAX,))
    day = Criterion("payment_date", (Range(date(2026, 9, 8), date(2026, 9, 8)),))
    with store.read() as db:
        pooled = documentary.make_targets(db, (supplier_only,), ())
        pooled = documentary.Targets(
            pooled.protocols,
            pooled.suppliers | payment_one.suppliers,
            pooled.tax_ids | payment_one.tax_ids,
            payment_one.amounts,
            payment_one.dates,
        )
        # Só o grupo do pagamento P1 relaciona o fragmento: justifica investigar, não candidatar.
        request_only = documentary.make_groups(db, (supplier_only,), ())[-1]
        ids_old, _ = documentary.collect(db, pooled)
        ids_new, _ = documentary.collect(db, pooled, groups=(payment_one, request_only))
        coherent = documentary.make_groups(db, (supplier_only, day), ())[-1]
        ids_request, _ = documentary.collect(
            db, documentary.make_targets(db, (supplier_only, day), ()), groups=(coherent,)
        )
    assert ids_old and not ids_new
    assert ids_request == ids_old  # pistas do pedido coerentes e consistentes ainda promovem


def test_protocolo_pedido_em_fragmento_continua_promovendo(dataset):
    store = rebuilt(
        dataset,
        {
            "comprovantes/txt/coluna-extra.txt": HEADER
            + ";extra\n"
            + line(ALIEN, amount="-321,90", date="11/10/2026")
            + ";"
            + P2
        },
    )
    request, interpreted = search(clue(Clue.PROTOCOL, P2))
    result = SQLiteRetrieval(store, document_search=True).retrieve(request, interpreted)
    report = coverage(result, "documental")
    recovered = {c.candidate_id: c for c in result.candidates}
    assert ALIEN in {c.protocol for c in recovered.values()}
    assert any(recovered[i].protocol == ALIEN for i in report.candidate_ids)


def test_protocolo_de_outro_pagamento_recuperado_nao_promove(dataset):
    store = rebuilt(
        dataset,
        {
            "comprovantes/txt/cita-outro.txt": HEADER
            + ";extra\n"
            + line(ALIEN, amount="-321,90", date="11/10/2026")
            + ";"
            + P1
        },
    )
    pooled = documentary.Targets(
        frozenset({P1, P2}), frozenset(), frozenset(), frozenset(), frozenset()
    )
    with store.read() as db:
        groups = documentary.make_groups(db, (Criterion("protocol", (P2,)),), ())
        old, _ = documentary.collect(db, pooled)
        new, _ = documentary.collect(db, pooled, groups=groups)
    assert len(old - new) == 1  # o candidato alheio saiu; P1 e P2 seguem pelo protocolo próprio


def test_ferramenta_investigativa_usa_grupos_por_pagamento():
    import inspect

    from olx_finance.data import tools

    assert "groups=documentary.make_groups" in inspect.getsource(tools.BoundFinancialTools)


def test_fragmento_de_candidato_com_extracao_suspeita_continua_bloqueando():
    suspect_fact = occurrence(
        "o2", protocol="SYN-2", supplier="forn-b", day=date(2026, 10, 1), cents=999
    ).model_copy(update={"amount_cents": fact(None, Quality.INVALID, "9x9")})
    cases = {
        "com_defeito_registrado": candidate(
            "c2", (suspect_fact,), protocol="SYN-2", issue_ids=("e1",)
        ),
        "campo_critico_invalido": candidate("c2", (suspect_fact,), protocol="SYN-2"),
    }
    for other in cases.values():
        issues = [fragment(("fornecedor", "valor")), issue("e1", fields=("amount_cents",))]
        ret = retrieval([candidate(), other], issues)
        result = verifier.verify(make_request(), by_protocol_clue(), ret)
        assert result.status == S.INCONCLUSIVE_DEFECT, result


def other_payment():
    return candidate(
        "c2",
        (occurrence("o2", protocol="SYN-2", supplier="forn-b", day=date(2026, 10, 1), cents=999),),
        protocol="SYN-2",
    )


def fragment(fields, source=None):
    base = issue("doc-1", IssueKind.UNPARSED_FRAGMENT, "documental", fields)
    return base.model_copy(
        update={
            "source": source
            or SourceRef(file_id="arquivo-1.xml", position="pos-o2", state=SourceState.QUARANTINED)
        }
    )


def test_fragmento_nao_material_de_pagamento_alheio_nao_bloqueia():
    ret = retrieval([candidate(), other_payment()], [fragment(("fornecedor", "valor"))])
    result = verifier.verify(make_request(), by_protocol_clue(), ret)
    assert result.status == S.IDENTIFIED and result.proven_boundary


def test_fragmento_parcial_com_protocolo_ou_centro_continua_bloqueando():
    for fields in (("protocolo", "valor"), ("fornecedor", "cost_center")):
        ret = retrieval([candidate(), other_payment()], [fragment(fields)])
        result = verifier.verify(make_request(), by_protocol_clue(), ret)
        assert result.status == S.INCONCLUSIVE_DEFECT and not result.proven_boundary


def test_fragmento_sem_origem_identificada_continua_bloqueando():
    orphan = fragment(
        ("fornecedor", "valor"),
        SourceRef(file_id="arquivo-9.xml", position="linha:3", state=SourceState.QUARANTINED),
    )
    result = verifier.verify(
        make_request(), by_protocol_clue(), retrieval([candidate(), other_payment()], [orphan])
    )
    assert result.status == S.INCONCLUSIVE_DEFECT


def test_conflito_material_continua_bloqueando_mesmo_com_fragmento_alheio():
    conflict = issue("cf", IssueKind.MATERIAL_CONFLICT, "protocolo:SYN-1", ("amount_cents",))
    ret = retrieval(
        [candidate(issue_ids=("cf",)), other_payment()], [conflict, fragment(("valor",))]
    )
    result = verifier.verify(make_request(), by_protocol_clue(), ret)
    assert result.status == S.INCONCLUSIVE_DEFECT and "cf" in result.conflict_ids


@pytest.mark.parametrize(
    "kind,scope,fields,position,clears",
    [
        (IssueKind.UNPARSED_FRAGMENT, "documental", ("fornecedor",), "pos-other", True),
        (IssueKind.UNPARSED_FRAGMENT, "documental", ("valor",), "pos-other", False),
        (IssueKind.UNPARSED_FRAGMENT, "documental", ("fornecedor",), "pos-elsewhere", False),
        (IssueKind.UNPARSED_FRAGMENT, "documental", ("extracao_divergente",), "pos-other", False),
        (IssueKind.UNPARSED_FRAGMENT, "documental", ("protocolo",), "pos-other", False),
        (IssueKind.INVALID_FIELD, None, ("supplier_id",), "pos-other", True),
        (IssueKind.INVALID_FIELD, "vinculo:SYN-1", ("supplier_id",), "pos-other", False),
        (IssueKind.INVALID_FIELD, None, ("cost_center",), "pos-other", False),
        (IssueKind.SOURCE_UNAVAILABLE, None, (), "pos-other", False),
        (IssueKind.LOOKUP_FAILURE, None, ("supplier_id",), "pos-other", False),
        (IssueKind.MATERIAL_CONFLICT, None, ("supplier_id",), "pos-other", False),
    ],
)
def test_refutacao_exige_lacuna_local_e_fato_independente(kind, scope, fields, position, clears):
    via = occurrence("other", "SYN-2", supplier=None, cents=999)
    other = candidate("c2", (via,), protocol="SYN-2")
    defect = issue("origin", kind, scope, fields).model_copy(
        update={"source": via.source.model_copy(update={"position": position})}
    )
    interp = interpretation(mention(Clue.AMOUNT, "150,00"), mention(Clue.DATE, "20/11/2026"))
    result = verifier.verify(make_request(), interp, retrieval([candidate(), other], [defect]))
    assert result.plausible_candidate_ids == ("c1",)
    assert result.proven_boundary is clears
    assert ("origin" in (*result.gap_ids, *result.conflict_ids)) is not clears


@pytest.mark.parametrize(
    "protocol,state,linked",
    [
        (None, SourceState.QUARANTINED, False),
        ("SYN-2", SourceState.QUARANTINED, False),
        ("SYN-2", SourceState.INTACT, True),
    ],
)
def test_contraprova_da_origem_preserva_quarentena_e_vinculo(protocol, state, linked):
    via = occurrence(
        "o2", protocol, supplier="forn-a" if linked else "forn-b", cents=999, state=state
    )
    other = candidate("c2", (via,), protocol=protocol)
    defect = fragment(("fornecedor",))
    interp = interpretation(mention(Clue.AMOUNT, "150,00"), mention(Clue.DATE, "20/11/2026"))
    result = verifier.verify(make_request(), interp, retrieval([candidate(), other], [defect]))
    assert result.plausible_candidate_ids == ("c1",)
    assert result.status == S.INCONCLUSIVE_DEFECT and result.gap_ids == (defect.issue_id,)


@pytest.mark.parametrize(
    "original,quality,requested,state,plausible",
    [
        ("03/04/2026", Quality.INVALID, date(2026, 4, 3), SourceState.INTACT, True),
        ("03/04/2026", Quality.INVALID, date(2026, 3, 4), SourceState.INTACT, True),
        ("03/04/2026", Quality.INVALID, date(2026, 11, 20), SourceState.INTACT, False),
        ("03/04/2026", Quality.PARSE_FAILED, date(2026, 11, 20), SourceState.INTACT, True),
        ("03/04/2026", Quality.INVALID, date(2026, 11, 20), SourceState.QUARANTINED, True),
        ("03/04/26", Quality.INVALID, date(2026, 11, 20), SourceState.INTACT, True),
    ],
)
def test_data_ambigua_refuta_somente_com_leituras_delimitadas(
    original, quality, requested, state, plausible
):
    target = candidate(occurrences=(occurrence(day=requested),))
    other = candidate(
        "c2",
        (occurrence("o2", "SYN-2", state=state, payment_date=fact(None, quality, original)),),
        protocol="SYN-2",
    )
    interp = interpretation(
        mention(Clue.AMOUNT, "150,00"), mention(Clue.DATE, requested.strftime("%d/%m/%Y"))
    )
    result = verifier.verify(make_request(), interp, retrieval([target, other]))
    assert result.plausible_candidate_ids == (("c1", "c2") if plausible else ("c1",))


def test_lacuna_sem_corroboracao_preserva_hipoteses_e_impede_conclusao():
    first = candidate(occurrences=(occurrence(cents=None),), issue_ids=("amount",))
    second = candidate("c2", (occurrence("o2", "SYN-2", cents=None),), protocol="SYN-2")
    defect = issue("amount", IssueKind.INVALID_FIELD, fields=("amount_cents",))
    interp = interpretation(mention(Clue.AMOUNT, "150,00"), mention(Clue.DATE, "20/11/2026"))
    result = verifier.verify(make_request(), interp, retrieval([first, second], [defect]))
    assert result.plausible_candidate_ids == ("c1", "c2")
    assert result.status == S.INCONCLUSIVE_DEFECT and result.gap_ids == ("amount",)


def test_sem_pistas_suficientes_nao_identifica():
    result = verifier.verify(
        make_request(),
        interpretation(mention(Clue.SUPPLIER, "Aurora Pixel")),
        retrieval([candidate()]),
    )
    assert result.status == S.INSUFFICIENT_INFORMATION


def corrupted_store(dataset):
    # O valor estruturado extraído (999,00) diverge do valor que o documento traz (640,10).
    return rebuilt(
        dataset,
        {
            "comprovantes/txt/extracao.txt": HEADER
            + ";extra\n"
            + line(ALIEN, amount="-999,00", date="08/09/2026")
            + ";-640,10"
        },
    )


def test_texto_confirma_pedido_e_extracao_contradiz_gera_fragmento_bloqueante(dataset):
    store = corrupted_store(dataset)
    criteria = (
        Criterion("supplier_name", ("aurora pixel",), (TAX,)),
        Criterion("payment_date", (Range(date(2026, 9, 8), date(2026, 9, 8)),)),
        Criterion("amount_cents", (Range(64010, 64010),)),
    )
    with store.read() as db:
        targets = documentary.make_targets(db, criteria, ())
        groups = documentary.make_groups(db, criteria, ())
        ids, defects = documentary.collect(db, targets, groups=groups)
    mine = [d for d in defects if "extracao.txt" in store.origin_path(d.source.file_id)]
    assert mine and all("extracao_divergente" in d.affected_fields for d in mine)


def test_verificador_nao_descarta_fragmento_de_extracao_divergente():
    frag = fragment(("data", "extracao_divergente", "fornecedor", "valor"))
    ret = retrieval([candidate(), other_payment()], [frag])
    result = verifier.verify(make_request(), by_protocol_clue(), ret)
    assert result.status == S.INCONCLUSIVE_DEFECT and not result.proven_boundary


def test_ferramenta_sem_protocolo_nao_perde_bloqueio_de_protocolo_pedido(dataset):
    store = rebuilt(
        dataset,
        {
            "comprovantes/txt/coluna-extra.txt": HEADER
            + ";extra\n"
            + line(ALIEN, amount="-321,90", date="11/10/2026")
            + ";"
            + P2
        },
    )
    request, interpreted = search(clue(Clue.PROTOCOL, P2))
    base = SQLiteRetrieval(store).retrieve(request, interpreted)
    with store.read() as db:
        targets = documentary.make_targets(db, (), base.candidates)
        groups = documentary.make_groups(db, (), base.candidates)
        _, defects = documentary.collect(db, targets, groups=groups)
    assert any("coluna-extra.txt" in store.origin_path(d.source.file_id) for d in defects)
