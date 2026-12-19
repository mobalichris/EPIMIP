"""Centralité des zones de santé dans le graphe des flux de mobilité observés (module 4, niveau zone de santé).

Pour chaque matrice de mobilité importée (python -m src.mobility.observed_flows), le module construit un graphe orienté
et pondéré : un nœud par zone de santé des provinces suivies qui a au moins un flux publié avec une autre zone suivie,
un lien de la zone de départ vers la zone d'arrivée pour chaque flux publié, de poids égal à ce flux.

Mesures du cahier des charges (module 4), toutes calculées sur ce graphe :

1. degré (nombre de zones liées, entrant, sortant, et part des liens possibles) ;
2. degré pondéré (flux publiés entrants, sortants, total) ;
3. intermédiarité : part des chemins les plus courts entre deux autres zones qui passent par la zone ;
4. proximité : inverse de la distance moyenne depuis les zones qui peuvent atteindre la zone (et, à part, vers celles qu'elle atteint) ;
5. vecteur propre : importance tirée de celle des zones dont la zone reçoit des flux ;
6. PageRank ;
7. scores de hub et d'autorité (HITS) ;
8. intermédiarité de chaque lien.

Pour les chemins les plus courts (mesures 3, 4 et 8), la longueur d'un lien est l'inverse de son flux : plus deux zones
échangent, plus elles sont proches. Les définitions et les normalisations sont celles de NetworkX (les tests comparent
chaque mesure à NetworkX) ; le calcul lui-même n'utilise que NumPy, pour tourner partout.

Ce que le module ne fait pas :

- l'indice composite (HCI) n'est calculé que si ses poids sont fixés dans config/model_parameters.yaml
  (hub_centrality_index.weights) : aucun poids n'est supposé ;
- la classification des hubs (primaire, secondaire, local…) et le niveau village attendent les flux village-village ;
- une zone absente de la matrice, ou sans aucun flux publié dans le périmètre, n'a pas de valeur (manquante, pas zéro) ;
- les flux avec une zone hors des provinces suivies ne sont pas dans le graphe ; ils sont comptés dans le rapport.

Les flux publiés sont des minimums (les cellules sous le seuil de publication manquent) : il en va de même des mesures.

Nature des valeurs : « calculee » (à partir de flux observés).

Utilisation, depuis la racine du projet :  python -m src.network.hub_detection
"""
from __future__ import annotations

import argparse
import heapq
import json
import sys

import numpy as np
import pandas as pd

from src.utils.config import Settings, load_model_parameters, load_settings
from src.utils.logging import get_logger
from src.utils.metadata import now_iso

OBSERVED = "observee"
NODE_MEASURES = ("degree_in", "degree_out", "degree_centrality", "strength_in", "strength_out", "weighted_degree", "betweenness", "closeness", "closeness_out",
                 "eigenvector", "pagerank", "hub_score", "authority_score")
COMPOSITE_INPUTS = ("degree_centrality", "weighted_degree", "betweenness", "closeness", "eigenvector", "pagerank", "hub_score", "authority_score")
AMBIGU = 1e-9                              # écart relatif sous lequel deux valeurs propres (ou singulières) dominantes sont tenues pour égales


class HubError(Exception):
    """Entrées absentes ou configuration inutilisable."""


def degrees(w: np.ndarray) -> dict:
    """Degrés et degrés pondérés d'un graphe orienté ; w[i, j] : flux de i vers j (0 = pas de lien)."""
    lien, n = w > 0, len(w)
    entrant, sortant = lien.sum(axis=0), lien.sum(axis=1)
    return {"degree_in": entrant.astype(float), "degree_out": sortant.astype(float),
            "degree_centrality": (entrant + sortant) / (n - 1) if n > 1 else np.zeros(n),          # convention NetworkX : entrants + sortants sur n - 1
            "strength_in": w.sum(axis=0), "strength_out": w.sum(axis=1), "weighted_degree": w.sum(axis=0) + w.sum(axis=1)}


