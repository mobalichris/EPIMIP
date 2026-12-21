"""Lecture des résultats de la plateforme pour le tableau de bord local.

Aucune valeur n'est fabriquée : un fichier absent donne None, et l'interface
l'annonce comme « non disponible ». Ce module ne dépend que de pandas et de numpy.
"""
from __future__ import annotations

import json
import sqlite3
import struct
from pathlib import Path

import numpy as np
import pandas as pd

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
FICHIERS = {
    "pop_provinces": "processed/population/population_provinces.csv",
    "pop_zones": "processed/population/population_zones.csv",
    "pop_areas": "processed/population/population_areas.csv",
    "pop_report": "processed/population/population_report.json",
    "pop_sex_zones": "processed/population/population_sex_zones.csv",
    "pop_sex_areas": "processed/population/population_sex_areas.csv",
    "pop_sex_report": "processed/population/population_sex_report.json",
    "geo_report": "processed/geographic/import_report.json",
    "epi_zone_week": "processed/epidemiology/cases_by_zone_week.csv",
    "epi_area_week": "processed/epidemiology/cases_by_area_week.csv",
    "care_zone_week": "processed/epidemiology/care_by_zone_week.csv",
    "epi_report": "processed/epidemiology/epidemiology_report.json",
    "unmatched_units": "processed/epidemiology/unmatched_units.csv",
    "risk_report": "processed/epidemiology/risk_report.json",
    "risk_zones": "processed/epidemiology/risk_by_zone.csv",
    "risk_origins": "processed/epidemiology/risk_importation_origins.csv",
    "risk_series": "processed/epidemiology/risk_series_by_zone_week.csv",
    "risk_areas": "processed/epidemiology/risk_by_area.csv",
    "user_inventory": "raw/user_data_inventory.json",
    "mobility_report": "processed/mobility/observed_flows_report.json",
    "flow_report": "processed/mobility/flow_assignment_report.json",
    "flow_zones": "processed/mobility/flow_assignment_by_zone.csv",
    "flow_pairs": "processed/mobility/flow_assignment_by_pair.csv",
    "hub_report": "processed/mobility/centrality_report.json",
    "hub_zones": "processed/mobility/zone_centrality.csv",
    "hub_links": "processed/mobility/link_centrality.csv",
    "network_report": "processed/networks/network_report.json",
    "cp_report": "processed/surveillance/control_points_report.json",
    "cp_registry": "processed/surveillance/control_points_registry.csv",
    "cp_activity": "processed/surveillance/screening_by_point_week.csv",
    "cp_detail": "processed/surveillance/screening_detail_by_province_week.csv",
    "cp_alerts": "processed/surveillance/poe_alerts_by_point_week.csv",
    "cp_distributions": "processed/surveillance/poe_alerts_distributions.json",
    "siting_report": "processed/surveillance/proposed_sites_report.json",
    "siting_sites": "processed/surveillance/proposed_sites.csv",
    "siting_epi_report": "processed/surveillance/proposed_sites_epi_report.json",
    "siting_epi_sites": "processed/surveillance/proposed_sites_epi.csv",
    "network_zones": "processed/networks/village_attachment_by_zone.csv",
    "zone_distances": "processed/networks/zone_distances.csv",
    "zone_distances_report": "processed/networks/zone_distances_report.json",
    "zone_axes_report": "processed/networks/zone_axes_report.json",
    "zone_axes_anchors": "processed/networks/zone_axes_anchors.csv",
    "osm_crossings_report": "processed/networks/osm_crossings_report.json",
}
SENS = {"declaree": "déclaré, à confirmer", "confirmee": "confirmé", "contredite": "contredit, à corriger"}
EPI_COLONNES = ["alerts", "confirme", "probable", "suspect", "non_cas", "autre", "non_classe", "cases"]


def date_fr(valeur) -> str:
    """« 2026-12-16 » -> « 16 décembre 2026 » ; chaîne vide si la date est absente ou illisible."""
    try:
        d = pd.Timestamp(valeur)
    except (ValueError, TypeError):
        return ""
    return "" if pd.isna(d) else f"{d.day} {MOIS[d.month - 1]} {d.year}"


def nombre(valeur, decimales: int = 0) -> str:
    """Nombre à la française : 26 359 767 ; « — » si la valeur manque."""
    if valeur is None or (isinstance(valeur, float) and np.isnan(valeur)):
        return "—"
    texte = f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")
    return texte


