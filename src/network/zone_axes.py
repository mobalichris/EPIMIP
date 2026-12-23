"""Axe routier le plus court entre deux zones de santé : distance parcourue, temps, ponts et rivières traversées.

Demande de l'utilisateur (21/12/2026) : dans « Départ et arrivée › Distance », la distance doit être celle de l'axe
réellement le plus court jusqu'à la zone d'arrivée, calculée d'après la friction (pas à vol d'oiseau), avec le nombre de
ponts et les rivières à traverser.

Méthode :

1. Lieu de départ et d'arrivée de chaque zone : sa localité la plus peuplée (choix de l'utilisateur), prise à son point
   d'accroche réel sur le réseau — aucun centroïde. Quand le réseau de la zone est en plusieurs morceaux, la localité est
   choisie sur le morceau qui dessert le plus d'habitants de la zone : sans cela, une localité posée sur un bout de route
   isolé couperait toute la zone des autres. Le rapport nomme les zones où cela change le choix.
2. Axe : le chemin le plus rapide entre les deux localités, d'après le temps de parcours des tronçons (surface de
   friction ; tronçon sans temps : vitesse médiane de sa province et de sa classe, comme pour l'affectation des flux).
   La distance parcourue est la longueur de ce chemin ; ce n'est ni une distance à vol d'oiseau, ni une moyenne.
3. Ponts : tronçons de l'axe dont la voie d'OpenStreetMap porte l'attribut bridge ; des tronçons de pont qui se suivent
   comptent pour un pont.
4. Rivières : lignes d'OpenStreetMap de type river coupées par l'axe. « Rivières traversées » compte les rivières
   différentes (par nom ; par ligne d'OpenStreetMap quand elle n'a pas de nom) ; « franchissements » compte les
   croisements, dont ceux qui tombent sur un pont relevé.

Ce qui n'est pas relié reste manquant : deux zones dont les localités ne sont jointes par aucun chemin n'ont ni distance,
ni temps, ni pont, ni rivière (jamais zéro).

Limites : voir `LIMITS`, recopiées dans le rapport.

Entrées (data/processed) : networks/road_graph.npz, roads_extract.npz, edge_weights.npz, village_attachment.csv,
osm_crossings_extract.npz (python -m src.network.osm_crossings) ; population/population_villages.csv.
Sorties (data/processed/networks) : zone_axes.csv, zone_axes_anchors.csv, zone_axes.npz (tracés pour la page),
zone_axes_report.json.

Utilisation, depuis la racine du projet :  python -m src.network.zone_axes        (SciPy requis)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from src.mobility.flow_assignment import ATTACHED, MIN_COST, impute_costs
from src.utils.config import Settings, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import CALCULATED, MISSING, now_iso

LIMITS = [
    "L'axe relie la localité la plus peuplée de chaque zone, pas l'ensemble de ses villages : une autre localité de la zone peut être plus proche ou plus loin.",
    "Un axe de repli part d'une localité qui n'est pas la principale de sa zone : il ne dessert que la part de la zone située sur ce morceau de réseau, parfois très petite (donnée avec la paire).",
    "La population des localités vient de la maille de population (estimation) : la localité retenue est la plus peuplée d'après cette maille.",
    "Le chemin est le plus rapide d'après la surface de friction, un modèle : ce n'est pas un temps mesuré sur la route.",
    "Le réseau est routier : ni voie d'eau ni bac. Deux localités séparées par un fleuve sans pont cartographié n'ont aucun axe.",
    "Les ponts sont ceux qu'OpenStreetMap a relevés (attribut bridge) : leur nombre est un minimum, et le relevé est inégal selon les provinces.",
    "Les rivières sont les lignes d'OpenStreetMap de type river ; les ruisseaux ne sont pas comptés. Une rivière traversée sans pont relevé peut être franchie par un pont non cartographié, un gué ou un bac.",
    "Le tronçon où se trouve la localité de départ ou d'arrivée n'est parcouru qu'en partie : ses ponts et ses rivières ne sont pas comptés.",
]


class AxisError(RuntimeError):
    """Entrée absente ou calcul impossible."""


# ---------------------------------------------------------------- croisements des tronçons et des rivières
def _cells(x0, y0, x1, y1, cell: float):
    """Cellules de la grille couvertes par la boîte de chaque segment : (rang du segment, clé de cellule)."""
    ix0, ix1 = np.floor(np.minimum(x0, x1) / cell).astype(np.int64), np.floor(np.maximum(x0, x1) / cell).astype(np.int64)
    iy0, iy1 = np.floor(np.minimum(y0, y1) / cell).astype(np.int64), np.floor(np.maximum(y0, y1) / cell).astype(np.int64)
    nx, ny = ix1 - ix0 + 1, iy1 - iy0 + 1
    segs, cles = [], []
    for dx in range(int(nx.max()) if len(nx) else 0):
        for dy in range(int(ny.max()) if len(ny) else 0):
            m = np.nonzero((nx > dx) & (ny > dy))[0]
            if len(m):
                segs.append(m)
                cles.append((ix0[m] + dx + 40000) * 100000 + (iy0[m] + dy + 40000))
    if not segs:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    return np.concatenate(segs), np.concatenate(cles)


def _signe(v):
    return np.where(v >= 0, 1, -1)             # zéro compté d'un côté : un nœud commun à la route et à la rivière (gué) donne un seul franchissement


def segment_crossings(ax, ay, bx, by, cx, cy, dx, dy, cell: float = 0.01, chunk: int = 400_000):
    """Paires (segment de route, segment de rivière) qui se coupent. Route : A-B ; rivière : C-D ; coordonnées en degrés."""
    rs, rc = _cells(cx, cy, dx, dy, cell)
    ordre = np.argsort(rc, kind="stable")
    rs, rc = rs[ordre], rc[ordre]
    cles, debut, nombre = np.unique(rc, return_index=True, return_counts=True)
    routes, rivieres = [], []
    for d in range(0, len(ax), chunk):
        f = min(len(ax), d + chunk)
        ss, sc = _cells(ax[d:f], ay[d:f], bx[d:f], by[d:f], cell)
        pos = np.searchsorted(cles, sc)
        ok = (pos < len(cles)) & (cles[np.minimum(pos, len(cles) - 1)] == sc) if len(cles) else np.zeros(len(sc), dtype=bool)
        ss, pos = ss[ok] + d, pos[ok]
        if not len(ss):
            continue
        n = nombre[pos]
        total = int(n.sum())
        i = np.repeat(ss, n)
        j = rs[np.arange(total) - np.repeat(np.cumsum(n) - n, n) + np.repeat(debut[pos], n)]
        ux, uy, vx, vy = bx[i] - ax[i], by[i] - ay[i], dx[j] - cx[j], dy[j] - cy[j]
        d1 = vx * (ay[i] - cy[j]) - vy * (ax[i] - cx[j])           # côté de A par rapport à C-D
        d2 = vx * (by[i] - cy[j]) - vy * (bx[i] - cx[j])           # côté de B
        d3 = ux * (cy[j] - ay[i]) - uy * (cx[j] - ax[i])           # côté de C par rapport à A-B
        d4 = ux * (dy[j] - ay[i]) - uy * (dx[j] - ax[i])           # côté de D
        coupe = (_signe(d1) != _signe(d2)) & (_signe(d3) != _signe(d4)) & ~((d1 == 0) & (d2 == 0))      # segments alignés : pas un franchissement
        routes.append(i[coupe])
        rivieres.append(j[coupe])
    if not routes:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    paires = np.unique(np.stack([np.concatenate(routes), np.concatenate(rivieres)], axis=1), axis=0)      # une paire vue dans plusieurs cellules n'est comptée qu'une fois
    return paires[:, 0], paires[:, 1]


def edge_river_crossings(lon, lat, start, end, river_lon, river_lat, river_offsets, part_feature, cell: float = 0.01) -> dict:
    """Pour chaque tronçon (points start..end, bornes comprises, de l'extrait des routes), les rivières qu'il coupe.

    Renvoie des tableaux triés par tronçon : edge, feature (rang de la rivière), count (nombre de franchissements)."""
    start, end = np.asarray(start, dtype=np.int64), np.asarray(end, dtype=np.int64)
    n = np.maximum(end - start, 0)
    seg = np.arange(int(n.sum()), dtype=np.int64) - np.repeat(np.cumsum(n) - n, n) + np.repeat(start, n)      # rang du premier point de chaque segment
    seg_edge = np.repeat(np.arange(len(start), dtype=np.int64), n)
    x, y = np.asarray(lon, dtype=np.float64), np.asarray(lat, dtype=np.float64)
    off = np.asarray(river_offsets, dtype=np.int64)
    m = np.maximum(off[1:] - off[:-1] - 1, 0)
    rseg = np.arange(int(m.sum()), dtype=np.int64) - np.repeat(np.cumsum(m) - m, m) + np.repeat(off[:-1], m)
    rseg_feature = np.repeat(np.asarray(part_feature, dtype=np.int64), m)
    rx, ry = np.asarray(river_lon, dtype=np.float64), np.asarray(river_lat, dtype=np.float64)
    i, j = segment_crossings(x[seg], y[seg], x[seg + 1], y[seg + 1], rx[rseg], ry[rseg], rx[rseg + 1], ry[rseg + 1], cell)
    if not len(i):
        vide = np.zeros(0, dtype=np.int64)
        return {"edge": vide, "feature": vide, "count": vide}
    paires, compte = np.unique(np.stack([seg_edge[i], rseg_feature[j]], axis=1), axis=0, return_counts=True)
    return {"edge": paires[:, 0], "feature": paires[:, 1], "count": compte.astype(np.int64)}


# ---------------------------------------------------------------- localité de départ et d'arrivée de chaque zone
def piece_anchors(villages: pd.DataFrame, population: pd.DataFrame) -> pd.DataFrame:
    """Une localité par zone et par morceau de réseau : la plus peuplée des localités de la zone rattachées à ce morceau.

    `principal` : celle du morceau qui dessert le plus d'habitants de la zone (lieu de départ et d'arrivée habituel de la zone).
    `component_population_share` : part des habitants rattachés de la zone desservie par le morceau."""
    v = villages[villages["attachment_status"] == ATTACHED].merge(population[["village_id", "population"]], on="village_id", how="left")
    if v.empty:
        raise AxisError("aucune localité rattachée au réseau")
    v["population"] = v["population"].fillna(0.0)
    premiere = v.sort_values(["zs_id", "population", "village_id"], ascending=[True, False, True]).groupby("zs_id", sort=True).head(1).set_index("zs_id")
    morceaux = v.groupby(["zs_id", "component"])["population"].agg(["sum", "size"]).reset_index()
    total = morceaux["zs_id"].map(v.groupby("zs_id")["population"].sum())
    morceaux["component_population_share"] = (morceaux["sum"] / total.where(total > 0)).round(4)
    morceaux = morceaux.sort_values(["zs_id", "sum", "size", "component"], ascending=[True, False, False, True])
    morceaux["principal"] = ~morceaux.duplicated("zs_id")
    choix = v.sort_values(["zs_id", "component", "population", "village_id"], ascending=[True, True, False, True]).groupby(["zs_id", "component"], sort=True).head(1)
    choix = choix.merge(morceaux[["zs_id", "component", "component_population_share", "principal"]], on=["zs_id", "component"])
    choix["most_populated"] = choix["village_id"].to_numpy() == premiere.loc[choix["zs_id"], "village_id"].to_numpy()
    choix["most_populated_name"] = premiere.loc[choix["zs_id"], "village_name"].to_numpy()
    return choix.sort_values(["province_name", "zs_name", "zs_id", "principal", "component"], ascending=[True, True, True, False, True]).reset_index(drop=True)


def choose_anchors(villages: pd.DataFrame, population: pd.DataFrame) -> pd.DataFrame:
    """Une localité par zone : la plus peuplée parmi celles rattachées au morceau de réseau qui dessert le plus d'habitants de la zone."""
    a = piece_anchors(villages, population)
    return a[a["principal"]].drop(columns="principal").reset_index(drop=True)


