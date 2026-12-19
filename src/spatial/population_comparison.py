"""Comparaison de deux sources de population par zone de santé.

Compare la source de travail (raster) à une source de contrôle (Kontur,
hexagones H3 de 400 m). Kontur n'est pas indépendant : il combine GHSL, les
couches de population de Meta, les bâtiments Microsoft et OpenStreetMap. Un
accord entre les deux ne valide donc rien ; un désaccord signale une zone à
examiner. La référence reste les populations par zone de santé fournies par
le programme (dénominateurs DHIS2, estimations Flowminder).

Utilisation, depuis la racine du projet :

    python -m src.spatial.population_comparison

Produit data/processed/population/population_sources_comparison.csv et
population_sources_comparison.json.
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import pandas as pd

from src.utils.config import Settings, load_model_parameters, load_settings
from src.utils.logging import get_logger
from src.utils.metadata import now_iso


class ComparisonError(Exception):
    pass


def compare_tables(reference: pd.DataFrame, other: pd.Series, low: float = 0.5, high: float = 2.0) -> pd.DataFrame:
    """Rapport source de travail / source de contrôle pour chaque zone.

    `reference` : colonnes zs_id, zs_name, province_name, population.
    `other` : population de la source de contrôle, indexée par zs_id.
    """
    t = reference[["zs_id", "zs_name", "province_name", "population"]].copy()
    t = t.rename(columns={"population": "population_working"})
    t["population_control"] = t["zs_id"].map(other)
    ok = t["population_control"].notna() & (t["population_control"] > 0) & (t["population_working"] > 0)
    t["ratio"] = np.where(ok, t["population_working"] / t["population_control"].where(ok, 1), np.nan)
    t["assessment"] = np.where(~ok, "non_comparable",
                               np.where(t["ratio"] > high, "source_de_travail_tres_superieure",
                                        np.where(t["ratio"] < low, "source_de_travail_tres_inferieure", "concordant")))
    return t.sort_values("ratio", ascending=False, na_position="last").reset_index(drop=True)


def kontur_by_zone(settings: Settings) -> tuple:
    """Population Kontur par zone de santé : chaque hexagone va à la zone qui contient son centre."""
    import geopandas as gpd

    dossier = settings.raw / "population" / "kontur"
    fichiers = sorted(dossier.glob("*.gpkg")) if dossier.exists() else []
    if not fichiers:
        raise ComparisonError("fichier Kontur absent de data/raw/population/kontur")
    zones_f = settings.processed / "geographic" / "health_zones.gpkg"
    if not zones_f.exists():
        raise ComparisonError("health_zones.gpkg absent : lancer d'abord l'import géographique")
    zones = gpd.read_file(zones_f)[["zs_id", "geometry"]]
    hexa = gpd.read_file(fichiers[-1])                       # le plus récent d'après son nom
    if "population" not in hexa.columns:
        raise ComparisonError(f"colonne « population » absente de {fichiers[-1].name}")
    centres = gpd.GeoDataFrame({"population": hexa["population"].to_numpy()},
                               geometry=hexa.geometry.centroid, crs=hexa.crs).to_crs(zones.crs)
    ouest, sud, est, nord = zones.total_bounds
    centres = centres.cx[ouest:est, sud:nord]
    joint = gpd.sjoin(centres, zones, how="inner", predicate="within")
    return joint.groupby("zs_id")["population"].sum(), fichiers[-1].name


def run_comparison(settings: Settings, parameters: dict | None = None, log=None) -> dict:
    log = log or get_logger("emip.population")
    sortie = settings.processed / "population"
    zones_csv = sortie / "population_zones.csv"
    if not zones_csv.exists():
        raise ComparisonError("population_zones.csv absent : lancer d'abord le calcul de population")
    travail = pd.read_csv(zones_csv)
    controle, fichier = kontur_by_zone(settings)
    seuils = (parameters or {}).get("population_quality_checks") or {}
    bas, haut = float(seuils.get("source_ratio_low", 0.5)), float(seuils.get("source_ratio_high", 2.0))
    table = compare_tables(travail, controle, bas, haut)
    table.to_csv(sortie / "population_sources_comparison.csv", index=False, encoding="utf-8")
    par_province = table.groupby("province_name").agg(
        working=("population_working", "sum"), control=("population_control", "sum")).round(0)
    par_province["ratio"] = (par_province["working"] / par_province["control"]).round(2)
    resume = {
        "generated_at": now_iso(),
        "working_source": str(travail["population_source"].iloc[0]) if "population_source" in travail.columns else None,
        "working_reference_period": str(travail["reference_period"].iloc[0]) if "reference_period" in travail.columns else None,
        "control_source": f"Kontur ({fichier})",
        "control_source_note": "Kontur intègre les données de population de Meta : source non indépendante.",
        "ratio_thresholds": {"low": bas, "high": haut},
        "totals": {"working": round(float(table["population_working"].sum()), 0),
                   "control": round(float(table["population_control"].sum()), 0)},
        "by_province": {k: {c: float(v) for c, v in ligne.items()} for k, ligne in par_province.iterrows()},
        "assessment": {str(k): int(v) for k, v in table["assessment"].value_counts().items()},
        "ratio_quantiles": {q: round(float(table["ratio"].quantile(p)), 2)
                            for q, p in (("p10", 0.1), ("median", 0.5), ("p90", 0.9))},
        "largest_gaps": json.loads(pd.concat([table.dropna(subset=["ratio"]).head(10),
                                              table.dropna(subset=["ratio"]).tail(10)])
                                   .drop_duplicates(subset="zs_id")
                                   .round({"population_working": 0, "population_control": 0, "ratio": 2})
                                   .to_json(orient="records", force_ascii=False)),
    }
    (sortie / "population_sources_comparison.json").write_text(
        json.dumps(resume, ensure_ascii=False, indent=1), encoding="utf-8")
    return resume


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : comparaison des sources de population").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.population", settings.logs, prefix="population_comparison")
    try:
        r = run_comparison(settings, load_model_parameters(), log)
    except ComparisonError as e:
        log.error(f"Comparaison impossible : {e}")
        return 1
    log.info(f"Source de travail : {r['working_source']} ({r['working_reference_period']}) ; contrôle : {r['control_source']}")
    log.info(f"   attention : {r['control_source_note']}")
    log.info(f"Totaux : {r['totals']['working']:,.0f} contre {r['totals']['control']:,.0f}".replace(",", " "))
    for province, d in r["by_province"].items():
        log.info(f"   {province:<12} {d['working']:>12,.0f} | {d['control']:>12,.0f} | rapport {d['ratio']}".replace(",", " "))
    log.info(f"Zones : {r['assessment']} ; rapport médian {r['ratio_quantiles']['median']}")
    log.info(f"Tableau complet : {settings.processed / 'population' / 'population_sources_comparison.csv'}")
    for z in r["largest_gaps"]:
        if z["assessment"] != "concordant":
            log.info(f"   {z['zs_name']} ({z['province_name']}) : {z['population_working']:,.0f} contre "
                     f"{z['population_control']:,.0f}, rapport {z['ratio']}".replace(",", " "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
