"""Tableau de bord local de la plateforme EMIP : préparation des données et ouverture de la page.

L'interface est une page web locale (app/index.html) qui s'ouvre d'un double-clic, sans serveur,
sans connexion et sans bibliothèque à installer. Ce module rassemble les résultats des modules dans
un seul fichier, app/data/emip_data.js, que la page lit. Aucune valeur n'est fabriquée : ce qui
n'a pas été calculé est transmis comme absent, et la page l'affiche « non calculé ».

Utilisation, depuis la racine du projet :

    python -m src.monitoring.dashboard_export            # met à jour les données et ouvre la page
    python -m src.monitoring.dashboard_export --no-open  # met à jour sans ouvrir

Les données sont des agrégats (comptes par zone, par aire, par semaine) : aucune ligne individuelle,
aucun nom, téléphone ni adresse n'est écrit dans la page.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import webbrowser
from pathlib import Path

import numpy as np
import pandas as pd

from src.monitoring import dashboard_data as D
from src.utils.config import ProvinceRegistry, Settings, load_provinces, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso
from src.utils.text import normalize

BAS_DE_PAGE_CHAMPS = ("name", "system", "motto", "developers", "team", "unit", "institutions", "licence", "licence_url", "version")
ADRESSE = re.compile(r"[^@\s<>\"']+@[^@\s<>\"']+\.[A-Za-z]{2,}")
LIEN = re.compile(r"https://[^\s<>\"']+")


def bas_de_page(interface: dict | None) -> dict | None:
    """Bloc institutionnel affiché sous chaque onglet (demande du 21/12/2026). Tout vient de `interface.footer` dans
    config/settings.yaml : aucun texte, nom ou adresse n'est supposé ici, et sans ce bloc la page n'a pas de bas de page."""
    bloc = (interface or {}).get("footer")
    if not isinstance(bloc, dict):
        return None
    bas = {c: str(bloc[c]).strip() for c in BAS_DE_PAGE_CHAMPS if bloc.get(c) is not None and str(bloc[c]).strip()}
    if not bas.get("name"):
        return None
    if "licence_url" in bas and not LIEN.fullmatch(bas["licence_url"]):          # un lien qui n'en est pas un n'est pas écrit dans la page
        del bas["licence_url"]
    contacts = bloc.get("contacts") or []
    bas["contacts"] = [c.strip() for c in ([contacts] if isinstance(contacts, str) else contacts) if isinstance(c, str) and ADRESSE.fullmatch(c.strip())]
    return bas


EN_TETE = {
    "surtitle": "Task Force Présidentielle Ebola 17",
    "title": "Système de Gestion de l'Incident MVE 17 : Epidemic Mobility Intelligence Platform",
    "subtitle": "Mobilité humaine, connectivité spatiale et surveillance épidémiologique dans huit provinces",
    "logo": "app/assets/embleme.png",
}


def _propre(valeur):
    """Valeur écrite en JSON : les manquants deviennent null, jamais zéro."""
    if valeur is None:
        return None
    if isinstance(valeur, (float, np.floating)):
        return None if np.isnan(valeur) else float(round(valeur, 3))
    if isinstance(valeur, (np.integer,)):
        return int(valeur)
    if valeur is pd.NA or valeur is pd.NaT:
        return None
    return valeur


def _lignes(df: pd.DataFrame, colonnes: list) -> list:
    return [[_propre(v) for v in ligne] for ligne in df[colonnes].itertuples(index=False, name=None)]


TOLERANCE_AFFICHAGE = 0.004      # degrés, environ 400 m : simplification des limites pour l'affichage seulement


def zones_geojson(root: Path):
    """Limites simplifiées des zones de santé (affichage seulement) ; None si l'import géographique n'a pas tourné."""
    from src.utils import gpkg_light

    source = Path(root) / "data" / "processed" / "geographic" / "health_zones.gpkg"
    cache = Path(root) / "data" / "outputs" / "app_cache" / "zones_simplifiees.geojson"
    if not source.exists():
        return None
    if cache.exists() and cache.stat().st_mtime >= source.stat().st_mtime:
        return json.loads(cache.read_text(encoding="utf-8"))
    entites = []
    for attributs, geometrie in gpkg_light.read_layer(source):
        if geometrie is None or geometrie[0] != "polygons":
            continue
        polygones = gpkg_light.simplify_polygons(geometrie[1], TOLERANCE_AFFICHAGE)
        if polygones:
            entites.append({"type": "Feature", "properties": {c: attributs.get(c) for c in ("zs_id", "zs_name", "province_name")},
                            "geometry": {"type": "MultiPolygon", "coordinates": polygones}})
    geo = {"type": "FeatureCollection", "features": entites}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(geo, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return geo


def zone_anchors(root: Path) -> dict:
    """Point d'ancrage de chaque zone pour tracer les flux sur la carte : moyenne des positions de ses villages, pondérée par leur population.

    Ce n'est pas un centroïde de polygone, et il ne sert qu'à l'affichage. Sans population, la moyenne est simple ; sans villages situés, pas de point.
    """
    fichier = Path(root) / "data" / "processed" / "networks" / "village_attachment.csv"
    if not fichier.exists():
        return {}
    v = pd.read_csv(fichier, usecols=["village_id", "zs_id", "lon", "lat"]).dropna(subset=["lon", "lat", "zs_id"])
    pop = Path(root) / "data" / "processed" / "population" / "population_villages.csv"
    v["poids"] = 0.0
    if pop.exists():
        v = v.drop(columns="poids").merge(pd.read_csv(pop, usecols=["village_id", "population"]).rename(columns={"population": "poids"}), on="village_id", how="left")
        v["poids"] = v["poids"].fillna(0.0)
    ancres = {}
    for zs, g in v.groupby("zs_id"):
        w = g["poids"].to_numpy() if g["poids"].sum() > 0 else np.ones(len(g))
        ancres[str(zs)] = [round(float(np.average(g["lon"], weights=w)), 4), round(float(np.average(g["lat"], weights=w)), 4)]
    return ancres


def _avec_ancres(geo, ancres: dict):
    if not geo:
        return geo
    return {"type": "FeatureCollection", "features": [{**f, "properties": {**f["properties"], "anchor": ancres.get(str(f["properties"].get("zs_id")))}} for f in geo["features"]]}


def _booleen(v):
    """Oui/non lu dans un tableau : None si la valeur manque (jamais « non » par défaut)."""
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA:
        return None
    return v.strip().lower() == "true" if isinstance(v, str) else bool(v)


def _texte(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA else str(v)


ACTIVITE = ["passed", "screened", "refused_screening", "washed", "refused_washing", "sensitized", "alerts_alive", "bodies", "passed_m", "passed_f", "screened_m", "screened_f",
            "completeness_n", "completeness", "timeliness", "n_screened", "d_screened", "n_washed", "d_washed", "n_sensitized", "d_sensitized", "n_refused_screening", "d_refused_screening",
            "n_refused_washing", "d_refused_washing"]
DETAIL_ACTIVITE = ["reports", "points", "passed_in", "passed_out", "passed_under5", "passed_over5", "screened_in", "screened_out", "screened_under5", "screened_over5"]
ALERTES = ["alerts", "alive", "deceased", "validated", "referred", "sampled", "positive", "negative", "pending", "international"]


def checkpoints_block(t: dict, actives: list) -> dict | None:
    """Points d'entrée et de contrôle pour la page : registre, activité par point et par semaine, alertes (comptes seulement)."""
    rapport = t.get("cp_report")
    if not rapport:
        return None
    act, ale, reg, detail = t.get("cp_activity"), t.get("cp_alerts"), t.get("cp_registry"), t.get("cp_detail")
    semaines = sorted({str(w) for df in (act, ale, detail) if df is not None for w in df["week_start"].dropna()})
    rang = {w: i for i, w in enumerate(semaines)}
    bloc = {"generated_at": rapport.get("generated_at"), "files": {k: {"file": v.get("file"), "modified": v.get("modified")} for k, v in (rapport.get("files") or {}).items()},
            "not_found": rapport.get("not_found") or [], "aliases": rapport.get("aliases"), "small_count": rapport.get("small_count"), "weeks": semaines,
            "registry": None, "activity": None, "alerts": None}

    def zone(r):
        return _texte(r.zs_name) or _texte(r.zs_label)

    if reg is not None and rapport.get("registry"):
        r0 = rapport["registry"]
        dans = reg[reg["in_study_area"].map(_booleen) == True]                                                  # noqa: E712
        points = [{"p": _texte(r.province_name), "z": _texte(r.zs_id), "zn": zone(r), "zm": _texte(r.zone_match), "as": _texte(r.as_label), "n": _texte(r.name), "k": _texte(getattr(r, "point_key", None)), "cat": _texte(r.category),
                   "cg": _texte(r.category_group), "nat": _texte(r.nature), "st": _booleen(r.status), "sts": _texte(r.status_source), "st2": _booleen(r.status_synthesis), "syn": _booleen(r.in_synthesis),
                   "feu": _booleen(r.in_sheet), "cab": _booleen(r.cabin), "bri": _booleen(r.briefing), "kit": _booleen(r.kit), "sl": _booleen(r.starlink), "tab": _booleen(r.tablet), "sol": _booleen(r.solar),
                   "act": _texte(r.activation_date), "actn": _texte(r.activation_note), "ptf": _texte(r.partner), "km": _texte(r.distance_label),
                   "lon": None if pd.isna(r.lon) else round(float(r.lon), 5), "lat": None if pd.isna(r.lat) else round(float(r.lat), 5),
                   "cs": _texte(r.coord_status), "pc": _texte(r.position_check), "zp": _texte(r.zs_position)} for r in dans.itertuples(index=False)]
        bloc["registry"] = {"points": points, "outside": r0.get("points_outside_study_area"), "synthesis": r0.get("synthesis"), "rows_read": r0.get("rows_read"), "rows_merged": r0.get("rows_merged"),
                            "coordinates": r0.get("coordinates"), "zone_match": r0.get("zone_match"),
                            "sheets": [[s_.get("sheet"), s_.get("province"), s_.get("rows"), len(s_.get("unlabelled_columns") or []), s_.get("error")] for s_ in r0.get("sheets") or []]}
    if act is not None and rapport.get("activity"):
        a0 = rapport["activity"]
        act = act[act["province_name"].isin(actives)]
        lignes = [[_texte(r.province_name), _texte(r.zs_id), zone(r), _texte(r.point_label), rang.get(str(r.week_start)), _propre(r.days), 0 if r.source == "base commune" else 1]
                  + [_propre(getattr(r, c)) for c in ACTIVITE] for r in act.itertuples(index=False)]
        details = [] if detail is None else [[_texte(r.province_name), rang.get(str(r.week_start))] + [_propre(getattr(r, c)) for c in DETAIL_ACTIVITE]
                                              for r in detail[detail["province_name"].isin(actives)].itertuples(index=False)]
        cles = {} if "point_key" not in act.columns else {_texte(l): _texte(k) for l, k in zip(act["point_label"], act["point_key"]) if _texte(l)}     # écriture du point -> clé de rapprochement avec le registre
        bloc["activity"] = {"columns": ACTIVITE, "rows": lignes, "keys": cles, "detail_columns": DETAIL_ACTIVITE, "detail": details,
                            "quality": {k: a0.get(k) for k in ("rows_read", "rows_in_totals", "identical_rows_dropped", "same_day_same_point_different_values", "provincial_rows_set_aside", "unified_from",
                                                               "rows_without_point", "misplaced_rows", "rows_using_declared_total", "zone_match", "unmatched_zones", "overlap", "points",
                                                               "points_found_in_registry", "period", "detail", "by_province", "week_differs_from_date")},
                            "sheets": [[s_.get("sheet"), s_.get("layout"), s_.get("rows"), s_.get("text_in_numeric_cells"), s_.get("total_differs_from_detail"), s_.get("total_without_detail_not_used"),
                                        s_.get("error")] for s_ in a0.get("sheets") or []]}
    if ale is not None and rapport.get("alerts"):
        l0 = rapport["alerts"]
        ale = ale[ale["province_name"].isin(actives)]
        lignes = [[_texte(r.province_name), _texte(r.zs_id), zone(r), _texte(r.point_label), _texte(r.nature), rang.get(str(r.week_start))] + [_propre(getattr(r, c)) for c in ALERTES]
                  for r in ale.itertuples(index=False)]
        repartitions = t.get("cp_distributions") or {}
        bloc["alerts"] = {"columns": ALERTES, "rows": lignes, "distributions": {"all": repartitions.get("all"), "by_province": {k: v for k, v in (repartitions.get("by_province") or {}).items() if k in actives}},
                          "quality": {k: l0.get(k) for k in ("rows_read", "identical_rows_dropped", "alerts", "alerts_in_study_area", "alerts_outside_study_area", "dated_by_declared_week", "without_date",
                                                             "week_differs_from_date", "temperature_unreadable", "zone_match", "unmatched_zones", "points", "weeks", "missing_columns")}}
    return bloc