def pair_plan(anchors: pd.DataFrame) -> dict:
    """Localités entre lesquelles l'axe de chaque paire de zones est cherché (demande du 21/12/2026 : Basali–Aungba).

    Les deux localités principales si elles sont sur le même morceau de réseau. Sinon, repli : sur le morceau commun aux deux zones qui dessert la plus
    grande part d'habitants de la zone la moins bien servie, la localité la plus peuplée de chaque zone. Sans morceau commun, aucun axe.
    Renvoie `zones` (dans l'ordre des localités principales), `used` (lignes de `anchors` utilisées, principales d'abord, une par zone) et `pair`
    (zones × zones : rang dans `used` de la localité de la zone i pour sa paire avec la zone j ; -1 sans morceau commun)."""
    princ = anchors.index[anchors["principal"].to_numpy()].to_numpy()
    zones = anchors.loc[princ, "zs_id"].tolist()
    Z, rang = len(zones), {z: k for k, z in enumerate(zones)}
    morceaux = [dict() for _ in range(Z)]
    for ligne, z, c, part in zip(anchors.index.tolist(), anchors["zs_id"], anchors["component"], anchors["component_population_share"]):
        morceaux[rang[z]][int(c)] = (int(ligne), 0.0 if part != part else float(part))
    pc = anchors.loc[princ, "component"].to_numpy()
    choix = np.full((Z, Z), -1, dtype=np.int64)
    for i in range(Z):
        for j in range(i + 1, Z):
            if pc[i] == pc[j]:
                choix[i, j], choix[j, i] = princ[i], princ[j]
                continue
            communs = morceaux[i].keys() & morceaux[j].keys()
            if communs:
                m = max(communs, key=lambda c: (min(morceaux[i][c][1], morceaux[j][c][1]), morceaux[i][c][1] + morceaux[j][c][1], -c))
                choix[i, j], choix[j, i] = morceaux[i][m][0], morceaux[j][m][0]
    used = np.concatenate([princ, np.setdiff1d(np.unique(choix[choix >= 0]), princ)])
    place = np.full(int(anchors.index.max()) + 2, -1, dtype=np.int64)
    place[used] = np.arange(len(used))
    return {"zones": zones, "used": used, "pair": np.where(choix >= 0, place[np.maximum(choix, 0)], -1)}


