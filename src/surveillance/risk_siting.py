"""Emplacements proposés pour des points de contrôle en tenant compte de la situation épidémiologique.

Le module src.surveillance.service_location cherche où passe le plus de monde. Celui-ci cherche où passe le plus de
monde venant de zones où l'épidémie est active : un flux qui part d'une zone sans cas récent ne pèse rien, un flux qui part
d'une zone très touchée pèse beaucoup.

Poids d'une paire de zones (i, j), la même construction que la pression d'importation de src.epidemiology.risk_index :

    flux à risque = F(i → j) × cas récents de i par habitant  +  F(j → i) × cas récents de j par habitant

F est le flux publié de la matrice de référence ; les cas récents sont les cas confirmés de la fenêtre du module de risque
(risk_by_zone.csv). Aucun coefficient n'est réglé : c'est le produit de deux grandeurs observées. Ce n'est pas un nombre
de cas attendus : c'est un indice qui sert à classer des routes.

Ensuite, même méthode que le module de captage : les points sont choisis un par un, en prenant à chaque pas l'arête du
réseau qui ajoute le plus de flux à risque non encore capté (minimum certain, sans double compte).

Pour chaque nombre de points, le rapport compare les deux classements : ce que les points choisis d'après le flux à
risque captent du flux à risque et du flux total, et ce qu'en captent les points choisis d'après le mouvement seul.

Ce qui limite la lecture : la population de 14 zones est « à vérifier » (elle entre au dénominateur des cas par habitant) ;
une zone touchée dont la population manque est écartée et comptée ; seuls les cas confirmés comptent ; les flux sont ceux
d'avril 2026.

Nature des valeurs : « estimee ».

Utilisation, depuis la racine du projet :  python -m src.surveillance.risk_siting   (après python -m src.epidemiology.risk_index)
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import pandas as pd

from src.surveillance.service_location import SitingError, describe_site, distances_km, greedy_capture, load_context
from src.utils.config import Settings, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso

FLAGGED = "a_verifier"


def zone_pressure(risk: pd.DataFrame, zone_ids: list) -> dict:
    """Cas confirmés récents par habitant de chaque zone, dans l'ordre de zone_ids.

    0 pour une zone sans cas récent ; manquant (nan) pour une zone touchée dont la population est inconnue, et pour une
    zone absente du tableau de risque. flagged : la population de la zone porte la marque « à vérifier ».
    """
    t = risk.drop_duplicates("zs_id").set_index("zs_id").reindex(zone_ids)
    cas = pd.to_numeric(t["cases_recent"], errors="coerce").to_numpy(dtype=float)
    population = pd.to_numeric(t["population"], errors="coerce").to_numpy(dtype=float)
    connue = np.isfinite(population) & (population > 0)
    pression = np.where(cas == 0, 0.0, np.where(connue & np.isfinite(cas), cas / np.where(connue, population, 1.0), np.nan))
    marque = t["population_flag"].astype(str).str.strip().eq(FLAGGED).to_numpy() if "population_flag" in t.columns else np.zeros(len(t), dtype=bool)
    return {"pressure": pression, "cases": cas, "population": population, "flagged": marque}


def pair_weights(flow_ij: np.ndarray, flow_ji: np.ndarray, zone_i: np.ndarray, zone_j: np.ndarray, pressure: np.ndarray) -> dict:
    """Flux à risque de chaque paire : chaque sens pesé par les cas par habitant de sa zone de départ.

    from_i, from_j : part due aux départs de i et aux départs de j ; unknown : flux publié partant d'une zone dont la
    pression est inconnue (il ne pèse rien, faute de pouvoir être pesé, et il est compté à part).
    """
    f_ij, f_ji = np.nan_to_num(np.asarray(flow_ij, dtype=float)), np.nan_to_num(np.asarray(flow_ji, dtype=float))
    p_i, p_j = pressure[zone_i], pressure[zone_j]
    de_i, de_j = f_ij * np.where(np.isfinite(p_i), p_i, 0.0), f_ji * np.where(np.isfinite(p_j), p_j, 0.0)
    return {"weight": de_i + de_j, "from_i": de_i, "from_j": de_j, "unknown": f_ij * ~np.isfinite(p_i) + f_ji * ~np.isfinite(p_j)}


def replay(pair: np.ndarray, chain: np.ndarray, share: np.ndarray, weight: np.ndarray, connected: np.ndarray, chains: list) -> list:
    """Ce que captent des points déjà choisis (arêtes `chains`, dans l'ordre) d'un autre poids : cumuls minimum et maximum après chaque point."""
    meilleur, somme, cumuls = np.zeros(len(weight)), np.zeros(len(weight)), []
    for c in chains:
        ici = chain == c
        np.maximum.at(meilleur, pair[ici], share[ici])
        np.add.at(somme, pair[ici], share[ici])
        cumuls.append((float((weight * meilleur).sum()), float((weight * np.minimum(connected, somme)).sum())))
    return cumuls


def run(settings: Settings, config: dict, log=None) -> dict:
    cfg = (config.get("siting") or {})
    n_points, pas = int(cfg.get("max_points", 100)), float(cfg.get("map_step_m", 300))
    surveillance, epidemiologie = settings.processed / "surveillance", settings.processed / "epidemiology"
    f_risque, f_rapport = epidemiologie / "risk_by_zone.csv", epidemiologie / "risk_report.json"
    if not f_risque.exists():
        raise SitingError("indices de risque absents (data/processed/epidemiology/risk_by_zone.csv) : lancer python -m src.epidemiology.risk_index")
    ctx = load_context(settings)
    p, zone_ids, flux_paire, relie, arete, part, paire, n_aretes, noms_zone = (ctx[k] for k in ("p", "zone_ids", "flux_paire", "relie", "arete", "part", "paire", "n_aretes", "noms_zone"))
    risque = pd.read_csv(f_risque)
    manque = {"zs_id", "cases_recent", "population"} - set(risque.columns)
    if manque:
        raise SitingError("colonnes absentes de risk_by_zone.csv : " + ", ".join(sorted(manque)))
    z = zone_pressure(risque, zone_ids)
    zi, zj = p["zone_i"].astype(np.int64), p["zone_j"].astype(np.int64)
    w = pair_weights(p["flow_ij"], p["flow_ji"], zi, zj, z["pressure"])
    poids = w["weight"]
    total, porte = float(poids.sum()), float((poids * relie).sum())
    if not porte > 0:
        raise SitingError("aucun flux publié ne part d'une zone ayant des cas confirmés récents et une population connue : rien à peser")
    publie_flux, porte_flux = float(flux_paire.sum()), float((flux_paire * relie).sum())

    retenus = greedy_capture(paire, arete, part, poids, relie, n_aretes, n_points)
    aretes_risque = [r["chain"] for r in retenus]
    mouvement = [r["chain"] for r in greedy_capture(paire, arete, part, flux_paire, relie, n_aretes, n_points)]       # classement par le mouvement seul, pour comparer
    rang_mouvement = {c: k for k, c in enumerate(mouvement, start=1)}
    flux_des_points_risque = replay(paire, arete, part, flux_paire, relie, aretes_risque)                            # flux total capté par les points choisis d'après le risque
    risque_des_points_mouvement = replay(paire, arete, part, poids, relie, mouvement)                                # flux à risque capté par les points choisis d'après le mouvement
    flux_des_points_mouvement = replay(paire, arete, part, flux_paire, relie, mouvement)

    # positions des points du classement par le mouvement seul : deux arêtes voisines d'une même route sont deux arêtes différentes, la distance dit si c'est le même endroit
    lieux_mouvement = [describe_site(ctx, c, pas)["lieu"] for c in mouvement]
    m_lon, m_lat = np.array([l["lon"] for l in lieux_mouvement]), np.array([l["lat"] for l in lieux_mouvement])
    # part du flux à risque de chaque zone de départ sur chaque arête retenue
    nom = lambda i: noms_zone.get(zone_ids[int(i)], zone_ids[int(i)])
    lignes, traces = [], {}
    for rang, r in enumerate(retenus, start=1):
        c = r["chain"]
        d = describe_site(ctx, c, pas)
        idx = np.nonzero(arete == c)[0]
        q = paire[idx]
        par_origine = np.bincount(np.concatenate([zi[q], zj[q]]), weights=np.concatenate([w["from_i"][q] * part[idx], w["from_j"][q] * part[idx]]), minlength=len(zone_ids))
        passe = float(par_origine.sum())
        origines = " ; ".join(f"{nom(i)} ({100 * par_origine[i] / passe:.0f} %)" for i in np.argsort(-par_origine)[:3] if par_origine[i] > 0) if passe > 0 else ""
        d_m = distances_km(d["lieu"]["lon"], d["lieu"]["lat"], m_lon, m_lat)
        im = int(d_m.argmin())
        lignes.append({
            "rank": rang, **d["lieu"], "edge_km": round(float(p["chain_km"][c]), 2),
            "risk_through": round(passe, 4), "risk_gain": round(r["gain"], 4), "risk_cumulative_min": round(r["captured_min"], 4), "risk_cumulative_max": round(r["captured_max"], 4),
            "share_of_risk_min": round(r["captured_min"] / porte, 5), "share_of_risk_max": round(r["captured_max"] / porte, 5),
            "flow_through": round(float(p["chain_flow"][c]), 1), "flow_cumulative_min": round(flux_des_points_risque[rang - 1][0], 1),
            "share_of_flow_min": round(flux_des_points_risque[rang - 1][0] / porte_flux, 5) if porte_flux else None,
            "movement_rank": rang_mouvement.get(c), "nearest_movement_rank": im + 1, "nearest_movement_km": round(float(d_m[im]), 1),
            "share_from_flagged_population": round(float(par_origine[z["flagged"]].sum() / passe), 4) if passe > 0 else None,
            **d["proche"], "main_sources": origines, "value_nature": "estimee",
        })
        traces[str(rang)] = d["traces"]

    table = pd.DataFrame(lignes)
    table["movement_rank"] = table["movement_rank"].astype("Int64")
    surveillance.mkdir(parents=True, exist_ok=True)
    table.to_csv(surveillance / "proposed_sites_epi.csv", index=False)

    touchees = np.isfinite(z["cases"]) & (z["cases"] > 0)
    sans_population = touchees & ~np.isfinite(z["pressure"])
    par_origine_total = np.bincount(np.concatenate([zi, zj]), weights=np.concatenate([w["from_i"], w["from_j"]]), minlength=len(zone_ids))
    paliers = []
    for k in (5, 10, 20, 30, 50, 75, 100):
        if k > len(lignes) or k > len(mouvement):
            continue
        paliers.append({
            "points": k,
            "risk_based": {"share_of_risk_min": lignes[k - 1]["share_of_risk_min"], "share_of_risk_max": lignes[k - 1]["share_of_risk_max"], "share_of_flow_min": lignes[k - 1]["share_of_flow_min"]},
            "movement_based": {"share_of_risk_min": round(risque_des_points_mouvement[k - 1][0] / porte, 5), "share_of_flow_min": round(flux_des_points_mouvement[k - 1][0] / porte_flux, 5) if porte_flux else None},
            "common_points": int(len(set(aretes_risque[:k]) & set(mouvement[:k])))})
    rapport_risque = json.loads(f_rapport.read_text(encoding="utf-8")) if f_rapport.exists() else {}
    rapport = {
        "generated_at": now_iso(), "module": "risk_siting", "value_nature": "estimee",
        "method": "captage du flux à risque : chaque flux publié est pesé par les cas confirmés récents par habitant de sa zone de départ, puis choix pas à pas de l'arête qui ajoute le plus au minimum capté",
        "weighting": "flux à risque d'une paire = F(i → j) × cas récents de i par habitant + F(j → i) × cas récents de j par habitant ; aucun coefficient réglé",
        "window": {"recent_weeks": rapport_risque.get("recent_weeks"), "window_weeks": rapport_risque.get("window_weeks"), "risk_generated_at": rapport_risque.get("generated_at"),
                   "data_date": rapport_risque.get("data_date")},
        "input": {"pairs": int(len(poids)), "pairs_with_risk": int((poids > 0).sum()), "pairs_with_risk_and_route": int(((poids > 0) & (relie > 0)).sum()), "candidate_edges": int(n_aretes)},
        "zones": {"with_recent_cases": int(touchees.sum()), "with_recent_cases_in_matrix": int((touchees & (par_origine_total > 0)).sum()),
                  "with_recent_cases_without_population": [nom(i) for i in np.nonzero(sans_population)[0]],
                  "published_flow_from_zones_without_pressure": round(float(w["unknown"].sum()), 1),
                  "share_of_risk_from_flagged_population": round(float(par_origine_total[z["flagged"]].sum() / total), 4) if total else None,
                  "flagged_population_zones_with_cases": [nom(i) for i in np.nonzero(z["flagged"] & touchees)[0]],
                  "main_sources": [{"zs_id": zone_ids[i], "zs_name": nom(i), "share_of_risk": round(float(par_origine_total[i] / total), 4), "population_flagged": bool(z["flagged"][i])}
                                   for i in np.argsort(-par_origine_total)[:10] if par_origine_total[i] > 0]},
        "volumes": {"risk_total": round(total, 4), "risk_routed": round(porte, 4), "risk_routed_share": round(porte / total, 5) if total else None,
                    "flow_published": publie_flux, "flow_routed": round(porte_flux, 1)},
        "points": len(lignes), "max_points": n_points, "milestones": paliers,
        "existing_points_located": 0 if ctx["existants"] is None else int(len(ctx["existants"])),
        "by_province": table.groupby("province_name").size().sort_values(ascending=False).to_dict(),
        "geometry": traces,
        "definitions": {
            "risk_through": "flux à risque passant par l'arête : somme, sur les paires de zones, du flux à risque de la paire multiplié par sa part sur l'arête",
            "risk_gain": "ce que le point ajoute au flux à risque capté, une fois comptés les points de rang inférieur",
            "share_of_risk_min": "part du flux à risque porté sur le réseau captée par les points de rang 1 à k, chaque paire comptée à hauteur de son meilleur point (minimum certain)",
            "share_of_flow_min": "part du flux total porté sur le réseau captée par ces mêmes points",
            "movement_rank": "rang de la même arête dans le classement par le mouvement seul (vide si elle n'est pas parmi les premiers)",
            "nearest_movement_rank": "rang du point du classement par le mouvement seul le plus proche à vol d'oiseau, et sa distance (nearest_movement_km)",
            "share_from_flagged_population": "part du flux à risque passant devant le point qui vient de zones dont la population est « à vérifier »",
            "common_points": "arêtes du réseau présentes dans les deux classements (une arête voisine sur la même route n'est pas comptée)",
            "main_sources": "zones de départ qui apportent le plus de flux à risque devant le point",
        },
        "limits": [
            "Le flux à risque est un indice de classement : flux publié multiplié par des cas par habitant. Ce n'est ni un nombre de cas attendus ni une probabilité.",
            "Les cas par habitant dépendent de la population : celle de 14 zones est « à vérifier » ; la part du flux à risque qui en vient est écrite dans le rapport.",
            "Seuls les cas confirmés de la fenêtre récente comptent ; une zone touchée dont la population manque est écartée et listée.",
            "Les flux sont ceux de la matrice de référence (avril 2026), valeurs publiées seulement (15 et plus) ; ni voie d'eau ni bac.",
            "Le sens de lecture de la matrice est déclaré, non vérifié : inversé, les flux pesés seraient ceux qui arrivent dans les zones touchées.",
            "La position est une proposition sur la route : sa faisabilité (sécurité, accès, personnel) reste à juger sur place.",
        ],
        "outputs": ["processed/surveillance/proposed_sites_epi.csv"],
    }
    (surveillance / "proposed_sites_epi_report.json").write_text(json.dumps(rapport, ensure_ascii=False), encoding="utf-8")
    if log:
        for m in paliers:
            log.info(f"{m['points']:3d} points : au moins {100 * m['risk_based']['share_of_risk_min']:.1f} % du flux à risque (et {100 * m['risk_based']['share_of_flow_min']:.1f} % du flux total) ; "
                     f"les points du mouvement seul en captent {100 * m['movement_based']['share_of_risk_min']:.1f} % ; {m['common_points']} points communs")
        log.info(f"Emplacements écrits : {len(lignes)} ; par province : " + ", ".join(f"{k} {v}" for k, v in rapport["by_province"].items()))
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : emplacements proposés pour des points de contrôle, flux pesés par la situation épidémiologique").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.surveillance", settings.logs, prefix="risk_siting")
    try:
        run(settings, load_yaml("surveillance.yaml"), log=log)
    except SitingError as e:
        log.error(f"Emplacements non calculés : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
