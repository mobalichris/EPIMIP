"""Import géographique normalisé (étape 1 : fondations géographiques).

Lit les fichiers bruts GRID3 (data/raw), ne garde que les provinces actives,
applique les paquets par province plus récents que la version nationale,
donne à chaque couche les mêmes noms de colonnes et les mêmes identifiants,
puis contrôle la cohérence village -> aire de santé -> zone de santé -> province.

Rien n'est corrigé ni supprimé en silence : chaque écart est qualifié dans une
colonne et compté dans le rapport.

Utilisation, depuis la racine du projet :

    python -m src.ingestion.geographic_import

Produit dans data/processed/geographic/ :
    provinces.gpkg, health_zones.gpkg, health_areas.gpkg, villages.gpkg,
    health_facilities.gpkg, import_report.json, anomalies/*.csv
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from src.ingestion import validation as val
from src.utils.config import ProvinceRegistry, Settings, load_provinces, load_settings
from src.utils.logging import get_logger
from src.utils.metadata import Manifest, now_iso
from src.utils.text import normalize

# Thème interne -> thème du manifeste et jeton du nom de couche dans les paquets par province
THEMES = {
    "health_zones": {"raw": "health_zones", "token": "healthzones"},
    "health_areas": {"raw": "health_areas", "token": "healthareas"},
    "villages": {"raw": "settlements", "token": "settlementnames"},
    "health_facilities": {"raw": "health_facilities", "token": "healthfacilities"},
}

# Colonnes GRID3 (en minuscules) -> colonnes normalisées
COMMON = {"prov_uid": "province_id", "province": "province_source", "antenne": "antenne",
          "source_acronym": "source_acronym", "date": "source_date", "sourceid": "source_ref"}
COLUMNS = {
    "health_zones": {"zs_uid": "zs_id", "zonesante": "zs_name", **COMMON, "grid3id": "grid3_id"},
    "health_areas": {"as_uid": "as_id", "airesante": "as_name", "asnom_alt": "as_name_alt",
                     "zs_uid": "zs_id", "zonesante": "zs_name", **COMMON, "grid3id": "grid3_id"},
    "villages": {"grid3id": "village_id", "localite": "village_name", "localite_alt": "village_name_alt",
                 "localitetype": "settlement_type_source", "as_uid": "as_id", "airesante": "as_name",
                 "zs_uid": "zs_id", "zonesante": "zs_name", **COMMON, "enclav": "enclaved",
                 "enclavdate": "enclaved_date", "lon": "lon", "lat": "lat", "precision": "coord_precision"},
    "health_facilities": {"grid3id": "facility_id", "essnom1": "facility_name", "essnom2": "facility_name_alt",
                          "esstype": "facility_type", "typeorig": "facility_type_source",
                          "categorie": "ownership", "dhis2": "dhis2_id", "localite": "village_name",
                          "as_uid": "as_id", "airesante": "as_name", "zs_uid": "zs_id", "zonesante": "zs_name",
                          **COMMON, "vaccfixe": "fixed_vaccination", "frigo": "fridge",
                          "frigofct": "fridge_working", "origine": "origin", "lon": "lon", "lat": "lat",
                          "precision": "coord_precision"},
}
NUMERIC = {"lon", "lat", "coord_precision"}
ID_COLUMN = {"health_zones": "zs_id", "health_areas": "as_id", "villages": "village_id",
             "health_facilities": "facility_id"}
POINT_THEMES = ("villages", "health_facilities")


class GeographicImportError(Exception):
    """L'import ne peut pas aboutir (fichier brut requis absent ou illisible)."""


# --------------------------------------------------------------------------
# Localisation et lecture des fichiers bruts
# --------------------------------------------------------------------------

