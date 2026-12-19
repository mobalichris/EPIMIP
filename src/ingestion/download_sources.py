"""Téléchargement des données ouvertes (catégorie A du cahier des charges, §2.3).

Ce module ne fait que télécharger, tracer et inventorier. Aucun traitement
analytique ici : le découpage sur les provinces actives, les identifiants
stables et les contrôles relèvent de geographic_import.py.

Tout est piloté par config/provinces.yaml et config/data_sources.yaml.

Utilisation, depuis la racine du projet :

    python -m src.ingestion.download_sources                 # tout
    python -m src.ingestion.download_sources --only grid3    # une étape
    python -m src.ingestion.download_sources --only inventory

Étapes : boundaries, grid3, hotosm, population, ferries, inventory.

Le téléchargement est reprenable : relancer la même commande ne refait que
ce qui manque. Chaque fichier est inscrit dans data/raw/manifest.json
(source, adresse, date, empreinte, licence) et décrit dans
data/raw/inventory.json (couches, colonnes, effectifs).
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path

import requests

from src.utils.config import (ProvinceRegistry, Settings, load_data_sources,
                              load_provinces, load_settings)
from src.utils.logging import get_logger
from src.utils.metadata import Manifest, now_iso, sha256_file
from src.utils.text import normalize, safe_filename

STEPS = ("boundaries", "grid3", "hotosm", "population", "ferries", "inventory")
VECTOR_SUFFIXES = (".gpkg", ".geojson", ".shp")


class NotFound(Exception):
    """La ressource n'existe pas à cette adresse (HTTP 404)."""


class NetworkError(Exception):
    """Le serveur n'a pas pu être joint ou n'a pas répondu correctement."""


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

class Http:
    """Session HTTP avec relances et reprise des téléchargements interrompus."""

    def __init__(self, user_agent: str, timeout: int = 180, attempts: int = 6,
                 pause: float = 5.0, trust_env: bool = True, log=None):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = user_agent
        self.session.trust_env = trust_env
        self.timeout, self.attempts, self.pause = timeout, attempts, pause
        self.log = log
        self.progress_step = 25 * 1000 * 1000   # un message tous les 25 Mo

    def _info(self, msg):
        if self.log:
            self.log.info(msg)

    def get_json(self, url: str, params: dict | None = None):
        derniere = None
        for i in range(self.attempts):
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
                if r.status_code == 404:
                    raise NotFound(url)
                r.raise_for_status()
                return r.json()
            except NotFound:
                raise
            except (requests.RequestException, ValueError) as e:
                derniere = e
                time.sleep(self.pause * (i + 1))
        raise NetworkError(f"{url} : {type(derniere).__name__}: {str(derniere)[:160]}")

    def download(self, url: str, dest: Path) -> Path:
        """Télécharge vers `dest` en reprenant un fichier partiel (.part)."""
        dest = Path(dest)
        if dest.exists() and dest.stat().st_size > 0:
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        derniere = None
        for i in range(self.attempts):
            try:
                pos = part.stat().st_size if part.exists() else 0
                entetes = {"Range": f"bytes={pos}-"} if pos else {}
                with self.session.get(url, stream=True, timeout=self.timeout, headers=entetes) as r:
                    if r.status_code == 404:
                        raise NotFound(url)
                    if r.status_code == 416 and pos:  # plage hors fichier : déjà complet
                        part.replace(dest)
                        return dest
                    r.raise_for_status()
                    reprise = bool(pos) and r.status_code == 206
                    recu = pos if reprise else 0
                    total = recu + int(r.headers.get("Content-Length") or 0)
                    palier = recu // self.progress_step
                    with open(part, "ab" if reprise else "wb") as fh:
                        for bloc in r.iter_content(1 << 20):
                            if bloc:
                                fh.write(bloc)
                                recu += len(bloc)
                                if recu // self.progress_step > palier:   # avancement des gros fichiers
                                    palier = recu // self.progress_step
                                    self._info(f"   … {recu / 1e6:.0f} Mo"
                                               + (f" / {total / 1e6:.0f} Mo" if total else ""))
                part.replace(dest)
                return dest
            except NotFound:
                raise
            except (requests.RequestException, OSError) as e:
                derniere = e
                self._info(f"   interruption ({type(e).__name__}), essai {i + 1}/{self.attempts}")
                time.sleep(self.pause * (i + 1))
        raise NetworkError(f"{url} : {type(derniere).__name__}: {str(derniere)[:160]}")