HUB_MESURES = ["pagerank", "betweenness", "weighted_degree", "strength_in", "strength_out", "degree_in", "degree_out", "degree_centrality", "closeness", "closeness_out",
               "eigenvector", "hub_score", "authority_score", "hci"]


def _chiffres(v, n: int = 6):
    """Valeur à n chiffres significatifs ; les manquants deviennent null, jamais zéro."""
    if v is None or v is pd.NA or (isinstance(v, (float, np.floating)) and np.isnan(v)):
        return None
    return float(f"{float(v):.{n}g}")


def trips_summary(paires, actives: list) -> dict | None:
    """Temps et distance moyens des trajets portés sur le réseau, pondérés par le flux porté (les deux sens) : ensemble, par province et par zone.

    Une paire de zones compte pour chacune de ses deux zones et pour chacune de ses provinces (une seule fois si ses deux zones sont dans la même).
    Une paire sans route reliée n'a ni temps ni distance : elle n'entre dans aucune moyenne. Valeurs : [minutes, kilomètres, flux porté].
    """
    besoin = {"zs_id_a", "zs_id_b", "province_a", "province_b", "routed_a_to_b", "routed_b_to_a", "mean_travel_minutes", "mean_km"}
    if paires is None or not len(paires) or not besoin <= set(paires.columns):
        return None
    p = paires[paires["province_a"].isin(actives) & paires["province_b"].isin(actives)]
    p = p.assign(w=p["routed_a_to_b"].fillna(0) + p["routed_b_to_a"].fillna(0))
    p = p[(p["w"] > 0) & p["mean_travel_minutes"].notna() & p["mean_km"].notna()]

    def moyenne(g):
        porte = float(g["w"].sum())
        if not porte > 0:
            return None
        return [round(float((g["w"] * g["mean_travel_minutes"]).sum()) / porte, 1), round(float((g["w"] * g["mean_km"]).sum()) / porte, 1), round(porte, 1)]

    zones = {z: moyenne(p[(p["zs_id_a"] == z) | (p["zs_id_b"] == z)]) for z in sorted(set(p["zs_id_a"]) | set(p["zs_id_b"]))}
    provinces = {nom: m for nom in actives if (m := moyenne(p[(p["province_a"] == nom) | (p["province_b"] == nom)]))}
    return {"all": moyenne(p), "provinces": provinces, "zones": zones}