def locate_sources(settings: Settings, registry: ProvinceRegistry) -> dict:
    """Fichiers bruts GRID3 par thème, d'après le manifeste de téléchargement.

    Retourne {"national": {thème: [(fichier, entrée)]}, "packages": {province: (fichier, entrée)}}.
    """
    manifeste = Manifest(settings.raw / "manifest.json")
    national = {theme: [] for theme in THEMES}
    paquets = {}
    par_brut = {regles["raw"]: theme for theme, regles in THEMES.items()}
    actives = {p.name for p in registry.active}
    entrees = {c: e for c, e in manifeste.entries.items() if e.get("source") == "grid3"}
    # Si plusieurs versions d'un même thème ont été téléchargées, seule la plus récente compte.
    dernier = {}
    for e in entrees.values():
        if e.get("theme") != "province_package":
            cle_version = (str(e.get("dataset_modified") or ""), str(e.get("dataset_id") or ""))
            if e.get("theme") not in dernier or cle_version > dernier[e.get("theme")]:
                dernier[e.get("theme")] = cle_version
    for cle, entree in entrees.items():
        if entree.get("theme") != "province_package" \
                and str(entree.get("dataset_id") or "") != dernier[entree.get("theme")][1]:
            continue
        chemin = settings.raw / cle
        if entree.get("theme") == "province_package":
            if entree.get("province") in actives and chemin.exists():
                paquets[entree["province"]] = (chemin, entree)
            continue
        theme = par_brut.get(entree.get("theme"))
        if theme is None or not chemin.exists():
            continue
        if chemin.is_dir():   # archive extraite : un fichier par province, ou un fichier national
            fichiers = sorted(p for p in chemin.rglob("*") if p.suffix.lower() in (".gpkg", ".shp", ".geojson"))
            cibles = [f for f in fichiers if any(p.name in actives for p in registry.find_in(f.name))]
            if not cibles:
                cibles = [f for f in fichiers if not registry.find_in(f.name)]
            national[theme] += [(f, entree) for f in cibles]
        else:
            national[theme].append((chemin, entree))
    return {"national": national, "packages": paquets}


def choose_layers(path: Path, registry: ProvinceRegistry) -> list:
    """Couches à lire dans un fichier GRID3.

    Un fichier peut contenir une couche nationale et une copie par province :
    on prend la couche nationale si elle existe, sinon celles des provinces actives.
    """
    import pyogrio

    noms = [str(n) for n, _ in pyogrio.list_layers(path)]
    if len(noms) <= 1:
        return noms
    actives = {p.name for p in registry.active}
    nationales = [n for n in noms if not registry.find_in(n)]
    if nationales:
        return nationales
    return [n for n in noms if any(p.name in actives for p in registry.find_in(n))]


def read_active(path: Path, layer: str | None, registry: ProvinceRegistry):
    """Lit une couche en ne chargeant que les entités des provinces actives."""
    import geopandas as gpd
    import pyogrio

    champs = [str(c) for c in pyogrio.read_info(path, layer=layer)["fields"]]
    col_province = next((c for c in champs if c.lower() == "province"), None)
    if col_province is None:
        return gpd.read_file(path, layer=layer)
    valeurs = pyogrio.read_dataframe(path, layer=layer, columns=[col_province],
                                     read_geometry=False)[col_province].dropna().unique()
    gardees = [v for v in valeurs if (p := registry.match(v)) is not None and p.active]
    if not gardees:
        return gpd.read_file(path, layer=layer, where="1 = 0")   # couche vide, colonnes conservées
    liste = ", ".join("'" + str(v).replace("'", "''") + "'" for v in gardees)
    return gpd.read_file(path, layer=layer, where=f'"{col_province}" IN ({liste})')


def package_layers(path: Path) -> dict:
    """Associe chaque thème à sa couche dans un paquet GRID3 par province."""
    import pyogrio

    trouvees = {}
    for nom, _ in pyogrio.list_layers(path):
        cle = normalize(nom)
        for theme, regles in THEMES.items():
            if cle.endswith(regles["token"]):
                trouvees[theme] = str(nom)
    return trouvees


# --------------------------------------------------------------------------
# Normalisation
# --------------------------------------------------------------------------

