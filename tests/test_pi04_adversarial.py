"""Ensaios adversariais do auditor independente (PI-04, commit f0c1bf7).

Somente material sintético. Variação independente do teste existente
``tests/test_pi04.py::test_rastro_danificado_so_acrescenta_hipotese``: o mesmo
campo de protocolo danificado, contendo o protocolo integral de P1, mas com o
dano à esquerda (ou separador interno alterado) em vez de sufixo/truncamento.

Expectativa da política ratificada (PI-04, linha "Rastro relevante em campo de
identidade danificado"; P3-A; P2) e da decisão registrada pelo próprio candidato
(docs/05 §Intervenção final: "Rastro em campo danificado ... justifica[m]
investigar um vínculo"): a decisão não pode passar de ``escalar`` a ``enviar``
conforme a posição do dano no mesmo campo de identidade.
"""

import pytest

from olx_finance.contracts.interpretation import Clue
from olx_finance.contracts.policy import Action
from tests.test_finance_data import HEADER, P1, clue, line
from tests.test_finance_data import dataset as base_dataset  # noqa: F401
from tests.test_pacote2c import decide, rebuilt

TXT = "comprovantes/txt/auditor_pi04.txt"
PROTOCOL = clue(Clue.PROTOCOL, P1)
DATE = clue(Clue.DATE, "08/09/2026")
AMOUNT = clue(Clue.AMOUNT, "640,10")


def _store(base, identifier):
    # Mesma ocorrência do teste existente: valor, data e CNPJ divergentes de P1,
    # portanto sem dupla concordante; o único vínculo observável é o rastro.
    row = line(identifier, amount="999,00", date="18/09/2026", tax="99000000900011")
    return rebuilt(base, {TXT: HEADER + "\n" + row})


@pytest.mark.parametrize("criteria", [(PROTOCOL,), (DATE, AMOUNT)])
def test_controle_sufixo_danificado_escala(base_dataset, criteria):  # noqa: F811
    # Controle: reproduz o comportamento já coberto pelo candidato.
    assert decide(_store(base_dataset, P1 + "X"), *criteria).row.acao == Action.ESCALATE


@pytest.mark.parametrize("criteria", [(PROTOCOL,), (DATE, AMOUNT)])
@pytest.mark.parametrize(
    "identifier",
    [
        "X" + P1,  # ruído à esquerda, protocolo integral preservado
        "#" + P1,
        "Nº " + P1,
        "PAG-2026/000001",  # separador interno alterado, ano e sequência integrais
    ],
)
def test_rastro_integral_com_dano_nao_prefixal_nao_libera_envio(base_dataset, criteria, identifier):  # noqa: F811
    store = _store(base_dataset, identifier)
    result = decide(store, *criteria)
    # Política: rastro relevante em campo de identidade danificado é indício a
    # investigar; persistindo a possibilidade de conflito, impede envio.
    assert result.row.acao != Action.SEND, (
        identifier,
        result.row.acao,
        result.audit.evidence.get("t3_admitidos"),
    )


@pytest.mark.parametrize("identifier", ["X" + P1, P1 + "X"])
def test_equivalencia_posicao_do_dano(tmp_path, identifier):
    # Apenas a fixture mudou: cada conteúdo tem seu próprio snapshot imutável.
    folders = (tmp_path / "sufixo", tmp_path / "variante")
    for folder in folders:
        folder.mkdir()
    reference = decide(_store(base_dataset.__wrapped__(folders[0]), P1 + "X"), PROTOCOL).row.acao
    assert (
        decide(_store(base_dataset.__wrapped__(folders[1]), identifier), PROTOCOL).row.acao
        == reference
    )
