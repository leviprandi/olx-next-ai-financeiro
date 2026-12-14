import argparse
import csv
import json

from evaluation.private_run import EVENT_FIELDS, GROUP_FIELDS, diagnose, freeze
from evaluation.synthetic import Suite, cases
from olx_finance.contracts.policy import Action


def test_frozen_split_groups_correlated_and_sample_only_development(tmp_path):
    label_path = tmp_path / "rotulos-sinteticos.csv"
    output = tmp_path / "congelamento"
    actions = list(Action)
    with label_path.open("w") as handle:
        writer = csv.writer(handle)
        writer.writerow(GROUP_FIELDS)
        for i in range(200):
            text = "Mesmo texto correlato" if i in (1, 2) else f"texto de teste {i}"
            writer.writerow((f"SYN-{i}", actions[(i // 2) % 3], f"grupo-{i // 2}", text))
    result = freeze(argparse.Namespace(labels=label_path, output=output))
    manifest = json.loads((output / "split.json").read_text())
    sample = json.loads((output / "amostra-desenvolvimento.json").read_text())
    development, holdout = set(manifest["development"]), set(manifest["holdout"])
    assert len(development) + len(holdout) == 200
    assert development.isdisjoint(holdout)
    cluster = {f"SYN-{i}" for i in range(4)}
    assert cluster <= development or cluster <= holdout
    assert all(n > 0 for n in result["reserva"]["acoes"].values())
    assert abs(len(development) - 120) <= 5
    assert len(sample["rows"]) == 20
    assert {r["id"] for r in sample["rows"]} <= development
    assert "SYN-" not in json.dumps(result)
    assert (output / "split.json").stat().st_mode & 0o777 == 0o600


def test_diagnostic_aggregates_only_allowlisted_labels(tmp_path):
    path = tmp_path / "eventos-sinteticos.csv"
    with path.open("w") as handle:
        writer = csv.writer(handle)
        writer.writerow(EVENT_FIELDS)
        writer.writerow(("escalar", "campo_invalido", "ValueError", 7))
        writer.writerow(("segredo", "segredo", "segredo", 2))
    report = diagnose(argparse.Namespace(events=path))
    assert report["n"] == 2
    assert report["tempo_ms"] == 9
    assert report["defeitos"] == {"campo_invalido": 1, "outro": 1}
    assert "segredo" not in json.dumps(report)


def test_synthetic_sets_have_30_and_60_independent_instances():
    screening = cases(Suite.SCREEN)
    confirmation = cases(Suite.CONFIRM)
    assert len(screening) == 30
    assert len(confirmation) == 60
    assert len({case.text for case in screening + confirmation}) == 90
    assert any(
        field.value == "valor" and literal.startswith("R$")
        for case in screening
        for field, literal, _, _ in case.mentions
    )