def shortest_paths(w: np.ndarray) -> dict:
    """Intermédiarité des nœuds et des liens (algorithme de Brandes) et distances entre toutes les paires ; longueur d'un lien = 1 / flux.

    Renvoie betweenness (n), edge_betweenness (n × n, 0 hors lien) et distance (n × n, inf si aucun chemin).
    Normalisations de NetworkX pour un graphe orienté : 1 / ((n - 1)(n - 2)) pour les nœuds, 1 / (n (n - 1)) pour les liens.
    """
    n = len(w)
    suivants = [[(int(j), 1.0 / float(w[i, j])) for j in np.nonzero(w[i] > 0)[0]] for i in range(n)]
    inter, inter_lien, distance = np.zeros(n), np.zeros((n, n)), np.full((n, n), np.inf)
    for s in range(n):
        ordre, avant, chemins, fait, vu = [], [[] for _ in range(n)], [0.0] * n, {}, {s: 0.0}
        chemins[s] = 1.0
        file, rang = [(0.0, 0, s)], 1
        while file:
            d, _, v = heapq.heappop(file)
            if v in fait:
                continue
            fait[v] = d
            ordre.append(v)
            for t, longueur in suivants[v]:
                nd = d + longueur
                if t not in fait and (t not in vu or nd < vu[t]):
                    vu[t] = nd
                    heapq.heappush(file, (nd, rang, t))
                    rang += 1
                    chemins[t], avant[t] = chemins[v], [v]
                elif t not in fait and nd == vu[t]:                    # autre chemin de même longueur
                    chemins[t] += chemins[v]
                    avant[t].append(v)
        dependance = [0.0] * n
        for t in reversed(ordre):
            coefficient = (1.0 + dependance[t]) / chemins[t]
            for v in avant[t]:
                part = chemins[v] * coefficient
                inter_lien[v, t] += part
                dependance[v] += part
            if t != s:
                inter[t] += dependance[t]
        for v, d in fait.items():
            distance[s, v] = d
    if n > 2:
        inter /= (n - 1) * (n - 2)
    if n > 1:
        inter_lien /= n * (n - 1)
    return {"betweenness": inter, "edge_betweenness": inter_lien, "distance": distance}


def closeness(distance: np.ndarray) -> dict:
    """Proximité (formule de Wasserman et Faust, celle de NetworkX) : entrante (distances vers la zone, convention de NetworkX) et sortante."""
    n = len(distance)

    def mesure(d):                                                     # d : distances entre la zone et celles qui comptent, elle comprise (0)
        atteintes = np.isfinite(d)
        total, k = d[atteintes].sum(), int(atteintes.sum()) - 1
        return (k / total) * (k / (n - 1)) if total > 0 and n > 1 else 0.0

    return {"closeness": np.array([mesure(distance[:, i]) for i in range(n)]), "closeness_out": np.array([mesure(distance[i, :]) for i in range(n)])}


def components(distance: np.ndarray) -> dict:
    """Composantes fortement connexes (chaque zone atteint l'autre) et faiblement connexes, d'après les distances."""
    n = len(distance)
    atteint = np.isfinite(distance)
    mutuel = atteint & atteint.T
    fortes = {tuple(np.nonzero(mutuel[i])[0].tolist()) for i in range(n)}
    voisin = atteint | atteint.T
    etiquette = np.arange(n)
    change = True
    while change:                                                      # propagation de la plus petite étiquette entre zones liées
        nouvelle = np.array([etiquette[voisin[i]].min() for i in range(n)])
        change = bool((nouvelle != etiquette).any())
        etiquette = nouvelle
    return {"strongly_connected": len(fortes), "largest_strongly_connected": max((len(c) for c in fortes), default=0), "weakly_connected": int(len(np.unique(etiquette)))}


def eigenvector(w: np.ndarray) -> tuple:
    """Centralité de vecteur propre (liens entrants, norme 1, convention de NetworkX). Renvoie (valeurs, état).

    État : « calcule », ou « ambigu » si deux valeurs propres dominantes se confondent (valeurs alors manquantes, pas choisies au hasard).
    Dans un graphe qui n'est pas fortement connexe, les zones situées en amont de la composante dominante valent 0 : c'est la mesure.
    """
    n = len(w)
    if n == 0 or not (w > 0).any():
        return np.full(n, np.nan), "sans_lien"
    valeurs, vecteurs = np.linalg.eig(w.T)
    ordre = np.argsort(-valeurs.real)
    dominante = valeurs[ordre[0]].real
    if dominante <= 0 or (n > 1 and abs(valeurs[ordre[1]].real - dominante) <= AMBIGU * max(1.0, abs(dominante)) and abs(valeurs[ordre[1]].imag) <= AMBIGU):
        return np.full(n, np.nan), "ambigu"
    v = vecteurs[:, ordre[0]].real
    v = v * (1.0 if v.sum() >= 0 else -1.0)
    v[np.abs(v) < 1e-12] = 0.0
    if (v < 0).any():
        return np.full(n, np.nan), "ambigu"
    return v / np.linalg.norm(v), "calcule"


