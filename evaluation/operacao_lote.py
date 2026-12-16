"""Operação segura de lotes persistentes (v1.3): estado, retomada, conciliação e exportação parcial.

Não chama o provedor, não lê credenciais e não toca o livro financeiro: só lê/atualiza o SQLite
de execução com a configuração que ele próprio registrou. A retomada do processamento continua
sendo feita pelo mesmo comando que iniciou o lote; aqui o operador registra a evidência que
libera a suspensão e decide, pedido a pedido, o que fazer com as retenções.
"""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from olx_finance.execution.runner import export_partial
from olx_finance.execution.store import ExecutionStore


def open_store(path: Path) -> ExecutionStore:
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
        stored = db.execute("SELECT value FROM run_meta WHERE key='config_json'").fetchone()
    if stored is None:
        raise SystemExit("banco sem configuração congelada")
    return ExecutionStore(path, json.loads(stored[0]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    for name in ("estado", "retomar", "conciliar", "exportar-parcial"):
        item = sub.add_parser(name)
        item.add_argument("banco", type=Path)
        if name == "retomar":
            item.add_argument("--evidencia", required=True, help="o que comprova a resolução")
        if name == "conciliar":
            item.add_argument("--pedido", action="append", required=True)
            item.add_argument("--resolucao", required=True, help="conferência feita pelo operador")
        if name == "exportar-parcial":
            item.add_argument("destino", type=Path, help="deve terminar em .PARCIAL.csv")
    args = parser.parse_args()
    with closing(open_store(args.banco)) as store:
        if args.comando == "retomar":
            print(json.dumps({"suspensao_encerrada": store.lift_suspension(args.evidencia)}))
        elif args.comando == "conciliar":
            for request_id in args.pedido:
                store.resolve_hold(request_id, args.resolucao)
        elif args.comando == "exportar-parcial":
            print(json.dumps(export_partial(store, args.destino), ensure_ascii=False, indent=2))
            return
        print(json.dumps(store.status(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