def signature(root: Path) -> tuple:
    """Dates de modification des fichiers lus : sert de clé de cache à l'interface."""
    data = Path(root) / "data"
    fichiers = [data / f for f in FICHIERS.values()] + sorted((data / "raw" / "mobility").glob("*.csv"))
    return tuple((str(f), f.stat().st_mtime) for f in fichiers if f.exists())


def load_tables(root: Path) -> dict:
    """Tous les tableaux et rapports produits par les modules ; None pour ce qui n'existe pas encore."""
    data, tables = Path(root) / "data", {}
    for cle, relatif in FICHIERS.items():
        f = data / relatif
        if not f.exists():
            tables[cle] = None
        elif f.suffix == ".json":
            tables[cle] = json.loads(f.read_text(encoding="utf-8"))
        else:
            tables[cle] = pd.read_csv(f)
    return tables


def filter_rows(df, provinces=None, zone=None, weeks=None):
    """Applique les filtres communs (provinces, zone de santé, semaines) aux colonnes présentes."""
    if df is None:
        return None
    d = df
    if provinces and "province_name" in d.columns:
        d = d[d["province_name"].isin(provinces)]
    if zone and "zs_name" in d.columns:
        d = d[d["zs_name"] == zone]
    if weeks and "week_start" in d.columns:
        d = d[d["week_start"].between(weeks[0], weeks[1])]
    return d


def epi_totals(df) -> dict:
    return {c: int(df[c].sum()) for c in EPI_COLONNES if df is not None and c in df.columns}


def epi_weekly(df) -> pd.DataFrame:
    """Alertes et cas par semaine (lundi), toutes unités filtrées confondues ; les lignes sans date sont laissées de côté."""
    d = df.dropna(subset=["week_start"])
    colonnes = [c for c in EPI_COLONNES if c in d.columns]
    return d.groupby("week_start", as_index=False)[colonnes].sum().sort_values("week_start")


def epi_by(df, keys: list) -> pd.DataFrame:
    colonnes = [c for c in EPI_COLONNES if c in df.columns]
    return df.groupby(keys, dropna=False, as_index=False)[colonnes].sum()


def complete_weeks(weekly: pd.DataFrame, file_date) -> pd.DataFrame:
    """Semaines entièrement couvertes par le fichier (la semaine en cours à la date du fichier est écartée)."""
    fin = pd.to_datetime(weekly["week_start"]) + pd.Timedelta(days=6)
    return weekly[fin <= pd.Timestamp(file_date)] if file_date else weekly


def recent_change(df, file_date, keys: list, n: int = 4) -> pd.DataFrame:
    """Compare les n dernières semaines complètes aux n précédentes, par unité."""
    d = df.dropna(subset=["week_start"]).copy()
    d["week_start"] = pd.to_datetime(d["week_start"])
    semaines = sorted(complete_weeks(d[["week_start"]].drop_duplicates(), file_date)["week_start"])
    if len(semaines) < 2 * n:
        return pd.DataFrame()
    recentes, precedentes = semaines[-n:], semaines[-2 * n:-n]
    lignes = []
    for cle, g in d.groupby(keys, dropna=False):
        cle = cle if isinstance(cle, tuple) else (cle,)
        ligne = dict(zip(keys, cle))
        for c in ("alerts", "cases"):
            a = int(g.loc[g["week_start"].isin(precedentes), c].sum())
            b = int(g.loc[g["week_start"].isin(recentes), c].sum())
            ligne.update({f"{c}_precedent": a, f"{c}_recent": b, f"{c}_variation_pct": round(100 * (b - a) / a, 1) if a else None})
        lignes.append(ligne)
    out = pd.DataFrame(lignes)
    out.attrs["periodes"] = (str(precedentes[0].date()), str((precedentes[-1] + pd.Timedelta(days=6)).date()),
                             str(recentes[0].date()), str((recentes[-1] + pd.Timedelta(days=6)).date()))
    return out


def geo_counts(geo_report) -> dict:
    """Nombre de provinces, zones, aires, villages et structures d'après le rapport d'import géographique."""
    couches = (geo_report or {}).get("layers") or {}
    return {nom: couches[nom]["rows"] for nom in ("provinces", "health_zones", "health_areas", "villages", "health_facilities") if nom in couches}