def distances_block(table, rapport, actives: list) -> dict | None:
    """Distance et temps par la route entre toutes les zones de santé (résultats de src.network.zone_distances).

    Forme compacte : `ids` (zones dans l'ordre du calcul) puis, pour chaque paire i < j rangée ligne par ligne, la distance moyenne (km),
    le temps moyen (minutes) et la part des couples de villages reliés. Une paire sans chemin garde une distance et un temps manquants.
    """
    besoin = {"zs_id_a", "zs_id_b", "province_a", "province_b", "connected_share", "mean_travel_minutes", "mean_km"}
    if table is None or not len(table) or not besoin <= set(table.columns):
        return None
    p = table[table["province_a"].isin(actives) & table["province_b"].isin(actives)]
    ids = list(dict.fromkeys(list(p["zs_id_a"]) + list(p["zs_id_b"])))
    n = len(ids)
    if n < 2:
        return None
    rang = {z: i for i, z in enumerate(ids)}
    i, j = p["zs_id_a"].map(rang).to_numpy(), p["zs_id_b"].map(rang).to_numpy()
    bas, haut = np.minimum(i, j), np.maximum(i, j)
    place = bas * (2 * n - bas - 1) // 2 + (haut - bas - 1)
    taille = n * (n - 1) // 2
    km, minutes, part = np.full(taille, np.nan), np.full(taille, np.nan), np.full(taille, np.nan)
    km[place], minutes[place], part[place] = p["mean_km"].to_numpy(dtype=float), p["mean_travel_minutes"].to_numpy(dtype=float), p["connected_share"].to_numpy(dtype=float)
    relie = np.isfinite(km) & np.isfinite(minutes)                 # sans chemin, le calcul laisse la distance et le temps manquants
    liste = lambda x, decimales: [None if not ok else (round(float(v), decimales) if decimales else int(round(float(v)))) for v, ok in zip(x, relie)]    # noqa: E731
    rapport = rapport or {}
    return {"generated_at": rapport.get("generated_at"), "ids": ids, "km": liste(km, 1), "minutes": liste(minutes, 0),
            "share": [None if not np.isfinite(v) else round(float(v), 3) for v in part],
            "pairs": {"pairs": int(taille), "connected": int(relie.sum()), "not_connected": int(taille - relie.sum())},
            "method": rapport.get("method"), "limits": rapport.get("limits") or []}


def hubs_block(t: dict, actives: list) -> dict | None:
    """Centralités par zone de santé et par lien, pour chaque matrice de mobilité (résultats de src.network.hub_detection)."""
    rapport, zones, liens = t.get("hub_report"), t.get("hub_zones"), t.get("hub_links")
    if not rapport or zones is None or liens is None:
        return None
    zones = zones[zones["province_name"].isin(actives)]
    suivies = set(zones["zs_id"])
    matrices = {}
    for nom, info in (rapport.get("files") or {}).items():
        z = zones[zones["source_file"] == nom]
        dans = z[z["in_graph"].eq(True)]
        l = liens[(liens["source_file"] == nom) & liens["origin_zs_id"].isin(suivies) & liens["destination_zs_id"].isin(suivies)]
        matrices[nom] = {
            **{k: info.get(k) for k in ("reference", "period", "nodes", "links", "published_total", "zones_in_perimeter", "zones_absent_from_matrix", "zones_without_published_link",
                                         "links_with_zone_outside_perimeter", "volume_with_zone_outside_perimeter", "strongly_connected", "largest_strongly_connected", "weakly_connected",
                                         "eigenvector", "hits", "composite")},
            "zones": [[r["zs_id"]] + [_chiffres(r[m]) for m in HUB_MESURES] for r in dans.to_dict("records")],
            "missing": [[r["zs_id"], r["reason"]] for r in z[~z["in_graph"].eq(True)].to_dict("records")],
            "edges": [[o, d, _chiffres(f), _chiffres(b)] for o, d, f, b in l[["origin_zs_id", "destination_zs_id", "flow", "edge_betweenness"]].itertuples(index=False, name=None)],
        }
    return {"generated_at": rapport.get("generated_at"), "level": rapport.get("level"), "measures": HUB_MESURES, "matrices": matrices,
            "pagerank_damping": rapport.get("pagerank_damping"), "pagerank_damping_status": rapport.get("pagerank_damping_status"),
            "composite": rapport.get("composite"), "definitions": rapport.get("definitions"), "limits": rapport.get("limits"), "link_distance": rapport.get("link_distance")}


SITES = ["rank", "lon", "lat", "province_name", "zs_id", "zs_name", "as_name", "road_class", "edge_km", "flow_through", "captured_gain", "captured_cumulative_min", "captured_cumulative_max",
         "nearest_village", "nearest_village_km", "nearest_existing_point", "nearest_existing_nature", "nearest_existing_activated", "nearest_existing_km", "main_exchanges"]


