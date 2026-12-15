"""Empacota o commit DEV congelado de atendimento contextual."""

import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import tarfile
from pathlib import Path

MODE_PATH = "src/olx_finance/policy/mode.py"
ENTRIES = (
    ".python-version",
    "pyproject.toml",
    "uv.lock",
    "src",
    "evaluation/__init__.py",
    "evaluation/benchmark.py",
    "evaluation/finance_data.py",
    "evaluation/pacote2.py",
    "evaluation/private_run.py",
    "evaluation/synthetic.py",
    "docs/17_atendimento_contextual.md",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def package(commit: str, destination: Path) -> None:
    if not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("informe o hash completo do commit")
    repo = Path(__file__).resolve().parents[1]
    archive = subprocess.check_output(["git", "-C", str(repo), "archive", commit, *ENTRIES])
    with tarfile.open(fileobj=io.BytesIO(archive)) as snapshot:
        files = {i.name: snapshot.extractfile(i).read() for i in snapshot if i.isfile()}
    profile = files[MODE_PATH]
    if b'class OperationalMode(StrEnum):\n    CONTEXTUAL = "contextual"\n' not in profile:
        raise ValueError("commit sem perfil contextual")
    destination.mkdir(mode=0o700)
    artifact = destination / "atendimento-contextual.tar.gz"
    with (
        artifact.open("xb") as raw,
        gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as zipped,
    ):
        with tarfile.open(mode="w", fileobj=zipped) as release:
            for name, data in sorted(files.items()):
                entry = tarfile.TarInfo(name)
                entry.mode = 0o644
                entry.size = len(data)
                release.addfile(entry, io.BytesIO(data))
    manifest = {
        "commit": commit,
        "modo_operacional": "contextual",
        "perfil_fixo": MODE_PATH,
        "perfil_sha256": sha256(profile),
        "artefato": artifact.name,
        "sha256": sha256(artifact.read_bytes()),
        "politica": "CONTEXTUAL-1.0",
        "entrada": "evaluation.pacote2",
        "acoes": ["enviar", "pedir_informacao", "escalar"],
    }
    (destination / "atendimento-contextual.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("destino", type=Path)
    args = parser.parse_args()
    package(args.commit, args.destino)


if __name__ == "__main__":
    main()