# --------------------------------------------------------------------------
# Fonctions pures (testées hors ligne)
# --------------------------------------------------------------------------

def title_version(title: str) -> tuple:
    """(8, 0) pour « ... v8.0 », (0, 0) si le titre ne porte pas de version."""
    m = re.search(r"v\s*(\d+)[._](\d+)", title or "", flags=re.I)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def format_rank(name: str, fmt: str):
    """Préférence de format d'une ressource (0 = meilleur, None = à écarter)."""
    s = f"{name} {fmt}".lower()
    if any(x in s for x in ("pdf", "xls", "csv", "docx", "web app", "geoservice", "kml", ".img",
                            "xml", "html", "pmtiles", "parquet")):
        return None
    if "gdb" in s or "geodatabase" in s:
        return 3
    if "gpkg" in s or "geopackage" in s:
        return 0
    if "geojson" in s:
        return 1
    if "shp" in s or "shapefile" in s or "zip" in s:
        return 2
    return None


def resource_url(resource: dict) -> str:
    return resource.get("download_url") or resource.get("url") or ""


def select_grid3_resources(datasets: list, registry: ProvinceRegistry) -> list:
    """Ressources GRID3 à télécharger pour couvrir les provinces actives.

    `datasets` : jeux HDX triés du plus récent au plus ancien. Pour chaque
    province active on retient le fichier par province le plus récent ; s'il
    en manque, on ajoute le premier fichier national rencontré.
    """
    actives = {p.name for p in registry.active}
    par_province, nationales = {}, []
    for jeu in datasets:
        candidats = []
        for r in jeu.get("resources") or []:
            url = resource_url(r)
            nom = r.get("name") or url.rsplit("/", 1)[-1]
            rang = format_rank(f"{nom} {url.rsplit('/', 1)[-1]}", r.get("format") or "")
            if url and rang is not None:
                candidats.append((rang, {
                    "url": url, "name": nom, "format": r.get("format"),
                    "dataset_title": jeu.get("title"), "dataset_id": jeu.get("id"),
                    "dataset_modified": jeu.get("metadata_modified"),
                    "licence": jeu.get("license_title") or jeu.get("license_id"),
                }))
        for _, info in sorted(candidats, key=lambda t: t[0]):
            cible = f"{info['name']} {info['url'].rsplit('/', 1)[-1]}"
            citees = [p.name for p in registry.find_in(cible)]
            if citees:
                for nom in citees:
                    if nom in actives:
                        par_province.setdefault(nom, info)
            else:
                nationales.append(info)
    choix = {info["url"]: info for info in par_province.values()}
    if (actives - set(par_province)) and nationales:
        choix.setdefault(nationales[0]["url"], nationales[0])
    return list(choix.values())


def select_hot_resource(resources: list):
    """Ressource vectorielle d'un export HOT : GeoPackage, sinon GeoJSON, sinon Shapefile.

    Les exports HOT livrent un fichier par thème et par format, nommé par une
    étiquette (« Roads (OSM), GeoPackage ») : on se fie au format et à
    l'adresse, pas au nom. À rang égal, le fichier le plus récent l'emporte.
    """
    meilleur, cle_meilleur = None, None
    for r in resources or []:
        url = resource_url(r)
        if not url:
            continue
        fmt = (r.get("format") or "").strip().lower()
        base = url.rsplit("/", 1)[-1].split("?")[0].lower()
        if fmt in ("geopackage", "gpkg") or base.endswith(("_gpkg.zip", ".gpkg")):
            rang = 0
        elif fmt == "geojson" or base.endswith(("_geojson.zip", ".geojson")):
            rang = 1
        elif fmt in ("shp", "shapefile", "zipped shapefile") or base.endswith("_shp.zip"):
            rang = 2
        else:
            continue
        cle = (-rang, str(r.get("last_modified") or ""))
        if cle_meilleur is None or cle > cle_meilleur:
            meilleur, cle_meilleur = r, cle
    return meilleur


def select_by_regex(resources: list, pattern: str, pick: str = "first"):
    """Ressource dont le nom correspond à `pattern` ; `pick` = first | last (ordre des noms)."""
    trouvees = sorted((r for r in resources or []
                       if resource_url(r) and re.search(pattern, r.get("name") or "")),
                      key=lambda r: r.get("name") or "")
    if not trouvees:
        return None
    return trouvees[-1] if pick == "last" else trouvees[0]