def standardize(gdf, theme: str, registry: ProvinceRegistry, dataset: str):
    """Mêmes noms de colonnes pour toutes les sources ; retourne (couche, colonnes absentes)."""
    import geopandas as gpd

    geom = gdf.geometry.name
    renommage = {c: str(c).strip().lower().rstrip("_") for c in gdf.columns if c != geom}
    src = gdf.rename(columns=renommage)
    src = src.loc[:, ~src.columns.duplicated()]
    donnees, absentes = {}, []
    for col_src, col_dst in COLUMNS[theme].items():
        if col_src in src.columns:
            s = src[col_src]
            donnees[col_dst] = pd.to_numeric(s, errors="coerce") if col_dst in NUMERIC else val.clean_text(s)
        else:
            donnees[col_dst] = None
            absentes.append(col_src)
    out = gpd.GeoDataFrame(pd.DataFrame(donnees, index=src.index), geometry=src.geometry, crs=src.crs)
    out = out.reset_index(drop=True)
    out["province_name"] = val.map_object(
        out["province_source"], lambda v: p.name if (p := registry.match(v)) is not None else None)
    if theme == "villages":
        out["settlement_type"] = val.map_object(out["settlement_type_source"], val.settlement_type)
        out["enclaved"] = val.map_object(
            out["enclaved"], lambda x: None if val.is_missing(x) else normalize(x) or None)
    out["source_dataset"] = dataset
    return out, absentes


def to_storage_crs(gdf, settings: Settings, notes: list, label: str):
    if gdf.crs is None:
        notes.append(f"{label} : système de coordonnées absent, supposé {settings.crs_storage}")
        return gdf.set_crs(settings.crs_storage)
    return gdf.to_crs(settings.crs_storage)


def polygonal(geom):
    """Partie surfacique d'une géométrie réparée (None s'il n'en reste pas)."""
    from shapely.ops import unary_union

    if geom is None or geom.is_empty:
        return None
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    if geom.geom_type == "GeometryCollection":
        parts = [g for g in geom.geoms if g.geom_type in ("Polygon", "MultiPolygon") and not g.is_empty]
        return unary_union(parts) if parts else None
    return None


def repair_polygons(gdf):
    """Répare les polygones invalides (make_valid) ; retourne (couche, bilan)."""
    import geopandas as gpd
    import shapely

    g = gdf.geometry
    vide = g.isna() | g.is_empty
    invalide = ~vide & ~g.is_valid
    bilan = {"null_or_empty": int(vide.sum()), "invalid": int(invalide.sum()), "repaired": 0}
    gdf = gdf.copy()
    gdf["geometry_status"] = "valide"
    gdf.loc[vide, "geometry_status"] = "absente"
    if invalide.any():
        reparees = [polygonal(x) for x in shapely.make_valid(g[invalide].to_numpy())]
        gdf.loc[invalide, g.name] = gpd.GeoSeries(reparees, index=gdf.index[invalide], crs=gdf.crs)
        ok = pd.Series([r is not None for r in reparees], index=gdf.index[invalide])
        gdf.loc[ok[ok].index, "geometry_status"] = "reparee"
        gdf.loc[ok[~ok].index, "geometry_status"] = "irreparable"
        bilan["repaired"] = int(ok.sum())
    return gdf, bilan


AREA_ID_GRID3 = "grid3"
AREA_ID_DERIVED = "derive_zone_nom"


def derive_area_ids(df) -> int:
    """Donne un identifiant aux aires de santé que GRID3 laisse sans `as_uid`.

    L'identifiant dérivé vaut « emip_<zs_id>_<nom d'aire normalisé> ». La même
    règle s'applique aux aires, aux villages et aux structures, qui portent tous
    la zone et le nom de l'aire : le lien entre eux est donc conservé.
    `as_id_origin` dit si l'identifiant vient de GRID3 ou de cette règle.
    """
    manquant = df["as_id"].isna() & df["zs_id"].notna() & df["as_name"].notna()
    df["as_id_origin"] = val.map_object(df["as_id"], lambda x: None if val.is_missing(x) else AREA_ID_GRID3)
    if manquant.any():
        df.loc[manquant, "as_id"] = [f"emip_{z}_{normalize(n)}"
                                     for z, n in zip(df.loc[manquant, "zs_id"], df.loc[manquant, "as_name"])]
        df.loc[manquant, "as_id_origin"] = AREA_ID_DERIVED
    return int(manquant.sum())