def siting_block(t: dict, actives: list) -> dict | None:
    """Emplacements proposés pour des points de contrôle (résultats de src.surveillance.service_location)."""
    rapport, sites = t.get("siting_report"), t.get("siting_sites")
    if not rapport or sites is None or not len(sites):
        return None
    sites = sites.reindex(columns=list(sites.columns) + [c for c in SITES if c not in sites.columns])
    lignes = []
    for r in sites.itertuples(index=False):
        ligne = []
        for c in SITES:
            v = getattr(r, c)
            ligne.append(_booleen(v) if c == "nearest_existing_activated" else _texte(v) if isinstance(v, str) or c in ("province_name", "zs_id", "zs_name", "as_name", "road_class", "nearest_village",
                                                                                                                  "nearest_existing_point", "nearest_existing_nature", "main_exchanges")
                         else None if pd.isna(v) else (int(v) if c == "rank" else round(float(v), 5 if c in ("lon", "lat") else 2)))
        lignes.append(ligne)
    return {"generated_at": rapport.get("generated_at"), "columns": SITES, "sites": lignes, "geometry": rapport.get("geometry") or {}, "volumes": rapport.get("volumes"),
            "input": rapport.get("input"), "existing_points_located": rapport.get("existing_points_located"), "method": rapport.get("method"), "limits": rapport.get("limits") or [],
            "provinces": actives}


SITES_EPI = ["rank", "lon", "lat", "province_name", "zs_id", "zs_name", "as_name", "road_class", "edge_km", "risk_through", "risk_gain", "risk_cumulative_min", "risk_cumulative_max",
             "flow_through", "flow_cumulative_min", "movement_rank", "nearest_movement_rank", "nearest_movement_km", "share_from_flagged_population",
             "nearest_village", "nearest_village_km", "nearest_existing_point", "nearest_existing_nature", "nearest_existing_activated", "nearest_existing_km", "main_sources"]
SITES_EPI_TEXTE = ("province_name", "zs_id", "zs_name", "as_name", "road_class", "nearest_village", "nearest_existing_point", "nearest_existing_nature", "main_sources")


def siting_epi_block(t: dict, actives: list) -> dict | None:
    """Emplacements proposés d'après le flux pesé par la situation épidémiologique (résultats de src.surveillance.risk_siting)."""
    rapport, sites = t.get("siting_epi_report"), t.get("siting_epi_sites")
    if not rapport or sites is None or not len(sites):
        return None
    sites = sites.reindex(columns=list(sites.columns) + [c for c in SITES_EPI if c not in sites.columns])
    lignes = []
    for r in sites.itertuples(index=False):
        ligne = []
        for c in SITES_EPI:
            v = getattr(r, c)
            ligne.append(_booleen(v) if c == "nearest_existing_activated" else _texte(v) if isinstance(v, str) or c in SITES_EPI_TEXTE
                         else None if pd.isna(v) else (int(v) if c in ("rank", "movement_rank", "nearest_movement_rank") else round(float(v), 5 if c in ("lon", "lat") else 4)))
        lignes.append(ligne)
    return {"generated_at": rapport.get("generated_at"), "columns": SITES_EPI, "sites": lignes, "geometry": rapport.get("geometry") or {}, "volumes": rapport.get("volumes"),
            "window": rapport.get("window"), "zones": rapport.get("zones"), "milestones": rapport.get("milestones") or [], "input": rapport.get("input"),
            "existing_points_located": rapport.get("existing_points_located"), "method": rapport.get("method"), "weighting": rapport.get("weighting"), "limits": rapport.get("limits") or [],
            "provinces": actives}


RISQUE_ZONES = ["zs_id", "population_flag", "cases_recent", "cases_previous", "cases_earlier", "alerts_recent", "trend", "incidence_per_100k", "importation_pressure", "importation_share_from_flagged_origins",
                "inflow", "inflow_from_affected_zones", "outflow", "destinations", "effective_destinations", "outflow_to_affected_zones", "exportation_pressure", "pagerank",
                "score_local", "score_importation", "score_diffusion", "risk_index", "risk_rank", "rank_best", "rank_worst", "high_share_across_weights",
                "high_local", "high_importation", "high_diffusion", "high_combined", "strengthen_surveillance", "activated_control_points", "missing_reason"]
RISQUE_AIRES = ["zs_id", "as_name", "cases_recent", "cases_previous", "alerts_recent", "population", "incidence_per_100k", "trend"]


def risk_block(t: dict, actives: list) -> dict | None:
    """Indices de risque par zone de santé, origines de la pression d'importation, évolution et aires (résultats de src.epidemiology.risk_index)."""
    rapport, zones = t.get("risk_report"), t.get("risk_zones")
    if not rapport or zones is None or not len(zones):
        return None
    zones = zones[zones["province_name"].isin(actives)]
    zones = zones.reindex(columns=list(zones.columns) + [c for c in RISQUE_ZONES if c not in zones.columns])
    suivies = set(zones["zs_id"])
    textes, drapeaux = {"zs_id", "trend", "missing_reason"}, {"high_local", "high_importation", "high_diffusion", "high_combined", "strengthen_surveillance"}
    lignes = [[_texte(r[c]) if c in textes else (_texte(r[c]) == "a_verifier") if c == "population_flag" else bool(_booleen(r[c])) if c in drapeaux else _chiffres(r[c]) for c in RISQUE_ZONES]
              for r in zones.to_dict("records")]
    origines, o = {}, t.get("risk_origins")
    if o is not None and len(o):
        o = o[o["destination_zs_id"].isin(suivies) & o["origin_zs_id"].isin(suivies)]
        for d, a, f, c, v, s in o[["destination_zs_id", "origin_zs_id", "flow", "origin_cases_recent", "contribution", "origin_population_flag"]].itertuples(index=False, name=None):
            origines.setdefault(d, []).append([a, _chiffres(f), _chiffres(c), _chiffres(v), _texte(s) == "a_verifier"])
    series, s = {}, t.get("risk_series")
    semaines = list(rapport.get("series_weeks") or [])
    if s is not None and len(s) and semaines:
        position = {w: k for k, w in enumerate(semaines)}
        s = s[s["zs_id"].isin(suivies) & s["window_end_week"].astype(str).isin(position)]
        for z, g in s.groupby("zs_id", sort=False):
            cas, pression = [None] * len(semaines), [None] * len(semaines)
            for w, c, i in g[["window_end_week", "cases_window", "importation_pressure"]].itertuples(index=False, name=None):
                cas[position[str(w)]], pression[position[str(w)]] = _chiffres(c), _chiffres(i, 4)
            if any(cas) or any(pression):          # une zone sans cas ni pression sur toute la période n'a pas de courbe à tracer
                series[z] = [cas, pression]
    aires, a = [], t.get("risk_areas")
    if a is not None and len(a):
        a = a[a["zs_id"].isin(suivies) & ((a["cases_recent"] > 0) | (a["cases_previous"] > 0) | (a["alerts_recent"] > 0))]
        aires = [[_texte(r[c]) if c in ("zs_id", "as_name", "trend") else _chiffres(r[c]) for c in RISQUE_AIRES] for r in a.to_dict("records")]
    return {"generated_at": rapport.get("generated_at"), "data_date": rapport.get("data_date"), "window_weeks": rapport.get("window_weeks"), "window_weeks_status": rapport.get("window_weeks_status"),
            "recent_weeks": rapport.get("recent_weeks"), "previous_weeks": rapport.get("previous_weeks"), "series_weeks": semaines, "mobility_matrix": rapport.get("mobility_matrix"),
            "weights": rapport.get("weights"), "weights_status": rapport.get("weights_status"), "normalisation": rapport.get("normalisation"), "high_class_share": rapport.get("high_class_share"),
            "sensitivity": rapport.get("sensitivity"), "totals": rapport.get("totals"), "definitions": rapport.get("definitions"), "limits": rapport.get("limits") or [],
            "columns": RISQUE_ZONES, "zones": lignes, "origins": origines, "series": series, "area_columns": RISQUE_AIRES, "areas": aires}


