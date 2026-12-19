"""Population : raster réduit à la zone d'étude, population par aire, zone, province et village.

Méthode (cahier des charges, module 1) :

1. Le raster de population est lu par blocs, sans jamais être chargé en entier.
2. Chaque cellule peuplée est rattachée à l'aire de santé qui contient son
   centre (rastérisation des limites d'aires). Les sommes par aire, puis par
   zone de santé et par province, en découlent.
3. Dans chaque aire, chaque cellule peuplée est attribuée au village le plus
   proche *de la même aire*. La population d'un village est la somme de ses
   cellules. Aucune population n'est placée à un centroïde.
4. La population d'une aire sans village reste « non allouée » : elle est
   comptée dans l'aire mais attribuée à aucun village.

Toutes les valeurs produites sont des estimations : elles héritent de la
source et de l'année de référence du raster, inscrites dans chaque fichier.

Utilisation, depuis la racine du projet :

    python -m src.spatial.population_analysis

Produit dans data/processed/population/ :
    population.tif              raster réduit aux aires des provinces actives
    population_villages.csv     population estimée par village
    population_areas.csv        par aire de santé
    population_zones.csv        par zone de santé
    population_provinces.csv    par province
    population_report.json      source, méthode, totaux, contrôles
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from src.utils.config import Settings, load_data_sources, load_model_parameters, load_settings
from src.utils.logging import get_logger
from src.utils.metadata import ESTIMATED, Manifest, now_iso

METERS_PER_DEGREE = 111_195.0      # longueur moyenne d'un degré d'arc
STATUS_ALLOCATED = "population_attribuee"
STATUS_NO_CELL = "aucune_cellule_attribuee"
STATUS_NO_AREA = "aire_absente_des_limites"
METHOD = "cellule -> village le plus proche de la meme aire de sante"


class PopulationError(Exception):
    """Le calcul ne peut pas aboutir (raster ou couches normalisées absents)."""


# --------------------------------------------------------------------------
# Cœur du calcul (numpy et scipy seulement : testable sans données géographiques)
# --------------------------------------------------------------------------

class VillageAllocator:
    """Attribue des cellules peuplées au village le plus proche de la même aire.

    `village_area` donne, pour chaque village, l'indice (>= 1) de son aire ;
    0 signifie que l'aire du village est inconnue des limites.
    """

    def __init__(self, village_lon, village_lat, village_area, n_areas: int):
        self.lon = np.asarray(village_lon, dtype=float)
        self.lat = np.asarray(village_lat, dtype=float)
        self.area = np.asarray(village_area, dtype=np.int64)
        n = len(self.lon)
        self.population = np.zeros(n)
        self.cells = np.zeros(n, dtype=np.int64)
        self.pop_distance = np.zeros(n)          # somme population x distance (m)
        self.max_distance = np.zeros(n)
        self.area_total = np.zeros(n_areas + 1)        # indice 0 : hors de toute aire
        self.area_cells = np.zeros(n_areas + 1, dtype=np.int64)
        self.area_unallocated = np.zeros(n_areas + 1)
        ordre = np.argsort(self.area, kind="stable")
        bornes = np.searchsorted(self.area[ordre], np.arange(n_areas + 2))
        self._membres = {a: ordre[bornes[a]:bornes[a + 1]] for a in range(1, n_areas + 1)
                         if bornes[a + 1] > bornes[a]}
        self._arbres = {}

    def _arbre(self, aire: int):
        from scipy.spatial import cKDTree

        if aire not in self._arbres:
            idx = self._membres[aire]
            echelle = math.cos(math.radians(float(self.lat[idx].mean())))
            self._arbres[aire] = (cKDTree(np.column_stack([self.lon[idx] * echelle, self.lat[idx]])), echelle, idx)
        return self._arbres[aire]

    def add_cells(self, lon, lat, population, area) -> None:
        """Ajoute des cellules peuplées (tableaux de même longueur, `area` >= 0)."""
        lon, lat = np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
        population, area = np.asarray(population, dtype=float), np.asarray(area, dtype=np.int64)
        if len(lon) == 0:
            return
        self.area_total += np.bincount(area, weights=population, minlength=len(self.area_total))
        self.area_cells += np.bincount(area, minlength=len(self.area_cells))
        ordre = np.argsort(area, kind="stable")
        aires, debuts = np.unique(area[ordre], return_index=True)
        fins = np.append(debuts[1:], len(ordre))
        for aire, d, f in zip(aires.tolist(), debuts.tolist(), fins.tolist()):
            if aire == 0:
                continue
            sel = ordre[d:f]
            if aire not in self._membres:               # aire sans village
                self.area_unallocated[aire] += population[sel].sum()
                continue
            arbre, echelle, idx = self._arbre(aire)
            dist, proche = arbre.query(np.column_stack([lon[sel] * echelle, lat[sel]]))
            villages = idx[proche]
            metres = dist * METERS_PER_DEGREE
            n = len(self.population)
            self.population += np.bincount(villages, weights=population[sel], minlength=n)
            self.cells += np.bincount(villages, minlength=n)
            self.pop_distance += np.bincount(villages, weights=population[sel] * metres, minlength=n)
            np.maximum.at(self.max_distance, villages, metres)


def flag_implausible_units(table: pd.DataFrame, factor: float = 3.0) -> pd.DataFrame:
    """Unités dont le nombre d'habitants par cellule peuplée s'écarte fortement de la médiane.

    Les rasters de population répartissent des totaux administratifs sur le bâti
    détecté. Quand un total a été affecté à la mauvaise unité, une zone se
    retrouve avec bien plus (ou bien moins) d'habitants par cellule que les
    autres : c'est le signe recherché ici. Ce n'est pas une preuve d'erreur :
    un centre-ville dense dépasse légitimement la médiane.
    """
    t = table[table["n_populated_cells"] > 0].copy()
    t["inhabitants_per_cell"] = t["population"] / t["n_populated_cells"]
    mediane = float(t["inhabitants_per_cell"].median()) if len(t) else float("nan")
    t["ratio_to_median"] = t["inhabitants_per_cell"] / mediane
    hors = t[(t["ratio_to_median"] > factor) | (t["ratio_to_median"] < 1 / factor)]
    return hors.sort_values("ratio_to_median", ascending=False).assign(median_inhabitants_per_cell=mediane)


FLAG_CHECK = "a_verifier"
FLAG_NONE = "aucun_signalement"


def write_population_layers(sortie: Path, geo: Path, crs_storage: str, aires, provinces, villages,
                            t_a, t_z, t_p, t_v) -> dict:
    """population.gpkg : provinces, zones, aires et villages avec leur population.

    Les aires et les villages reprennent les géométries du calcul. Les zones
    de santé prennent leurs limites dans health_zones.gpkg ; à défaut, elles
    sont la réunion de leurs aires. Leur population est toujours la somme des
    aires, elles-mêmes sommes de leurs cellules.
    """
    import geopandas as gpd

    def couche(table, geometrie):
        return gpd.GeoDataFrame(table.reset_index(drop=True), geometry=list(geometrie), crs=aires.crs).to_crs(crs_storage)

    g_a = couche(t_a, aires.geometry)
    fichier_zones = geo / "health_zones.gpkg"
    if fichier_zones.exists():
        limites = gpd.read_file(fichier_zones)
        limites = limites[["zs_id", limites.geometry.name]].to_crs(crs_storage)
        origine = "limites des zones de santé"
    else:
        limites = g_a[["zs_id", g_a.geometry.name]].dissolve(by="zs_id", as_index=False)
        origine = "réunion des aires de santé"
    g_z = limites.merge(t_z, on="zs_id", how="right")
    g_p = provinces[["province_name", provinces.geometry.name]].to_crs(crs_storage).merge(t_p, on="province_name", how="right")
    g_v = couche(t_v, villages.geometry)
    tmp = sortie / "population.ecriture.gpkg"
    tmp.unlink(missing_ok=True)
    couches = {"provinces": g_p, "health_zones": g_z, "health_areas": g_a, "villages": g_v}
    for nom, gdf in couches.items():
        gdf.to_file(tmp, layer=nom, driver="GPKG")
    tmp.replace(sortie / "population.gpkg")
    return {"output": "population.gpkg", "layers": {nom: int(len(gdf)) for nom, gdf in couches.items()},
            "zone_boundaries": origine}


def block_windows(col_off: int, row_off: int, width: int, height: int, size: int):
    """Découpe une fenêtre en blocs de `size` pixels : (colonne, ligne, largeur, hauteur)."""
    for r in range(row_off, row_off + height, size):
        for c in range(col_off, col_off + width, size):
            yield c, r, min(size, col_off + width - c), min(size, row_off + height - r)


def pixel_window(transform, raster_width: int, raster_height: int, bounds) -> tuple:
    """Fenêtre en pixels couvrant `bounds` (ouest, sud, est, nord), bornée au raster."""
    a, e, x0, y0 = transform.a, transform.e, transform.c, transform.f
    if transform.b != 0 or transform.d != 0 or e >= 0 or a <= 0:
        raise PopulationError("raster non orienté au nord : cas non pris en charge")
    ouest, sud, est, nord = bounds
    tol = 1e-6       # en pixels : absorbe les erreurs d'arrondi des divisions
    c0 = max(0, math.floor((ouest - x0) / a + tol))
    c1 = min(raster_width, math.ceil((est - x0) / a - tol))
    r0 = max(0, math.floor((y0 - nord) / -e + tol))
    r1 = min(raster_height, math.ceil((y0 - sud) / -e - tol))
    if c1 <= c0 or r1 <= r0:
        raise PopulationError("le raster de population ne recouvre pas la zone d'étude")
    return c0, r0, c1 - c0, r1 - r0


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------

def find_population_raster(settings: Settings, sources: dict) -> tuple:
    """Raster à utiliser, par ordre de préférence : GRID3 déposé à la main, Meta, WorldPop."""
    base = settings.raw / "population"
    manifeste = Manifest(settings.raw / "manifest.json")
    cfg = sources.get("sources", {})

    def plus_gros(dossier: Path, motif: str = "*.tif"):
        fichiers = sorted(dossier.rglob(motif), key=lambda p: p.stat().st_size) if dossier.exists() else []
        return fichiers[-1] if fichiers else None

    candidats = [
        ("population_grid3", plus_gros(base / "grid3", "*gridded*.tif") or plus_gros(base / "grid3")),
        ("population_meta_hrsl", plus_gros(base / "meta_hrsl")),
        ("worldpop", plus_gros(base / "worldpop", "*100m*.tif") or plus_gros(base / "worldpop")),
    ]
    for cle, chemin in candidats:
        if chemin is None:
            continue
        entree = next((e for k, e in manifeste.entries.items()
                       if (settings.raw / k) == chemin or (settings.raw / k) in chemin.parents), {})
        regles = cfg.get(cle, {})
        return chemin, {
            "source_key": cle,
            "provider": regles.get("provider"),
            "file": chemin.relative_to(settings.raw).as_posix(),
            "dataset_title": entree.get("dataset_title"),
            "reference_period": regles.get("reference_period") or entree.get("reference_period")
            or (str(regles["year"]) if regles.get("year") else None),
            "licence": entree.get("licence") or regles.get("licence"),
        }
    raise PopulationError("aucun raster de population dans data/raw/population (téléchargement à relancer ?)")


# --------------------------------------------------------------------------
# Calcul complet
# --------------------------------------------------------------------------

def run_population(settings: Settings, sources: dict, parameters: dict, log=None) -> dict:
    import geopandas as gpd
    import rasterio
    from rasterio import features
    from rasterio.windows import Window
    from rasterio.windows import transform as window_transform
    from shapely.geometry import box

    log = log or get_logger("emip.population")
    geo = settings.processed / "geographic"
    sortie = settings.processed / "population"
    for requis in ("health_areas.gpkg", "villages.gpkg", "provinces.gpkg"):
        if not (geo / requis).exists():
            raise PopulationError(f"couche normalisée absente : {requis} (lancer d'abord l'import géographique)")
    taille = int((parameters.get("population_allocation") or {}).get("block_size_px", 4096))
    chemin, source = find_population_raster(settings, sources)
    log.info(f"Raster : {source['file']} ({source.get('provider') or source['source_key']})")

    aires = gpd.read_file(geo / "health_areas.gpkg")
    villages = gpd.read_file(geo / "villages.gpkg")
    provinces = gpd.read_file(geo / "provinces.gpkg")

    with rasterio.open(chemin) as src:
        if src.crs is None:
            raise PopulationError("raster sans système de coordonnées")
        aires, villages, provinces = (g.to_crs(src.crs) for g in (aires, villages, provinces))
        aires = aires[aires.geometry.notna() & ~aires.geometry.is_empty].reset_index(drop=True)
        # indice d'aire : 1..n, dans l'ordre de la couche ; un identifiant répété garde sa première ligne
        indice_aire = {}
        for i, identifiant in enumerate(aires["as_id"], start=1):
            if not (identifiant is None or identifiant != identifiant):
                indice_aire.setdefault(identifiant, i)
        v_aire = np.asarray([indice_aire.get(a, 0) for a in villages["as_id"]], dtype=np.int64)
        pts = villages.geometry
        sans_point = (pts.isna() | pts.is_empty).to_numpy()
        v_lon = np.where(sans_point, np.nan, pts.x.to_numpy())
        v_lat = np.where(sans_point, np.nan, pts.y.to_numpy())
        v_aire[sans_point] = 0                       # un village sans coordonnées ne reçoit pas de cellules
        alloc = VillageAllocator(v_lon, v_lat, v_aire, len(aires))
        province_total = np.zeros(len(provinces) + 1)

        c0, r0, largeur, hauteur = pixel_window(src.transform, src.width, src.height, tuple(aires.total_bounds))
        fenetre = Window(c0, r0, largeur, hauteur)
        profil = {"driver": "GTiff", "height": hauteur, "width": largeur, "count": 1, "dtype": "float32",
                  "crs": src.crs, "transform": window_transform(fenetre, src.transform), "nodata": float("nan"),
                  "compress": "deflate", "predictor": 3, "tiled": True, "blockxsize": 512, "blockysize": 512,
                  "BIGTIFF": "IF_SAFER"}
        sortie.mkdir(parents=True, exist_ok=True)
        tmp = sortie / "population.ecriture.tif"
        blocs = list(block_windows(c0, r0, largeur, hauteur, taille))
        log.info(f"Fenêtre d'étude : {largeur} x {hauteur} pixels, {len(blocs)} blocs de {taille}")
        nodata = src.nodata
        hors_aires_dans_province = 0.0
        vide = np.full((taille, taille), np.nan, dtype="float32")
        index_aires, index_prov = aires.sindex, provinces.sindex

        with rasterio.open(tmp, "w", **profil) as dst:
            for k, (c, r, w, h) in enumerate(blocs, start=1):
                win = Window(c, r, w, h)
                cible = Window(c - c0, r - r0, w, h)
                data = src.read(1, window=win).astype("float64")
                valide = np.isfinite(data) & (data > 0)
                if nodata is not None and nodata == nodata:
                    valide &= data != nodata
                if not valide.any():
                    dst.write(vide[:h, :w], 1, window=cible)
                    continue
                tr = window_transform(win, src.transform)
                emprise = box(tr.c, tr.f + h * tr.e, tr.c + w * tr.a, tr.f)

                def rasteriser(couche, index):
                    pos = index.query(emprise, predicate="intersects")
                    formes = [(couche.geometry.iloc[i], int(i) + 1) for i in pos]
                    if not formes:
                        return np.zeros((h, w), dtype="int32")
                    return features.rasterize(formes, out_shape=(h, w), transform=tr, fill=0, dtype="int32")

                id_aire = rasteriser(aires, index_aires)
                dans_aire = valide & (id_aire > 0)
                reste = valide & ~dans_aire
                if reste.any():      # population dans une province active mais dans aucune aire
                    id_prov = rasteriser(provinces, index_prov)
                    hors_aires_dans_province += float(data[reste & (id_prov > 0)].sum())
                lignes, cols = np.nonzero(dans_aire)
                if len(lignes):
                    lon = tr.c + (cols + 0.5) * tr.a
                    lat = tr.f + (lignes + 0.5) * tr.e
                    alloc.add_cells(lon, lat, data[lignes, cols], id_aire[lignes, cols])
                bloc = np.where(dans_aire, data, np.nan).astype("float32")
                dst.write(bloc, 1, window=cible)
                if k % 10 == 0 or k == len(blocs):
                    log.info(f"   bloc {k}/{len(blocs)} : {alloc.area_total[1:].sum():,.0f} habitants cumulés".replace(",", " "))
        tmp.replace(sortie / "population.tif")
        resolution = [float(src.res[0]), float(src.res[1])]
        crs_raster = str(src.crs)

    # ---- tableaux de résultats
    reference = source.get("reference_period")
    communs = {"value_nature": ESTIMATED, "population_source": source["source_key"], "reference_period": reference}

    t_v = pd.DataFrame({
        "village_id": villages["village_id"], "village_name": villages["village_name"],
        "as_id": villages["as_id"], "zs_id": villages["zs_id"], "province_name": villages["province_name"],
        "population": np.round(alloc.population, 3), "n_cells": alloc.cells,
        "mean_distance_m": np.where(alloc.population > 0, alloc.pop_distance / np.where(alloc.population > 0, alloc.population, 1), np.nan).round(0),
        "max_distance_m": np.where(alloc.cells > 0, alloc.max_distance, np.nan).round(0),
    })
    t_v["allocation_status"] = np.where(v_aire == 0, STATUS_NO_AREA,
                                        np.where(alloc.cells > 0, STATUS_ALLOCATED, STATUS_NO_CELL))
    t_v = t_v.assign(allocation_method=METHOD, **communs)

    t_a = pd.DataFrame(aires.drop(columns=aires.geometry.name))[
        [c for c in ("as_id", "as_name", "zs_id", "zs_name", "province_id", "province_name", "area_km2", "n_villages")
         if c in aires.columns]].copy()
    t_a["population"] = np.round(alloc.area_total[1:], 3)
    t_a["n_populated_cells"] = alloc.area_cells[1:]
    t_a["population_unallocated"] = np.round(alloc.area_unallocated[1:], 3)
    pop_villages = pd.Series(alloc.population).groupby(v_aire).sum()
    t_a["population_in_villages"] = np.round(pop_villages.reindex(range(1, len(aires) + 1)).fillna(0).to_numpy(), 3)
    avec_pop = pd.Series(alloc.cells > 0).groupby(v_aire).sum()
    t_a["n_villages_with_population"] = avec_pop.reindex(range(1, len(aires) + 1)).fillna(0).astype(int).to_numpy()
    if "area_km2" in t_a.columns:
        t_a["density_per_km2"] = (t_a["population"] / t_a["area_km2"].where(t_a["area_km2"] > 0)).round(2)
    t_a = t_a.assign(**communs)

    def agreger(cles):
        g = t_a.groupby(cles, dropna=False).agg(
            population=("population", "sum"), population_unallocated=("population_unallocated", "sum"),
            area_km2=("area_km2", "sum"), n_areas=("as_id", "size"),
            n_populated_cells=("n_populated_cells", "sum")).reset_index()
        g["density_per_km2"] = (g["population"] / g["area_km2"].where(g["area_km2"] > 0)).round(2)
        g["inhabitants_per_cell"] = (g["population"] / g["n_populated_cells"].where(g["n_populated_cells"] > 0)).round(3)
        return g.assign(**communs)

    t_z = agreger(["zs_id", "zs_name", "province_name"])
    t_p = agreger(["province_name"])

    # ---- vraisemblance : les zones signalées gardent leur valeur et portent une marque
    facteur = float((parameters.get("population_quality_checks") or {}).get("inhabitants_per_cell_ratio", 3.0))
    douteuses = flag_implausible_units(t_z, facteur)
    signalees = set(douteuses["zs_id"])
    t_z["plausibility"] = np.where(t_z["zs_id"].isin(signalees), FLAG_CHECK, FLAG_NONE)
    t_a["zone_plausibility"] = np.where(t_a["zs_id"].isin(signalees), FLAG_CHECK, FLAG_NONE)

    for nom, table in (("population_villages", t_v), ("population_areas", t_a),
                       ("population_zones", t_z), ("population_provinces", t_p)):
        table.to_csv(sortie / f"{nom}.csv", index=False, encoding="utf-8")
    log.info(" - écriture de population.gpkg (provinces, zones, aires, villages)")
    couches = write_population_layers(sortie, geo, settings.crs_storage, aires, provinces, villages, t_a, t_z, t_p, t_v)
    total = float(alloc.area_total[1:].sum())
    alloue = float(alloc.population.sum())
    non_alloue = float(alloc.area_unallocated[1:].sum())
    rapport = {
        "generated_at": now_iso(), "source": source, "value_nature": ESTIMATED,
        "method": METHOD, "block_size_px": taille,
        "aggregation": "cellules -> aires de santé -> zones de santé -> provinces (sommes successives)",
        "layers": couches,
        "raster": {"crs": crs_raster, "resolution_deg": resolution, "width": largeur, "height": hauteur,
                   "output": "population.tif"},
        "totals": {"population_in_areas": round(total, 1), "population_in_villages": round(alloue, 1),
                   "population_unallocated": round(non_alloue, 1),
                   "population_in_provinces_outside_areas": round(hors_aires_dans_province, 1)},
        "by_province": {str(k): round(float(v), 1) for k, v in t_p.set_index("province_name")["population"].items()},
        "villages": {"total": int(len(t_v)), "status": {str(k): int(v) for k, v in t_v["allocation_status"].value_counts().items()},
                     "population_quantiles": {q: float(t_v.loc[t_v["population"] > 0, "population"].quantile(p))
                                              for q, p in (("p10", 0.1), ("median", 0.5), ("p90", 0.9), ("max", 1.0))}
                     if (t_v["population"] > 0).any() else {},
                     "mean_distance_m_median": float(t_v["mean_distance_m"].median()) if t_v["mean_distance_m"].notna().any() else None},
        "areas": {"total": int(len(t_a)), "without_population": int((t_a["population"] <= 0).sum()),
                  "with_unallocated_population": int((t_a["population_unallocated"] > 0).sum())},
        "checks": {"allocation_conserves_population": bool(abs(total - alloue - non_alloue) <= 1e-6 * max(total, 1.0)),
                   "difference": round(total - alloue - non_alloue, 6)},
        "plausibility": {
            "indicator": "habitants par cellule peuplée, par zone de santé",
            "median": None if douteuses.empty else round(float(douteuses["median_inhabitants_per_cell"].iloc[0]), 3),
            "ratio_threshold": facteur,
            "rule": f"zones dont le rapport à la médiane dépasse {facteur:g} ou tombe sous 1/{facteur:g}",
            "note": "Seuil de signalement : il ne modifie aucune valeur. Une zone signalée est à vérifier, pas forcément fausse.",
            "zones_flagged": [
                {"zs_name": l.zs_name, "province_name": l.province_name, "population": round(float(l.population), 0),
                 "inhabitants_per_cell": round(float(l.inhabitants_per_cell), 2),
                 "ratio_to_median": round(float(l.ratio_to_median), 2)}
                for l in douteuses.itertuples()],
        },
        "limits": [
            "Estimations issues d'un raster : elles valent pour la période de référence de la source.",
            "Un village sans cellule attribuée n'est pas pour autant inhabité : le raster peut ne pas détecter les petits habitats.",
            "La population d'une aire sans village n'est attribuée à aucun village.",
        ],
    }
    (sortie / "population_report.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : population par aire, zone et village").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.population", settings.logs, prefix="population")
    try:
        rapport = run_population(settings, load_data_sources(), load_model_parameters(), log)
    except PopulationError as e:
        log.error(f"Calcul impossible : {e}")
        return 1
    t = rapport["totals"]
    log.info("Résultat :")
    for province, pop in sorted(rapport["by_province"].items()):
        log.info(f"   {province:<12} {pop:>13,.0f} habitants".replace(",", " "))
    log.info(f"   total dans les aires : {t['population_in_areas']:,.0f} ; attribué à des villages : "
             f"{t['population_in_villages']:,.0f} ; non alloué : {t['population_unallocated']:,.0f}".replace(",", " "))
    log.info(f"   villages : {rapport['villages']['status']}")
    log.info(f"   couches : {rapport['layers']['layers']} dans population.gpkg")
    douteuses = rapport["plausibility"]["zones_flagged"]
    if douteuses:
        log.warning(f"   {len(douteuses)} zone(s) de santé à la population peu vraisemblable "
                    "(habitants par cellule très éloignés de la médiane) :")
        for z in douteuses:
            habitants = f"{z['population']:,.0f}".replace(",", " ")
            log.warning(f"      {z['zs_name']} ({z['province_name']}) : {habitants} habitants, "
                        f"{z['inhabitants_per_cell']} par cellule, {z['ratio_to_median']} fois la médiane")
    log.info(f"Rapport : {settings.processed / 'population' / 'population_report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
