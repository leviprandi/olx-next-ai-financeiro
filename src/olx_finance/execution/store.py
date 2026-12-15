"""SQLite de execução (D13/D25): fila persistente, checkpoints transacionais e retomada.

Banco separado do financeiro, escrita controlada por uma conexão. Estados: pendente,
processando, concluido, falha. A conclusão grava resultado e estado na mesma transação,
então reexecutar ou retomar não duplica nem perde linhas.
"""

import fcntl
import hashlib
import json
import os
import sqlite3
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from olx_finance.contracts.policy import Action
from olx_finance.policy.mode import POLICY_REVISION, OperationalMode, resolve_mode

SCHEMA = """
CREATE TABLE IF NOT EXISTS run_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT;
CREATE TABLE IF NOT EXISTS requests (
  request_id TEXT PRIMARY KEY,
  state TEXT NOT NULL CHECK (state IN ('pendente','processando','concluido','falha')),
  attempts INTEGER NOT NULL DEFAULT 0,
  error_kind TEXT,
  updated_at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS checkpoints (
  request_id TEXT NOT NULL REFERENCES requests(request_id),
  stage TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (request_id, stage)
) STRICT;
CREATE TABLE IF NOT EXISTS results (
  request_id TEXT PRIMARY KEY REFERENCES requests(request_id),
  acao TEXT NOT NULL,
  protocolo TEXT NOT NULL,
  arquivo TEXT NOT NULL,
  justificativa TEXT NOT NULL,
  resposta_rascunho TEXT NOT NULL,
  audit TEXT NOT NULL,
  created_at TEXT NOT NULL
) STRICT;
"""


class ConfigurationMismatch(RuntimeError):
    """A configuração congelada difere da registrada no banco (reprocessamento controlado)."""


def fingerprint(config: dict) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class StoredResult:
    request_id: str
    acao: str
    protocolo: str
    arquivo: str
    justificativa: str
    resposta_rascunho: str


class ExecutionStore:
    def __init__(self, path: str | Path, config: dict, *, allow_config_change: bool = False):
        self.mode = resolve_mode(config.get("modo_operacional"))
        config = config | {"modo_operacional": self.mode.value, "revisao_politica": POLICY_REVISION}
        self._lease = None
        if str(path) != ":memory:":
            path = Path(path).resolve()
            guard = path.with_name(path.name + ".worker.lock")
            self._lease = os.open(guard, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if self._lease is not None:
                fcntl.flock(self._lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.db = sqlite3.connect(str(path), isolation_level=None)
            try:
                self._initialize(config, allow_config_change=allow_config_change)
            except BaseException:
                self.db.close()
                raise
        except BaseException:
            if self._lease is not None:
                os.close(self._lease)
            raise

    def _initialize(self, config, *, allow_config_change):
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        digest = fingerprint(config)
        with self._tx():
            row = self.db.execute("SELECT value FROM run_meta WHERE key='config'").fetchone()
            if row is None:
                self.db.execute(
                    "INSERT INTO run_meta VALUES ('config', ?), ('config_json', ?)",
                    (digest, json.dumps(config, sort_keys=True, default=str)),
                )
            elif row[0] != digest:
                if (
                    not allow_config_change
                    or self.db.execute("SELECT 1 FROM requests LIMIT 1").fetchone()
                ):
                    raise ConfigurationMismatch("configuração congelada divergente")
                self.db.executemany(
                    "UPDATE run_meta SET value=? WHERE key=?",
                    [
                        (digest, "config"),
                        (json.dumps(config, sort_keys=True, default=str), "config_json"),
                    ],
                )
        if (
            self.mode == OperationalMode.CONTINGENCY
            and self.db.execute(
                "SELECT 1 FROM results WHERE acao=? LIMIT 1", (Action.SEND,)
            ).fetchone()
        ):
            raise ConfigurationMismatch("checkpoint_com_envio_em_contingencia")
        self.recover_interrupted()

    @contextmanager
    def _tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def enqueue(self, request_ids: Iterable[str]) -> int:
        with self._tx():
            before = self.db.total_changes
            self.db.executemany(
                "INSERT OR IGNORE INTO requests(request_id,state,updated_at) VALUES (?,'pendente',?)",
                [(i, _now()) for i in request_ids],
            )
            return self.db.total_changes - before

    def recover_interrupted(self) -> int:
        """Pedidos que ficaram 'processando' voltam à fila; concluídos nunca são tocados."""
        with self._tx():
            cursor = self.db.execute(
                "UPDATE requests SET state='pendente', updated_at=? WHERE state='processando'",
                (_now(),),
            )
            return cursor.rowcount

    def claim(self) -> str | None:
        with self._tx():
            row = self.db.execute(
                "SELECT request_id FROM requests WHERE state='pendente' ORDER BY request_id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            self.db.execute(
                "UPDATE requests SET state='processando', attempts=attempts+1, updated_at=?"
                " WHERE request_id=?",
                (_now(), row[0]),
            )
            return row[0]

    def checkpoint(self, request_id: str, stage: str, payload: str) -> None:
        with self._tx():
            self.db.execute(
                "INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?)",
                (request_id, stage, payload, _now()),
            )

    def get_checkpoint(self, request_id: str, stage: str) -> str | None:
        row = self.db.execute(
            "SELECT payload FROM checkpoints WHERE request_id=? AND stage=?", (request_id, stage)
        ).fetchone()
        return None if row is None else row[0]

    def complete(self, result: StoredResult, audit: dict, *, failed: str | None = None) -> None:
        if resolve_mode(self.mode) == OperationalMode.CONTINGENCY and result.acao == Action.SEND:
            raise ConfigurationMismatch("envio_em_contingencia")
        with self._tx():
            inserted = self.db.execute(
                "INSERT OR IGNORE INTO results VALUES (?,?,?,?,?,?,?,?)",
                (
                    result.request_id,
                    result.acao,
                    result.protocolo,
                    result.arquivo,
                    result.justificativa,
                    result.resposta_rascunho,
                    json.dumps(audit, default=str, ensure_ascii=False),
                    _now(),
                ),
            )
            if not inserted.rowcount:
                return
            self.db.execute(
                "UPDATE requests SET state=?, error_kind=?, updated_at=? WHERE request_id=?",
                ("falha" if failed else "concluido", failed, _now(), result.request_id),
            )

    def release(self, request_id: str) -> None:
        with self._tx():
            self.db.execute(
                "UPDATE requests SET state='pendente', updated_at=? WHERE request_id=?"
                " AND state='processando'",
                (_now(), request_id),
            )

    def counts(self) -> dict[str, int]:
        rows = self.db.execute("SELECT state, COUNT(*) FROM requests GROUP BY state").fetchall()
        return dict(rows)

    def results(self) -> list[StoredResult]:
        rows = self.db.execute(
            "SELECT request_id,acao,protocolo,arquivo,justificativa,resposta_rascunho"
            " FROM results ORDER BY request_id"
        ).fetchall()
        return [StoredResult(*row) for row in rows]

    def close(self) -> None:
        self.db.close()
        if self._lease is not None:
            os.close(self._lease)
            self._lease = None