# ---------------------------------------------------------------- graphe et recherche des chemins
def build_graph(u, v, cost, n_nodes: int) -> dict:
    """Graphe non orienté pour la recherche des chemins : entre deux nœuds, seule l'arête la moins coûteuse est gardée ; les boucles sont écartées."""
    from scipy import sparse
    u, v, cost = np.asarray(u, dtype=np.int64), np.asarray(v, dtype=np.int64), np.asarray(cost, dtype=np.float64)
    a, b = np.minimum(u, v), np.maximum(u, v)
    cle = a * n_nodes + b
    ordre = np.lexsort((np.arange(len(cle)), cost, cle))
    premier = np.ones(len(cle), dtype=bool)
    premier[1:] = cle[ordre][1:] != cle[ordre][:-1]
    garde = ordre[premier & (a[ordre] != b[ordre])]
    m = sparse.coo_matrix((cost[garde], (a[garde], b[garde])), shape=(n_nodes, n_nodes)).tocsr()
    return {"csr": (m + m.T).tocsr(), "keys": cle[garde], "edges": garde, "n": n_nodes}


def incoming_edges(graph: dict, pred: np.ndarray) -> np.ndarray:
    """Arête par laquelle chaque nœud est atteint (−1 pour la racine et les nœuds non atteints)."""
    n = graph["n"]
    noeud = np.nonzero(pred >= 0)[0]
    p = pred[noeud].astype(np.int64)
    cle = np.minimum(p, noeud) * n + np.maximum(p, noeud)
    pos = np.searchsorted(graph["keys"], cle)
    if len(pos) and not np.array_equal(graph["keys"][pos], cle):
        raise AxisError("arête du chemin introuvable dans le graphe")
    entrante = np.full(len(pred), -1, dtype=np.int64)
    entrante[noeud] = graph["edges"][pos]
    return entrante


