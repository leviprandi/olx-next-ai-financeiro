"""Teto financeiro acumulado (v1.3): conferir e elevar o teto interno do livro, sem reinicializá-lo.

``conferir`` lê o livro local sem rede nem credencial. ``atualizar`` confere na conta o limite e o
uso reais da chave (descritor 3, como nas demais etapas autenticadas) e só então registra o novo
teto. Gasto, reservas (inclusive incertas), chamadas e histórico permanecem intactos; o teto só
cresce, até o máximo autorizado, e cada elevação fica registrada com sua evidência.
"""

import argparse
import json
import os
import pwd
from pathlib import Path

from evaluation.evidencias_v11 import authenticated, dedicated_state
from evaluation.lote_privado import private_backend
from olx_finance.agent.openrouter import AUTHORIZED_CEILING, NANO, BudgetLedger


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    check = sub.add_parser("conferir")
    update = sub.add_parser("atualizar")
    for item in (check, update):
        item.add_argument("--livro", type=Path, help="livro financeiro (padrão: estado da conta)")
    update.add_argument("--para", type=float, required=True, help="novo teto em US$")
    update.add_argument("--evidencia", required=True, help="o que o operador conferiu na conta")
    update.add_argument("--privacidade-confirmada", action="store_true")
    args = parser.parse_args()
    ledger_path = (args.livro or dedicated_state() / "openrouter.sqlite3").expanduser()
    if args.comando == "conferir":
        print(json.dumps(BudgetLedger.inspect(ledger_path), ensure_ascii=False, indent=2))
        return
    if not args.privacidade_confirmada:
        parser.error("a conferência na conta exige a confirmação de privacidade do operador")
    new = round(args.para * NANO)
    if new > AUTHORIZED_CEILING:
        parser.error("acima do teto autorizado pelo candidato (US$ 7)")
    dev = pwd.getpwuid(os.getuid()).pw_name == "devprojeto"
    backend = authenticated() if dev else private_backend(ledger_path)
    before = BudgetLedger.inspect(ledger_path)
    after = backend.raise_ceiling(new, evidence=args.evidencia)
    print(
        json.dumps(
            {"antes": before, "depois": after, "conta": backend.reconcile_account()},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