def merge_split_areas(aires):
    """Réunit les aires livrées en plusieurs lignes (même identifiant, même nom, même zone).

    Les doublons d'identifiant dont le nom ou la zone diffèrent ne sont pas
    fusionnés : ils restent signalés par `id_status`. Retourne (couche, fusions).
    """
    import geopandas as gpd

    aires = aires.copy()
    aires["merged_parts"] = 1
    double = aires["as_id"].notna() & aires["as_id"].duplicated(keep=False)
    fusions, a_retirer = [], []
    for identifiant, groupe in aires[double].groupby("as_id"):
        if groupe["as_name"].map(normalize).nunique() != 1 or groupe["zs_id"].nunique(dropna=False) != 1:
            continue
        geoms = groupe.geometry[groupe.geometry.notna() & ~groupe.geometry.is_empty]
        if geoms.empty:
            continue
        reunion = geoms.union_all() if hasattr(geoms, "union_all") else geoms.unary_union
        premier = groupe.index[0]
        aires.loc[[premier], aires.geometry.name] = gpd.GeoSeries([reunion], index=[premier], crs=aires.crs)
        aires.loc[premier, "merged_parts"] = len(groupe)
        a_retirer += list(groupe.index[1:])
        fusions.append({"as_id": str(identifiant), "as_name": groupe["as_name"].iloc[0],
                        "zs_name": groupe["zs_name"].iloc[0], "parts": int(len(groupe))})
    return aires.drop(index=a_retirer).reset_index(drop=True), fusions


def add_area_km2(gdf, settings: Settings):
    surfaces = gdf.geometry.to_crs(settings.crs_metric).area / 1e6
    gdf["area_km2"] = surfaces.round(3)
    return gdf


def load_theme(theme: str, sources: dict, registry: ProvinceRegistry, settings: Settings, log, rapport: dict):
    """Assemble un thème : version nationale, puis remplacement par les paquets par province."""
    import geopandas as gpd

    notes = rapport["notes"]
    morceaux, origine = [], []
    for chemin, entree in sources["national"][theme]:
        for couche in choose_layers(chemin, registry) or [None]:
            brut = read_active(chemin, couche, registry)
            if brut.empty:
                continue
            brut = to_storage_crs(brut, settings, notes, f"{chemin.name}/{couche}")
            std, absentes = standardize(brut, theme, registry, entree.get("dataset_title") or chemin.name)
            if absentes:
                notes.append(f"{theme} ({chemin.name}) : colonnes absentes {absentes}")
            morceaux.append(std)
            origine.append({"file": chemin.name, "layer": couche, "rows": int(len(std)),
                            "dataset": entree.get("dataset_title")})
    base = (gpd.GeoDataFrame(pd.concat(morceaux, ignore_index=True), crs=settings.crs_storage)
            if morceaux else None)

    remplacements = {}
    for province, (chemin, entree) in sorted(sources["packages"].items()):
        couche = package_layers(chemin).get(theme)
        if couche is None:
            notes.append(f"paquet {province} : pas de couche pour {theme}")
            continue
        brut = read_active(chemin, couche, registry)
        brut = to_storage_crs(brut, settings, notes, f"{chemin.name}/{couche}")
        std, absentes = standardize(brut, theme, registry, entree.get("dataset_title") or chemin.name)
        if absentes:
            notes.append(f"{theme} (paquet {province}) : colonnes absentes {absentes}")
        std = std[std["province_name"] == province]
        avant = int((base["province_name"] == province).sum()) if base is not None else 0
        if base is not None:
            base = base[base["province_name"] != province]
        base = gpd.GeoDataFrame(pd.concat([base, std] if base is not None else [std], ignore_index=True),
                                crs=settings.crs_storage)
        remplacements[province] = {"national_rows": avant, "package_rows": int(len(std)),
                                   "dataset": entree.get("dataset_title"),
                                   "dataset_modified": str(entree.get("dataset_modified"))[:10]}
        log.info(f"   {theme} / {province} : {avant} lignes nationales remplacées par {len(std)} (paquet)")
    if base is None or base.empty:
        raise GeographicImportError(f"aucune donnée brute pour « {theme} » (téléchargement à relancer ?)")
    base = base[base["province_name"].notna()].reset_index(drop=True)
    rapport["sources"][theme] = {"national": origine, "province_packages": remplacements}
    return base