# ---------------------------------------------------------------- mobilité observée

def flow_matrices(root: Path) -> dict:
    """Matrices déposées dans data/raw/mobility : {nom du fichier: tableau carré indexé par zone}."""
    matrices = {}
    for f in sorted((Path(root) / "data" / "raw" / "mobility").glob("*.csv")):
        try:
            m = pd.read_csv(f)
        except (ValueError, OSError):
            continue
        if m.shape[1] < 3:
            continue
        m = m.set_index(m.columns[0])
        m.index = m.index.astype(str).str.strip()
        m.columns = [str(c).strip() for c in m.columns]
        if len(set(m.index) & set(m.columns)) >= 0.9 * len(m.index):
            matrices[f.name] = m.apply(pd.to_numeric, errors="coerce")
    return matrices


def matrix_stats(m: pd.DataFrame, zones: list | None = None) -> dict:
    """Effectifs d'une matrice ; avec `zones`, restreints aux liaisons entre ces zones."""
    if zones is not None:
        garde = [z for z in m.index if z in set(zones) and z in m.columns]
        m = m.loc[garde, garde]
    a = m.to_numpy(dtype=float)
    positifs = a[a > 0]
    return {"zones": int(len(m)), "published_links": int(len(positifs)), "published_total": float(positifs.sum()),
            "empty_cells": int(np.isnan(a).sum()), "zero_cells": int((a == 0).sum()),
            "min_published": float(positifs.min()) if len(positifs) else None}


def partners(m: pd.DataFrame, zone: str, n: int = 15) -> pd.DataFrame:
    """Valeurs les plus élevées de la ligne et de la colonne d'une zone (le sens des flux n'est pas présumé)."""
    if zone not in m.index or zone not in m.columns:
        return pd.DataFrame()
    t = pd.DataFrame({"sur_sa_ligne": m.loc[zone], "sur_sa_colonne": m[zone]})
    t = t[(t.fillna(0) > 0).any(axis=1)]
    t["maximum"] = t.max(axis=1)
    return t.sort_values("maximum", ascending=False).drop(columns="maximum").head(n).rename_axis("zone_partenaire").reset_index()


def match_zone_names(m: pd.DataFrame, zones: pd.DataFrame) -> dict:
    """Zones du périmètre présentes dans une matrice : {libellé de la matrice: (zone, province)}."""
    from src.utils.text import normalize

    index = {}
    for z, p in zip(zones["zs_name"], zones["province_name"]):
        index.setdefault(normalize(z), []).append((z, p))
    trouve = {}
    for libelle in m.index:
        base, _, reste = libelle.partition(" (")
        candidats = index.get(normalize(base), [])
        if reste:
            candidats = [c for c in candidats if normalize(c[1]) == normalize(reste.rstrip(")"))]
        if len(candidats) == 1:
            trouve[libelle] = candidats[0]
    return trouve


# ---------------------------------------------------------------- points de contrôle

def surveillance_points(root: Path):
    """Points d'entrée et de contrôle déposés (toutes couches de points) ; None si aucun fichier lisible.

    Chaque point reçoit, en plus de ce que déclare le fichier, la zone de santé dont les limites le contiennent.
    """
    from src.utils import gpkg_light

    dossier = Path(root) / "data" / "raw" / "geographic" / "surveillance"
    morceaux = []
    for f in sorted(dossier.glob("*.gpkg")) if dossier.exists() else []:
        try:
            lignes = gpkg_light.read_layer(f)
        except (gpkg_light.GpkgError, OSError, sqlite3.Error, struct.error, ValueError):
            continue
        for attributs, geometrie in lignes:
            if geometrie is None or geometrie[0] != "point" or geometrie[1] is None:
                continue
            x, y = geometrie[1]
            if np.isfinite(x) and np.isfinite(y):
                morceaux.append({**attributs, "lon": float(x), "lat": float(y), "fichier": f.name})
    if not morceaux:
        return None
    return locate_in_zones(pd.DataFrame(morceaux), Path(root) / "data" / "processed" / "geographic" / "health_zones.gpkg")


