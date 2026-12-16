"""Cadastro operacional do snapshot financeiro, sem inferência de autorização."""

import unicodedata
from pathlib import PurePosixPath

from .retrieval import resolve_names
from .store import FinancialStore


class SQLiteOrgDirectory:
    def __init__(self, store: FinancialStore) -> None:
        self.store = store

    def default_cost_center(self, supplier_id: str) -> str | None:
        centers = {center for _, center in self.store.supplier_defaults(supplier_id)}
        if len(centers) == 1:
            center = next(iter(centers))
            if center and self.center_owner(center):
                return center
        return None

    def center_owner(self, center_id: str) -> str | None:
        owners = self.store.center_departments(center_id)
        return owners[0] if len(owners) == 1 else None

    def supplier_name(self, supplier_id: str) -> str | None:
        with self.store.read() as db:
            catalog = db.execute(
                "SELECT DISTINCT json_extract(payload,'$.name') FROM catalog "
                "WHERE kind='suppliers' AND json_extract(payload,'$.tax_id')=?",
                (supplier_id,),
            ).fetchall()
            if len(catalog) == 1:
                return catalog[0][0]
            observed = db.execute(
                "SELECT DISTINCT json_extract(raw,'$.name') FROM occurrences "
                "WHERE supplier_id=? AND supplier_name IS NOT NULL AND reason IS NULL",
                (supplier_id,),
            ).fetchall()
        return observed[0][0] if len(observed) == 1 else None

    def exact_supplier(self, literal: str) -> str | None:
        with self.store.read() as db:
            _, matches = resolve_names(db, literal)
        return matches[0] if len(matches) == 1 else None

    def supplier_matches(self, literal: str, supplier_id: str, *, approximate: bool) -> bool | None:
        with self.store.read() as db:
            exact_names, exact = resolve_names(db, literal)
            if supplier_id in exact:
                return True
            if exact and not approximate:
                return False
            if approximate or not exact_names:
                _, hypotheses = resolve_names(db, literal, fuzzy=True)
                if supplier_id in hypotheses:
                    return None
            own_alias = db.execute(
                "SELECT 1 FROM supplier_aliases WHERE supplier_id=? LIMIT 1", (supplier_id,)
            ).fetchone()
        return False if own_alias and (exact_names or exact) else None

    def file_name(self, file_id: str) -> str:
        path = self.store.origin_path(file_id)
        if path is None:
            raise ValueError("origem_do_arquivo_indeterminada")
        # Nome em NFC: o sistema de arquivos pode guardar acentos decompostos (NFD).
        return unicodedata.normalize("NFC", PurePosixPath(path).name)
