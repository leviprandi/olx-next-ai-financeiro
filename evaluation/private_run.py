"""Rotinas manuais do candidato. stdout é um relatório agregado para revisão."""

import argparse
import csv
import hashlib
import json
import os
import pwd
import random
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from evaluation.benchmark import arguments, infer, local_model, profile, score, summarize, validate
from evaluation.synthetic import Case
from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import Action
from olx_finance.contracts.retrieval import IssueKind, Quality

SEED = 20261214
LABEL_COUNT = 200
GROUP_FIELDS = ("Id_pedido", "acao", "grupo", "texto")
EVENT_FIELDS = ("acao", "defeito", "excecao", "tempo_ms")
EXCEPTIONS = {
    "",
    "ValueError",
    "TimeoutError",
    "OSError",
    "ValidationError",
    "UnicodeDecodeError",
    "ParseError",
    "BadZipFile",
    "OperationalError",
    "IntegrityError",
}


@dataclass(frozen=True)
class Label:
    request_id: str
    action: Action
    group: str
    text: str


def external_path(path: Path) -> Path:
    root = Path(__file__).resolve().parents[1]
    resolved = path.expanduser().resolve()
    if resolved.is_relative_to(root):
        raise ValueError("artefatos de execução devem ficar fora da árvore de código")
    return resolved


def rows(path: Path, required: tuple[str, ...]):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        if tuple(reader.fieldnames or ()) != required:
            raise ValueError("cabeçalho fora do contrato privado")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("linha fora do contrato privado")
            yield row


def read_labels(path: Path) -> list[Label]:
    labels = [
        Label(row["Id_pedido"], Action(row["acao"]), row["grupo"], row["texto"])
        for row in rows(path, GROUP_FIELDS)
    ]
    if len(labels) != LABEL_COUNT or len({label.request_id for label in labels}) != LABEL_COUNT:
        raise ValueError("são esperados 200 rótulos com IDs únicos")
    if any(not all(value.strip() for value in (r.request_id, r.group, r.text)) for r in labels):
        raise ValueError("rótulo sem ID, agrupamento ou texto")
    if set(Counter(row.action for row in labels)) != set(Action):
        raise ValueError("cada classe deve estar representada")
    return labels


def correlated_groups(labels: list[Label]) -> list[list[Label]]:
    # Grupo revisado pelo candidato + união transitiva de duplicatas textuais normalizadas.
    parents = {row.group: row.group for row in labels}
    first = {}

    def root(group: str) -> str:
        while parents[group] != group:
            parents[group] = parents[parents[group]]
            group = parents[group]
        return group

    for row in labels:
        normalized = " ".join(unicodedata.normalize("NFKC", row.text).casefold().split())
        previous = first.setdefault(normalized, row.group)
        parents[root(row.group)] = root(previous)
    groups = defaultdict(list)
    for row in sorted(labels, key=lambda item: item.request_id):
        groups[root(row.group)].append(row)
    return sorted(groups.values(), key=lambda group: group[0].request_id)


def counts(labels: list[Label]) -> dict:
    actions = Counter(row.action for row in labels)
    return {"n": len(labels), "acoes": {action: actions[action] for action in Action}}


def grouped_split(labels: list[Label]) -> tuple[list[Label], list[Label]]:
    groups = correlated_groups(labels)
    total = Counter(r.action for r in labels)
    targets = {action: n * 0.6 for action, n in total.items()}
    target_size = len(labels) * 0.6
    rng = random.Random(SEED)
    group_counts = [Counter(row.action for row in group) for group in groups]

    def cost(n: int, actions: Counter) -> float:
        return ((n - target_size) / target_size) ** 2 + sum(
            ((actions[action] - target) / target) ** 2 for action, target in targets.items()
        )

    best = None
    for _ in range(128):
        order = list(range(len(groups)))
        rng.shuffle(order)
        selected = []
        actions = Counter()
        size = 0
        for index in order:
            new_size = size + len(groups[index])
            new_actions = actions + group_counts[index]
            if cost(new_size, new_actions) < cost(size, actions):
                selected.append(index)
                size, actions = new_size, new_actions
        if all(0 < actions[action] < n for action, n in total.items()):
            trial = (cost(size, actions), tuple(sorted(selected)))
            if best is None or trial < best:
                best = trial
    if best is None:
        raise ValueError("agrupamento impede divisão balanceada nas duas partições")
    selected = set(best[1])
    development, holdout = [], []
    for index, group in enumerate(groups):
        (development if index in selected else holdout).extend(group)
    return development, holdout


def sample_development(development: list[Label]) -> list[Label]:
    rng = random.Random(SEED + 1)
    by_action = defaultdict(list)
    for row in sorted(development, key=lambda item: item.request_id):
        by_action[row.action].append(row)
    selected = []
    seen_groups = set()
    n = min(20, len(development))
    for queue in by_action.values():
        rng.shuffle(queue)
    for _ in range(n):
        available = [action for action in Action if by_action[action]]
        action = min(
            available,
            key=lambda a: (
                sum(row.action == a for row in selected) - len(by_action[a]) * n / len(development),
                a,
            ),
        )
        queue = by_action[action]
        index = next((i for i, row in enumerate(queue) if row.group not in seen_groups), 0)
        row = queue.pop(index)
        selected.append(row)
        seen_groups.add(row.group)
    return selected


