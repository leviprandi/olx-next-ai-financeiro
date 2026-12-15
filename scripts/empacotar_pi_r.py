"""Prepara as variantes executáveis de um commit congelado em diretório DEV novo."""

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
UNRESTRICTED_PROFILE = "RELEASE_MODE: OperationalMode | None = None\n"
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
    "docs/15_pi_r.md",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def variants(commit: str, destination: Path) -> None:
    if not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("informe o hash completo do commit")
    repo = Path(__file__).resolve().parents[1]
    archive = subprocess.check_output(["git", "-C", str(repo), "archive", commit, *ENTRIES])
    with tarfile.open(fileobj=io.BytesIO(archive)) as snapshot:
        files = {item.name: snapshot.extractfile(item).read() for item in snapshot if item.isfile()}
    profile = files[MODE_PATH].decode()
    if profile.count(UNRESTRICTED_PROFILE) != 1:
        raise ValueError("perfil DEV inesperado")
    destination.mkdir(mode=0o700)
    for option, value in (("PRINCIPAL", "principal"), ("CONTINGENCY", "contingencia")):
        configured = profile.replace(
            UNRESTRICTED_PROFILE, f"RELEASE_MODE = OperationalMode.{option}\n"
        ).encode()
        files[MODE_PATH] = configured
        artifact = destination / f"pi-r-{value}.tar.gz"
        with artifact.open("xb") as raw, gzip.GzipFile(fileobj=raw, filename="", mtime=0) as gz:
            with tarfile.open(mode="w", fileobj=gz) as package:
                for name, data in sorted(files.items()):
                    entry = tarfile.TarInfo(name)
                    entry.mode = 0o644
                    entry.size = len(data)
                    package.addfile(entry, io.BytesIO(data))
        manifest = {
            "commit": commit,
            "modo_operacional": value,
            "perfil_fixo": MODE_PATH,
            "perfil_sha256": sha256(configured),
            "artefato": artifact.name,
            "sha256": sha256(artifact.read_bytes()),
            "politica": "PI-R-1.1",
            "entrada": "evaluation.pacote2",
            "envio_habilitado": value == "principal",
        }
        (destination / f"pi-r-{value}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("destino", type=Path)
    args = parser.parse_args()
    variants(args.commit, args.destino)


if __name__ == "__main__":
    main()