def describe_resources(resources: list) -> str:
    """Liste lisible des ressources d'un jeu (pour expliquer une sélection vide)."""
    return " ; ".join(f"{r.get('name')} [{r.get('format')}]" for r in resources or []) or "aucune ressource"


def cache_name(url: str, fmt: str = "") -> str:
    """Nom de fichier local déduit de l'adresse (et du format s'il manque une extension)."""
    base = safe_filename(url.rsplit("/", 1)[-1].split("?")[0])
    if "." not in base:
        f = (fmt or "").lower()
        base += ".gpkg" if ("gpkg" in f or "geopackage" in f) else ".geojson" if "geojson" in f else ".zip"
    return base


def worldpop_urls(cfg: dict, iso3: str, resolution: str) -> list:
    chemin = cfg["paths"][resolution].format(year=cfg["year"], ISO3=iso3.upper(), iso3=iso3.lower())
    return [f"{h.rstrip('/')}/{chemin}" for h in cfg["hosts"]]


def sniff_suffix(path: Path) -> str | None:
    """Extension réelle d'après les premiers octets (zip ou GeoPackage)."""
    with open(path, "rb") as fh:
        tete = fh.read(16)
    if tete.startswith(b"PK"):
        return ".zip"
    if tete.startswith(b"SQLite format 3"):
        return ".gpkg"
    return None


# --------------------------------------------------------------------------
# Collecteur
# --------------------------------------------------------------------------