def locate_in_zones(points: pd.DataFrame, zones_file: Path) -> pd.DataFrame:
    """Ajoute la zone de santé et la province dont les limites contiennent chaque point (colonnes zs_position, province_position).

    La zone déclarée dans le fichier n'est pas modifiée. Un point hors de toutes les zones garde des valeurs manquantes.
    Si les limites manquent ou sont illisibles, les colonnes ne sont pas créées : l'interface l'annonce.
    """
    from src.utils import gpkg_light

    if not Path(zones_file).exists() or len(points) == 0:
        return points
    try:
        zones = [(a.get("zs_name"), a.get("province_name"), g[1], gpkg_light.bounds(g[1]))
                 for a, g in gpkg_light.read_layer(zones_file) if g is not None and g[0] == "polygons"]
    except (gpkg_light.GpkgError, OSError, sqlite3.Error, struct.error, ValueError):
        return points
    noms, provinces = [], []
    for x, y in zip(points["lon"], points["lat"]):
        trouve = next(((n, p) for n, p, polygones, e in zones
                       if e is not None and e[0] <= x <= e[2] and e[1] <= y <= e[3] and gpkg_light.contains(polygones, x, y)), (None, None))
        noms.append(trouve[0])
        provinces.append(trouve[1])
    resultat = points.copy()
    resultat["zs_position"], resultat["province_position"] = noms, provinces
    return resultat


def harmonise(serie: pd.Series) -> pd.Series:
    """Regroupe les libellés qui ne diffèrent que par la casse ou les espaces (« Non activé », « Non Activé  »).

    Chaque groupe prend l'écriture la plus fréquente du fichier ; rien d'autre n'est corrigé.
    """
    s = serie.astype("string").str.replace("\u00a0", " ").str.strip().str.replace(r"\s+", " ", regex=True)
    cle = s.str.lower()
    usuel = s.groupby(cle).agg(lambda g: g.value_counts().index[0])
    return cle.map(usuel).astype("string").where(s.notna())


def _etat_hubs(rapport, mobilite) -> str:
    """État du calcul des centralités : ce qui est fait (niveau zone de santé) et ce qui ne l'est pas."""
    if not rapport:
        return "À lancer : python -m src.network.hub_detection" if mobilite else "Non calculé (dépend du réseau et des flux)"
    reference = next((f for f in (rapport.get("files") or {}).values() if f.get("reference")), None) or next(iter((rapport.get("files") or {}).values()), None)
    if not reference:
        return "Non calculé : aucune matrice de mobilité importée"
    indice = "indice composite calculé" if (rapport.get("composite") or {}).get("status") == "calcule" else "indice composite en attente de ses poids"
    return (f"Zones carrefours calculées par zone de santé : {nombre(reference['nodes'])} zones, {nombre(reference['links'])} liens publiés ; "
            f"{indice} ; classification des hubs et niveau village non calculés")


def _etat_risque(rapport, epi, mobilite) -> str:
    """Indices de risque : ce qui est calculé (niveau zone de santé), avec quels poids, et ce qui ne l'est pas."""
    if not rapport:
        return "À lancer : python -m src.epidemiology.risk_index" if epi and mobilite else "Non calculé (dépend des étapes 3 et 5)"
    t = rapport.get("totals") or {}
    poids = {"non_fixes": "indice combiné en attente de ses poids", "par_defaut_a_confirmer": "indice combiné avec des poids par défaut, à confirmer",
             "valide": "indice combiné avec des poids validés"}.get(rapport.get("weights_status"), f"indice combiné : poids « {rapport.get('weights_status')} »")
    return (f"Calculés par zone de santé sur les {rapport.get('window_weeks')} dernières semaines complètes : local, importation, diffusion ; {nombre(t.get('zones_ranked'))} zones classées sur "
            f"{nombre(t.get('zones'))} ; {poids} ; Rt non estimé")


def _etat_emplacements(rapport, affectation, has_points: bool) -> str:
    """Emplacements proposés d'après les flux : ce qui est calculé, et ce qui reste à faire pour la planification."""
    if not rapport:
        if affectation and affectation.get("pairs"):
            return "À lancer : python -m src.surveillance.service_location (emplacements proposés d'après les flux)"
        return "Points de contrôle reçus ; scénarios non calculés" if has_points else "Non calculé"
    palier = next((m for m in rapport.get("milestones") or [] if m["points"] == 20), None) or ((rapport.get("milestones") or [None])[-1])
    capte = f" ; {palier['points']} points captent au moins {nombre(100 * palier['share_of_routed_min'], 1)} % du flux porté sur le réseau" if palier else ""
    return f"Emplacements proposés d'après les flux : {nombre(rapport['points'])} points classés{capte} ; couverture des services de santé non calculée"


