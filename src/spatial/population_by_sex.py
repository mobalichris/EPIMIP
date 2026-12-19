"""Population par sexe : hommes et femmes par aire de santé, zone de santé et province.

Source : les mailles « hommes » et « femmes » de Meta (High Resolution Population Density Maps, même grille que la maille
de population totale), téléchargées par python -m src.ingestion.download_sources --only population.

Méthode, la même que pour la population totale : chaque maille est rattachée à l'aire de santé qui contient son centre ;
les aires sont sommées en zones, les zones en provinces. Aucune répartition par sexe n'est supposée : sans les deux
mailles, le module s'arrête et la page affiche « non calculé ».

Contrôle : la somme hommes + femmes est comparée, zone par zone, à la population totale déjà calculée
(population_zones.csv) ; les écarts sont comptés dans le rapport, aucune valeur n'est ajustée.

Sorties (data/processed/population) : population_sex_areas.csv, population_sex_zones.csv, population_sex_provinces.csv,
population_sex_report.json. Nature des valeurs : « estimee ».

Utilisation, depuis la racine du projet :  python -m src.spatial.population_by_sex
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import pandas as pd

from src.spatial.population_analysis import block_windows, pixel_window
from src.utils.config import Settings, load_data_sources, load_model_parameters, load_settings
from src.utils.logging import get_logger
from src.utils.metadata import now_iso

SEXES = {"men": "population_meta_hrsl_men", "women": "population_meta_hrsl_women"}       # sexe -> clé de la source dans config/data_sources.yaml


class SexError(Exception):
    """Mailles par sexe absentes ou inutilisables."""


def sum_by_area(labels: np.ndarray, values: np.ndarray, n_areas: int, nodata=None) -> np.ndarray:
    """Somme des mailles par aire. labels : indice d'aire de chaque maille (0 = hors de toute aire) ; renvoie n_areas + 1 sommes (l'indice 0 reste à zéro).

    Une maille sans valeur, nulle, négative ou égale à la valeur « sans donnée » ne compte pas.
    """
    valeurs = np.asarray(values, dtype="float64")
    ok = (labels > 0) & np.isfinite(valeurs) & (valeurs > 0)
    if nodata is not None and nodata == nodata:
        ok &= valeurs != nodata
    sommes = np.bincount(labels[ok].ravel(), weights=valeurs[ok].ravel(), minlength=n_areas + 1)
    sommes[0] = 0.0
    return sommes


def find_sex_rasters(settings: Settings, sources: dict) -> dict:
    """Maille de chaque sexe : le plus gros .tif du dossier cible de sa source. Renvoie {sexe: (chemin, description)} ; lève SexError s'il en manque une."""
    cfg = sources.get("sources", {})
    trouves, manquants = {}, []
    for sexe, cle in SEXES.items():
        regles = cfg.get(cle) or {}
        dossier = settings.raw / regles.get("target", "population/meta_hrsl_sex")
        motif = regles.get("raster_glob", f"*_{sexe}_*.tif")                    # « _men_ » ne se trouve pas dans « _women_ »
        fichiers = sorted(dossier.rglob(motif), key=lambda p: p.stat().st_size) if dossier.exists() else []
        if not fichiers:
            manquants.append(f"{sexe} ({dossier.relative_to(settings.root).as_posix()}/{motif})")
            continue
        trouves[sexe] = (fichiers[-1], {"source_key": cle, "provider": regles.get("provider"), "file": fichiers[-1].relative_to(settings.raw).as_posix(),
                                        "reference_period": regles.get("reference_period")})
    if manquants:
        raise SexError("maille(s) absente(s) : " + ", ".join(manquants) + " — lancer python -m src.ingestion.download_sources --only population")
    return trouves