class Collector:
    def __init__(self, settings: Settings, registry: ProvinceRegistry, sources: dict,
                 http: Http | None = None, log=None):
        self.settings, self.registry, self.cfg = settings, registry, sources
        self.raw = settings.raw
        self.log = log or get_logger("emip.download")
        h = settings.http
        self.http = http or Http(h.get("user_agent", "EMIP"), h.get("timeout_s", 180),
                                 h.get("attempts", 6), log=self.log)
        self.manifest = Manifest(self.raw / "manifest.json")
        self.issues: list = []
        self.legacy_cache = settings.root / "data" / "cache"   # première collecte (script initial)

    # -- utilitaires ------------------------------------------------------

    def issue(self, msg: str) -> None:
        self.log.warning(f"ATTENTION : {msg}")
        self.issues.append(msg)

    def rel(self, path: Path) -> str:
        return path.relative_to(self.raw).as_posix()

    def reuse_legacy(self, dest: Path) -> bool:
        """Récupère un fichier déjà téléchargé par la première collecte."""
        if dest.exists() or not self.legacy_cache.exists():
            return False
        for ancien in self.legacy_cache.rglob(dest.name):
            if ancien.is_file() and ancien.stat().st_size > 0:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(ancien), str(dest))
                self.log.info(f"   repris de la première collecte : {dest.name}")
                return True
        return False

    def fetch(self, url: str, dest: Path, **infos) -> Path:
        """Télécharge un fichier (ou le reprend) et l'inscrit au manifeste."""
        cle = self.rel(dest)
        if dest.exists() and dest.stat().st_size > 0 and self.manifest.get(cle):
            return dest
        if not dest.exists():
            self.reuse_legacy(dest)
        if not dest.exists():
            self.log.info(f"   téléchargement : {dest.name}")
            self.http.download(url, dest)
        self.manifest.record(cle, url=url, bytes=dest.stat().st_size,
                             sha256=sha256_file(dest), downloaded_at=now_iso(), **infos)
        return dest

    def fetch_archive(self, url: str, dest_dir: Path, name: str, **infos) -> Path:
        """Télécharge une archive zip et l'extrait dans dest_dir/<nom sans .zip>/."""
        dossier = dest_dir / re.sub(r"\.zip$", "", name, flags=re.I)
        temoin = dossier / ".complete"
        if temoin.exists() and self.manifest.get(self.rel(dossier)):
            return dossier
        archive = dest_dir / name
        if not archive.exists():
            self.reuse_legacy(archive)
        if not archive.exists():
            self.log.info(f"   téléchargement : {name}")
            self.http.download(url, archive)
        empreinte, taille = sha256_file(archive), archive.stat().st_size
        tmp = dest_dir / (dossier.name + ".extraction")
        if tmp.exists():
            shutil.rmtree(tmp)
        try:
            with zipfile.ZipFile(archive) as z:
                z.extractall(tmp)
        except zipfile.BadZipFile:
            archive.unlink()
            raise NetworkError(f"archive corrompue, à retélécharger : {name}")
        if dossier.exists():
            shutil.rmtree(dossier)
        tmp.rename(dossier)
        fichiers = sorted(p.relative_to(dossier).as_posix() for p in dossier.rglob("*") if p.is_file())
        temoin.write_text(json.dumps({"sha256": empreinte, "bytes": taille}), encoding="utf-8")
        archive.unlink()
        self.manifest.record(self.rel(dossier), url=url, archive=name, bytes=taille, sha256=empreinte,
                             downloaded_at=now_iso(), files=fichiers, **infos)
        return dossier

    def fetch_gzip(self, url: str, dest_dir: Path, name: str, **infos) -> Path:
        """Télécharge un fichier compressé .gz et le décompresse (nom sans .gz)."""
        dest = dest_dir / re.sub(r"\.gz$", "", name, flags=re.I)
        if dest.exists() and dest.stat().st_size > 0 and self.manifest.get(self.rel(dest)):
            return dest
        archive = dest_dir / name
        if not archive.exists():
            self.log.info(f"   téléchargement : {name}")
            self.http.download(url, archive)
        empreinte, taille = sha256_file(archive), archive.stat().st_size
        tmp = dest.with_name(dest.name + ".tmp")
        try:
            with gzip.open(archive, "rb") as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
        except (OSError, EOFError):
            tmp.unlink(missing_ok=True)
            archive.unlink()
            raise NetworkError(f"archive corrompue, à retélécharger : {name}")
        tmp.replace(dest)
        archive.unlink()
        self.manifest.record(self.rel(dest), url=url, archive=name, archive_bytes=taille,
                             archive_sha256=empreinte, bytes=dest.stat().st_size,
                             sha256=sha256_file(dest), downloaded_at=now_iso(), **infos)
        return dest

    def fetch_resource(self, url: str, dest_dir: Path, fmt: str = "", **infos) -> Path:
        """Fichier simple ou archive, selon le contenu réellement reçu."""
        nom = cache_name(url, fmt)
        if nom.lower().endswith(".zip"):
            return self.fetch_archive(url, dest_dir, nom, **infos)
        if nom.lower().endswith(".gz"):
            return self.fetch_gzip(url, dest_dir, nom, **infos)
        if (dest_dir / (nom + ".zip")).exists() or (dest_dir / nom / ".complete").exists():
            return self.fetch_archive(url, dest_dir, nom + ".zip", **infos)
        chemin = dest_dir / nom
        deja = chemin.exists() and bool(self.manifest.get(self.rel(chemin)))
        chemin = self.fetch(url, chemin, **infos)
        if not deja and sniff_suffix(chemin) == ".zip":   # zip livré sans extension .zip
            archive = dest_dir / (nom + ".zip")
            chemin.replace(archive)
            self.manifest.entries.pop(self.rel(chemin), None)
            return self.fetch_archive(url, dest_dir, archive.name, **infos)
        return chemin

    def hdx(self, action: str, **params):
        return self.http.get_json(self.cfg["hdx"]["api"] + action, params=params)["result"]

    # -- étapes -----------------------------------------------------------

    def step_boundaries(self) -> None:
        src = self.cfg["sources"]["geoboundaries"]
        iso3 = self.registry.country_iso3
        dossier = self.raw / src["target"]
        for niveau in src["levels"]:
            dest = dossier / f"geoBoundaries-{iso3}-{niveau}.geojson"
            if dest.exists() and self.manifest.get(self.rel(dest)):
                continue
            self.log.info(f" - geoBoundaries / {niveau}")
            self.reuse_legacy(dest)
            try:   # métadonnées de provenance (et adresse si le fichier manque)
                meta = self.http.get_json(src["api"].format(iso3=iso3, level=niveau))
                meta = meta[0] if isinstance(meta, list) else meta
            except (NetworkError, NotFound) as e:
                if not dest.exists():
                    raise NetworkError(f"API geoBoundaries injoignable ({niveau}) : {e}")
                meta = {}
            url = meta.get("gjDownloadURL")
            if not url and not dest.exists():
                raise NotFound(f"geoBoundaries {niveau} : adresse de téléchargement absente")
            self.fetch(url or "", dest, source="geoboundaries", provider=src["provider"],
                       category=src["category"], level=niveau,
                       origin=meta.get("boundarySource") or meta.get("boundarySource-1"),
                       year=meta.get("boundaryYearRepresented"),
                       licence=meta.get("boundaryLicense"))

    def grid3_datasets(self, theme: dict, organisation: str) -> list:
        jeux, panne = {}, None
        try:
            res = self.hdx("package_search", q=f"GRID3 {self.registry.country_iso3} {theme['query']}",
                           fq=f"organization:{organisation}", rows=200)
            for j in res["results"]:
                titre = j.get("title") or ""
                if re.search(rf"\b{re.escape(self.registry.country_iso3)}\b", titre) \
                        and theme["token"] in normalize(titre):
                    jeux[j["id"]] = j
        except (NetworkError, NotFound, KeyError) as e:
            panne = e if isinstance(e, NetworkError) else panne
            self.log.info(f"   recherche HDX impossible ({type(e).__name__}), essai par identifiant")
        if not jeux and theme.get("fallback_id"):
            try:
                j = self.hdx("package_show", id=theme["fallback_id"])
                jeux[j["id"]] = j
            except (NetworkError, NotFound) as e:
                panne = e if isinstance(e, NetworkError) else panne
                self.log.info(f"   jeu HDX {theme['fallback_id']} inaccessible ({type(e).__name__})")
        if not jeux and panne is not None:
            raise NetworkError(f"HDX injoignable : {panne}")
        return sorted(jeux.values(),
                      key=lambda j: (title_version(j.get("title")), j.get("metadata_modified") or ""),
                      reverse=True)

    def step_grid3(self) -> None:
        src = self.cfg["sources"]["grid3"]
        for nom, theme in src["themes"].items():
            self.log.info(f" - GRID3 / {nom}")
            try:
                jeux = self.grid3_datasets(theme, src["hdx_organization"])
                if not jeux:
                    raise NotFound("aucun jeu de données trouvé sur HDX")
                ressources = select_grid3_resources(jeux, self.registry)
                if not ressources:
                    raise NotFound("aucune ressource exploitable dans les jeux trouvés")
                for info in ressources:
                    self.fetch_resource(
                        info["url"], self.raw / src["target"] / nom, info.get("format") or "",
                        source="grid3", theme=nom, provider=src["provider"], category=src["category"],
                        dataset_title=info["dataset_title"], dataset_id=info["dataset_id"],
                        dataset_modified=info["dataset_modified"], resource_name=info["name"],
                        licence=info.get("licence") or src.get("licence"))
                    self.log.info(f"   {info['dataset_title']} : {info['name']}")
            except (NetworkError, NotFound, OSError) as e:
                self.issue(f"GRID3 / {nom} non récupéré : {type(e).__name__}: {e}")
        self.step_grid3_packages()

    def step_grid3_packages(self) -> None:
        """Paquets GRID3 par province (ZS, AS, villages, structures) plus récents que la version nationale."""
        src = self.cfg["sources"]["grid3"]
        regles = src.get("province_packages")
        if not regles:
            return
        self.log.info(" - GRID3 / paquets par province")
        actives = {p.name for p in self.registry.active}
        jeux = {}
        try:
            res = self.hdx("package_search", q=f"GRID3 {self.registry.country_iso3} {regles['query']}",
                           fq=f"organization:{src['hdx_organization']}", rows=200)
            for j in res["results"]:
                if regles["token"] in normalize(j.get("title")):
                    jeux[j["id"]] = j
        except (NetworkError, NotFound, KeyError) as e:
            self.log.info(f"   recherche HDX impossible ({type(e).__name__}), essai par identifiants")
        if not jeux:
            for ident in regles.get("fallback_ids") or []:
                try:
                    j = self.hdx("package_show", id=ident)
                    jeux[j["id"]] = j
                except (NetworkError, NotFound) as e:
                    self.log.info(f"   jeu HDX {ident} inaccessible ({type(e).__name__})")
        par_province = {}
        for j in sorted(jeux.values(), key=lambda j: j.get("metadata_modified") or "", reverse=True):
            for p in self.registry.find_in(j.get("title")):
                if p.name in actives:
                    par_province.setdefault(p.name, j)   # le plus récent par province
        if not par_province:
            self.log.info("   aucun paquet pour les provinces actives")
        for province, j in sorted(par_province.items()):
            candidats = sorted(((format_rank(r.get("name") or "", r.get("format") or ""), r)
                                for r in j.get("resources") or [] if resource_url(r)),
                               key=lambda t: (t[0] is None, t[0] or 0))
            if not candidats or candidats[0][0] is None:
                self.issue(f"paquet GRID3 {province} sans fichier exploitable : {describe_resources(j.get('resources'))}")
                continue
            r = candidats[0][1]
            try:
                self.fetch_resource(
                    resource_url(r), self.raw / src["target"] / "province_packages", r.get("format") or "",
                    source="grid3", theme="province_package", province=province, provider=src["provider"],
                    category=src["category"], dataset_title=j.get("title"), dataset_id=j.get("id"),
                    dataset_modified=j.get("metadata_modified"), resource_name=r.get("name"),
                    licence=j.get("license_title") or src.get("licence"),
                    supersedes="couches nationales GRID3 pour cette province")
                self.log.info(f"   {province} : {j.get('title')} ({str(j.get('metadata_modified'))[:10]})")
            except (NetworkError, NotFound, OSError) as e:
                self.issue(f"paquet GRID3 {province} non récupéré : {type(e).__name__}: {e}")

    def step_hotosm(self) -> None:
        src = self.cfg["sources"]["hotosm"]
        iso3 = self.registry.country_iso3.lower()
        for theme, regles in src["datasets"].items():
            dataset_id = f"{src['dataset_prefix']}_{iso3}_{theme}"
            self.log.info(f" - OpenStreetMap (export HOT) / {theme}")
            try:
                jeu = self.hdx("package_show", id=dataset_id)
            except (NetworkError, NotFound) as e:
                msg = f"export HOT « {dataset_id} » inaccessible : {type(e).__name__}: {e}"
                self.issue(msg) if regles.get("required") else self.log.info(f"   {msg}")
                continue
            r = select_hot_resource(jeu.get("resources"))
            if r is None:
                msg = (f"export HOT « {dataset_id} » : aucun fichier vectoriel reconnu "
                       f"({describe_resources(jeu.get('resources'))})")
                self.issue(msg) if regles.get("required") else self.log.info(f"   {msg}")
                continue
            try:
                self.fetch_resource(
                    resource_url(r), self.raw / src["target"] / theme, r.get("format") or "",
                    source="hotosm", theme=theme, provider=src["provider"],
                    category=src["category"], dataset_title=jeu.get("title"), dataset_id=jeu.get("id"),
                    dataset_modified=jeu.get("metadata_modified"),
                    resource_modified=r.get("last_modified"), resource_name=r.get("name"),
                    licence=src.get("licence"))
                self.log.info(f"   {r.get('name')} (export du {str(r.get('last_modified'))[:10]})")
            except (NetworkError, NotFound, OSError) as e:
                self.issue(f"export HOT « {dataset_id} » non récupéré : {type(e).__name__}: {e}")

    def step_population(self) -> None:
        """Population maillée : chaque source configurée et joignable est téléchargée."""
        sources = self.cfg["sources"]
        for cle, src in sources.items():
            if src.get("kind") != "population_hdx" or src.get("enabled", True) is False:
                continue
            self.log.info(f" - Population / {cle}")
            try:
                jeu = self.hdx("package_show", id=src["hdx_dataset"])
                r = select_by_regex(jeu.get("resources"), src["resource_regex"], src.get("pick", "first"))
                if r is None:
                    raise NotFound(f"aucune ressource ne correspond ({describe_resources(jeu.get('resources'))[:300]})")
                self.fetch_resource(
                    resource_url(r), self.raw / src["target"], r.get("format") or "",
                    source=cle, provider=src["provider"], category=src["category"],
                    dataset_title=jeu.get("title"), dataset_id=jeu.get("id"),
                    dataset_modified=jeu.get("metadata_modified"), resource_name=r.get("name"),
                    reference_period=jeu.get("dataset_date"),
                    licence=jeu.get("license_title") or src.get("licence"))
                self.log.info(f"   {r.get('name')}")
            except (NetworkError, NotFound, OSError, KeyError) as e:
                msg = f"population « {cle} » non récupérée : {type(e).__name__}: {e}"
                self.issue(msg) if src.get("required") else self.log.info(f"   {msg}")
        wp = sources.get("worldpop") or {}
        if wp.get("enabled"):
            self.step_worldpop(wp)
        elif wp:
            self.log.info(" - WorldPop : désactivé dans la configuration (serveurs injoignables depuis ce réseau)")

    def step_worldpop(self, src: dict) -> None:
        iso3 = self.registry.country_iso3
        for resolution in src["resolutions"]:
            self.log.info(f" - WorldPop {src['year']} / {resolution}")
            echecs = []
            for url in worldpop_urls(src, iso3, resolution):
                dest = self.raw / src["target"] / url.rsplit("/", 1)[-1]
                try:
                    self.fetch(url, dest, source="worldpop", provider=src["provider"],
                               category=src["category"], year=src["year"], resolution=resolution,
                               licence=src.get("licence"))
                    self.log.info(f"   {dest.name}")
                    echecs = []
                    break
                except (NetworkError, NotFound) as e:   # on essaie l'hôte suivant
                    echecs.append(f"{url.split('/')[2]} ({type(e).__name__})")
                    self.log.info(f"   échec sur {url.split('/')[2]}, hôte suivant")
            if echecs:
                self.issue(f"WorldPop {resolution} non récupéré : {', '.join(echecs)}")

    def study_bbox(self):
        """Emprise (ouest, sud, est, nord) des provinces actives, d'après geoBoundaries."""
        import geopandas as gpd
        src = self.cfg["sources"]["geoboundaries"]
        f = self.raw / src["target"] / f"geoBoundaries-{self.registry.country_iso3}-ADM1.geojson"
        if not f.exists():
            return None
        adm1 = gpd.read_file(f)
        actives = {p.name for p in self.registry.active}

        def nom(ligne):
            for champ in ("shapeName", "shapeISO"):
                p = self.registry.match(ligne.get(champ))
                if p is not None:
                    return p.name
            return None

        garde = adm1[[nom(l) in actives for _, l in adm1.iterrows()]]
        if garde.empty:
            return None
        ouest, sud, est, nord = garde.total_bounds
        return float(ouest), float(sud), float(est), float(nord)

    def step_ferries(self) -> None:
        """Bacs et traversées (route=ferry) : petite requête Overpass, facultative."""
        src = self.cfg["sources"]["osm_ferries"]
        dest = self.raw / src["target"] / "ferries.json"
        if dest.exists() and self.manifest.get(self.rel(dest)):
            return
        bbox = self.study_bbox()
        if bbox is None:
            self.issue("bacs OSM : emprise inconnue (limites non téléchargées)")
            return
        o, s, e, n = bbox
        requete = (f"[out:json][timeout:120];(way[\"route\"=\"ferry\"]({s:.4f},{o:.4f},{n:.4f},{e:.4f});"
                   f"relation[\"route\"=\"ferry\"]({s:.4f},{o:.4f},{n:.4f},{e:.4f}););out geom;")
        derniere = None
        for url in src["endpoints"]:
            try:
                r = self.http.session.post(url, data={"data": requete}, timeout=90)
                r.raise_for_status()
                data = r.json()
                if "elements" not in data or "error" in str(data.get("remark", "")).lower():
                    raise ValueError(str(data.get("remark", "réponse sans éléments"))[:120])
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(json.dumps(data), encoding="utf-8")
                self.manifest.record(self.rel(dest), url=url, query=requete, bytes=dest.stat().st_size,
                                     sha256=sha256_file(dest), downloaded_at=now_iso(), source="osm_ferries",
                                     provider=src["provider"], category=src["category"],
                                     licence=src.get("licence"), elements=len(data["elements"]))
                self.log.info(f"   {len(data['elements'])} liaisons par bac")
                return
            except (requests.RequestException, ValueError) as ex:
                derniere = f"{type(ex).__name__}: {ex}"
        self.issue(f"bacs OSM non récupérés (facultatif, serveur Overpass) : {derniere}")

    # -- inventaire -------------------------------------------------------

    def step_inventory(self) -> dict:
        """Décrit chaque fichier brut : couches, colonnes, effectifs, emprise, modalités."""
        colonnes_cat = set((self.cfg.get("inventory") or {}).get("categorical_columns") or [])
        inventaire = {"generated_at": now_iso(), "files": {}}
        fichiers = sorted(p for p in self.raw.rglob("*")
                          if p.is_file() and p.suffix.lower() in VECTOR_SUFFIXES + (".tif",))
        for f in fichiers:
            cle = self.rel(f)
            try:
                inventaire["files"][cle] = (describe_raster(f) if f.suffix.lower() == ".tif"
                                            else describe_vector(f, colonnes_cat))
            except Exception as e:   # un fichier illisible ne doit pas bloquer l'inventaire
                inventaire["files"][cle] = {"error": f"{type(e).__name__}: {e}"}
                self.issue(f"fichier illisible : {cle} ({type(e).__name__})")
        inventaire["issues"] = list(self.issues)
        dest = self.raw / "inventory.json"
        dest.write_text(json.dumps(inventaire, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        self.log.info(f"   inventaire : {len(inventaire['files'])} fichiers décrits -> {dest}")
        return inventaire

    def run(self, steps) -> int:
        self.raw.mkdir(parents=True, exist_ok=True)
        actions = {"boundaries": self.step_boundaries, "grid3": self.step_grid3,
                   "hotosm": self.step_hotosm, "population": self.step_population,
                   "ferries": self.step_ferries, "inventory": self.step_inventory}
        for nom in STEPS:
            if nom not in steps:
                continue
            self.log.info(f"=== {nom} ===")
            try:
                actions[nom]()
            except Exception as e:   # une étape en échec n'empêche pas les suivantes
                self.issue(f"étape « {nom} » interrompue : {type(e).__name__}: {e}")
        if self.issues:
            self.log.info("Terminé avec des points d'attention :")
            for m in self.issues:
                self.log.info(f"   - {m}")
            self.log.info("Relancez la même commande : seul ce qui manque sera retéléchargé.")
        else:
            self.log.info("Terminé sans anomalie.")
        return 1 if self.issues else 0


# --------------------------------------------------------------------------
# Description des fichiers (nécessite pyogrio / rasterio)
# --------------------------------------------------------------------------

def describe_vector(path: Path, categorical: set, max_modalites: int = 60) -> dict:
    import pyogrio

    couches = {}
    for nom, _type in pyogrio.list_layers(path):
        info = pyogrio.read_info(path, layer=nom, force_feature_count=True, force_total_bounds=True)
        champs = [str(c) for c in info.get("fields", [])]
        desc = {
            "features": int(info.get("features", -1)),
            "geometry_type": info.get("geometry_type"),
            "crs": info.get("crs"),
            "bounds": [round(float(x), 5) for x in info["total_bounds"]] if info.get("total_bounds") is not None else None,
            "fields": dict(zip(champs, [str(d) for d in info.get("dtypes", [])])),
        }
        try:
            ech = pyogrio.read_dataframe(path, layer=nom, max_features=3, read_geometry=False)
            desc["sample"] = json.loads(ech.to_json(orient="records", force_ascii=False, date_format="iso"))
        except Exception as e:
            desc["sample_error"] = f"{type(e).__name__}: {e}"
        a_compter = [c for c in champs if c.lower() in categorical]
        if a_compter:
            try:
                df = pyogrio.read_dataframe(path, layer=nom, columns=a_compter, read_geometry=False)
                desc["value_counts"] = {
                    c: {str(k): int(v) for k, v in df[c].value_counts(dropna=False).head(max_modalites).items()}
                    for c in a_compter}
            except Exception as e:
                desc["value_counts_error"] = f"{type(e).__name__}: {e}"
        couches[str(nom)] = desc
    return {"type": "vector", "bytes": path.stat().st_size, "layers": couches}


def describe_raster(path: Path) -> dict:
    import rasterio

    with rasterio.open(path) as src:
        return {"type": "raster", "bytes": path.stat().st_size, "crs": str(src.crs),
                "width": src.width, "height": src.height, "bands": src.count,
                "dtype": src.dtypes[0], "nodata": src.nodata,
                "resolution": [float(src.res[0]), float(src.res[1])],
                "bounds": [round(float(x), 5) for x in src.bounds]}


# --------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="EMIP : téléchargement des données ouvertes")
    ap.add_argument("--only", nargs="+", choices=STEPS, help="ne lancer que ces étapes")
    args = ap.parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.download", settings.logs, prefix="download")
    registry = load_provinces()
    log.info(f"Projet : {settings.root}")
    log.info("Provinces actives : " + ", ".join(p.name for p in registry.active))
    collecteur = Collector(settings, registry, load_data_sources(), log=log)
    return collecteur.run(args.only or STEPS)


if __name__ == "__main__":
    sys.exit(main())
