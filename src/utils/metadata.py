"""Provenance des données (cahier des charges §2.4) et manifeste des fichiers bruts."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

# Nature d'une valeur : à porter par chaque indicateur produit.
OBSERVED = "observee"
ESTIMATED = "estimee"
CALCULATED = "calculee"
MISSING = "manquante"
IMPUTED = "imputee"
VALUE_NATURES = (OBSERVED, ESTIMATED, CALCULATED, MISSING, IMPUTED)

# Catégories de sources (§2.3).
CATEGORY_DOWNLOADED = "A"
CATEGORY_OBSERVED_MOBILITY = "B"
CATEGORY_EPIDEMIOLOGICAL = "C"


def sha256_file(path: Path, bloc: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for morceau in iter(lambda: fh.read(bloc), b""):
            h.update(morceau)
    return h.hexdigest()


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class Manifest:
    """Registre JSON des fichiers bruts : d'où vient chaque fichier, quand, sous quelle licence.

    Une entrée par clé (chemin relatif au dossier brut). Réécrit à chaque ajout
    pour qu'une interruption ne fasse rien perdre.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: dict = {}
        if self.path.exists():
            try:
                self.entries = json.loads(self.path.read_text(encoding="utf-8")).get("entries", {})
            except (ValueError, OSError):
                self.entries = {}

    def get(self, key: str) -> dict | None:
        return self.entries.get(key)

    def record(self, key: str, **infos) -> dict:
        entree = {"recorded_at": now_iso(), **infos}
        self.entries[key] = entree
        self.save()
        return entree

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"updated_at": now_iso(), "entries": self.entries},
                                  ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        tmp.replace(self.path)