def points_table(p) -> list:
    """Points d'entrée et de contrôle : nom, catégorie, nature, statut, zone déclarée, position."""
    if p is None or len(p) == 0:
        return []

    def colonne(*fragments, exact=False):
        return next((c for c in p.columns if any((normalize(c) == f) if exact else (f in normalize(c)) for f in fragments)), None)

    def libelles(col):
        return D.harmonise(p[col]).fillna("non renseigné").tolist() if col else ["non renseigné"] * len(p)

    nom = colonne("poepoc", "nom", "name")
    statut = libelles(colonne("statut", "status"))
    noms = p[nom].astype(str).str.strip().tolist() if nom else [f"Point {i + 1}" for i in range(len(p))]
    lignes = [{"nom": n, "categorie": c, "nature": na, "statut": s, "zone": z, "lon": round(float(x), 5), "lat": round(float(y), 5),
               "actif": s.lower().startswith("activ")}
              for n, c, na, s, z, x, y in zip(noms, libelles(colonne("categorie")), libelles(colonne("nature")), statut,
                                              libelles(colonne("zs", exact=True)), p["lon"], p["lat"])]
    if "zs_position" in p.columns and "province_position" in p.columns:        # position calculée sur les limites exactes
        for ligne, zs, province in zip(lignes, p["zs_position"], p["province_position"]):
            ligne.update(localise=True, zs_position=_propre(None if pd.isna(zs) else zs), province_position=_propre(None if pd.isna(province) else province))
    return lignes


ANALYSES_ETATS = ("realisable", "partiel", "non_realisable")
ANALYSES_CHAMPS = ("code", "short", "model", "dimension", "keyword", "question", "status", "next")


def _texte_valeur(v, unite: str):
    if not isinstance(v, (int, float)) or isinstance(v, bool) or v != v:
        return None
    if unite == "%":
        return f"{v:.1f}".replace(".", ",") + " %"
    if unite == "min":
        return (f"{v / 60:.1f}".replace(".", ",") + " h") if v >= 90 else f"{v:.0f} min"
    return f"{v:g}".replace(".", ",")


def analyse_resultats(root, a: dict) -> dict | None:
    """Résultats d'une analyse faite : le fichier écrit par son script (`results_file`, dans le dossier du projet), lu tel quel.

    Rien n'est recalculé ni complété ici ; fichier absent, illisible, hors du projet ou sans indicateur : pas de résultat."""
    chemin = a.get("results_file")
    if root is None or not isinstance(chemin, str) or not chemin.strip():
        return None
    racine = Path(root).resolve()
    f = (racine / chemin.strip()).resolve()
    if racine not in f.parents or not f.is_file():
        return None
    try:
        brut = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(brut, dict) or not isinstance(brut.get("zones"), dict):
        return None
    inds = [{"key": str(i["key"]), "label": str(i["label"]), "unit": str(i.get("unit") or "")} for i in brut.get("indicators") or []
            if isinstance(i, dict) and i.get("key") and i.get("label")]
    if not inds:
        return None
    nombre = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None      # noqa: E731
    ens = brut.get("ensemble") if isinstance(brut.get("ensemble"), dict) else {}
    return {"date": str(brut.get("date") or "") or None, "nature": str(brut.get("value_nature") or "") or None, "indicators": inds,
            "zones": {str(z): {i["key"]: nombre(v.get(i["key"])) for i in inds} for z, v in brut["zones"].items() if isinstance(v, dict)},
            "kpis": [{"label": i["label"], "value": _texte_valeur(ens.get(i["key"]), i["unit"]), "note": "ensemble des provinces suivies"} for i in inds],
            "summary": str(a.get("results_summary") or "").strip() or None,
            "limits": [str(x) for x in (a.get("results_limits") or [])], "files": [str(x) for x in (a.get("results_files") or [])]}


def analyses_block(root=None) -> dict | None:
    """Diagnostic des treize analyses de mobilité (config/analyses.yaml) pour l'onglet « Analyses » : ce que les données permettent, ce qui manque.

    Une entrée incomplète ou d'état inconnu est écartée ; sans fichier, pas de bloc. Avec `root`, une analyse faite reçoit en plus
    ses résultats (`analyse_resultats`) ; sans `root`, aucun résultat."""
    try:
        brut = load_yaml("analyses.yaml")
    except FileNotFoundError:
        return None
    items = []
    for a in brut.get("items") or []:
        if not isinstance(a, dict) or any(not isinstance(a.get(c), str) or not a[c].strip() for c in ANALYSES_CHAMPS) or a["status"] not in ANALYSES_ETATS:
            continue
        item = {c: a[c].strip() for c in ANALYSES_CHAMPS}
        item["available"] = [str(x) for x in (a.get("available") or [])]
        item["missing"] = [str(x) for x in (a.get("missing") or [])]
        if isinstance(a.get("alternative"), str) and a["alternative"].strip():
            item["alternative"] = a["alternative"].strip()
        resultats = analyse_resultats(root, a)
        if resultats:
            item["results"] = resultats
        items.append(item)
    if not items:
        return None
    return {"diagnostic_date": str(brut.get("diagnostic_date") or "") or None, "status_note": str(brut.get("status_note") or "") or None, "items": items}


