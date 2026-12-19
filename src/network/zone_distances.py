"""Distance et temps de trajet par la route entre toutes les zones de santé du périmètre.

Le module répond à « à quelle distance, et à combien de temps, la zone A est-elle de la zone B ? » pour chaque paire
de zones, qu'un flux soit publié entre elles ou non. Il n'utilise aucun flux et n'en produit aucun.

Méthode, la même que celle de l'affectation des flux (src/mobility/flow_assignment.py) :

1. aucun centroïde : chaque village rattaché part de son point d'accroche réel sur le réseau ;
2. entre deux villages, le chemin retenu est le plus rapide (temps de parcours des tronçons) ; sa longueur est celle
   de ce chemin, non celle du chemin le plus court en kilomètres ;
3. la distance et le temps entre deux zones sont les moyennes sur les couples (village de A, village de B) reliés par
   le réseau, chaque couple pesant le produit des parts de ses deux villages dans la population de leur zone.

Ce qui n'est pas relié est compté, jamais remplacé : `connected_share` est la part des couples de villages reliés
(pondérés par la population) ; à zéro, la distance et le temps restent manquants.

Temps et longueur sortent d'une seule recherche de chemins : le poids d'une arête est un entier qui range le temps
(en unités de temps) au-dessus de la longueur (en unités de longueur). Les unités sont choisies pour que la somme le
long de n'importe quel chemin reste un entier exact (voir `coded_weights`) ; l'arrondi par arête est écrit au rapport.

Nature des valeurs : « calculee » (longueurs du réseau, temps de parcours tirés du raster de friction).

Utilisation, depuis la racine du projet :  python -m src.network.zone_distances
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from src.mobility.flow_assignment import ATTACHED, AssignmentError, impute_costs, reduce_graph, split_edges
from src.utils.config import Settings, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import CALCULATED, MISSING, now_iso

UNITS = ((0.001, 1.0), (0.002, 1.0), (0.005, 2.0), (0.01, 4.0), (0.02, 8.0), (0.05, 16.0), (0.1, 32.0))    # (minutes, mètres) par unité, du plus fin au plus grossier
EXACT = 2.0 ** 53          # au-delà, un nombre flottant ne représente plus tous les entiers


class DistanceError(RuntimeError):
    """Entrée absente ou calcul impossible."""


# ---------------------------------------------------------------------------------------------- poids des arêtes
def coded_weights(cost_min: np.ndarray, length_m: np.ndarray, longest_minutes: float, n_nodes: int) -> dict:
    """Poids entier de chaque arête : temps × 2^bits + longueur, dans les unités les plus fines qui restent exactes.

    `longest_minutes` : majorant du temps de trajet entre deux nœuds reliés. Avec T le temps d'une arête en unités
    (au moins 1) et L sa longueur en unités, tout chemin vérifie L ≤ v × T, où v est le plus grand rapport L / T d'une
    arête. Le chemin de poids minimal a donc un temps au plus égal au majorant (plus une unité d'arrondi par arête) et
    une longueur inférieure à 2^bits : le temps et la longueur se relisent sans erreur dans la somme.
    """
    cost_min, length_m = np.asarray(cost_min, dtype=float), np.asarray(length_m, dtype=float)
    for unite_min, unite_m in UNITS:
        t = np.maximum(np.rint(cost_min / unite_min), 1.0)
        l = np.rint(length_m / unite_m)
        rapport = float((l / t).max()) if len(t) else 0.0
        t_max = np.ceil(longest_minutes / unite_min) + n_nodes       # arrondi : au plus une unité par arête du chemin
        bits = int(np.ceil(np.log2(rapport * t_max + 2.0)))
        if (t_max + (float(t.max()) if len(t) else 0.0) + 2.0) * 2.0 ** bits < EXACT:
            return {"weight": t * 2.0 ** bits + l, "bits": bits, "minutes_per_unit": unite_min, "metres_per_unit": unite_m}
    raise DistanceError("réseau trop étendu pour un calcul exact du temps et de la longueur en une seule recherche")


def decode(total: np.ndarray, coding: dict) -> tuple:
    """Temps (minutes) et longueur (mètres) lus dans une somme de poids ; manquants là où aucun chemin n'existe."""
    total = np.asarray(total, dtype=float)
    relie = np.isfinite(total)
    somme = np.where(relie, total, 0.0)
    t = np.floor(somme / 2.0 ** coding["bits"])
    l = somme - t * 2.0 ** coding["bits"]
    return np.where(relie, t * coding["minutes_per_unit"], np.nan), np.where(relie, l * coding["metres_per_unit"], np.nan)


def longest_time(graph, sources: np.ndarray, batch: int = 32) -> float:
    """Majorant du temps de trajet entre deux nœuds reliés à un point de départ.

    Dans un morceau de réseau, deux nœuds sont à moins de deux fois la plus grande distance depuis un même nœud
    (on peut toujours passer par lui). Une recherche par morceau contenant un point de départ suffit.
    """
    from scipy.sparse.csgraph import connected_components, dijkstra

    _, morceau = connected_components(graph, directed=False)
    _, premier = np.unique(morceau[sources], return_index=True)
    centres, plus_loin = np.asarray(sources)[premier], 0.0
    for debut in range(0, len(centres), batch):
        d = dijkstra(graph, directed=True, indices=centres[debut:debut + batch])
        plus_loin = max(plus_loin, float(d[np.isfinite(d)].max()))
    return 2.0 * plus_loin


# ---------------------------------------------------------------------------------------------- calcul par lots
_ETAT: dict = {}


def _charger(chemin: str) -> None:
    """Initialise un processus de calcul : graphe de routage et villages, lus dans le fichier préparé."""
    from scipy import sparse

    with np.load(chemin, allow_pickle=False) as z:
        d = {k: z[k] for k in z.files}
    n, n_zones, n_points = int(d["n_nodes"]), int(d["n_zones"]), len(d["points"])
    poids = sparse.csr_matrix((d["w_data"], d["w_indices"], d["w_indptr"]), shape=(n_zones, n_points))
    _ETAT.clear()
    _ETAT.update(graphe=sparse.csr_matrix((d["g_data"], d["g_indices"], d["g_indptr"]), shape=(n, n)), points=d["points"], poids=poids, poids_colonnes=poids.tocsc(),
                 bornes=d["bornes"], lot=int(d["lot"]), dossier=str(d["dossier"]), n_zones=n_zones,
                 code={"bits": int(d["bits"]), "minutes_per_unit": float(d["minutes_per_unit"]), "metres_per_unit": float(d["metres_per_unit"])})


def _lot(c: int) -> dict:
    """Sommes par paire de zones pour une tranche de points de départ : part reliée, minutes et mètres pondérés."""
    from scipy.sparse.csgraph import dijkstra

    e = _ETAT
    cible = Path(e["dossier"]) / f"lot_{c}.npz"
    if cible.exists():
        with np.load(cible, allow_pickle=False) as z:
            return {"lot": c, "sources": int(z["sources"]), "repris": True}
    t0 = time.time()
    rangs = np.arange(e["bornes"][c], e["bornes"][c + 1])            # rangs des points de départ de la tranche, dans la liste des points de villages
    k = e["n_zones"]
    masse, minutes, metres, plus_long = np.zeros((k, k)), np.zeros((k, k)), np.zeros((k, k)), 0.0
    for debut in range(0, len(rangs), e["lot"]):
        r = rangs[debut:debut + e["lot"]]
        somme = dijkstra(e["graphe"], directed=True, indices=e["points"][r])[:, e["points"]]      # une ligne par point de départ, une colonne par point de village
        plus_long = max(plus_long, float(somme[np.isfinite(somme)].max()))
        t, l = decode(somme, e["code"])
        relie = np.isfinite(t)
        depart = e["poids_colonnes"][:, r]                           # part de chaque point de départ dans la population de sa zone
        masse += depart @ (e["poids"] @ relie.T.astype(float)).T
        minutes += depart @ (e["poids"] @ np.where(relie, t, 0.0).T).T
        metres += depart @ (e["poids"] @ np.where(relie, l, 0.0).T).T
    provisoire = cible.with_suffix(".tmp.npz")
    np.savez(provisoire, mass=masse, minutes=minutes, metres=metres, longest=plus_long, sources=len(rangs), seconds=time.time() - t0)
    os.replace(provisoire, cible)
    return {"lot": c, "sources": int(len(rangs)), "repris": False}


def zone_distances(u, v, cost, length_m, n_nodes: int, village_edge, village_offset_m, village_zone, village_share, n_zones: int,
                   work_dir: Path, processes: int = 1, batch: int = 16, chunk: int = 256, signature: str = "", progress=None) -> dict:
    """Part reliée, temps moyen (minutes) et distance moyenne (km) entre toutes les zones.

    village_* : villages rattachés (tronçon, distance depuis le nœud u, rang de la zone, part de la population de la zone).
    Renvoie connected_share, mean_minutes et mean_km (matrices symétriques ; temps et distance manquants sans chemin),
    et la description du graphe de routage. La diagonale décrit les trajets entre villages d'une même zone.
    """
    try:
        from scipy import sparse
    except ImportError as erreur:                                  # pragma: no cover
        raise DistanceError("scipy est nécessaire au calcul des plus courts chemins (pip install scipy)") from erreur

    debut = time.time()
    village_zone, village_share = np.asarray(village_zone, dtype=np.int64), np.asarray(village_share, dtype=float)
    utile = village_share > 0                                      # un village sans population ne pèse dans aucune moyenne
    if not utile.any():
        raise DistanceError("aucun village rattaché n'a de population")
    s = split_edges(u, v, cost, length_m, n_nodes, np.asarray(village_edge)[utile], np.asarray(village_offset_m)[utile])
    ancre = np.zeros(s["n_nodes"], dtype=bool)
    ancre[s["village_node"]] = True
    g = reduce_graph(s["n_nodes"], s["a"], s["b"], s["cost"], ancre)
    n, m = g["n_nodes"], len(g["ca"])
    porte = g["chain"] >= 0
    longueur = np.bincount(g["chain"][porte], weights=s["length_m"][porte], minlength=m)          # longueur de chaque arête du graphe de routage
    noeud = g["node_index"][s["village_node"]]
    points, rang = np.unique(noeud, return_inverse=True)           # points de villages distincts : à la fois départs et arrivées
    poids = sparse.coo_matrix((village_share[utile], (village_zone[utile], np.asarray(rang).ravel())), shape=(n_zones, len(points))).tocsr()
    poids.sum_duplicates()

    double = lambda x: np.concatenate([x, x])                      # noqa: E731 — chaque arête dans les deux sens
    lignes, colonnes = np.concatenate([g["ca"], g["cb"]]), np.concatenate([g["cb"], g["ca"]])
    code = coded_weights(g["ccost"], longueur, longest_time(sparse.coo_matrix((double(g["ccost"]), (lignes, colonnes)), shape=(n, n)).tocsr(), points), n)
    graphe = sparse.coo_matrix((double(code["weight"]), (lignes, colonnes)), shape=(n, n)).tocsr()

    work_dir = Path(work_dir)
    marque = hashlib.sha256((signature + f"|{n}|{m}|{float(g['ccost'].sum()):.6f}|{float(longueur.sum()):.3f}|{float(village_share[utile].sum()):.9f}|{chunk}|{code['bits']}").encode()).hexdigest()[:16]
    temoin = work_dir / "signature.txt"
    if work_dir.exists() and (not temoin.exists() or temoin.read_text(encoding="utf-8") != marque):
        shutil.rmtree(work_dir)                                    # calcul précédent fait sur d'autres données : on repart de zéro
    work_dir.mkdir(parents=True, exist_ok=True)
    temoin.write_text(marque, encoding="utf-8")
    bornes = np.unique(np.concatenate([np.arange(0, len(points), max(1, int(chunk))), [len(points)]]))
    prepare = work_dir / "routage.npz"
    np.savez(prepare, n_nodes=n, n_zones=n_zones, points=points, bornes=bornes, lot=batch, dossier=str(work_dir), g_data=graphe.data, g_indices=graphe.indices, g_indptr=graphe.indptr,
             w_data=poids.data, w_indices=poids.indices, w_indptr=poids.indptr, bits=code["bits"], minutes_per_unit=code["minutes_per_unit"], metres_per_unit=code["metres_per_unit"])

    taches, fait = list(range(len(bornes) - 1)), 0

    def note(r):
        nonlocal fait
        fait += r["sources"]
        if progress:
            progress(fait, len(points), time.time() - debut)

    if processes <= 1 or len(taches) <= 1:
        _charger(str(prepare))
        for c in taches:
            note(_lot(c))
    else:
        with multiprocessing.get_context("spawn").Pool(processes, initializer=_charger, initargs=(str(prepare),)) as bassin:
            for r in bassin.imap_unordered(_lot, taches):
                note(r)

    masse, minutes, metres, plus_long = np.zeros((n_zones, n_zones)), np.zeros((n_zones, n_zones)), np.zeros((n_zones, n_zones)), 0.0
    for c in taches:
        with np.load(work_dir / f"lot_{c}.npz", allow_pickle=False) as z:
            masse += z["mass"]
            minutes += z["minutes"]
            metres += z["metres"]
            plus_long = max(plus_long, float(z["longest"]))
    if plus_long >= EXACT:                                         # ne peut pas arriver : le choix des unités l'exclut
        raise DistanceError("somme de poids hors du domaine exact")
    ecart = float(np.abs(masse - masse.T).max())                   # le réseau se parcourt dans les deux sens : les matrices sont symétriques
    masse, minutes, metres = (masse + masse.T) / 2.0, (minutes + minutes.T) / 2.0, (metres + metres.T) / 2.0
    with np.errstate(invalid="ignore", divide="ignore"):
        moyenne_min = np.where(masse > 0, minutes / masse, np.nan)
        moyenne_km = np.where(masse > 0, metres / masse / 1000.0, np.nan)
    return {"connected_share": masse, "mean_minutes": moyenne_min, "mean_km": moyenne_km, "share_by_zone": np.asarray(poids.sum(axis=1)).ravel(),
            "graph": {"pieces": int(len(s["a"])), "routing_nodes": int(n), "routing_edges": int(m), "starting_points": int(len(points)), "bits_for_length": code["bits"],
                      "minutes_per_unit": code["minutes_per_unit"], "metres_per_unit": code["metres_per_unit"], "asymmetry_before_averaging": ecart,
                      "longest_minutes": float(np.floor(plus_long / 2.0 ** code["bits"]) * code["minutes_per_unit"]), "seconds": round(time.time() - debut, 1)}}


# ---------------------------------------------------------------------------------------------- exécution sur les fichiers du projet
def run(settings: Settings, config: dict, log=None) -> dict:
    cfg = config.get("zone_distances") or {}
    reseau, population = settings.processed / "networks", settings.processed / "population"
    entrees = {"graphe": reseau / "road_graph.npz", "poids": reseau / "edge_weights.npz", "villages": reseau / "village_attachment.csv",
               "population_villages": population / "population_villages.csv", "population_zones": population / "population_zones.csv"}
    manquants = [str(p.relative_to(settings.root)) for p in entrees.values() if not p.exists()]
    if manquants:
        raise DistanceError("entrées absentes : " + ", ".join(manquants))

    with np.load(entrees["graphe"], allow_pickle=False) as z:
        g = {k: z[k] for k in ("u", "v", "length_m", "class_code", "province_code", "node_lon")}
    with np.load(entrees["poids"], allow_pickle=False) as z:
        temps = z["travel_time_min"].astype(float)
    mediane = int(cfg.get("min_edges_for_median", 30))
    try:
        couts = impute_costs(temps, g["length_m"], g["class_code"], g["province_code"], mediane)
    except AssignmentError as erreur:
        raise DistanceError(str(erreur)) from erreur

    zones = pd.read_csv(entrees["population_zones"], usecols=["zs_id", "zs_name", "province_name", "population"]).sort_values(["province_name", "zs_name"]).reset_index(drop=True)
    rang_zone = {z: i for i, z in enumerate(zones["zs_id"])}
    n_zones = len(zones)
    villages = pd.read_csv(entrees["villages"], usecols=["village_id", "zs_id", "edge_id", "edge_offset_m", "attachment_status"])
    villages = villages.merge(pd.read_csv(entrees["population_villages"], usecols=["village_id", "population"]), on="village_id", how="left")
    villages = villages[villages["zs_id"].isin(rang_zone)]
    villages["z"] = villages["zs_id"].map(rang_zone)
    total_zone = zones["population"].to_numpy(dtype=float)[villages["z"].to_numpy()]
    villages["part"] = np.divide(villages["population"].fillna(0.0).to_numpy(), total_zone, out=np.zeros(len(villages)), where=np.isfinite(total_zone) & (total_zone > 0))
    rattache = villages[(villages["attachment_status"] == ATTACHED) & villages["edge_id"].notna()]

    processus = int(cfg.get("processes") or 0) or max(1, (os.cpu_count() or 1))
    if log:
        log.info(f"Distances entre {n_zones} zones de santé ; {len(rattache):,} villages rattachés ; {processus} processus".replace(",", " "))
    dernier = [0.0]

    def avance(fait, total, secondes):
        if log and (secondes - dernier[0] >= 60 or fait == total):
            dernier[0] = secondes
            log.info(f"   {fait:,} points de départ traités sur {total:,} ({100 * fait / max(total, 1):.0f} %) en {secondes / 60:.1f} min".replace(",", " "))

    signature = "|".join(f"{p.name}:{p.stat().st_size}:{int(p.stat().st_mtime)}" for p in entrees.values()) + f"|{mediane}"
    travail = reseau / "zone_distances_work"
    r = zone_distances(g["u"], g["v"], couts["cost"], g["length_m"], len(g["node_lon"]), rattache["edge_id"].to_numpy(dtype=np.int64), rattache["edge_offset_m"].to_numpy(dtype=float),
                       rattache["z"].to_numpy(), rattache["part"].to_numpy(), n_zones, travail, processes=processus, batch=int(cfg.get("batch", 16)),
                       chunk=int(cfg.get("chunk", 256)), signature=signature, progress=avance)
    shutil.rmtree(travail, ignore_errors=True)                     # fichiers de travail du calcul

    i, j = np.triu_indices(n_zones, k=1)
    relie, minutes, km = r["connected_share"][i, j], r["mean_minutes"][i, j], r["mean_km"][i, j]
    avec = relie > 0
    ids, noms, provinces = zones["zs_id"].to_numpy(), zones["zs_name"].to_numpy(), zones["province_name"].to_numpy()
    table = pd.DataFrame({
        "zs_id_a": ids[i], "zs_name_a": noms[i], "province_a": provinces[i], "zs_id_b": ids[j], "zs_name_b": noms[j], "province_b": provinces[j],
        "connected_share": np.round(relie, 4), "mean_travel_minutes": np.round(minutes, 1), "mean_km": np.round(km, 1), "value_nature": np.where(avec, CALCULATED, MISSING)})
    table.to_csv(reseau / "zone_distances.csv", index=False)

    part = r["share_by_zone"]
    par_province = {}
    for p in sorted(set(provinces)):
        dedans = (provinces[i] == p) & (provinces[j] == p)
        par_province[str(p)] = {"zones": int((provinces == p).sum()), "pairs": int(dedans.sum()), "pairs_connected": int((dedans & avec).sum()),
                                "median_km": round(float(np.median(km[dedans & avec])), 1) if (dedans & avec).any() else None}
    rapport = {
        "generated_at": now_iso(), "status": "calcule", "value_nature": CALCULATED,
        "method": {"points": "points d'accroche des villages rattachés ; aucun centroïde",
                   "path": "chemin le plus rapide (temps de parcours des tronçons) ; la distance est la longueur de ce chemin",
                   "aggregation": "moyenne sur les couples de villages reliés, pondérée par le produit des parts de population des deux villages dans leur zone",
                   "missing_time": "vitesse médiane des tronçons de même province et de même classe (comme l'affectation des flux)",
                   "rounding": f"{r['graph']['minutes_per_unit'] * 60:g} s et {r['graph']['metres_per_unit']:g} m par arête du graphe de routage"},
        "zones": {"zones": int(n_zones), "with_attached_population": int((part > 0).sum()), "without_attached_population": [str(x) for x in noms[part <= 0]]},
        "villages": {"attached": int(len(rattache)), "attached_with_population": int((rattache["part"] > 0).sum()), "starting_points": r["graph"]["starting_points"]},
        "routing_graph": r["graph"],
        "travel_time": {"edges_imputed": int(couts["imputed"].sum()), "km_imputed": round(float(g["length_m"][couts["imputed"]].sum()) / 1000.0, 1)},
        "pairs": {"pairs": int(len(table)), "connected": int(avec.sum()), "not_connected": int((~avec).sum()), "fully_connected": int((relie >= 0.9995).sum()),
                  "connected_share_below_half": int((avec & (relie < 0.5)).sum()),
                  "km_quantiles": {q: round(float(np.quantile(km[avec], x)), 1) for q, x in (("p10", 0.1), ("p50", 0.5), ("p90", 0.9), ("max", 1.0))} if avec.any() else None,
                  "hours_quantiles": {q: round(float(np.quantile(minutes[avec], x)) / 60.0, 1) for q, x in (("p10", 0.1), ("p50", 0.5), ("p90", 0.9), ("max", 1.0))} if avec.any() else None},
        "by_province": par_province,
        "outputs": {"networks/zone_distances.csv": int(len(table))},
        "definitions": {
            "connected_share": "part des couples (village de A, village de B), pondérés par leurs populations, reliés par le réseau ; elle compte aussi la population non rattachée comme non reliée",
            "mean_travel_minutes": "temps de trajet moyen des couples reliés, par le chemin le plus rapide",
            "mean_km": "longueur moyenne du chemin le plus rapide des couples reliés"},
        "limits": [
            "Aucune voie d'eau, aucun bac : deux zones séparées par un morceau de réseau non relié n'ont ni distance ni temps (valeur manquante, jamais zéro).",
            "La moyenne ne porte que sur les couples de villages reliés : lire la distance avec la part reliée.",
            "Le temps vient du raster de friction ; un tronçon hors du raster reçoit la vitesse médiane de sa province et de sa classe.",
            "Ce fichier ne contient aucun flux : une distance entre deux zones ne dit pas qu'un déplacement a été observé entre elles."],
    }
    (reseau / "zone_distances_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    if log:
        q = rapport["pairs"]
        log.info(f"Paires de zones : {q['pairs']:,} ; reliées : {q['connected']:,} ; sans chemin : {q['not_connected']:,} ; distance médiane {q['km_quantiles']['p50'] if q['km_quantiles'] else '—'} km ; "
                 f"calcul en {r['graph']['seconds'] / 60:.1f} min".replace(",", " "))
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : distance et temps de trajet par la route entre toutes les zones de santé").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.network", settings.logs, prefix="zone_distances")
    try:
        config = dict(load_yaml("network.yaml"))
        reglages = dict(config.get("zone_distances") or {})
        reglages.setdefault("min_edges_for_median", ((load_yaml("mobility.yaml").get("flow_assignment") or {}).get("min_edges_for_median", 30)))    # même temps de parcours que l'affectation des flux
        config["zone_distances"] = reglages
        run(settings, config, log=log)
    except DistanceError as e:
        log.error(f"Calcul impossible : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
