"""Emplacements proposés pour des points de contrôle : où intercepter la plus grande part des flux de mobilité.

Entrée : les itinéraires par paire de zones de santé (pair_flows.npz, écrit par python -m src.mobility.flow_assignment).
Pour chaque paire de zones et chaque arête du réseau routier, ce fichier donne la part des couples de villages de la paire
dont le chemin le plus rapide passe par l'arête.

Question posée : avec k points placés sur des routes, quelle part des flux publiés entre zones passe par au moins un point,
et où placer ces points ?

Méthode (modèle de captage des flux, choix pas à pas) :

- un point placé sur une arête capte, pour chaque paire de zones, la part de la paire qui passe par cette arête ;
- avec plusieurs points, la part captée d'une paire est comptée à hauteur de son meilleur point (le maximum des parts) :
  c'est un minimum certain, sans double compte — un voyageur qui passe devant deux points n'est compté qu'une fois ;
  la part réellement captée est comprise entre ce minimum et la somme des parts, plafonnée à la part de la paire que le
  réseau relie : les deux bornes sont écrites ;
- les points sont choisis un par un : à chaque pas, l'arête qui ajoute le plus au minimum capté. Toutes les arêtes
  empruntées sont candidates ; aucun paramètre n'est réglé.

Position proposée : le milieu du plus long tronçon de l'arête retenue (le flux est le même tout le long de l'arête, qui
ne croise aucun embranchement emprunté). Pour s'y retrouver sur le terrain, le module donne la zone et l'aire de santé, la
classe de la voie, le village le plus proche et, si le registre des points est importé, le point existant le plus proche.

Ce que le module ne dit pas : la faisabilité sur place (sécurité, accès, personnel), les voies d'eau et les pistes absentes
du réseau, les flux non publiés (moins de 15) et les déplacements à l'intérieur d'une zone de santé.

Nature des valeurs : « estimee » (flux observés entre zones, itinéraires calculés).

Utilisation, depuis la racine du projet :  python -m src.surveillance.service_location
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import pandas as pd

from src.network.road_network import ECHELLE, segment_lengths
from src.utils.config import Settings, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso

RAYON_TERRE_KM = 6371.0088


class SitingError(Exception):
    """Entrées absentes ou inutilisables."""


def greedy_capture(pair: np.ndarray, chain: np.ndarray, share: np.ndarray, pair_flow: np.ndarray, connected: np.ndarray, n_chains: int, n_points: int) -> list:
    """Choix pas à pas des arêtes qui captent le plus de flux.

    pair, chain, share : une ligne par (paire de zones, arête) : part de la paire passant par l'arête.
    pair_flow : flux publié de chaque paire (les deux sens réunis) ; connected : part de la paire reliée par le réseau.
    Renvoie, par point retenu : chain, gain (ajout au minimum capté), captured_min et captured_max (cumuls).
    """
    poids = pair_flow[pair]
    meilleur, somme = np.zeros(len(pair_flow)), np.zeros(len(pair_flow))
    retenus = []
    for _ in range(int(n_points)):
        gain = np.bincount(chain, weights=poids * np.maximum(share - meilleur[pair], 0.0), minlength=n_chains)
        c = int(gain.argmax())
        if not gain[c] > 0:
            break
        ici = chain == c
        np.maximum.at(meilleur, pair[ici], share[ici])
        np.add.at(somme, pair[ici], share[ici])
        retenus.append({"chain": c, "gain": float(gain[c]), "captured_min": float((pair_flow * meilleur).sum()),
                        "captured_max": float((pair_flow * np.minimum(connected, somme)).sum())})
    return retenus


def midpoint(lon: np.ndarray, lat: np.ndarray) -> tuple:
    """Point situé à mi-longueur d'un tracé (sommets en degrés)."""
    if len(lon) == 1:
        return float(lon[0]), float(lat[0])
    longueurs = segment_lengths(lon, lat)
    total = float(longueurs.sum())
    if total <= 0:
        return float(lon[0]), float(lat[0])
    cumul = np.concatenate([[0.0], np.cumsum(longueurs)])
    i = min(int(np.searchsorted(cumul, total / 2, side="right")) - 1, len(longueurs) - 1)
    t = (total / 2 - cumul[i]) / longueurs[i] if longueurs[i] > 0 else 0.0
    return float(lon[i] + t * (lon[i + 1] - lon[i])), float(lat[i] + t * (lat[i + 1] - lat[i]))


