"""Manifesto de rastreabilidade (v1.3): vincula candidato, Skill, snapshot e artefatos históricos.

Cada vínculo declara sua ``prova``: ``contemporanea`` quando o próprio artefato registrou o dado
no momento da execução (hash da Skill e snapshot no recibo ou no run_meta) e ``retrospectiva``
quando o operador estabeleceu o vínculo depois (commit e horário dos arquivos).
"""

import argparse
import hashlib
import json
import sqlite3
import subprocess
from pathlib import Path

from olx_finance.agent.limits import AgentLimits
from olx_finance.agent.native import load_skill
from olx_finance.agent.openrouter import ENDPOINT, MODEL, TOTAL
from olx_finance.execution.candidate import CANDIDATE, source_digest


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def historical(state: Path, base_commit: str) -> list[dict]:
    skill = load_skill()[1]
    items = []
    for path in sorted(state.glob("recibo-v12-*")) + [state / "execucao-sintetica-v12.db"]:
        entry = {"artefato": path.name, "sha256": sha256(path), "bytes": path.stat().st_size}
        recorded = None
        if path.suffix == ".db":
            with sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True) as db:
                recorded = json.loads(
                    db.execute("SELECT value FROM run_meta WHERE key='config_json'").fetchone()[0]
                )
        else:
            recorded = json.loads(path.read_text()).get("configuracao")
        if recorded:
            entry["skill_sha256_registrada"] = recorded["skill_sha256"]
            entry["snapshot_registrado"] = recorded["snapshot"]
            entry["skill_confere_com_commit_v12"] = recorded["skill_sha256"] == skill
            entry["prova_skill_snapshot"] = "contemporanea"
        entry["commit_v12"] = base_commit
        entry["prova_commit"] = "retrospectiva_do_operador"
        items.append(entry)
    return items


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="commit v1.2 aprovado")
    parser.add_argument("--estado", type=Path, required=True)
    args = parser.parse_args()
    # A Skill é a do checkout atual; a conferência com a v1.2 compara com o commit base.
    base_skill = hashlib.sha256(
        subprocess.run(
            ["git", "show", f"{args.base}:src/olx_finance/agent/investigador_skill.md"],
            capture_output=True,
            check=False,
        ).stdout
    ).hexdigest()
    manifest = {
        "candidato": CANDIDATE,
        "commit_base_v12": args.base,
        "commit_candidato": git("rev-parse", "HEAD"),
        "arvore_limpa": not git("status", "--porcelain"),
        "codigo_sha256": source_digest(),
        "skill_sha256": load_skill()[1],
        "skill_sha256_no_commit_v12": base_skill,
        "perfil": {"modelo": MODEL, "endpoint": ENDPOINT, "orcamento_nano_usd": TOTAL},
        "limites": AgentLimits().model_dump(),
        "uv_lock_sha256": sha256(Path("uv.lock")),
        "artefatos_historicos": historical(args.estado, args.base),
    }
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