def build(settings: Settings, registry: ProvinceRegistry, geo="auto", points="auto") -> dict:
    """Rassemble les résultats disponibles. `geo` et `points` : « auto » pour les lire sur le disque."""
    root = settings.root
    t = D.load_tables(root)
    actives = [p.name for p in registry.active]
    entete = {**EN_TETE, **((settings.raw_config.get("interface") or {}).get("header") or {})}
    rapport_epi = t["epi_report"] or {}
    date_donnees = (rapport_epi.get("file") or {}).get("date_in_name") or None
    logo = root / entete["logo"]
    if isinstance(geo, str) and geo == "auto":
        try:
            geo = zones_geojson(root)
        except Exception as e:                      # la carte manque, le reste s'affiche
            geo = None
            get_logger("emip.dashboard").warning(f"Limites des zones non lues : {type(e).__name__} : {e}")
    if isinstance(points, str) and points == "auto":
        try:
            points = D.surveillance_points(root)
        except Exception as e:
            points = None
            get_logger("emip.dashboard").warning(f"Points de contrôle non lus : {type(e).__name__} : {e}")
    matrices = D.flow_matrices(root)

    data = {
        "meta": {"surtitle": entete["surtitle"], "title": entete["title"], "subtitle": entete["subtitle"],
                 "data_date": date_donnees, "data_date_fr": D.date_fr(date_donnees), "generated_at": now_iso(),
                 "logo": Path(entete["logo"]).relative_to("app").as_posix() if logo.exists() and entete["logo"].startswith("app/") else None,
                 "footer": bas_de_page(settings.raw_config.get("interface")), "provinces": actives},
        "modules": D.module_status(t, len(matrices), points is not None and len(points) > 0).values.tolist(),
        "geo": _avec_ancres(geo, zone_anchors(root)), "population": None, "epi": None, "mobility": [], "points": points_table(points), "inventory": [],
    }
    try:
        data["checkpoints"] = checkpoints_block(t, actives)
    except Exception as e:                          # le reste de la page s'affiche ; l'onglet annonce que l'import est à relancer
        data["checkpoints"] = None
        get_logger("emip.dashboard").warning(f"Points de contrôle non préparés : {type(e).__name__} : {e}")

    try:
        data["siting"] = siting_block(t, actives)
    except Exception as e:                          # la rubrique annonce « non calculé » ; le reste de la page s'affiche
        data["siting"] = None
        get_logger("emip.dashboard").warning(f"Emplacements proposés non préparés : {type(e).__name__} : {e}")
    try:
        data["siting_epi"] = siting_epi_block(t, actives)
    except Exception as e:                          # la vue annonce « non calculé » ; le reste de la page s'affiche
        data["siting_epi"] = None
        get_logger("emip.dashboard").warning(f"Emplacements pesés par l'épidémiologie non préparés : {type(e).__name__} : {e}")
    try:
        data["risk"] = risk_block(t, actives)
    except Exception as e:                          # l'onglet Risque annonce « non calculé » ; le reste de la page s'affiche
        data["risk"] = None
        get_logger("emip.dashboard").warning(f"Indices de risque non préparés : {type(e).__name__} : {e}")
    try:
        data["hubs"] = hubs_block(t, actives)
    except Exception as e:                          # l'onglet Hubs annonce « non calculé » ; le reste de la page s'affiche
        data["hubs"] = None
        get_logger("emip.dashboard").warning(f"Centralités non préparées : {type(e).__name__} : {e}")

    # ---- population
    pz, pa = t["pop_zones"], t["pop_areas"]
    if pz is not None:
        pz = pz[pz["province_name"].isin(actives)].copy()
        controle = "plausibility" in pz.columns                    # absent : contrôle non lancé, et non « aucune zone signalée »
        colonnes_zones = ["zs_id", "zs_name", "province_name", "population", "area_km2", "density_per_km2", "n_areas", "plausibility", "population_men", "population_women"]
        colonnes_aires = ["zs_id", "as_name", "population", "area_km2", "n_villages", "population_men", "population_women"]
        # population par sexe : seulement si le module population_by_sex a tourné ; sinon les colonnes restent vides (jamais une répartition supposée)
        sz, sa, sexe = t.get("pop_sex_zones"), t.get("pop_sex_areas"), t.get("pop_sex_report")
        if sz is not None and {"zs_id", "population_men", "population_women"} <= set(sz.columns):
            pz = pz.drop(columns=[c for c in ("population_men", "population_women") if c in pz.columns]).merge(sz[["zs_id", "population_men", "population_women"]], on="zs_id", how="left")
        pz = pz.reindex(columns=list(pz.columns) + [c for c in colonnes_zones if c not in pz.columns])
        if pa is not None:
            pa = pa[pa["province_name"].isin(actives)]
            if sa is not None and "as_id" in pa.columns and {"as_id", "population_men", "population_women"} <= set(sa.columns):
                pa = pa.drop(columns=[c for c in ("population_men", "population_women") if c in pa.columns]).merge(sa[["as_id", "population_men", "population_women"]].drop_duplicates("as_id"), on="as_id", how="left")
            pa = pa.reindex(columns=list(pa.columns) + [c for c in colonnes_aires if c not in pa.columns])
        source = (t["pop_report"] or {}).get("source") or {}
        regle = (t["pop_report"] or {}).get("plausibility") or {}
        data["population"] = {
            "provider": source.get("provider"), "period": source.get("reference_period"),
            "sex": None if not sexe else {"provider": (sexe.get("source") or {}).get("provider"), "period": (sexe.get("source") or {}).get("reference_period"), "generated_at": sexe.get("generated_at"),
                                          "men": (sexe.get("totals") or {}).get("men"), "women": (sexe.get("totals") or {}).get("women"),
                                          "ratio_to_total": (sexe.get("comparison") or {}).get("sex_sum_over_population"), "zones_differing": (sexe.get("comparison") or {}).get("zones_differing_more_than_1_percent")},
            "plausibility": {"checked": controle, "indicator": regle.get("indicator"), "rule": regle.get("rule"), "median": regle.get("median")},
            "zones": _lignes(pz, colonnes_zones),
            "areas": [] if pa is None else _lignes(pa, colonnes_aires),
        }

    # ---- épidémiologie (zones rattachées des provinces actives)
    ez, ea, soins = t["epi_zone_week"], t["epi_area_week"], t["care_zone_week"]
    if ez is not None:
        garde = lambda d: d[(d["zone_status"] == "rattachee") & d["province_name"].isin(actives)]   # noqa: E731
        ez = garde(ez)
        tot = D.epi_totals(ez)
        semaines = sorted(pd.concat([ez["week_start"], ea["week_start"] if ea is not None else ez["week_start"][:0]]).dropna().unique().tolist())
        rang = {s: i for i, s in enumerate(semaines)}
        aires, aire_semaine = [], []
        if ea is not None:
            ea = garde(ea).copy()
            cle = ["province_name", "zs_id", "zs_name", "as_name", "area_status"]
            ea["_aire"] = ea.groupby(cle, dropna=False, sort=False).ngroup()
            aires = _lignes(ea.drop_duplicates("_aire").sort_values("_aire"), cle)
            ea["_sem"] = ea["week_start"].map(rang)
            g = ea.groupby(["_aire", "_sem"], dropna=False, as_index=False)[["alerts", "cases", "probable", "suspect"]].sum()
            aire_semaine = _lignes(g, ["_aire", "_sem", "alerts", "cases", "probable", "suspect"])
        ez = ez.assign(_sem=ez["week_start"].map(rang))
        if "non_classe" not in ez.columns:
            ez["non_classe"] = np.nan
        soins = None if soins is None else garde(soins).assign(_sem=lambda d: d["week_start"].map(rang))
        hors = soins[soins["_sem"].isna()] if soins is not None else None
        data["epi"] = {
            "file": (rapport_epi.get("file") or {}).get("name"), "unreadable": bool(tot.get("cases", 0) == 0 and tot.get("autre", 0) > 0),
            "weeks": semaines, "zone_names": {z: [n, p] for z, n, p in zip(ez["zs_id"], ez["zs_name"], ez["province_name"])},
            "zone_week": _lignes(ez, ["zs_id", "_sem", "alerts", "cases", "probable", "suspect", "non_cas", "non_classe"]),
            "areas": aires, "area_week": aire_semaine,
            "care": [] if soins is None else _lignes(soins, ["zs_id", "_sem", "admissions", "admissions_cases", "discharges"]),
            # dates d'admission ou de sortie hors des semaines de rapportage : comptées dans le total, absentes des séries hebdomadaires
            "care_outside_weeks": None if hors is None else {"admissions": int(hors["admissions"].sum()), "discharges": int(hors["discharges"].sum())},
            "totals": {"areas_with_cases": (rapport_epi.get("totals") or {}).get("areas_with_cases"),
                       "zones_with_cases": (rapport_epi.get("totals") or {}).get("zones_with_cases")},
            "quality": {"rows": rapport_epi.get("rows"), "location": rapport_epi.get("location"),
                        "labels": (rapport_epi.get("classification") or {}).get("labels"), "dates": rapport_epi.get("dates"),
                        "generated_at": rapport_epi.get("generated_at")},
            "unmatched": [] if t["unmatched_units"] is None else _lignes(
                t["unmatched_units"].head(150), ["level", "province_name", "zone_name", "source_name", "status", "alerts", "cases", "closest_reference_name"]),
        }

    # ---- mobilité observée : liaisons publiées qui touchent une zone des provinces actives
    zones_ref = t["pop_zones"][t["pop_zones"]["province_name"].isin(actives)] if t["pop_zones"] is not None else None
    rapport_mob = t["mobility_report"] or {}
    data["mobility_info"] = {"use": rapport_mob.get("use"), "measure": rapport_mob.get("measure"), "threshold": rapport_mob.get("redaction_threshold"),
                             "reference_label": (rapport_mob.get("reference") or {}).get("period_label")} if rapport_mob else None
    for nom, m in matrices.items():
        perimetre = D.match_zone_names(m, zones_ref) if zones_ref is not None else {}
        etiquettes = list(m.index)
        position = {e: i for i, e in enumerate(etiquettes)}
        dedans = np.array([e in perimetre for e in etiquettes])
        a = m.reindex(columns=etiquettes).to_numpy(dtype=float)
        i, j = np.nonzero((a > 0) & (dedans[:, None] | dedans[None, :]))
        try:
            from src.ingestion.user_data_inventory import export_name_info
            annonce = export_name_info(nom)
        except ImportError:
            annonce = {"declared_direction": None, "declared_period": None}
        data["mobility"].append({
            "name": nom, "direction": annonce["declared_direction"], "period": annonce["declared_period"],
            "labels": etiquettes, "perimeter": {str(position[e]): list(v) for e, v in perimetre.items()},
            "links": [[int(x), int(y), float(a[x, y])] for x, y in zip(i, j)],
            "stats": D.matrix_stats(m, list(perimetre)), "zones_in_file": int(len(m)),
            # sens de lecture : celui de l'import de la mobilité observée ; absent tant que cet import n'a pas tourné
            "orientation": ((rapport_mob.get("files") or {}).get(nom) or {}).get("orientation"),
            "orientation_status": ((rapport_mob.get("files") or {}).get(nom) or {}).get("orientation_status"),
            "reference": bool(((rapport_mob.get("files") or {}).get(nom) or {}).get("reference")),
        })

    # ---- réseau routier et situation des villages
    res, zones_res = t["network_report"], t["network_zones"]
    data["network"] = None
    if res:
        candidats = [int(float(c)) for c in ((res["villages"].get("distance_to_network") or {}).get("beyond_m") or {})]
        provinces = []
        for nom, g in (res["graph"].get("by_province") or {}).items():
            v = (res["villages"].get("by_province") or {}).get(nom) or {}
            q = v.get("quantiles_m") or {}
            provinces.append([nom, g.get("edges"), g.get("km"), g.get("km_in_main_component"), v.get("villages"), q.get("p50"), q.get("p90"), v.get("max_m"), v.get("in_main_component")]
                             + [(v.get("beyond_m") or {}).get(str(c)) for c in candidats])
        colonnes = ["province_name", "zs_id", "zs_name", "villages", "located", "median_snap_m", "p90_snap_m", "max_snap_m", "in_main_component"] + [f"beyond_{c}_m" for c in candidats]
        if zones_res is not None:
            zones_res = zones_res[zones_res["province_name"].isin(actives)]
            zones_res = zones_res.reindex(columns=list(zones_res.columns) + [c for c in colonnes if c not in zones_res.columns])
        data["network"] = {"graph": {k: res["graph"].get(k) for k in ("nodes", "edges", "km")}, "by_class": [[k, v.get("edges"), v.get("km"), v.get("km_in_main_component")] for k, v in (res["graph"].get("by_class") or {}).items()],
                           "components": res.get("components"), "villages": {k: res["villages"].get(k) for k in ("total", "without_coordinates", "in_main_component", "max_snap_distance_m", "status_counts", "distance_to_network")},
                           "candidates": candidats, "provinces": provinces, "zones": [] if zones_res is None else _lignes(zones_res, colonnes), "limits": res.get("limits") or []}
        poids = None
        fichier_poids = root / "data" / "processed" / "networks" / "edge_weights_report.json"
        if fichier_poids.exists():
            poids = json.loads(fichier_poids.read_text(encoding="utf-8"))
        tt = (poids or {}).get("travel_time") or {}
        data["network"]["weights"] = None if not poids else {
            "generated_at": poids.get("generated_at"), "status": tt.get("status"), "raster": tt.get("raster"), "share_of_km_with_time": tt.get("share_of_km_with_time"),
            "speed_kmh_quantiles": tt.get("speed_kmh_quantiles"), "edges_crossing_barrier": tt.get("edges_crossing_barrier"), "tolerance_px": tt.get("friction_tolerance_px"),
            "by_province": [[k, v.get("km"), v.get("km_with_time"), v.get("hours"), v.get("speed_kmh")] for k, v in (tt.get("by_province") or {}).items()],
            "by_class": [[k, v.get("km"), v.get("km_with_time"), v.get("hours"), v.get("speed_kmh")] for k, v in (tt.get("by_class") or {}).items()],
            "population_attached": (poids.get("population") or {}).get("population_attached")}
        from src.monitoring import network_maps
        try:
            pas = float(((load_yaml("network.yaml").get("edge_weights") or {}).get("display_step_m")) or 60)
        except (OSError, ValueError, AttributeError):
            pas = 60.0
        try:
            affectation = load_yaml("mobility.yaml").get("flow_assignment") or {}
        except (OSError, ValueError, AttributeError):
            affectation = {}
        data["network"]["maps"] = network_maps.write_maps(root, actives, pas, float(affectation.get("overview_min_flow", 15)), float(affectation.get("overview_step_m", 400)))

        # ---- flux par tronçon (affectation des flux observés au réseau)
        aff, zones_aff = t["flow_report"], t["flow_zones"]
        data["network"]["flows"] = None
        if aff and (root / "data" / "processed" / "networks" / "edge_flows.npz").exists():
            colonnes_aff = ["zs_id", "has_published_flows", "published_out", "published_in", "population_share_attached", "population_share_not_attachable", "population_share_without_village",
                            "routed_out", "routed_in", "routed_share", "km", "km_with_flow", "flow_km", "flow_km_zone", "flow_max", "transit_share"]
            if zones_aff is not None:
                zones_aff = zones_aff[zones_aff["province_name"].isin(actives)]
                zones_aff = zones_aff.reindex(columns=list(zones_aff.columns) + [c for c in colonnes_aff if c not in zones_aff.columns])
            data["network"]["flows"] = {
                "generated_at": aff.get("generated_at"), "matrix": aff.get("matrix"), "method": aff.get("method"), "volumes": aff.get("volumes"), "edges": aff.get("edges"),
                "villages": aff.get("villages"), "travel_time": aff.get("travel_time"), "limits": aff.get("limits") or [],
                "by_province": [[k, v.get("km"), v.get("km_with_flow"), v.get("flow_km"), v.get("flow_max")] for k, v in (aff.get("by_province") or {}).items() if k in actives],
                "by_class": [[k, v.get("km"), v.get("km_with_flow"), v.get("flow_km"), v.get("flow_max")] for k, v in (aff.get("by_class") or {}).items()],
                "zones": [] if zones_aff is None else _lignes(zones_aff, colonnes_aff),
                "overview": network_maps.overview_info(root) if data["network"]["maps"] else None,
                "od": network_maps.pairs_info(root) if data["network"]["maps"] else None, "pairs": aff.get("pairs"), "trips": trips_summary(t.get("flow_pairs"), actives)}

    # ---- distance et temps par la route entre toutes les zones (indépendants des flux)
    if data.get("network"):
        data["network"]["distances"] = distances_block(t.get("zone_distances"), t.get("zone_distances_report"), actives)
        # ---- axe le plus court entre deux zones : distance parcourue, temps, ponts, rivières ; tracés écrits dans app/data/axes/
        from src.monitoring import axes_maps
        data["network"]["axes"] = axes_maps.export(root, t.get("zone_axes_anchors"), t.get("zone_axes_report"), t.get("osm_crossings_report"), actives)

    # ---- fichiers fournis
    for dossier, contenu in ((t["user_inventory"] or {}).get("folders") or {}).items():
        for f in contenu["files"]:
            feuille = next(iter((f.get("sheets") or f.get("layers") or {}).values()), {})
            data["inventory"].append([dossier, f["file"].split("/")[-1], round(f["bytes"] / 1e6, 2),
                                      feuille.get("kind", "couche de points" if f.get("layers") else ""),
                                      feuille.get("rows") or (feuille.get("matrix") or {}).get("n_rows"), "erreur" if "error" in f else "lu"])
    data["analyses"] = analyses_block(root)
    data["runs"] = [[nom, str((t[cle] or {}).get("generated_at", ""))[:16].replace("T", " ") or None]
                    for nom, cle in (("Import géographique", "geo_report"), ("Population", "pop_report"),
                                     ("Réseau routier", "network_report"), ("Import épidémiologique", "epi_report"), ("Mobilité observée", "mobility_report"), ("Affectation des flux au réseau", "flow_report"), ("Distances entre zones", "zone_distances_report"), ("Axes entre zones : ponts et rivières", "zone_axes_report"), ("Zones carrefours (centralité des zones)", "hub_report"), ("Indices de risque", "risk_report"), ("Emplacements proposés", "siting_report"), ("Emplacements pesés par l'épidémiologie", "siting_epi_report"),
                                     ("Points d'entrée et de contrôle", "cp_report"), ("Inventaire des données fournies", "user_inventory"))]
    return data