def distances_km(lon: float, lat: float, lons: np.ndarray, lats: np.ndarray) -> np.ndarray:
    """Distance à vol d'oiseau (grand cercle) d'un point à une série de points, en kilomètres."""
    p1, p2 = np.radians(lat), np.radians(lats)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lons - lon) / 2) ** 2
    return 2 * RAYON_TERRE_KM * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def _allege(lon: np.ndarray, lat: np.ndarray, pas_m: float) -> list:
    """Tracé pour la carte : extrémités, plus un sommet chaque fois que la distance parcourue franchit un multiple du pas."""
    if len(lon) <= 2:
        garde = np.ones(len(lon), dtype=bool)
    else:
        palier = np.floor(np.concatenate([[0.0], np.cumsum(segment_lengths(lon, lat))]) / pas_m)
        garde = np.concatenate([[True], palier[1:] != palier[:-1]])
        garde[-1] = True
    return [round(float(v), 5) for xy in zip(lon[garde], lat[garde]) for v in xy]


def load_context(settings: Settings) -> dict:
    """Itinéraires par paire de zones, réseau, aires, villages et points existants : tout ce qu'il faut pour choisir et décrire des emplacements."""
    reseau, mobilite, surveillance = settings.processed / "networks", settings.processed / "mobility", settings.processed / "surveillance"
    entrees = {"paires": mobilite / "pair_flows.npz", "graphe": reseau / "road_graph.npz", "traces": reseau / "roads_extract.npz", "poids": reseau / "edge_weights.npz",
               "aires": reseau / "areas_simplified.json", "villages": reseau / "village_attachment.csv"}
    manquants = [str(p.relative_to(settings.root)) for p in entrees.values() if not p.exists()]
    if manquants:
        raise SitingError("entrées absentes : " + ", ".join(manquants) + " (lancer python -m src.mobility.flow_assignment)")

    with np.load(entrees["paires"], allow_pickle=False) as z:
        p = {k: z[k] for k in z.files}
    flux_paire = np.nan_to_num(p["flow_ij"].astype(float)) + np.nan_to_num(p["flow_ji"].astype(float))
    with np.load(entrees["graphe"], allow_pickle=False) as z:
        g = {k: z[k] for k in ("start", "end", "length_m", "class_code", "classes", "province_code", "provinces", "osm_id")}
    with np.load(entrees["traces"], allow_pickle=False) as z:
        lon, lat = z["lon"] / ECHELLE, z["lat"] / ECHELLE
    with np.load(entrees["poids"], allow_pickle=False) as z:
        aire_troncon = z["area_index"]
    aires = json.loads(entrees["aires"].read_text(encoding="utf-8"))
    villages = pd.read_csv(entrees["villages"], usecols=["village_name", "lon", "lat"]).dropna(subset=["lon", "lat"])
    registre = surveillance / "control_points_registry.csv"
    existants = None
    if registre.exists():
        e = pd.read_csv(registre)
        e = e[e["in_study_area"].astype(str).str.lower().eq("true") & e["lon"].notna() & e["lat"].notna()]
        if "position_check" in e.columns:
            e = e[e["position_check"] != "hors des zones suivies"]
        existants = e.reset_index(drop=True) if len(e) else None
    n_aretes = len(p["chain_km"])
    ordre = np.argsort(p["chain_edge_chain"], kind="stable")
    return {"p": p, "zone_ids": [str(i) for i in p["zone_ids"]], "flux_paire": flux_paire, "relie": p["connected_share"].astype(float), "arete": p["chain"].astype(np.int64), "part": p["share"].astype(float),
            "paire": np.repeat(np.arange(len(flux_paire)), np.diff(p["start"])), "n_aretes": n_aretes, "g": g, "lon": lon, "lat": lat, "aire_troncon": aire_troncon, "aires": aires,
            "noms_zone": {str(a["zs_id"]): a["zs_name"] for a in aires}, "villages": villages, "v_lon": villages["lon"].to_numpy(float), "v_lat": villages["lat"].to_numpy(float), "existants": existants,
            "par_arete": p["chain_edge_edge"].astype(np.int64)[ordre], "bornes": np.searchsorted(p["chain_edge_chain"][ordre], np.arange(n_aretes + 1)),
            "partage": np.bincount(p["chain_edge_edge"].astype(np.int64), minlength=len(g["start"]))}             # nombre d'arêtes qui empruntent chaque tronçon