def accumulate(parent: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Somme, pour chaque nœud, des valeurs portées par les nœuds du chemin qui le relie à la racine (racine : son propre parent, valeur nulle)."""
    p, s = parent.copy(), np.array(values, dtype=np.float64, copy=True)
    for _ in range(64):
        q = p[p]
        if np.array_equal(p, q):
            break
        s = s + s[..., p]
        p = q
    return s


def nearest_marked(parent: np.ndarray, marked: np.ndarray) -> np.ndarray:
    """Pour chaque nœud, le premier nœud marqué en remontant vers la racine, lui compris ; la racine à défaut."""
    h = np.where(marked, np.arange(len(parent)), parent)
    for _ in range(64):
        g = h[h]
        if np.array_equal(g, h):
            break
        h = g
    return h


def ancestors(parent: np.ndarray, leaves: np.ndarray) -> np.ndarray:
    """Nœuds situés sur les chemins qui relient les feuilles à la racine (feuilles comprises, racine comprise)."""
    sur = np.zeros(len(parent), dtype=bool)
    front = np.unique(leaves)
    while len(front):
        front = front[~sur[front]]
        sur[front] = True
        front = np.unique(parent[front])
    return np.nonzero(sur)[0]


# ---------------------------------------------------------------- tracés : tronçons réunis en lignes, puis allégés
def simplify(points: np.ndarray, tolerance: float) -> np.ndarray:
    """Douglas-Peucker : garde les points qui s'écartent de plus de `tolerance` (en degrés) de la ligne allégée ; extrémités gardées."""
    n = len(points)
    if n <= 2 or tolerance <= 0:
        return points
    garde = np.zeros(n, dtype=bool)
    garde[0] = garde[-1] = True
    pile = [(0, n - 1)]
    while pile:
        a, b = pile.pop()
        if b - a < 2:
            continue
        p, q = points[a], points[b]
        d = q - p
        norme = float(np.hypot(d[0], d[1]))
        r = points[a + 1:b] - p
        ecart = np.abs(d[0] * r[:, 1] - d[1] * r[:, 0]) / norme if norme > 0 else np.hypot(r[:, 0], r[:, 1])
        k = int(np.argmax(ecart))
        if ecart[k] > tolerance:
            garde[a + 1 + k] = True
            pile += [(a, a + 1 + k), (a + 1 + k, b)]
    return points[garde]


def cut_polyline(points: np.ndarray, fraction: float, towards_start: bool) -> np.ndarray:
    """Portion d'une ligne entre le point situé à `fraction` de sa longueur et l'une de ses extrémités, en partant du point de coupe."""
    if len(points) < 2:
        return points
    pas = np.hypot(np.diff(points[:, 0]), np.diff(points[:, 1]))
    cumul = np.concatenate([[0.0], np.cumsum(pas)])
    cible = float(np.clip(fraction, 0.0, 1.0)) * cumul[-1]
    k = int(np.clip(np.searchsorted(cumul, cible, side="right") - 1, 0, len(points) - 2))
    t = (cible - cumul[k]) / pas[k] if pas[k] > 0 else 0.0
    coupe = points[k] + t * (points[k + 1] - points[k])
    if towards_start:
        return np.vstack([coupe, points[:k + 1][::-1]])
    return np.vstack([coupe, points[k + 1:]])


def build_skeleton(used_edges: np.ndarray, u, v, keep: np.ndarray, geometry, tolerance: float) -> dict:
    """Réunit les arêtes empruntées en lignes : une ligne va d'un nœud gardé (carrefour des axes, bout de ligne, localité de départ) au suivant.

    geometry(arête, depuis) -> points (n, 2) de l'arête, parcourue à partir du nœud `depuis`."""
    voisins: dict = {}
    for e in used_edges.tolist():
        a, b = int(u[e]), int(v[e])
        voisins.setdefault(a, []).append((b, e))
        voisins.setdefault(b, []).append((a, e))
    garde = {n for n, l in voisins.items() if len(l) != 2} | {int(n) for n in keep if int(n) in voisins}
    rang = {n: i for i, n in enumerate(sorted(garde))}
    vues, lignes = set(), []
    for depart in sorted(garde):
        for (suivant, e) in voisins[depart]:
            if e in vues:
                continue
            noeuds, aretes, courant, arete = [depart], [], depart, e
            while True:
                vues.add(arete)
                aretes.append(arete)
                autre = int(v[arete]) if int(u[arete]) == courant else int(u[arete])
                noeuds.append(autre)
                if autre in garde:
                    break
                courant = autre
                arete = next(x for (_, x) in voisins[courant] if x != arete)
            points = [geometry(a, n) for a, n in zip(aretes, noeuds[:-1])]
            trace = np.vstack([points[0]] + [p[1:] for p in points[1:]]) if points else np.zeros((0, 2))
            lignes.append({"a": rang[noeuds[0]], "b": rang[noeuds[-1]], "first": noeuds[1], "last": noeuds[-2], "na": noeuds[0], "nb": noeuds[-1],
                           "edges": aretes, "points": simplify(trace, tolerance)})
    return {"nodes": np.array(sorted(garde), dtype=np.int64), "rank": rang, "lines": lignes}


# ---------------------------------------------------------------- calcul
def zone_axes(u, v, length_m, cost, imputed, bridge, crossings: dict, n_nodes: int, anchor_edge, anchor_offset_m, feature_key, batch: int = 8, progress=None) -> dict:
    """Axes entre toutes les localités de départ (une par zone).

    crossings : tableaux edge, feature, count triés par arête ; feature_key : clé de rivière de chaque ligne d'eau (même clé = même rivière).
    Renvoie les matrices (départ, arrivée) et, par départ, l'arbre des chemins (nœuds et parents)."""
    from scipy.sparse.csgraph import dijkstra
    u, v = np.asarray(u, dtype=np.int64), np.asarray(v, dtype=np.int64)
    length_m, cost = np.asarray(length_m, dtype=np.float64), np.asarray(cost, dtype=np.float64)
    E, Z = len(u), len(anchor_edge)
    ae, ao = np.asarray(anchor_edge, dtype=np.int64), np.asarray(anchor_offset_m, dtype=np.float64)
    part = np.clip(ao / np.where(length_m[ae] > 0, length_m[ae], 1.0), 0.0, 1.0)
    virtuel = n_nodes + np.arange(Z, dtype=np.int64)
    # deux arêtes par localité : de son point d'accroche vers chaque bout de son tronçon ; elles ne portent ni pont ni rivière (tronçon parcouru en partie)
    u2 = np.concatenate([u, virtuel, virtuel])
    v2 = np.concatenate([v, u[ae], v[ae]])
    l2 = np.concatenate([length_m, length_m[ae] * part, length_m[ae] * (1 - part)])
    c2 = np.concatenate([cost, cost[ae] * part, cost[ae] * (1 - part)])
    i2 = np.concatenate([np.asarray(imputed, dtype=bool), np.asarray(imputed, dtype=bool)[ae], np.asarray(imputed, dtype=bool)[ae]])
    b2 = np.concatenate([np.asarray(bridge, dtype=bool), np.zeros(2 * Z, dtype=bool)])
    # deux localités sur le même tronçon : arête directe, de la longueur qui les sépare
    meme = pd.Series(np.arange(Z)).groupby(ae).apply(list)
    pu, pv, pl, pc, pi = [], [], [], [], []
    for e, groupe in meme.items():
        for x in range(len(groupe)):
            for y in range(x + 1, len(groupe)):
                a, b = groupe[x], groupe[y]
                ecart = abs(part[a] - part[b])
                pu.append(virtuel[a]); pv.append(virtuel[b]); pl.append(length_m[e] * ecart); pc.append(cost[e] * ecart); pi.append(bool(imputed[e]))
    if pu:
        u2, v2 = np.concatenate([u2, pu]), np.concatenate([v2, pv])
        l2, c2 = np.concatenate([l2, pl]), np.concatenate([c2, pc])
        i2, b2 = np.concatenate([i2, pi]), np.concatenate([b2, np.zeros(len(pu), dtype=bool)])
    M = n_nodes + Z
    c2 = np.maximum(c2, MIN_COST)                                     # localité posée sur un nœud : son lien garde un coût strictement positif, donc reste une arête du graphe
    graphe = build_graph(u2, v2, c2, M)
    # franchissements par arête
    nx = np.zeros(len(u2), dtype=np.float64)
    ce, cf, cc = np.asarray(crossings["edge"], dtype=np.int64), np.asarray(crossings["feature"], dtype=np.int64), np.asarray(crossings["count"], dtype=np.int64)
    np.add.at(nx, ce, cc)
    debut_x = np.searchsorted(ce, np.arange(len(u2) + 1))
    longueur_imputee = np.where(i2, l2, 0.0)

    res = {k: np.full((Z, Z), np.nan) for k in ("km", "minutes", "imputed_km")}
    res.update({k: np.full((Z, Z), -1, dtype=np.int32) for k in ("bridges", "rivers", "crossings", "crossings_on_bridge")})
    rivieres = [[None] * Z for _ in range(Z)]
    arbres, utilisees = [], np.zeros(len(u2), dtype=bool)
    idx = np.arange(M)
    t0 = time.time()
    for d in range(0, Z, batch):
        sources = virtuel[d:d + batch]
        dist, pred = dijkstra(graphe["csr"], directed=True, indices=sources, return_predecessors=True)
        for k, s in enumerate(sources):
            i = d + k
            p = pred[k].astype(np.int64)
            atteint = p >= 0
            entrante = incoming_edges(graphe, p)
            parent = np.where(atteint, p, idx)
            e = np.where(atteint, entrante, 0)
            pont = np.where(atteint, b2[e], False)
            debut_pont = pont & ~pont[parent]                         # premier tronçon d'un pont : des tronçons de pont qui se suivent comptent pour un pont
            valeurs = np.stack([np.where(atteint, l2[e], 0.0), np.where(atteint, c2[e], 0.0), np.where(atteint, longueur_imputee[e], 0.0),
                                debut_pont.astype(np.float64), np.where(atteint, nx[e], 0.0), np.where(pont, nx[e], 0.0)])
            somme = accumulate(parent, valeurs)
            cibles = virtuel
            joint = atteint[cibles]
            joint[i] = False
            j = np.nonzero(joint)[0]
            res["km"][i, j], res["minutes"][i, j], res["imputed_km"][i, j] = somme[0, cibles[j]] / 1000.0, somme[1, cibles[j]], somme[2, cibles[j]] / 1000.0
            res["bridges"][i, j], res["crossings"][i, j], res["crossings_on_bridge"][i, j] = somme[3, cibles[j]], somme[4, cibles[j]], somme[5, cibles[j]]
            # rivières de chaque axe, dans l'ordre du trajet
            marque = atteint & (nx[e] > 0)
            saut = nearest_marked(parent, marque)
            for jj in j:
                x, suite = saut[cibles[jj]], []
                while marque[x]:
                    a = entrante[x]
                    suite.append(cf[debut_x[a]:debut_x[a + 1]])
                    x = saut[parent[x]]
                cles = feature_key[np.concatenate(suite[::-1])] if suite else np.zeros(0, dtype=np.int64)
                _, premier = np.unique(cles, return_index=True)
                rivieres[i][jj] = cles[np.sort(premier)]
                res["rivers"][i, jj] = len(premier)
            sur = ancestors(parent, cibles[j]) if len(j) else np.array([s])
            sur = sur[sur != s]
            utilisees[entrante[sur]] = True
            arbres.append({"nodes": sur, "parent": parent[sur]})
            if progress:
                progress(i + 1, Z, time.time() - t0)
    return {"stats": res, "rivers": rivieres, "trees": arbres, "used": utilisees, "u": u2, "v": v2, "virtual": virtuel, "part": part, "n_real_edges": E}


def run(settings: Settings, config: dict, log=None) -> dict:
    cfg = (config or {}).get("zone_axes") or {}
    base = settings.root / "data" / "processed"
    res_dir = base / "networks"
    besoin = {"road_graph.npz": "python -m src.network.road_network", "roads_extract.npz": "python -m src.network.road_network", "edge_weights.npz": "python -m src.network.edge_weights",
              "village_attachment.csv": "python -m src.network.road_network", "osm_crossings_extract.npz": "python -m src.network.osm_crossings"}
    for nom, commande in besoin.items():
        if not (res_dir / nom).exists():
            raise AxisError(f"{nom} absent : lancer d'abord {commande}")
    pop_path = base / "population" / "population_villages.csv"
    if not pop_path.exists():
        raise AxisError("population des localités absente : lancer d'abord python -m src.spatial.population_analysis")
    try:
        import scipy  # noqa: F401
    except ImportError as e:
        raise AxisError("SciPy est requis pour la recherche des chemins (pip install scipy)") from e

    g = dict(np.load(res_dir / "road_graph.npz"))
    w = dict(np.load(res_dir / "edge_weights.npz"))
    x = dict(np.load(res_dir / "osm_crossings_extract.npz"))
    with np.load(res_dir / "roads_extract.npz") as r:
        lon, lat = r["lon"].astype(np.float64) / 1e7, r["lat"].astype(np.float64) / 1e7
    villages = pd.read_csv(res_dir / "village_attachment.csv")
    population = pd.read_csv(pop_path, usecols=["village_id", "population"])
    n_nodes, E = len(g["node_lon"]), len(g["u"])
    couts = impute_costs(w["travel_time_min"], g["length_m"], g["class_code"], g["province_code"], int(cfg.get("min_edges_for_median", 30)))
    pont = np.isin(g["osm_id"], x["bridge_way"])
    if log:
        log.info(f"Réseau : {n_nodes} nœuds, {E} tronçons, dont {int(pont.sum())} tronçons de pont ; rivières : {len(x['river_osm_id'])}")
    crois = edge_river_crossings(lon, lat, g["start"], g["end"], x["river_lon"].astype(np.float64) / 1e7, x["river_lat"].astype(np.float64) / 1e7,
                                 x["river_offsets"], x["river_part_feature"], float(cfg.get("grid_cell_deg", 0.01)))
    # même nom = même rivière ; sans nom : une rivière par ligne d'OpenStreetMap
    noms = np.char.strip(x["river_name"].astype(str))
    libelles, cle_nom = np.unique(noms[noms != ""], return_inverse=True)
    cle = np.empty(len(noms), dtype=np.int64)
    cle[noms != ""] = cle_nom
    cle[noms == ""] = len(libelles) + np.arange(int((noms == "").sum()))
    if log:
        log.info(f"Franchissements : {len(crois['edge'])} couples tronçon-rivière, {int(crois['count'].sum())} croisements, sur {len(np.unique(crois['edge']))} tronçons")

    toutes = piece_anchors(villages, population)
    plan = pair_plan(toutes)
    util = toutes.loc[plan["used"]].reset_index(drop=True)             # localités utilisées : d'abord la principale de chaque zone, puis les localités de repli
    Z, nU, P = len(plan["zones"]), len(util), plan["pair"]
    ancres = util.iloc[:Z]
    avec = (P >= 0) & (P.T >= 0)
    de, vers = np.maximum(P, 0), np.maximum(P.T, 0)                    # pour la paire (i, j) : localité de la zone i, localité de la zone j

    def avance(fait, total, secondes):
        if log and (fait % 20 == 0 or fait == total):
            log.info(f"  axes : {fait}/{total} localités de départ, {secondes:.0f} s")

    calc = zone_axes(g["u"], g["v"], g["length_m"], couts["cost"], couts["imputed"], pont, crois, n_nodes, util["edge_id"].to_numpy(), util["edge_offset_m"].to_numpy(),
                     cle, int(cfg.get("batch", 8)), avance)
    S = {k: np.where(avec, m[de, vers], np.nan if m.dtype.kind == "f" else -1) for k, m in calc["stats"].items()}
    relie = np.isfinite(S["km"])
    rivieres_de = lambda a, b: calc["rivers"][P[a, b]][P[b, a]] if avec[a, b] else None      # noqa: E731
    repli = (P >= Z) & relie                                           # la zone i ne part pas de sa localité principale pour sa paire avec j

    # ---- tracés pour la page
    u2, v2, virtuel, part = calc["u"], calc["v"], calc["virtual"], calc["part"]
    ae = util["edge_id"].to_numpy().astype(np.int64)
    ax, ay = util["snap_lon"].to_numpy(dtype=float), util["snap_lat"].to_numpy(dtype=float)

    def ligne(e: int) -> np.ndarray:
        return np.column_stack([lon[g["start"][e]:g["end"][e] + 1], lat[g["start"][e]:g["end"][e] + 1]])

    def geometrie(e: int, depuis: int) -> np.ndarray:
        if e < E:
            p = ligne(e)
            return p if int(g["u"][e]) == depuis else p[::-1]
        k = e - E
        if k < 2 * nU:                                                 # du point d'accroche vers un bout du tronçon de la localité
            z, vers_u = (k, True) if k < nU else (k - nU, False)
            p = cut_polyline(ligne(int(ae[z])), float(part[z]), vers_u)
            p[0] = (ax[z], ay[z])
            return p if depuis == int(virtuel[z]) else p[::-1]
        a, b = int(u2[e]) - n_nodes, int(v2[e]) - n_nodes              # deux localités sur le même tronçon
        p = np.array([[ax[a], ay[a]], [ax[b], ay[b]]])
        return p if depuis == int(virtuel[a]) else p[::-1]

    sq = build_skeleton(np.nonzero(calc["used"])[0], u2, v2, virtuel, geometrie, float(cfg.get("simplify_tolerance_deg", 0.0003)))
    L = sq["lines"]
    na, nb = np.array([l["na"] for l in L], dtype=np.int64), np.array([l["nb"] for l in L], dtype=np.int64)
    prem, dern = np.array([l["first"] for l in L], dtype=np.int64), np.array([l["last"] for l in L], dtype=np.int64)
    ra, rb = np.array([l["a"] for l in L], dtype=np.int32), np.array([l["b"] for l in L], dtype=np.int32)
    plein = np.full(n_nodes + nU, -1, dtype=np.int64)
    enfants, parents, lignes_arbre, bornes = [], [], [], [0]
    for a in calc["trees"]:
        plein[a["nodes"]] = a["parent"]
        aller = (plein[nb] == dern) & (plein[prem] == na)              # ligne parcourue de A vers B dans l'arbre de ce départ
        retour = (plein[na] == prem) & (plein[dern] == nb) & ~aller
        enfants.append(np.concatenate([rb[aller], ra[retour]]))
        parents.append(np.concatenate([ra[aller], rb[retour]]))
        lignes_arbre.append(np.concatenate([np.nonzero(aller)[0], np.nonzero(retour)[0]]).astype(np.int32))
        bornes.append(bornes[-1] + len(enfants[-1]))
        plein[a["nodes"]] = -1
    pts = [np.round(l["points"] * 1e5).astype(np.int32) for l in L]
    decal = np.concatenate([[0], np.cumsum([len(p) for p in pts])]).astype(np.int64)
    riv_bornes, riv_ids = [0], []
    for i in range(Z):
        for j in range(Z):
            r = rivieres_de(i, j)
            if r is not None and len(r):
                riv_ids.append(r[r < len(libelles)])                   # seules les rivières nommées sont gardées par leur nom ; les autres sont comptées
            riv_bornes.append(riv_bornes[-1] + (len(riv_ids[-1]) if r is not None and len(r) else 0))
    zone_de = np.array([plan["zones"].index(z) for z in util["zs_id"]], dtype=np.int32)
    np.savez_compressed(res_dir / "zone_axes.npz", zs_id=np.array(plan["zones"], dtype=str), km=S["km"].astype(np.float32), minutes=S["minutes"].astype(np.float32),
                        imputed_km=S["imputed_km"].astype(np.float32), bridges=S["bridges"].astype(np.int16), rivers=S["rivers"].astype(np.int16), crossings=S["crossings"].astype(np.int16),
                        crossings_on_bridge=S["crossings_on_bridge"].astype(np.int16), river_names=libelles.astype(str), pair_river_offsets=np.array(riv_bornes, dtype=np.int64),
                        pair_river_ids=(np.concatenate(riv_ids) if riv_ids else np.zeros(0)).astype(np.int32),
                        pair_anchor=np.where(relie, P, -1).astype(np.int16), anchor_zone=zone_de,
                        line_points=(np.vstack(pts) if pts else np.zeros((0, 2), dtype=np.int32)), line_offsets=decal, line_a=ra, line_b=rb,
                        anchor_node=np.array([sq["rank"][int(n)] if int(n) in sq["rank"] else -1 for n in virtuel], dtype=np.int32),
                        tree_offsets=np.array(bornes, dtype=np.int64), tree_child=np.concatenate(enfants).astype(np.int32) if enfants else np.zeros(0, dtype=np.int32),
                        tree_parent=np.concatenate(parents).astype(np.int32) if parents else np.zeros(0, dtype=np.int32),
                        tree_line=np.concatenate(lignes_arbre) if lignes_arbre else np.zeros(0, dtype=np.int32))

    # ---- tableaux
    a_csv = util[["zs_id", "zs_name", "province_name", "village_id", "village_name", "settlement_type", "population", "snap_lon", "snap_lat", "snap_distance_m", "component",
                  "in_main_component", "principal", "most_populated", "most_populated_name", "component_population_share"]].copy()
    a_csv["population"] = a_csv["population"].round(0)
    a_csv["value_nature"] = CALCULATED
    a_csv.to_csv(res_dir / "zone_axes_anchors.csv", index=False)
    i, j = np.triu_indices(Z, 1)
    la, lb = np.where(relie[i, j], P[i, j], i), np.where(relie[i, j], P[j, i], j)      # sans axe : les localités principales sont nommées
    nom_riv = lambda a, b: " ; ".join(libelles[r[r < len(libelles)]]) if (r := rivieres_de(a, b)) is not None and len(r) else ""      # noqa: E731
    noms_l, parts_l = util["village_name"].to_numpy(), util["component_population_share"].to_numpy()
    paires = pd.DataFrame({
        "zs_id_a": ancres["zs_id"].to_numpy()[i], "zs_name_a": ancres["zs_name"].to_numpy()[i], "province_a": ancres["province_name"].to_numpy()[i], "locality_a": noms_l[la],
        "zs_id_b": ancres["zs_id"].to_numpy()[j], "zs_name_b": ancres["zs_name"].to_numpy()[j], "province_b": ancres["province_name"].to_numpy()[j], "locality_b": noms_l[lb],
        "connected": relie[i, j], "fallback_a": repli[i, j], "fallback_b": repli[j, i], "population_share_a": parts_l[la], "population_share_b": parts_l[lb],
        "km": np.round(S["km"][i, j], 1), "travel_minutes": np.round(S["minutes"][i, j], 1),
        "bridges": np.where(relie[i, j], S["bridges"][i, j], -1), "rivers": np.where(relie[i, j], S["rivers"][i, j], -1), "river_crossings": np.where(relie[i, j], S["crossings"][i, j], -1),
        "crossings_on_bridge": np.where(relie[i, j], S["crossings_on_bridge"][i, j], -1), "imputed_time_km": np.round(S["imputed_km"][i, j], 1),
        "river_names": [nom_riv(a, b) for a, b in zip(i, j)]})
    for c in ("bridges", "rivers", "river_crossings", "crossings_on_bridge"):
        paires[c] = paires[c].astype("Int64").where(paires["connected"])          # non relié : manquant, jamais zéro
    paires["value_nature"] = np.where(paires["connected"], CALCULATED, MISSING)
    paires.to_csv(res_dir / "zone_axes.csv", index=False)

    ecart = np.nanmax(np.abs(S["km"] - S["km"].T)) if relie.any() else 0.0
    km = S["km"][i, j][relie[i, j]]
    changes = ancres[~ancres["most_populated"]]
    atteintes = relie.sum(axis=1)
    hors = [{"zone": r.zs_name, "province": r.province_name, "locality": r.village_name, "zones_reached": int(atteintes[k])}
            for k, r in enumerate(ancres.itertuples()) if not r.in_main_component]
    en_repli = repli[i, j] | repli[j, i]
    petite = np.minimum(parts_l[la], parts_l[lb])
    rapport = {
        "generated_at": now_iso(),
        "anchors": {"rule": "localité la plus peuplée de la zone, parmi celles rattachées au morceau de réseau qui dessert le plus d'habitants de la zone", "zones": int(Z),
                    "not_the_most_populated": [{"zone": r.zs_name, "province": r.province_name, "retained": r.village_name, "most_populated": r.most_populated_name,
                                                "share_of_zone_population_on_retained_piece": float(r.component_population_share)} for r in changes.itertuples()],
                    "outside_main_component": int((~ancres["in_main_component"]).sum()), "outside_main_component_zones": hors},
        "fallback": {"rule": "quand les localités principales de deux zones ne sont pas sur le même morceau de réseau, l'axe relie, sur le morceau commun aux deux zones qui "
                             "dessert la plus grande part d'habitants de la zone la moins bien servie, la localité la plus peuplée de chaque zone",
                     "localities": int(nU - Z), "zones_with_fallback_locality": int(len(np.unique(zone_de[Z:]))), "pairs": int(en_repli.sum()),
                     "pairs_where_a_locality_serves_under_1_percent": int((en_repli & (petite < 0.01)).sum()),
                     "pairs_where_a_locality_serves_under_10_percent": int((en_repli & (petite < 0.10)).sum())},
        "pairs": {"total": int(len(i)), "connected": int(relie[i, j].sum()), "connected_between_main_localities": int((relie[i, j] & ~en_repli).sum()),
                  "connected_by_fallback": int(en_repli.sum()), "not_connected": int((~relie[i, j]).sum()),
                  "km_median": round(float(np.median(km)), 1) if len(km) else None, "km_max": round(float(km.max()), 1) if len(km) else None,
                  "hours_median": round(float(np.median(S["minutes"][i, j][relie[i, j]])) / 60, 1) if len(km) else None,
                  "with_bridge": int((S["bridges"][i, j] > 0).sum()), "with_river": int((S["rivers"][i, j] > 0).sum()),
                  "with_crossing_off_bridge": int((S["crossings"][i, j] > S["crossings_on_bridge"][i, j]).sum()),
                  "bridges_max": int(S["bridges"].max()), "rivers_max": int(S["rivers"].max()),
                  "max_asymmetry_km": round(float(ecart), 3)},
        "network": {"bridge_edges": int(pont.sum()), "edge_river_pairs": int(len(crois["edge"])), "river_crossings": int(crois["count"].sum()),
                    "crossings_on_bridge_edges": int(crois["count"][pont[crois["edge"]]].sum()), "imputed_time_edges": int(couts["imputed"].sum()),
                    # tronçons des localités, parcourus en partie : leurs ponts et rivières ne sont pas comptés ; ce nombre dit combien sont concernés
                    "anchor_edges_with_bridge_or_river": int((pont[ae] | np.isin(ae, crois["edge"])).sum())},
        "drawing": {"lines": int(len(L)), "points": int(decal[-1]), "nodes": int(len(sq["nodes"])), "used_edges": int(calc["used"].sum()), "tree_entries": int(bornes[-1]),
                    "simplify_tolerance_deg": float(cfg.get("simplify_tolerance_deg", 0.0003))},
        "method": ["Une localité par zone : la plus peuplée (voir anchors.rule), à son point d'accroche sur le réseau ; aucun centroïde.",
                   "Si les localités de deux zones ne sont reliées par aucune route, repli sur la localité la plus peuplée de chaque zone qui est reliée à l'autre (voir fallback.rule) ; la paire le signale.",
                   "Axe : chemin le plus rapide d'après le temps de parcours des tronçons (surface de friction ; tronçon sans temps : vitesse médiane de sa province et de sa classe).",
                   "Distance parcourue : longueur de ce chemin. Ponts : voies portant l'attribut bridge, des tronçons de pont qui se suivent comptant pour un. Rivières : lignes de type river coupées par le chemin."],
        "limits": LIMITS, "outputs": ["zone_axes.csv", "zone_axes_anchors.csv", "zone_axes.npz"]}
    (res_dir / "zone_axes_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    if log:
        log.info(f"Axes : {rapport['pairs']['connected']} paires reliées sur {rapport['pairs']['total']}, dont {rapport['pairs']['connected_by_fallback']} par une localité de repli ; "
                 f"distance médiane {rapport['pairs']['km_median']} km ; tracés : {len(L)} lignes, {int(decal[-1])} points")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : axe routier le plus court entre zones de santé (distance parcourue, temps, ponts, rivières)").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.network", settings.logs, prefix="zone_axes")
    try:
        config = dict(load_yaml("network.yaml"))
        reglages = dict(config.get("zone_axes") or {})
        reglages.setdefault("min_edges_for_median", ((load_yaml("mobility.yaml").get("flow_assignment") or {}).get("min_edges_for_median", 30)))      # même temps de parcours que l'affectation des flux
        config["zone_axes"] = reglages
        run(settings, config, log=log)
    except AxisError as e:
        log.error(f"Calcul impossible : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