def run(settings: Settings, sources: dict, parameters: dict, log=None) -> dict:
    import geopandas as gpd
    import rasterio
    from rasterio import features
    from rasterio.windows import Window
    from rasterio.windows import transform as window_transform
    from shapely.geometry import box

    log = log or get_logger("emip.population")
    geo, sortie = settings.processed / "geographic", settings.processed / "population"
    if not (geo / "health_areas.gpkg").exists():
        raise SexError("couche normalisée absente : health_areas.gpkg (lancer d'abord l'import géographique)")
    rasters = find_sex_rasters(settings, sources)
    taille = int((parameters.get("population_allocation") or {}).get("block_size_px", 4096))
    aires0 = gpd.read_file(geo / "health_areas.gpkg")
    aires0 = aires0[aires0.geometry.notna() & ~aires0.geometry.is_empty].reset_index(drop=True)
    par_sexe, grilles = {}, {}
    for sexe, (chemin, description) in rasters.items():
        log.info(f"Maille « {sexe} » : {description['file']}")
        with rasterio.open(chemin) as src:
            if src.crs is None:
                raise SexError(f"maille « {sexe} » sans système de coordonnées")
            aires = aires0.to_crs(src.crs)
            index = aires.sindex
            c0, r0, largeur, hauteur = pixel_window(src.transform, src.width, src.height, tuple(aires.total_bounds))
            blocs = list(block_windows(c0, r0, largeur, hauteur, taille))
            sommes = np.zeros(len(aires) + 1)
            for k, (c, r, w, h) in enumerate(blocs, start=1):
                win = Window(c, r, w, h)
                data = src.read(1, window=win)
                if not (np.isfinite(data) & (data > 0)).any():
                    continue
                tr = window_transform(win, src.transform)
                emprise = box(tr.c, tr.f + h * tr.e, tr.c + w * tr.a, tr.f)
                pos = index.query(emprise, predicate="intersects")
                if len(pos):
                    formes = [(aires.geometry.iloc[i], int(i) + 1) for i in pos]
                    labels = features.rasterize(formes, out_shape=(h, w), transform=tr, fill=0, dtype="int32")
                    sommes += sum_by_area(labels, data, len(aires), src.nodata)
                if k % 10 == 0 or k == len(blocs):
                    log.info(f"   bloc {k}/{len(blocs)} : {sommes.sum():,.0f} cumulés".replace(",", " "))
            par_sexe[sexe] = sommes[1:]
            grilles[sexe] = {"crs": str(src.crs), "resolution": [float(src.res[0]), float(src.res[1])], "width": int(src.width), "height": int(src.height)}

    colonnes = [c for c in ("as_id", "as_name", "zs_id", "zs_name", "province_name") if c in aires0.columns]
    t = pd.DataFrame({c: aires0[c] for c in colonnes})
    t["population_men"], t["population_women"] = par_sexe["men"], par_sexe["women"]
    t = t.groupby(colonnes, as_index=False, dropna=False)[["population_men", "population_women"]].sum()          # une aire livrée en plusieurs lignes : réunie
    t["population_sex_total"] = t["population_men"] + t["population_women"]
    t["women_share"] = np.where(t["population_sex_total"] > 0, t["population_women"] / t["population_sex_total"].where(t["population_sex_total"] > 0), np.nan)
    t["value_nature"] = "estimee"
    zones = t.groupby([c for c in ("zs_id", "zs_name", "province_name") if c in t.columns], as_index=False)[["population_men", "population_women", "population_sex_total"]].sum()
    zones["women_share"] = np.where(zones["population_sex_total"] > 0, zones["population_women"] / zones["population_sex_total"].where(zones["population_sex_total"] > 0), np.nan)
    zones["value_nature"] = "estimee"
    provinces = zones.groupby("province_name", as_index=False)[["population_men", "population_women", "population_sex_total"]].sum() if "province_name" in zones.columns else None

    # comparaison avec la population totale déjà calculée : aucun ajustement, seulement un constat
    comparaison = {"population_file": None, "sex_sum_over_population": None, "zones_compared": 0, "zones_differing_more_than_1_percent": None}
    reference = sortie / "population_zones.csv"
    if reference.exists():
        ref = pd.read_csv(reference, usecols=["zs_id", "population"]).merge(zones[["zs_id", "population_sex_total"]], on="zs_id", how="inner").dropna()
        ref = ref[ref["population"] > 0]
        if len(ref):
            rapport_zone = ref["population_sex_total"] / ref["population"]
            comparaison = {"population_file": "processed/population/population_zones.csv", "sex_sum_over_population": round(float(ref["population_sex_total"].sum() / ref["population"].sum()), 5),
                           "zones_compared": int(len(ref)), "zones_differing_more_than_1_percent": int((np.abs(rapport_zone - 1) > 0.01).sum()),
                           "ratio_min": round(float(rapport_zone.min()), 4), "ratio_max": round(float(rapport_zone.max()), 4)}

    sortie.mkdir(parents=True, exist_ok=True)
    t.to_csv(sortie / "population_sex_areas.csv", index=False)
    zones.to_csv(sortie / "population_sex_zones.csv", index=False)
    if provinces is not None:
        provinces.to_csv(sortie / "population_sex_provinces.csv", index=False)
    description = rasters["men"][1]
    rapport = {
        "generated_at": now_iso(), "module": "population_by_sex",
        "source": {"provider": description.get("provider"), "reference_period": description.get("reference_period"), "files": {s: d["file"] for s, (_, d) in rasters.items()}, "grids": grilles},
        "method": "chaque maille est rattachée à l'aire de santé qui contient son centre ; aires sommées en zones, zones en provinces ; aucune répartition supposée",
        "totals": {"men": round(float(t["population_men"].sum()), 1), "women": round(float(t["population_women"].sum()), 1),
                   "women_share": round(float(t["population_women"].sum() / t["population_sex_total"].sum()), 5) if t["population_sex_total"].sum() > 0 else None,
                   "areas": int(len(t)), "zones": int(len(zones))},
        "comparison": comparaison,
        "limits": ["Les mailles par sexe de Meta répartissent la population totale selon les proportions du dernier recensement ou des enquêtes, par unité administrative : "
                   "la part des femmes varie donc peu d'une maille à l'autre à l'intérieur d'une même unité.",
                   "Les zones signalées « à vérifier » pour la population totale le restent pour la population par sexe."],
        "outputs": ["processed/population/population_sex_areas.csv", "processed/population/population_sex_zones.csv", "processed/population/population_sex_provinces.csv"],
    }
    (sortie / "population_sex_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"Hommes : {rapport['totals']['men']:,.0f} ; femmes : {rapport['totals']['women']:,.0f}".replace(",", " ")
             + (f" ; somme des deux : {100 * comparaison['sex_sum_over_population']:.1f} % de la population totale" if comparaison.get("sex_sum_over_population") else ""))
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : population par sexe (hommes, femmes) par aire, zone et province").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.population", settings.logs, prefix="population_by_sex")
    try:
        run(settings, load_data_sources(), load_model_parameters(), log)
    except SexError as e:
        log.error(f"Population par sexe non calculée : {e}")
        return 1
    except ImportError as e:
        log.error(f"Bibliothèque manquante ({e}) : lancer ce module dans l'environnement Python du projet (geopandas, rasterio).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
