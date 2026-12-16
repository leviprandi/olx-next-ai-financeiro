"""Impedimentos operacionais (v1.3/A1): distinguem falha sistêmica de decisão financeira.

``OperationalImpediment`` herda de ``BaseException`` de propósito: os tratadores de falha
segura do pipeline (``except Exception``/``InferenceError``) convertem erros individuais em
escalonamento técnico, e um impedimento sistêmico jamais pode ser absorvido por eles.
Só o ``BatchRunner`` o captura.
"""

from enum import StrEnum
from threading import Lock

# Falhas consecutivas e sem sucesso intercalado exigidas para declarar indisponibilidade do
# provedor. Fica acima da concorrência máxima (4): uma instabilidade pontual que atinge de
# uma vez todos os pedidos em voo não basta; é preciso persistência além dessa rajada.
PROVIDER_FAILURE_THRESHOLD = 5
# Reenvios do mesmo pedido após falha sem cobrança incerta (cada um usa uma época nova).
MAX_REQUEST_ATTEMPTS = 3


class Cause(StrEnum):
    BUDGET = "orcamento_esgotado"
    AUTH = "autenticacao_ou_credito"
    ROUTING = "violacao_de_roteamento"
    PROVIDER = "indisponibilidade_do_provedor"
    LEDGER = "livro_financeiro_bloqueado"
    INTERRUPTED = "interrupcao_do_operador"
    UNCERTAIN = "cobranca_incerta"
    UNAVAILABLE_ONCE = "falha_isolada_do_provedor"


SYSTEMIC = frozenset(
    {Cause.BUDGET, Cause.AUTH, Cause.ROUTING, Cause.PROVIDER, Cause.LEDGER, Cause.INTERRUPTED}
)


class OperationalImpediment(BaseException):  # noqa: N818 - precisa escapar de ``except Exception``
    """Falha operacional: ``cause`` em SYSTEMIC suspende o lote; as demais isolam o pedido.

    ``uncertain`` indica reserva financeira sem desfecho conhecido: o pedido exige
    conciliação e nunca é reenviado automaticamente.
    """

    def __init__(self, cause: Cause, detail: str = "", *, uncertain: bool = False) -> None:
        super().__init__(cause.value, detail)
        self.cause, self.detail, self.uncertain = cause, detail, uncertain

    @property
    def systemic(self) -> bool:
        return self.cause in SYSTEMIC


class BatchSuspended(RuntimeError):
    """O lote foi suspenso por impedimento sistêmico; o CSV final está proibido."""

    def __init__(self, cause: str, detail: str = "") -> None:
        super().__init__(f"lote suspenso: {cause}")
        self.cause, self.detail = cause, detail


class ProviderGuard:
    """Estado compartilhado entre as sessões: suspensão e falhas consecutivas do provedor.

    Substitui um disjuntor externo: a persistência, a coordenação e o livro já existem; falta
    apenas um contador thread-safe e a bandeira de suspensão lida antes de cada inferência.
    """

    def __init__(self, threshold: int = PROVIDER_FAILURE_THRESHOLD) -> None:
        self.threshold = threshold
        self._lock = Lock()
        self._consecutive = 0
        self.halt: OperationalImpediment | None = None

    def tripped(self) -> OperationalImpediment | None:
        return self.halt

    def trip(self, impediment: OperationalImpediment) -> None:
        with self._lock:
            if self.halt is None:
                self.halt = impediment

    def success(self) -> None:
        with self._lock:
            self._consecutive = 0

    def failure(self) -> bool:
        """Registra falha do provedor; devolve True quando a persistência passa do limiar."""
        with self._lock:
            self._consecutive += 1
            if self._consecutive >= self.threshold and self.halt is None:
                self.halt = OperationalImpediment(
                    Cause.PROVIDER, f"{self._consecutive}_falhas_consecutivas"
                )
            return self.halt is not None