def national_zone_reference(sources: dict, registry: ProvinceRegistry, zones_actives) -> pd.DataFrame:
    """Noms de toutes les zones de santé du pays, sans géométrie.

    Zones normalisées des provinces actives, complétées par celles des autres
    provinces (version nationale). Sert à reconnaître les noms des fichiers
    nationaux, comme les matrices de mobilité, et à repérer les homonymes.
    """
    import pyogrio

    colonnes = ["zs_id", "zs_name", "province_name"]
    morceaux = [pd.DataFrame(zones_actives[colonnes]).assign(in_study_area=True)]
    for chemin, _ in sources["national"]["health_zones"]:
        for couche in choose_layers(chemin, registry) or [None]:
            brut = pyogrio.read_dataframe(chemin, layer=couche, read_geometry=False)
            brut.columns = [str(c).strip().lower().rstrip("_") for c in brut.columns]
            if not {"zonesante", "province"} <= set(brut.columns):
                continue
            provinces = [registry.match(v) for v in brut["province"]]
            table = pd.DataFrame({
                "zs_id": val.clean_text(brut["zs_uid"]) if "zs_uid" in brut.columns else None,
                "zs_name": val.clean_text(brut["zonesante"]),
                "province_name": [p.name if p is not None else (None if val.is_missing(v) else str(v).strip())
                                  for p, v in zip(provinces, brut["province"])]})
            hors = np.array([p is None or not p.active for p in provinces], dtype=bool)
            morceaux.append(table[hors].assign(in_study_area=False))
    return (pd.concat(morceaux, ignore_index=True).drop_duplicates(subset=["zs_name", "province_name"])
            .sort_values(["province_name", "zs_name"], na_position="last").reset_index(drop=True))


# --------------------------------------------------------------------------
# Contrôles spatiaux
# --------------------------------------------------------------------------

def spatial_admin_check(points, areas, settings: Settings):
    """Compare l'aire de santé déclarée de chaque point à celle où il se trouve.

    Ajoute : as_id_spatial, zs_id_spatial, admin_match, dist_declared_area_m
    (distance à l'aire déclarée quand le point n'y est pas). Ne modifie pas as_id.
    """
    import geopandas as gpd

    points = points.copy()
    g = points.geometry
    a_geom = ~(g.isna() | g.is_empty)
    polys = areas[areas.geometry.notna() & ~areas.geometry.is_empty][["as_id", "zs_id", "geometry"]]
    polys = polys.rename(columns={"as_id": "as_id_spatial", "zs_id": "zs_id_spatial"})
    j = gpd.sjoin(points.loc[a_geom, ["as_id", "geometry"]], polys, how="left", predicate="within")
    j["_meme"] = (j["as_id"] == j["as_id_spatial"]).astype(int)
    recouvrements = j.groupby(level=0)["as_id_spatial"].count()
    j = j.sort_values("_meme", ascending=False)        # si recouvrement, on préfère l'aire déclarée
    j = j[~j.index.duplicated(keep="first")]
    points["as_id_spatial"] = j["as_id_spatial"].reindex(points.index)
    points["zs_id_spatial"] = j["zs_id_spatial"].reindex(points.index)
    points["admin_match"] = val.classify_admin_match(
        points["as_id"], points["as_id_spatial"], points["zs_id"], points["zs_id_spatial"], a_geom)

    points["dist_declared_area_m"] = float("nan")
    ref = areas.dropna(subset=["as_id"]).drop_duplicates("as_id")
    ref = ref[ref.geometry.notna() & ~ref.geometry.is_empty].set_index("as_id").geometry.to_crs(settings.crs_metric)
    a_mesurer = a_geom & points["admin_match"].isin([val.MATCH_OTHER_AREA, val.MATCH_OTHER_ZONE, val.MATCH_OUTSIDE]) \
        & points["as_id"].isin(ref.index)
    if a_mesurer.any():
        idx = points.index[a_mesurer]
        pts_m = points.loc[idx].geometry.to_crs(settings.crs_metric)
        cibles = gpd.GeoSeries(ref.reindex(points.loc[idx, "as_id"]).values, index=idx, crs=settings.crs_metric)
        points.loc[idx, "dist_declared_area_m"] = pts_m.distance(cibles).round(0)
    return points, int((recouvrements > 1).sum())