def pagerank(w: np.ndarray, damping: float, tol: float = 1e-12, max_iter: int = 1000) -> tuple:
    """PageRank pondéré (algorithme de NetworkX : une zone sans lien sortant redistribue à toutes). Renvoie (valeurs, itérations)."""
    n = len(w)
    sorties = w.sum(axis=1)
    transition = np.divide(w, sorties[:, None], out=np.zeros_like(w, dtype=float), where=sorties[:, None] > 0)
    sans_sortie, uniforme = sorties == 0, np.full(n, 1.0 / n)
    x = uniforme.copy()
    for k in range(1, max_iter + 1):
        precedent = x
        x = damping * (x @ transition + x[sans_sortie].sum() * uniforme) + (1.0 - damping) * uniforme
        if np.abs(x - precedent).sum() < n * tol:
            return x, k
    raise HubError(f"PageRank : pas de convergence en {max_iter} itérations")


def hits(w: np.ndarray) -> tuple:
    """Scores de hub (zones qui envoient vers les bonnes autorités) et d'autorité (zones qui reçoivent des bons hubs), sommes égales à 1. Renvoie (hub, autorité, état)."""
    n = len(w)
    if n == 0 or not (w > 0).any():
        return np.full(n, np.nan), np.full(n, np.nan), "sans_lien"
    _, singulieres, vt = np.linalg.svd(w)
    if n > 1 and abs(singulieres[0] - singulieres[1]) <= AMBIGU * max(1.0, singulieres[0]):
        return np.full(n, np.nan), np.full(n, np.nan), "ambigu"
    autorite = vt[0] * (1.0 if vt[0].sum() >= 0 else -1.0)
    autorite[np.abs(autorite) < 1e-12] = 0.0
    hub = w @ autorite
    if (autorite < 0).any() or hub.sum() <= 0:
        return np.full(n, np.nan), np.full(n, np.nan), "ambigu"
    return hub / hub.sum(), autorite / autorite.sum(), "calcule"


def composite(mesures: dict, poids: dict | None) -> tuple:
    """Indice composite : moyenne pondérée des mesures ramenées entre 0 et 1 (minimum et maximum du graphe). Renvoie (valeurs ou None, état)."""
    if not poids:
        return None, "non_calcule : poids non fixés (config/model_parameters.yaml, hub_centrality_index.weights)"
    inconnus = sorted(set(poids) - set(COMPOSITE_INPUTS))
    if inconnus:
        raise HubError("hub_centrality_index.weights : mesures inconnues " + ", ".join(inconnus) + " ; mesures admises : " + ", ".join(COMPOSITE_INPUTS))
    utiles = {k: float(v) for k, v in poids.items() if v is not None and float(v) != 0}
    if not utiles or any(v < 0 for v in utiles.values()):
        raise HubError("hub_centrality_index.weights : il faut au moins un poids positif, et aucun poids négatif")
    manquantes = [k for k in utiles if np.isnan(mesures[k]).any()]
    if manquantes:
        return None, "non_calcule : mesure(s) manquante(s) " + ", ".join(manquantes)
    total = np.zeros(len(next(iter(mesures.values()))))
    for k, p in utiles.items():
        x = mesures[k]
        etendue = x.max() - x.min()
        total += p * ((x - x.min()) / etendue if etendue > 0 else np.zeros_like(x))
    return total / sum(utiles.values()), "calcule"


def centralities(w: np.ndarray, damping: float | None, poids: dict | None = None) -> dict:
    """Toutes les mesures d'un graphe ; w[i, j] : flux de i vers j. Renvoie {nodes: {mesure: valeurs}, edge_betweenness, info}."""
    w = np.asarray(w, dtype=float)
    mesures = degrees(w)
    chemins = shortest_paths(w)
    mesures["betweenness"] = chemins["betweenness"]
    mesures.update(closeness(chemins["distance"]))
    mesures["eigenvector"], etat_propre = eigenvector(w)
    iterations = None
    if damping is None:
        mesures["pagerank"] = np.full(len(w), np.nan)
    else:
        mesures["pagerank"], iterations = pagerank(w, float(damping))
    mesures["hub_score"], mesures["authority_score"], etat_hits = hits(w)
    indice, etat_indice = composite(mesures, poids)
    mesures["hci"] = np.full(len(w), np.nan) if indice is None else indice
    info = {"eigenvector": etat_propre, "hits": etat_hits, "pagerank_iterations": iterations, "composite": etat_indice}
    info.update(components(chemins["distance"]))
    return {"nodes": mesures, "edge_betweenness": chemins["edge_betweenness"], "info": info}