def _etat_points(rapport) -> str:
    """État de l'import des points de contrôle, d'après son rapport."""
    if not rapport:
        return "Non importé : python -m src.surveillance.control_points"
    morceaux = []
    if rapport.get("registry"):
        morceaux.append(f"{nombre(rapport['registry'].get('points_in_study_area'))} points au registre")
    if (rapport.get("activity") or {}).get("totals"):
        morceaux.append(f"{nombre(rapport['activity']['totals'].get('passed'))} voyageurs passés")
    if (rapport.get("alerts") or {}).get("alerts_in_study_area") is not None:
        morceaux.append(f"{nombre(rapport['alerts']['alerts_in_study_area'])} alertes aux points")
    manque = rapport.get("not_found") or []
    return "Fait : " + ", ".join(morceaux) + (f" ; fichier(s) non trouvé(s) : {len(manque)}" if manque else "")


def module_status(tables: dict, n_matrices: int, has_points: bool) -> pd.DataFrame:
    """État réel de chaque module, d'après les fichiers présents."""
    def date(rapport, cle="generated_at"):
        return str((rapport or {}).get(cle, ""))[:16].replace("T", " ")
    epi, mob, res, aff = tables.get("epi_report"), tables.get("mobility_report"), tables.get("network_report"), tables.get("flow_report")
    signalees = len(((tables.get("pop_report") or {}).get("plausibility") or {}).get("zones_flagged") or [])
    lignes = [
        ("1", "Fondations géographiques", "Fait" if tables.get("geo_report") else "À lancer", date(tables.get("geo_report"))),
        ("1", "Population (cellules → aires → zones → provinces)",
         (f"Fait, {signalees} zone(s) à vérifier" if signalees else "Fait") if tables.get("pop_report") else "À lancer", date(tables.get("pop_report"))),
        ("1", "Base PostgreSQL/PostGIS", "En attente de l'installation de PostgreSQL", ""),
        ("2", "Réseau de transport et rattachement des villages",
         ("Graphe routier construit, villages situés ; " + ("distance maximale de rattachement à fixer" if (res["villages"].get("max_snap_distance_m") is None)
                                                              else f"rattachement à {res['villages']['max_snap_distance_m']} m au plus") + " ; voies d'eau non intégrées") if res else "Non construit", date(res)),
        ("3", "Mobilité observée (Flowminder)",
         (f"Fait : {sum(1 for f in mob['files'].values() if f.get('orientation'))} matrice(s) ; sens de lecture {SENS.get(mob['orientation']['status'], mob['orientation']['status'])}" if mob
          else (f"{n_matrices} matrice(s) reçue(s) ; import à lancer" if n_matrices else "Aucune matrice")), date(mob)),
        ("3", "Affectation des flux observés au réseau (flux par tronçon)",
         (f"Fait : {nombre(100 * aff['volumes']['routed_share'], 1)} % du volume publié porté sur {nombre(aff['edges']['km_with_flow'])} km de tronçons" if aff
          else ("À lancer : python -m src.mobility.flow_assignment" if mob and res else "Non calculé (dépend du réseau et de la mobilité observée)")), date(aff)),
        ("3", "Modèle gravitaire village-village", "Non calculé (les flux par tronçon viennent pour l'instant de la matrice observée)" if aff else "Non calculé (dépend du réseau)", ""),
        ("4", "Hubs et zones carrefours", _etat_hubs(tables.get("hub_report"), mob), date(tables.get("hub_report"))),
        ("5", "Import épidémiologique (alertes, cas, prise en charge)", "Fait" if epi else "À lancer", date(epi)),
        ("6", "Indices de risque", _etat_risque(tables.get("risk_report"), epi, mob), date(tables.get("risk_report"))),
        ("7", "Points d'entrée et de contrôle (registre, activité, alertes)", _etat_points(tables.get("cp_report")), date(tables.get("cp_report"))),
        ("7", "Planification de la surveillance", _etat_emplacements(tables.get("siting_report"), aff, has_points), date(tables.get("siting_report"))),
        ("8", "Suivi et tableau de bord", "Interface en service ; indicateurs de suivi partiels", ""),
    ]
    return pd.DataFrame(lignes, columns=["Étape", "Module", "État", "Dernière exécution"])