def describe_site(ctx: dict, c: int, pas: float) -> dict:
    """Position proposée sur l'arête c et repères pour s'y retrouver : lieu (colonnes de localisation), proche (village et point existant les plus proches), traces (pour la carte)."""
    g, lon, lat, aires = ctx["g"], ctx["lon"], ctx["lat"], ctx["aires"]
    troncons = ctx["par_arete"][ctx["bornes"][c]:ctx["bornes"][c + 1]]
    if not len(troncons):
        raise SitingError(f"arête {c} sans tronçon : pair_flows.npz incohérent, relancer python -m src.mobility.flow_assignment")
    seuls = troncons[ctx["partage"][troncons] == 1]                                                   # de préférence un tronçon que l'arête ne partage pas
    choix = seuls if len(seuls) else troncons
    k = int(choix[np.argmax(g["length_m"][choix])])
    x, y = midpoint(lon[g["start"][k]:g["end"][k] + 1], lat[g["start"][k]:g["end"][k] + 1])
    a = aires[int(ctx["aire_troncon"][k])] if ctx["aire_troncon"][k] >= 0 else None
    d_v = distances_km(x, y, ctx["v_lon"], ctx["v_lat"])
    iv = int(d_v.argmin()) if len(d_v) else None
    lieu = {"lon": round(x, 5), "lat": round(y, 5),
            "province_name": a["province_name"] if a else str(g["provinces"][g["province_code"][k]]), "zs_id": a["zs_id"] if a else None, "zs_name": a["zs_name"] if a else None,
            "as_id": a["as_id"] if a else None, "as_name": a["as_name"] if a else None, "road_class": str(g["classes"][g["class_code"][k]]), "osm_id": int(g["osm_id"][k])}
    proche = {"nearest_village": None if iv is None else ctx["villages"]["village_name"].iloc[iv], "nearest_village_km": None if iv is None else round(float(d_v[iv]), 2),
              "nearest_existing_point": None, "nearest_existing_nature": None, "nearest_existing_activated": None, "nearest_existing_km": None}
    existants = ctx["existants"]
    if existants is not None:
        d_e = distances_km(x, y, existants["lon"].to_numpy(float), existants["lat"].to_numpy(float))
        ie = int(d_e.argmin())
        proche.update({"nearest_existing_point": existants["name"].iloc[ie], "nearest_existing_nature": existants["nature"].iloc[ie] if "nature" in existants.columns else None,
                       "nearest_existing_activated": existants["status"].iloc[ie] if "status" in existants.columns else None, "nearest_existing_km": round(float(d_e[ie]), 1)})
    traces = [_allege(lon[g["start"][t]:g["end"][t] + 1], lat[g["start"][t]:g["end"][t] + 1], pas) for t in troncons.tolist()]
    return {"lieu": lieu, "proche": proche, "traces": traces}


