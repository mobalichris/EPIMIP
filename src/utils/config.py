"""Lecture de la configuration (dossier config/).

Aucun algorithme ne contient de nom de province ni de chemin en dur : tout
passe par ces fonctions.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from src.utils.text import normalize


def project_root() -> Path:
    """Racine du projet : variable EMIP_HOME, sinon le dossier parent de src/."""
    env = os.environ.get("EMIP_HOME")
    return Path(env).expanduser().resolve() if env else Path(__file__).resolve().parents[2]


def load_yaml(name: str, root: Path | None = None) -> dict:
    path = (root or project_root()) / "config" / name
    if not path.exists():
        raise FileNotFoundError(f"Fichier de configuration introuvable : {path}")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


@dataclass(frozen=True)
class Province:
    name: str
    iso: str
    active: bool = False
    aliases: tuple = ()

    @property
    def keys(self) -> tuple:
        """Écritures normalisées reconnues pour cette province."""
        return tuple(dict.fromkeys(normalize(x) for x in (self.name, *self.aliases)))


@dataclass(frozen=True)
class ProvinceRegistry:
    country_iso3: str
    country_name: str
    provinces: tuple = field(default_factory=tuple)

    @property
    def active(self) -> tuple:
        return tuple(p for p in self.provinces if p.active)

    @property
    def inactive(self) -> tuple:
        return tuple(p for p in self.provinces if not p.active)

    def match(self, text) -> Province | None:
        """Province dont une écriture est exactement `text` (après normalisation)."""
        n = normalize(text)
        if not n:
            return None
        for p in self.provinces:
            if n in p.keys:
                return p
        for p in self.provinces:  # code ISO, avec ou sans tiret
            if n == normalize(p.iso):
                return p
        return None

    def find_in(self, text) -> list:
        """Provinces citées dans un texte libre (nom de fichier, titre).

        Les écritures les plus longues sont cherchées d'abord pour que
        « Haut-Lomami » ne soit pas aussi compté comme « Lomami ».
        """
        reste = normalize(text)
        candidats = sorted(((k, p) for p in self.provinces for k in p.keys),
                           key=lambda kp: len(kp[0]), reverse=True)
        trouvees = []
        for cle, prov in candidats:
            if cle and cle in reste:
                reste = reste.replace(cle, " ")
                if prov not in trouvees:
                    trouvees.append(prov)
        return trouvees


def build_registry(data: dict) -> ProvinceRegistry:
    pays = data.get("country") or {}
    provs = tuple(
        Province(name=p["name"], iso=p.get("iso", ""), active=bool(p.get("active", False)),
                 aliases=tuple(p.get("aliases") or ()))
        for p in data.get("provinces") or ()
    )
    noms = [p.name for p in provs]
    if len(noms) != len(set(noms)):
        raise ValueError("provinces.yaml : noms de province en double")
    return ProvinceRegistry(pays.get("iso3", ""), pays.get("name", ""), provs)


@dataclass(frozen=True)
class Settings:
    root: Path
    raw: Path
    processed: Path
    outputs: Path
    logs: Path
    crs_storage: str
    crs_metric: str
    database_url_env: str
    database_schema: str
    http: dict
    raw_config: dict

    @property
    def database_url(self) -> str | None:
        return os.environ.get(self.database_url_env)


def build_settings(data: dict, root: Path) -> Settings:
    chemins = data.get("paths") or {}
    crs = data.get("crs") or {}
    base = data.get("database") or {}
    return Settings(
        root=root,
        raw=root / chemins.get("raw", "data/raw"),
        processed=root / chemins.get("processed", "data/processed"),
        outputs=root / chemins.get("outputs", "data/outputs"),
        logs=root / chemins.get("logs", "logs"),
        crs_storage=crs.get("storage", "EPSG:4326"),
        crs_metric=crs.get("metric", ""),
        database_url_env=base.get("url_env", "EMIP_DATABASE_URL"),
        database_schema=base.get("schema", "emip"),
        http=data.get("http") or {},
        raw_config=data,
    )


@lru_cache(maxsize=None)
def load_settings() -> Settings:
    root = project_root()
    return build_settings(load_yaml("settings.yaml", root), root)


@lru_cache(maxsize=None)
def load_provinces() -> ProvinceRegistry:
    return build_registry(load_yaml("provinces.yaml"))


@lru_cache(maxsize=None)
def load_data_sources() -> dict:
    return load_yaml("data_sources.yaml")


@lru_cache(maxsize=None)
def load_model_parameters() -> dict:
    return load_yaml("model_parameters.yaml")