def write(root: Path, data: dict) -> Path:
    cible = Path(root) / "app" / "data" / "emip_data.js"
    cible.parent.mkdir(parents=True, exist_ok=True)
    texte = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    cible.write_text("window.EMIP_DATA = " + texte + ";\n", encoding="utf-8")
    return cible


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="EMIP : tableau de bord local")
    analyse.add_argument("--no-open", action="store_true", help="met à jour les données sans ouvrir la page")
    options = analyse.parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.dashboard", settings.logs, prefix="dashboard")
    data = build(settings, load_provinces())
    cible = write(settings.root, data)
    page = settings.root / "app" / "index.html"
    log.info(f"Données du tableau de bord : {cible} ({cible.stat().st_size / 1e6:.1f} Mo)")
    log.info(f"   population : {'oui' if data['population'] else 'non calculée'} ; épidémiologie : "
             f"{'oui' if data['epi'] else 'non importée'} ; matrices : {len(data['mobility'])} ; points : {len(data['points'])} ; "
             f"carte : {'oui' if data['geo'] else 'non'} ; emblème : {'oui' if data['meta']['logo'] else 'non déposé'}")
    if data["epi"] and data["epi"]["unreadable"]:
        log.warning("   classification non reconnue au dernier import : relancer python -m src.epidemiology.alerts_import")
    log.info(f"Page : {page}")
    if not options.no_open and page.exists():
        adresse = None
        try:                                      # si le lanceur sert déjà ce dossier, la page s'ouvre à son adresse, où les fonds de carte s'affichent
            from scripts.serveur_local import en_service
            adresse = en_service(page.parent)
        except Exception:                         # sans le lanceur, la page s'ouvre depuis le fichier, comme avant
            adresse = None
        if adresse:
            log.info(f"Page ouverte à l'adresse locale {adresse} : fonds de carte disponibles")
        else:
            log.info("Page ouverte depuis le fichier, sans fond de carte. Pour les fonds : python scripts/serveur_local.py (ou double-clic sur « Ouvrir EMIP.command »)")
        webbrowser.open(adresse or page.as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