def run(settings: Settings, config: dict, log=None) -> dict:
    cfg = (config.get("siting") or {})
    n_points, pas = int(cfg.get("max_points", 100)), float(cfg.get("map_step_m", 300))
    surveillance = settings.processed / "surveillance"
    ctx = load_context(settings)
    p, zone_ids, flux_paire, relie, arete, part, paire, n_aretes, noms_zone, existants = (ctx[k] for k in ("p", "zone_ids", "flux_paire", "relie", "arete", "part", "paire", "n_aretes", "noms_zone", "existants"))
    publie, porte = float(flux_paire.sum()), float((flux_paire * relie).sum())
    retenus = greedy_capture(paire, arete, part, flux_paire, relie, n_aretes, n_points)
    if not retenus:
        raise SitingError("aucun flux porté sur le réseau : rien à capter")

    lignes, traces = [], {}
    for rang, r in enumerate(retenus, start=1):
        c = r["chain"]
        d = describe_site(ctx, c, pas)
        idx = np.nonzero(arete == c)[0]
        capte = flux_paire[paire[idx]] * part[idx]                                                     # ce que ce point capte de chaque paire, pris seul
        nom_zone = lambda i: noms_zone.get(zone_ids[int(i)], zone_ids[int(i)])
        echanges = " ; ".join(f"{nom_zone(p['zone_i'][paire[idx[j]]])} – {nom_zone(p['zone_j'][paire[idx[j]]])} ({capte[j]:.0f})" for j in np.argsort(-capte)[:3] if capte[j] > 0)
        lignes.append({
            "rank": rang, **d["lieu"],
            "edge_km": round(float(p["chain_km"][c]), 2), "flow_through": round(float(p["chain_flow"][c]), 1), "captured_gain": round(r["gain"], 1),
            "captured_cumulative_min": round(r["captured_min"], 1), "captured_cumulative_max": round(r["captured_max"], 1),
            "share_of_routed_min": round(r["captured_min"] / porte, 5), "share_of_routed_max": round(r["captured_max"] / porte, 5), "share_of_published_min": round(r["captured_min"] / publie, 5),
            **d["proche"], "main_exchanges": echanges, "value_nature": "estimee",
        })
        traces[str(rang)] = d["traces"]

    table = pd.DataFrame(lignes)
    surveillance.mkdir(parents=True, exist_ok=True)
    table.to_csv(surveillance / "proposed_sites.csv", index=False)
    paliers = [k for k in (5, 10, 20, 30, 50, 75, 100) if k <= len(lignes)]
    rapport = {
        "generated_at": now_iso(), "module": "service_location",
        "method": "captage des flux : choix pas à pas de l'arête qui ajoute le plus au minimum capté ; la part captée d'une paire de zones est celle de son meilleur point",
        "input": {"file": "processed/mobility/pair_flows.npz", "pairs": int(len(flux_paire)), "pairs_with_route": int((relie > 0).sum()), "candidate_edges": int(n_aretes)},
        "volumes": {"published": publie, "routed": round(porte, 1), "routed_share": round(porte / publie, 5) if publie else None},
        "points": len(lignes), "max_points": n_points,
        "existing_points_located": 0 if existants is None else int(len(existants)), "existing_points_file": "processed/surveillance/control_points_registry.csv" if existants is not None else None,
        "milestones": [{"points": k, "captured_min": lignes[k - 1]["captured_cumulative_min"], "captured_max": lignes[k - 1]["captured_cumulative_max"],
                        "share_of_routed_min": lignes[k - 1]["share_of_routed_min"], "share_of_routed_max": lignes[k - 1]["share_of_routed_max"],
                        "share_of_published_min": lignes[k - 1]["share_of_published_min"]} for k in paliers],
        "by_province": table.groupby("province_name").size().sort_values(ascending=False).to_dict(),
        "geometry": traces,
        "definitions": {
            "flow_through": "flux total passant par l'arête, les deux sens réunis (toutes paires de zones)",
            "captured_gain": "ce que le point ajoute au minimum capté, une fois comptés les points de rang inférieur",
            "captured_cumulative_min": "flux capté par les points de rang 1 à k, chaque paire de zones comptée à hauteur de son meilleur point : minimum certain, sans double compte",
            "captured_cumulative_max": "somme, par paire de zones, des parts passant par les points de rang 1 à k, plafonnée à la part reliée : maximum possible",
            "share_of_routed": "part du flux porté sur le réseau",
            "share_of_published": "part du flux publié entre zones suivies (le flux non porté sur le réseau ne peut pas être capté)",
        },
        "limits": [
            "Les flux sont ceux de la matrice de référence : changements de zone de résidence entre deux mois, valeurs publiées seulement (15 et plus).",
            "Les itinéraires sont les chemins les plus rapides d'après le raster de friction ; ni voie d'eau ni bac.",
            "Les déplacements à l'intérieur d'une zone de santé ne sont pas dans la matrice : ils ne sont pas comptés.",
            "La position est une proposition sur la route : sa faisabilité (sécurité, accès, personnel) reste à juger sur place.",
            "Le choix pas à pas donne une bonne solution, pas forcément la meilleure combinaison de k points.",
        ],
        "outputs": ["processed/surveillance/proposed_sites.csv"],
    }
    (surveillance / "proposed_sites_report.json").write_text(json.dumps(rapport, ensure_ascii=False), encoding="utf-8")
    if log:
        for m in rapport["milestones"]:
            log.info(f"{m['points']:3d} points : au moins {100 * m['share_of_routed_min']:.1f} % du flux porté ({100 * m['share_of_published_min']:.1f} % du flux publié), au plus {100 * m['share_of_routed_max']:.1f} %")
        log.info(f"Emplacements écrits : {len(lignes)} ; par province : " + ", ".join(f"{k} {v}" for k, v in rapport["by_province"].items()))
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : emplacements proposés pour des points de contrôle, d'après les flux portés sur le réseau").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.surveillance", settings.logs, prefix="service_location")
    try:
        run(settings, load_yaml("surveillance.yaml"), log=log)
    except SitingError as e:
        log.error(f"Emplacements non calculés : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