def write_private(path: Path, payload: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def freeze(args: argparse.Namespace) -> dict:
    labels_path = external_path(args.labels)
    fingerprint = hashlib.sha256(labels_path.read_bytes()).hexdigest()
    labels = read_labels(labels_path)
    if hashlib.sha256(labels_path.read_bytes()).hexdigest() != fingerprint:
        raise ValueError("entrada alterada durante o congelamento")
    development, holdout = grouped_split(labels)
    sample = sample_development(development)
    output = external_path(args.output)
    output.mkdir(mode=0o700)
    write_private(
        output / "split.json",
        {
            "version": 1,
            "seed": SEED,
            "labeled_sha256": fingerprint,
            "development": sorted(row.request_id for row in development),
            "holdout": sorted(row.request_id for row in holdout),
        },
    )
    write_private(
        output / "amostra-desenvolvimento.json",
        {
            "version": 1,
            "partition": "development",
            "rows": [
                {"id": row.request_id, "action": row.action, "text": row.text} for row in sample
            ],
        },
    )
    write_private(output / "concluido.json", {"version": 1})
    return {
        "split": "congelado",
        "grupos": len(correlated_groups(labels)),
        "desenvolvimento": counts(development),
        "reserva": counts(holdout),
        "amostra_desenvolvimento": counts(sample),
    }


def private_benchmark(args: argparse.Namespace) -> dict:
    directory = external_path(args.split)
    if not (directory / "concluido.json").is_file():
        raise ValueError("congelamento incompleto")
    sample = json.loads((directory / "amostra-desenvolvimento.json").read_text(encoding="utf-8"))
    if sample["version"] != 1 or sample["partition"] != "development":
        raise ValueError("partição inválida")
    if not 1 <= len(sample["rows"]) <= 20:
        raise ValueError("amostra fora do escopo autorizado")
    ids = {row["id"] for row in sample["rows"]}
    if len(ids) != len(sample["rows"]):
        raise ValueError("amostra repetida")
    gold = {}
    if args.gold:
        gold = json.loads(external_path(args.gold).read_text(encoding="utf-8"))
        if not set(gold) <= ids:
            raise ValueError("anotação fora da amostra de desenvolvimento")
    work = []
    for row in sample["rows"]:
        reference = (
            InterpretedRequest.model_validate_json(json.dumps(gold[row["id"]]))
            if row["id"] in gold
            else None
        )
        if reference is not None:
            reference.verify_evidence(row["text"])
        work.append((row["text"], Action(row["action"]), reference))
    local_model(args)
    warm_start = time.perf_counter()
    warm = infer(args, "Preciso de um comprovante.")
    warm_s = time.perf_counter() - warm_start
    records = []
    actions = Counter()
    start = time.perf_counter()
    for text, action, expected in work:
        actions[action] += 1
        before = time.perf_counter()
        raw = {}
        passed = set()
        failure = None
        try:
            raw = infer(args, text)
            parsed = validate(raw, text, args)
            if expected is not None:
                case = Case(
                    text,
                    expected.intent,
                    tuple((m.field, m.literal, m.precision, m.status) for m in expected.mentions),
                    tuple(a.field for a in expected.ambiguities),
                )
                passed = score(case, parsed)
        except ValueError:
            failure = "InterpretacaoInvalida"
        except OSError, RuntimeError:
            failure = "FalhaRuntime"
        records.append((time.perf_counter() - before, passed, raw, failure))
    return {
        "conjunto": "amostra_desenvolvimento",
        "modelo": args.model,
        "digest": args.digest,
        "prompt": profile(args)[0],
        "contexto": args.context,
        "max_saida": args.predict,
        "thinking": args.think,
        "concorrencia": 1,
        "n_com_anotacao_semantica": len(gold),
        "acoes_rotuladas": actions,
        "aquecimento_s": warm_s,
        "carga_inicial_ns": warm.get("load_duration"),
        "resultado": summarize(records, time.perf_counter() - start),
    }


def diagnose(args: argparse.Namespace) -> dict:
    categories = {"", *(kind.value for kind in IssueKind), *(quality.value for quality in Quality)}
    defects, actions, errors = Counter(), Counter(), Counter()
    elapsed = 0
    count = 0
    for row in rows(external_path(args.events), EVENT_FIELDS):
        category = row["defeito"] if row["defeito"] in categories else "outro"
        action = row["acao"] if row["acao"] in set(Action) else "indisponivel"
        error = row["excecao"] if row["excecao"] in EXCEPTIONS else "OutraExcecao"
        duration = int(row["tempo_ms"])
        if duration < 0:
            raise ValueError("duração negativa")
        defects[category or "sem_defeito"] += 1
        actions[action] += 1
        errors[error or "sem_excecao"] += 1
        elapsed += duration
        count += 1
    return {
        "n": count,
        "defeitos": defects,
        "acoes": actions,
        "excecoes": errors,
        "tempo_ms": elapsed,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    subs = parser.add_subparsers(required=True)
    split = subs.add_parser("congelar")
    split.add_argument("--labels", type=Path, required=True)
    split.add_argument("--output", type=Path, required=True)
    split.set_defaults(run=freeze)
    benchmark = subs.add_parser("benchmark", parents=[arguments()], add_help=False)
    benchmark.add_argument("--split", type=Path, required=True)
    benchmark.add_argument("--gold", type=Path)
    benchmark.set_defaults(run=private_benchmark)
    diag = subs.add_parser("diagnostico")
    diag.add_argument("--events", type=Path, required=True)
    diag.set_defaults(run=diagnose)
    args = parser.parse_args()
    if pwd.getpwuid(os.getuid()).pw_name == "devprojeto":
        raise SystemExit("Execução privada reservada ao candidato fora da conta DEV.")
    try:
        result = args.run(args)
        print(json.dumps(result, ensure_ascii=False))
    except Exception as error:
        # Nunca encaminhar mensagens de exceção, valores de entrada ou stack traces.
        raise SystemExit(
            json.dumps({"estado": "falhou", "excecao": type(error).__name__})
        ) from None


if __name__ == "__main__":
    main()