def _valeur(config: dict, cle: str):
    v = config.get(cle)
    return v.get("value") if isinstance(v, dict) else v


def run(settings: Settings, parametres: dict, log=None) -> dict:
    mobilite, population = settings.processed / "mobility", settings.processed / "population"
    entrees = {"flux": mobilite / "observed_flows.csv", "rapport_flux": mobilite / "observed_flows_report.json", "zones": population / "population_zones.csv"}
    manquants = [str(p.relative_to(settings.root)) for p in entrees.values() if not p.exists()]
    if manquants:
        raise HubError("entrées absentes : " + ", ".join(manquants))
    reglages = parametres.get("hub_centrality") or {}
    amortissement = _valeur(reglages, "pagerank_damping")
    if amortissement is not None and not 0 < float(amortissement) < 1:
        raise HubError("hub_centrality.pagerank_damping doit être strictement entre 0 et 1")
    poids = (parametres.get("hub_centrality_index") or {}).get("weights")

    zones = pd.read_csv(entrees["zones"], usecols=["zs_id", "zs_name", "province_name"]).sort_values(["province_name", "zs_name"]).reset_index(drop=True)
    perimetre = set(zones["zs_id"])
    rapport_flux = json.loads(entrees["rapport_flux"].read_text(encoding="utf-8"))
    reference = (rapport_flux.get("reference") or {}).get("file")
    flux = pd.read_csv(entrees["flux"])
    lignes_zones, lignes_liens, fichiers = [], [], {}
    for fichier, tout in flux.groupby("source_file", sort=True):
        presentes = (set(tout["origin_zs_id"]) | set(tout["destination_zs_id"])) & perimetre            # zones du périmètre que la matrice contient
        publies = tout[(tout["value_nature"] == OBSERVED) & (tout["flow"] > 0) & (tout["origin_zs_id"] != tout["destination_zs_id"])]
        dedans = publies["origin_zs_id"].isin(perimetre) & publies["destination_zs_id"].isin(perimetre)
        hors, liens = publies[~dedans & (publies["origin_zs_id"].isin(perimetre) | publies["destination_zs_id"].isin(perimetre))], publies[dedans]
        liens = liens.groupby(["origin_zs_id", "destination_zs_id"], as_index=False)["flow"].sum()
        noeuds = [z for z in zones["zs_id"] if z in set(liens["origin_zs_id"]) | set(liens["destination_zs_id"])]
        rang = {z: i for i, z in enumerate(noeuds)}
        n = len(noeuds)
        w = np.zeros((n, n))
        w[liens["origin_zs_id"].map(rang).to_numpy(), liens["destination_zs_id"].map(rang).to_numpy()] = liens["flow"].to_numpy(dtype=float)
        r = centralities(w, amortissement, poids) if n else {"nodes": {}, "edge_betweenness": w, "info": {}}
        ordre_indice = None
        if n and not np.isnan(r["nodes"]["hci"]).any():
            ordre_indice = pd.Series(r["nodes"]["hci"]).rank(ascending=False, method="min").astype(int).to_numpy()
        periode = tout["period"].dropna().iloc[0] if "period" in tout.columns and tout["period"].notna().any() else None
        for z in zones.itertuples(index=False):
            dans = z.zs_id in rang
            ligne = {"source_file": fichier, "period": periode, "reference": fichier == reference, "zs_id": z.zs_id, "zs_name": z.zs_name, "province_name": z.province_name, "in_graph": dans,
                     "reason": None if dans else ("aucun flux publié avec une autre zone suivie" if z.zs_id in presentes else "zone absente de la matrice")}
            for m in NODE_MEASURES + ("hci",):
                ligne[m] = float(r["nodes"][m][rang[z.zs_id]]) if dans else np.nan
            ligne["hci_rank"] = int(ordre_indice[rang[z.zs_id]]) if dans and ordre_indice is not None else pd.NA
            ligne["value_nature"] = "calculee" if dans else "manquante"
            lignes_zones.append(ligne)
        for o, d, f in liens.itertuples(index=False):
            lignes_liens.append({"source_file": fichier, "origin_zs_id": o, "destination_zs_id": d, "flow": float(f), "edge_betweenness": float(r["edge_betweenness"][rang[o], rang[d]]),
                                 "value_nature": "calculee"})
        fichiers[fichier] = {
            "period": periode, "reference": fichier == reference, "orientation_status": tout["orientation_status"].iloc[0] if "orientation_status" in tout.columns else None,
            "zones_in_perimeter": int(len(zones)), "zones_in_matrix": int(len(presentes)), "zones_absent_from_matrix": int(len(perimetre - presentes)),
            "zones_without_published_link": int(len(presentes) - n), "nodes": n, "links": int(len(liens)), "published_total": float(liens["flow"].sum()),
            "links_with_zone_outside_perimeter": int(len(hors)), "volume_with_zone_outside_perimeter": float(hors["flow"].sum()),
            **r["info"],
        }
        if log:
            log.info(f"{fichier} : {n} zones et {len(liens)} liens publiés ; composantes fortement connexes : {r['info'].get('strongly_connected')} "
                     f"(la plus grande : {r['info'].get('largest_strongly_connected')} zones) ; vecteur propre : {r['info'].get('eigenvector')} ; indice composite : {r['info'].get('composite')}")

    table_zones = pd.DataFrame(lignes_zones)
    table_liens = pd.DataFrame(lignes_liens, columns=["source_file", "origin_zs_id", "destination_zs_id", "flow", "edge_betweenness", "value_nature"])
    mobilite.mkdir(parents=True, exist_ok=True)
    table_zones.to_csv(mobilite / "zone_centrality.csv", index=False)
    table_liens.to_csv(mobilite / "link_centrality.csv", index=False)
    rapport = {
        "generated_at": now_iso(), "module": "hub_detection", "level": "zone de santé",
        "graph": "un nœud par zone de santé suivie ayant au moins un flux publié avec une autre zone suivie ; un lien orienté par flux publié, de poids égal au flux",
        "link_distance": "inverse du flux publié (chemins les plus courts : intermédiarité, proximité, intermédiarité des liens)",
        "pagerank_damping": None if amortissement is None else float(amortissement),
        "pagerank_damping_status": (reglages.get("pagerank_damping") or {}).get("status") if isinstance(reglages.get("pagerank_damping"), dict) else None,
        "composite": {"weights": poids, "normalisation": "minimum et maximum du graphe", "inputs": list(COMPOSITE_INPUTS),
                      "status": "calcule" if poids else "non_calcule : poids non fixés (config/model_parameters.yaml, hub_centrality_index.weights)"},
        "files": fichiers,
        "definitions": {
            "degree_in / degree_out": "nombre de zones dont la zone reçoit un flux publié / vers lesquelles elle en envoie",
            "degree_centrality": "liens entrants et sortants de la zone, divisés par le nombre des autres zones du graphe",
            "strength_in / strength_out / weighted_degree": "flux publiés entrants, sortants, et leur somme",
            "betweenness": "part des chemins les plus courts entre deux autres zones qui passent par la zone (longueur d'un lien : inverse du flux)",
            "closeness": "proximité entrante : inverse de la distance moyenne depuis les zones qui peuvent atteindre la zone, pondérée par la part des zones qui l'atteignent",
            "closeness_out": "proximité sortante : même mesure vers les zones que la zone peut atteindre",
            "eigenvector": "importance tirée de celle des zones dont la zone reçoit des flux (vecteur propre dominant, norme 1)",
            "pagerank": "probabilité de se trouver dans la zone en suivant les flux au hasard, avec retour aléatoire (amortissement)",
            "hub_score / authority_score": "HITS : un bon hub envoie vers de bonnes autorités, une bonne autorité reçoit de bons hubs (sommes égales à 1)",
            "edge_betweenness": "part des chemins les plus courts entre deux zones qui empruntent le lien",
            "hci": "indice composite : moyenne pondérée des mesures ramenées entre 0 et 1 ; calculé seulement si les poids sont fixés",
        },
        "limits": [
            "Niveau zone de santé : le niveau village attend les flux village-village (modèle gravitaire).",
            "Flux publiés seulement : les cellules sous le seuil de publication manquent, les mesures sont calculées sur un graphe incomplet.",
            "Les liens avec des zones hors des provinces suivies ne sont pas dans le graphe.",
            "Une zone absente de la matrice ou sans flux publié dans le périmètre n'a pas de valeur (manquante, pas zéro).",
            "Le sens des flux est celui déclaré à l'import de la mobilité observée ; s'il s'inverse, entrant et sortant s'échangent.",
            "La classification des hubs et l'indice composite ne sont pas produits tant que leurs règles et leurs poids ne sont pas fixés.",
        ],
        "outputs": ["processed/mobility/zone_centrality.csv", "processed/mobility/link_centrality.csv"],
    }
    (mobilite / "centrality_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : centralité des zones de santé dans le graphe des flux observés").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.network", settings.logs, prefix="hub_detection")
    try:
        run(settings, load_model_parameters(), log=log)
    except HubError as e:
        log.error(f"Centralités non calculées : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