def point_geometry_check(gdf) -> dict:
    g = gdf.geometry
    ok = ~(g.isna() | g.is_empty)
    pts = g[ok]
    if not (pts.geom_type == "Point").all():
        pts = pts.representative_point()
    ecart = val.coordinate_gap(pts.x, pts.y, gdf.loc[ok, "lon"], gdf.loc[ok, "lat"])
    return {"null_or_empty": int((~ok).sum()), "geometry_vs_lon_lat": ecart}


# --------------------------------------------------------------------------
# Écriture
# --------------------------------------------------------------------------

def write_layer(gdf, path: Path, layer: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".ecriture.gpkg")
    if tmp.exists():
        tmp.unlink()
    gdf.to_file(tmp, layer=layer, driver="GPKG")
    tmp.replace(path)


def write_anomalies(df, path: Path, columns: list) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = [c for c in columns if c in df.columns]
    pd.DataFrame(df[cols]).to_csv(path, index=False, encoding="utf-8")
    return int(len(df))


# --------------------------------------------------------------------------
# Import complet
# --------------------------------------------------------------------------

def run_import(settings: Settings, registry: ProvinceRegistry, log=None) -> dict:
    log = log or get_logger("emip.import")
    sortie = settings.processed / "geographic"
    anomalies = sortie / "anomalies"
    rapport = {"generated_at": now_iso(), "active_provinces": [p.name for p in registry.active],
               "crs_storage": settings.crs_storage, "crs_metric": settings.crs_metric,
               "sources": {}, "layers": {}, "checks": {}, "notes": [], "anomaly_files": {}}
    sources = locate_sources(settings, registry)
    if sources["packages"]:
        log.info("Paquets par province appliqués : " + ", ".join(sorted(sources["packages"])))

    # ---- lecture et normalisation
    couches = {}
    for theme in THEMES:
        log.info(f" - lecture : {theme}")
        couches[theme] = load_theme(theme, sources, registry, settings, log, rapport)
    # ---- identifiants d'aire manquants : règle commune aux aires, villages et structures
    derives = {theme: derive_area_ids(couches[theme]) for theme in ("health_areas",) + POINT_THEMES}

    # ---- géométries des polygones, puis réunion des aires livrées en plusieurs morceaux
    for theme in ("health_zones", "health_areas"):
        couches[theme], bilan = repair_polygons(couches[theme])
        rapport["checks"].setdefault("geometry", {})[theme] = bilan
    couches["health_areas"], fusions = merge_split_areas(couches["health_areas"])
    for theme in ("health_zones", "health_areas"):
        couches[theme] = add_area_km2(couches[theme], settings)
    rapport["checks"]["area_ids"] = {"derived_rows": derives, "rule": "emip_<zs_id>_<nom d'aire normalisé>",
                                     "merged_split_areas": fusions}
    if derives["health_areas"] or fusions:
        log.info(f"   aires sans code GRID3 : {derives['health_areas']} (identifiant dérivé) ; "
                 f"aires réunies : {len(fusions)}")
    zs, aires = couches["health_zones"], couches["health_areas"]

    # ---- identifiants
    rapport["checks"]["identifiers"] = {}
    for theme, col in ID_COLUMN.items():
        couches[theme]["id_status"] = val.id_status(couches[theme][col])
        rapport["checks"]["identifiers"][theme] = val.identifier_report(couches[theme], col)

    # ---- rattachements déclarés (attributs)
    liens = rapport["checks"]["declared_links"] = {}
    liens["areas_to_zones"] = val.foreign_key_report(aires, "zs_id", zs["zs_id"])
    for theme in POINT_THEMES:
        c = couches[theme]
        liens[f"{theme}_to_areas"] = val.foreign_key_report(c, "as_id", aires["as_id"])
        liens[f"{theme}_to_zones"] = val.foreign_key_report(c, "zs_id", zs["zs_id"])
        c["zone_mismatch"] = val.hierarchy_mismatch(c, aires, "as_id", "zs_id")
        liens[f"{theme}_zone_differs_from_area_zone"] = int(c["zone_mismatch"].sum())

    # ---- position des points par rapport aux aires déclarées
    spatial = rapport["checks"]["spatial_match"] = {}
    for theme in POINT_THEMES:
        log.info(f" - contrôle spatial : {theme}")
        c = couches[theme]
        rapport["checks"].setdefault("geometry", {})[theme] = point_geometry_check(c)
        c, recouvr = spatial_admin_check(c, aires, settings)
        couches[theme] = c
        ecarts = c["dist_declared_area_m"].dropna()
        spatial[theme] = {
            "status": val.counts(c["admin_match"]),
            "status_by_province": val.counts_by(c, "province_name", "admin_match"),
            "points_in_overlapping_areas": recouvr,
            "distance_to_declared_area_m": ({} if ecarts.empty else {
                "count": int(len(ecarts)),
                "median": float(ecarts.median()), "p90": float(ecarts.quantile(0.9)),
                "max": float(ecarts.max()),
                "under_500m": int((ecarts <= 500).sum()), "over_5km": int((ecarts > 5000).sum())}),
        }

    villages, structures = couches["villages"], couches["health_facilities"]

    # ---- couverture : aires sans village, zones sans aire
    aires_avec = set(villages["as_id"].dropna())
    aires["n_villages"] = aires["as_id"].map(villages.groupby("as_id").size()).fillna(0).astype(int)
    aires["n_facilities"] = aires["as_id"].map(structures.groupby("as_id").size()).fillna(0).astype(int)
    zs["n_areas"] = zs["zs_id"].map(aires.groupby("zs_id").size()).fillna(0).astype(int)
    zs["n_villages"] = zs["zs_id"].map(villages.groupby("zs_id").size()).fillna(0).astype(int)
    rapport["checks"]["coverage"] = {
        "areas_without_village": int((~aires["as_id"].isin(aires_avec)).sum()),
        "areas_without_village_by_province": val.counts(aires.loc[aires["n_villages"] == 0, "province_name"]),
        "areas_without_facility": int((aires["n_facilities"] == 0).sum()),
        "zones_without_area": int((zs["n_areas"] == 0).sum()),
        "villages_per_area": {"median": float(aires["n_villages"].median()), "max": int(aires["n_villages"].max())},
    }
    rapport["checks"]["settlement_types"] = {
        "all": val.counts(villages["settlement_type"]),
        "by_province": val.counts_by(villages, "province_name", "settlement_type"),
        "enclaved_by_province": val.counts_by(villages, "province_name", "enclaved"),
    }

    # ---- provinces : réunion des zones de santé (cohérence avec la pyramide sanitaire)
    valides = zs[zs.geometry.notna() & ~zs.geometry.is_empty]
    provinces = valides[["province_name", "province_id", "geometry"]].dissolve(
        by="province_name", as_index=False, aggfunc="first")
    iso = {p.name: p.iso for p in registry.provinces}
    provinces["iso_code"] = provinces["province_name"].map(iso)
    provinces["n_zones"] = provinces["province_name"].map(zs.groupby("province_name").size()).fillna(0).astype(int)
    provinces["n_areas"] = provinces["province_name"].map(aires.groupby("province_name").size()).fillna(0).astype(int)
    provinces["n_villages"] = provinces["province_name"].map(villages.groupby("province_name").size()).fillna(0).astype(int)
    provinces["n_facilities"] = provinces["province_name"].map(structures.groupby("province_name").size()).fillna(0).astype(int)
    provinces["source_dataset"] = "Réunion des zones de santé GRID3"
    provinces = add_area_km2(provinces, settings)
    manquantes = sorted(set(rapport["active_provinces"]) - set(provinces["province_name"]))
    if manquantes:
        rapport["notes"].append(f"provinces actives sans zone de santé : {manquantes}")

    # ---- écriture
    log.info(" - écriture des couches normalisées")
    fichiers = {"provinces": provinces, "health_zones": zs, "health_areas": aires,
                "villages": villages, "health_facilities": structures}
    for nom, gdf in fichiers.items():
        write_layer(gdf, sortie / f"{nom}.gpkg", nom)
        par_province = val.counts(gdf["province_name"]) if "province_name" in gdf.columns else {}
        rapport["layers"][nom] = {"rows": int(len(gdf)), "by_province": par_province,
                                  "columns": [c for c in gdf.columns if c != gdf.geometry.name]}

    national = national_zone_reference(sources, registry, zs)
    national.to_csv(sortie / "health_zones_national.csv", index=False, encoding="utf-8")
    rapport["layers"]["health_zones_national"] = {
        "rows": int(len(national)), "in_study_area": int(national["in_study_area"].sum()),
        "note": "noms et provinces de toutes les zones de santé du pays, sans géométrie"}

    # ---- fichiers d'anomalies (tout ce qui demande un regard humain)
    fa = rapport["anomaly_files"]
    for theme, col in ID_COLUMN.items():
        c = couches[theme]
        mauvais = c[c["id_status"] != val.ID_UNIQUE]
        if len(mauvais):
            fa[f"{theme}_identifiants.csv"] = write_anomalies(
                mauvais, anomalies / f"{theme}_identifiants.csv",
                [col, "id_status", "province_name", "zs_name", "as_name", "village_name", "facility_name", "source_dataset"])
    for theme, nom_col in (("villages", "village_name"), ("health_facilities", "facility_name")):
        c = couches[theme]
        ecart = c[c["admin_match"] != val.MATCH_OK]
        if len(ecart):
            fa[f"{theme}_rattachement.csv"] = write_anomalies(
                ecart, anomalies / f"{theme}_rattachement.csv",
                [ID_COLUMN[theme], nom_col, "province_name", "zs_name", "as_name", "as_id", "as_id_spatial",
                 "zs_id", "zs_id_spatial", "admin_match", "dist_declared_area_m", "lon", "lat", "source_dataset"])
    sans_village = aires[aires["n_villages"] == 0]
    if len(sans_village):
        fa["aires_sans_village.csv"] = write_anomalies(
            sans_village, anomalies / "aires_sans_village.csv",
            ["as_id", "as_id_origin", "as_name", "zs_name", "province_name", "area_km2", "n_facilities",
             "source_dataset"])

    (sortie / "import_report.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return rapport


def print_summary(rapport: dict, log) -> None:
    c = rapport["checks"]
    log.info("Résultat :")
    for nom, d in rapport["layers"].items():
        log.info(f"   {nom:<18} {d['rows']:>7} entités")
    for theme, d in c["identifiers"].items():
        if d["missing"] or d["duplicated_rows"]:
            log.info(f"   identifiants {theme} : {d['missing']} manquants, {d['duplicated_rows']} lignes en double")
    for theme, d in c["spatial_match"].items():
        log.info(f"   position des {theme} : " + ", ".join(f"{k} {v}" for k, v in d["status"].items()))
    cov = c["coverage"]
    log.info(f"   aires de santé sans village : {cov['areas_without_village']} ; sans structure : {cov['areas_without_facility']}")
    for note in rapport["notes"]:
        log.info(f"   note : {note}")


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : import géographique normalisé").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.import", settings.logs, prefix="geographic_import")
    try:
        rapport = run_import(settings, load_provinces(), log)
    except GeographicImportError as e:
        log.error(f"Import impossible : {e}")
        return 1
    print_summary(rapport, log)
    log.info(f"Rapport : {settings.processed / 'geographic' / 'import_report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
