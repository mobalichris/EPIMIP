"""Affectation des flux de mobilité observés au réseau routier : volume de personnes par tronçon.

Les flux publiés entre zones de santé (matrice de référence, config/mobility.yaml) sont portés sur le réseau :

1. le flux d'une paire de zones est réparti entre leurs villages au prorata de la population
   (flux village a -> village b = flux zone i -> zone j × part de a dans i × part de b dans j) ;
   aucun centroïde : chaque village part de son point d'accroche réel sur le réseau ;
2. chaque paire de villages emprunte le chemin le plus rapide (temps de parcours des tronçons) ;
3. le flux d'un tronçon est la somme des flux des chemins qui l'empruntent, les deux sens réunis.

Trois grandeurs restent séparées : le temps de parcours (coût, edge_weights), la population rattachée
(poids structurel, edge_weights) et le flux (ce module, edge_flows.npz).

Ce qui n'est pas affecté est compté, jamais effacé : part de la population dans des villages non rattachables
ou dans des aires sans village, villages situés sur des morceaux de réseau non reliés entre eux, flux dont une
zone est hors du périmètre. Les cellules non publiées de la matrice ne sont pas remplacées : les flux affectés
sont des minimums.

Nature des valeurs : « estimee » (flux observés entre zones, répartition et itinéraires calculés).

Utilisation, depuis la racine du projet :  python -m src.mobility.flow_assignment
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

from src.utils.config import Settings, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso

ATTACHED = "rattache"
OBSERVED = "observee"
MIN_COST = 1e-9            # minutes : un tronçon de longueur nulle garde un coût strictement positif
POINT_TOLERANCE_M = 0.05   # un village accroché à moins de 5 cm d'un nœud part de ce nœud


class AssignmentError(RuntimeError):
    """Affectation impossible (entrée absente, aucun flux publié, bibliothèque manquante)."""


# ---------------------------------------------------------------------------------------------- coût des tronçons
def impute_costs(time_min: np.ndarray, length_m: np.ndarray, class_code: np.ndarray, province_code: np.ndarray, min_edges: int = 30) -> dict:
    """Coût de routage de chaque tronçon, en minutes.

    Un tronçon sans temps de parcours (hors du raster de friction) reçoit le temps que donne la vitesse médiane des
    tronçons de même province et de même classe ; à défaut (moins de `min_edges` tronçons connus), celle de sa classe,
    puis celle de l'ensemble du réseau. Ces tronçons sont marqués « imputés » : leur temps reste manquant ailleurs.
    """
    t, m = np.asarray(time_min, dtype=float), np.asarray(length_m, dtype=float)
    connu = np.isfinite(t) & (t > 0) & (m > 0)
    if not connu.any():
        raise AssignmentError("aucun tronçon n'a de temps de parcours : lancer d'abord python -m src.network.edge_weights")
    table = pd.DataFrame({"p": np.asarray(province_code)[connu], "c": np.asarray(class_code)[connu], "v": m[connu] / t[connu]})
    par_pc = table.groupby(["p", "c"])["v"].agg(["median", "size"])
    par_c = table.groupby("c")["v"].agg(["median", "size"])
    ensemble = float(table["v"].median())
    cout, impute = np.where(connu, t, np.nan), ~connu & (m > 0)
    niveau = np.zeros(len(t), dtype=np.int8)                       # 0 : temps connu ; 1 : province et classe ; 2 : classe ; 3 : ensemble
    if impute.any():
        i = np.nonzero(impute)[0]
        cles = pd.MultiIndex.from_arrays([np.asarray(province_code)[i], np.asarray(class_code)[i]])
        v1 = par_pc["median"].where(par_pc["size"] >= min_edges).reindex(cles).to_numpy()
        v2 = par_c["median"].where(par_c["size"] >= min_edges).reindex(np.asarray(class_code)[i]).to_numpy()
        vitesse = np.where(np.isfinite(v1), v1, np.where(np.isfinite(v2), v2, ensemble))
        niveau[i] = np.where(np.isfinite(v1), 1, np.where(np.isfinite(v2), 2, 3))
        cout[i] = m[i] / vitesse
    cout = np.maximum(np.nan_to_num(cout, nan=0.0), MIN_COST)      # longueur nulle : coût minimal
    return {"cost": cout, "imputed": impute, "level": niveau, "overall_speed_m_per_min": ensemble}


# ---------------------------------------------------------------------------------------------- graphe de routage
def split_edges(u: np.ndarray, v: np.ndarray, cost: np.ndarray, length_m: np.ndarray, n_nodes: int, edge: np.ndarray, offset_m: np.ndarray) -> dict:
    """Coupe les tronçons aux points d'accroche des villages.

    `edge` et `offset_m` : tronçon de chaque village et distance, le long du tracé, depuis le nœud u du tronçon.
    Renvoie les morceaux (a, b, cost, length_m, parent) et le nœud de chaque village (un nœud existant si le village
    est accroché à une extrémité, un nœud nouveau sinon ; deux villages accrochés au même point partagent leur nœud).
    """
    u, v, edge = np.asarray(u, dtype=np.int64), np.asarray(v, dtype=np.int64), np.asarray(edge, dtype=np.int64)
    cost, length_m = np.asarray(cost, dtype=float), np.asarray(length_m, dtype=float)
    longueur = length_m[edge]
    o = np.clip(np.asarray(offset_m, dtype=float), 0.0, longueur)
    en_u = o <= POINT_TOLERANCE_M
    en_v = (o >= longueur - POINT_TOLERANCE_M) & ~en_u
    dedans = ~(en_u | en_v)
    noeud = np.where(en_u, u[edge], np.where(en_v, v[edge], -1))
    points, inverse = np.unique(np.column_stack([edge[dedans], np.round(o[dedans], 1)]), axis=0, return_inverse=True)   # triés par tronçon puis par distance
    pe, po = points[:, 0].astype(np.int64), points[:, 1]
    nouveau = n_nodes + np.arange(len(pe), dtype=np.int64)
    noeud[dedans] = nouveau[np.asarray(inverse).ravel()]
    premier = np.ones(len(pe), dtype=bool)
    premier[1:] = pe[1:] != pe[:-1]
    dernier = np.ones(len(pe), dtype=bool)
    dernier[:-1] = pe[1:] != pe[:-1]
    avant = np.where(premier, u[pe], np.roll(nouveau, 1))          # le premier point d'un tronçon part du nœud u, les suivants du point précédent
    o_avant = np.where(premier, 0.0, np.roll(po, 1))
    sa, sb = np.concatenate([avant, nouveau[dernier]]), np.concatenate([nouveau, v[pe[dernier]]])
    sl = np.concatenate([po - o_avant, length_m[pe[dernier]] - po[dernier]])
    sp = np.concatenate([pe, pe[dernier]])
    sc = cost[sp] * sl / length_m[sp]
    coupe = np.zeros(len(u), dtype=bool)
    coupe[pe] = True
    entier = np.nonzero(~coupe)[0]
    return {"a": np.concatenate([u[entier], sa]), "b": np.concatenate([v[entier], sb]), "cost": np.maximum(np.concatenate([cost[entier], sc]), MIN_COST),
            "length_m": np.concatenate([length_m[entier], sl]), "parent": np.concatenate([entier, sp]), "n_nodes": int(n_nodes + len(pe)), "village_node": noeud}


def reduce_graph(n_nodes: int, a: np.ndarray, b: np.ndarray, cost: np.ndarray, anchor: np.ndarray) -> dict:
    """Graphe équivalent, plus petit, pour chercher les chemins entre les nœuds d'ancrage (`anchor`, booléen par nœud).

    - une boucle sur un nœud, ou le plus coûteux de deux morceaux reliant les mêmes nœuds, n'est sur aucun plus court chemin ;
    - une impasse sans point d'ancrage n'est sur aucun chemin entre deux points d'ancrage ;
    - une suite de morceaux reliés par des nœuds de degré 2 sans ancrage se parcourt d'un bout à l'autre : elle devient une arête.

    Renvoie les arêtes (ca, cb, ccost), le rang de chaque nœud gardé (node_index, -1 sinon) et, pour chaque morceau
    d'entrée, l'arête qui le porte (chain, -1 s'il n'est sur aucun plus court chemin).
    """
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    a, b, cost = np.asarray(a, dtype=np.int64), np.asarray(b, dtype=np.int64), np.asarray(cost, dtype=float)
    m = len(a)
    bas, haut = np.minimum(a, b), np.maximum(a, b)
    ordre = np.lexsort((cost, haut, bas))
    ordre = ordre[a[ordre] != b[ordre]]
    garde = np.ones(len(ordre), dtype=bool)
    garde[1:] = (bas[ordre][1:] != bas[ordre][:-1]) | (haut[ordre][1:] != haut[ordre][:-1])
    vivant = np.zeros(m, dtype=bool)
    vivant[ordre[garde]] = True
    while True:                                                    # impasses sans ancrage, de proche en proche
        degre = np.bincount(a[vivant], minlength=n_nodes) + np.bincount(b[vivant], minlength=n_nodes)
        feuille = (degre == 1) & ~anchor
        retire = vivant & (feuille[a] | feuille[b])
        if not retire.any():
            break
        vivant &= ~retire
    passage = (degre == 2) & ~anchor
    idx = np.nonzero(vivant)[0]
    ea, eb, k = a[idx], b[idx], len(idx)
    bouts, rangs = np.concatenate([ea, eb]), np.concatenate([np.arange(k), np.arange(k)])
    choix = passage[bouts]
    tri = np.argsort(bouts[choix], kind="stable")
    paires = rangs[choix][tri]                                     # chaque nœud de passage apparaît exactement deux fois de suite
    n_chaines, chaine = connected_components(sparse.coo_matrix((np.ones(len(paires) // 2), (paires[0::2], paires[1::2])), shape=(k, k)), directed=False)
    ccost = np.bincount(chaine, weights=cost[idx], minlength=n_chaines)
    fixes = ~passage[bouts]
    ext_noeud, ext_chaine = bouts[fixes], np.concatenate([chaine, chaine])[fixes]
    tri = np.argsort(ext_chaine, kind="stable")
    ext_noeud, ext_chaine = ext_noeud[tri], ext_chaine[tri]
    nombre = np.bincount(ext_chaine, minlength=n_chaines)
    debut = np.concatenate([[0], np.cumsum(nombre)])[:-1]
    valide = nombre == 2                                           # 0 : anneau isolé ; 2 : chaîne entre deux nœuds gardés
    ca, cb = np.full(n_chaines, -1, dtype=np.int64), np.full(n_chaines, -1, dtype=np.int64)
    ca[valide], cb[valide] = ext_noeud[debut[valide]], ext_noeud[debut[valide] + 1]
    valide &= ca != cb                                             # chaîne qui revient à son point de départ
    bas, haut = np.minimum(ca, cb), np.maximum(ca, cb)
    ordre = np.lexsort((ccost, haut, bas))
    ordre = ordre[valide[ordre]]
    garde = np.ones(len(ordre), dtype=bool)
    garde[1:] = (bas[ordre][1:] != bas[ordre][:-1]) | (haut[ordre][1:] != haut[ordre][:-1])
    retenues = ordre[garde]
    rang_chaine = np.full(n_chaines, -1, dtype=np.int64)
    rang_chaine[retenues] = np.arange(len(retenues))
    utile = np.asarray(anchor, dtype=bool).copy()
    utile[ca[retenues]] = True
    utile[cb[retenues]] = True
    node_index = np.full(n_nodes, -1, dtype=np.int64)
    node_index[utile] = np.arange(int(utile.sum()))
    chain = np.full(m, -1, dtype=np.int64)
    chain[idx] = rang_chaine[chaine]
    return {"ca": node_index[ca[retenues]], "cb": node_index[cb[retenues]], "ccost": ccost[retenues], "node_index": node_index, "chain": chain, "n_nodes": int(utile.sum())}


def ancestors(pred: np.ndarray, start: np.ndarray) -> np.ndarray:
    """Nœuds situés sur le chemin d'au moins un nœud de `start` vers la racine d'un arbre de plus courts chemins (start compris), triés.

    `pred` : parent de chaque nœud, négatif à la racine et hors d'atteinte. Marquage par doublement : à chaque tour,
    chaque nœud marqué marque son ancêtre situé 1, 2, 4, 8… arêtes plus haut.
    """
    n = len(pred)
    ancetre = np.append(np.where(pred >= 0, pred, n), n).astype(np.int64)      # n : puits au-delà de la racine
    marque = np.zeros(n + 1, dtype=bool)
    marque[start] = True
    actifs = np.unique(start)
    while True:
        haut = ancetre[actifs]
        haut = haut[haut != n]
        if not len(haut):
            break
        marque[haut] = True
        actifs = np.flatnonzero(marque[:n])
        ancetre = ancetre[ancetre]
    return np.flatnonzero(marque[:n])


def subtree_sums_by_column(pred: np.ndarray, dist: np.ndarray, nodes: np.ndarray, columns: np.ndarray, weights: np.ndarray, n_columns: int) -> tuple:
    """Pour chaque arête de l'arbre et chaque colonne, somme des poids situés en aval de l'arête.

    Des poids (`weights`) sont posés sur des nœuds (`nodes`), chacun dans une colonne (`columns` : ici, la zone d'arrivée).
    Renvoie (nœud aval de l'arête, colonne, somme) pour les seules sommes non nulles : la valeur portée par l'arête
    (pred[nœud], nœud) est ce qui, dans cette colonne, passe par elle pour rejoindre la racine. L'arbre est d'abord réduit
    aux ancêtres des nœuds pesés ; les sommes s'obtiennent alors par une résolution triangulaire, les enfants avant les parents.
    """
    from scipy import sparse
    from scipy.sparse.linalg import spsolve_triangular

    vide = (np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64), np.zeros(0))
    if not len(nodes):
        return vide
    utiles = ancestors(pred, nodes)
    parent = pred[utiles]
    enfant = parent >= 0
    if not enfant.any():
        return vide
    position = np.full(len(pred), -1, dtype=np.int64)
    position[utiles] = np.arange(len(utiles))
    ordre = np.argsort(-dist[utiles], kind="stable")                       # du plus loin au plus proche de la racine : les enfants d'abord
    rang = np.empty(len(utiles), dtype=np.int64)
    rang[ordre] = np.arange(len(utiles))
    k = len(utiles)
    systeme = sparse.csr_matrix((np.concatenate([np.ones(k), -np.ones(int(enfant.sum()))]),
                                 (np.concatenate([rang, rang[position[parent[enfant]]]]), np.concatenate([rang, rang[enfant]]))), shape=(k, k))
    second = np.zeros((k, n_columns))
    np.add.at(second, (rang[position[nodes]], columns), weights)
    sommes = spsolve_triangular(systeme, second, lower=True)
    sommes = sommes.reshape(k, n_columns)[rang[enfant]]
    ligne, colonne = np.nonzero(sommes)
    return utiles[enfant][ligne], colonne.astype(np.int64), sommes[ligne, colonne]


# ---------------------------------------------------------------------------------------------- affectation
_ETAT: dict = {}


def _charger(chemin: str) -> None:
    """Initialise un processus de calcul : graphe de routage et demandes, lus dans le fichier préparé."""
    from scipy import sparse

    with np.load(chemin, allow_pickle=False) as z:
        d = {k: z[k] for k in z.files}
    n = int(d["n_nodes"])
    _ETAT.clear()
    _ETAT.update(
        n=n, m=len(d["cle"]), cle=d["cle"], lot=int(d["lot"]), dossier=str(d["dossier"]),
        graphe=sparse.csr_matrix((d["g_data"], d["g_indices"], d["g_indptr"]), shape=(n, n)),
        poids=sparse.csr_matrix((d["w_data"], d["w_indices"], d["w_indptr"]), shape=(len(d["volume"]), n)),
        volume=d["volume"], src_debut=d["src_debut"], src_noeud=d["src_noeud"], src_part=d["src_part"])


def _somme_par_cle(cle: np.ndarray, valeur: np.ndarray) -> tuple:
    """Clés distinctes, triées, et somme des valeurs de chacune."""
    if not len(cle):
        return cle, valeur
    uniques, inverse = np.unique(cle, return_inverse=True)
    return uniques, np.bincount(inverse, weights=valeur, minlength=len(uniques))


def _zone(i: int) -> dict:
    """Part de chaque paire (zone i, zone partenaire) qui emprunte chaque arête, vue depuis les villages de la zone i.

    Une recherche de chemins par point de départ. Pour une zone partenaire j et une arête, la valeur est la part des
    couples (village de i, village de j), pondérés par leurs populations, dont le chemin passe par l'arête.
    """
    from scipy.sparse.csgraph import dijkstra

    e = _ETAT
    cible = Path(e["dossier"]) / f"zone_{i}.npz"
    if cible.exists():
        with np.load(cible, allow_pickle=False) as z:
            return {"zone": i, "sources": int(z["sources"]), "seconds": float(z["seconds"]), "repris": True}
    t0 = time.time()
    n, m, poids = e["n"], e["m"], e["poids"]
    noeuds, parts = e["src_noeud"][e["src_debut"][i]:e["src_debut"][i + 1]], e["src_part"][e["src_debut"][i]:e["src_debut"][i + 1]]
    partenaires = np.nonzero(e["volume"][i] > 0)[0]
    k = len(partenaires)
    bornes = [(poids.indptr[j], poids.indptr[j + 1]) for j in partenaires]
    d_noeud = np.concatenate([poids.indices[a:b] for a, b in bornes]).astype(np.int64) if k else np.zeros(0, dtype=np.int64)     # villages des zones partenaires
    d_colonne = np.concatenate([np.full(b - a, c, dtype=np.int64) for c, (a, b) in enumerate(bornes)]) if k else np.zeros(0, dtype=np.int64)
    d_poids = np.concatenate([poids.data[a:b] for a, b in bornes]) if k else np.zeros(0)                                         # part du village dans la population de sa zone
    cle, valeur = np.zeros(0, dtype=np.int64), np.zeros(0)
    masse, minutes = np.zeros(k), np.zeros(k)                      # par zone partenaire : part des couples reliés, et temps de trajet cumulé
    if len(d_noeud):
        for debut in range(0, len(noeuds), e["lot"]):
            lot = noeuds[debut:debut + e["lot"]]
            distance, parent = dijkstra(e["graphe"], directed=True, indices=lot, return_predecessors=True)
            cles, valeurs = [cle], [valeur]
            for r in range(len(lot)):
                part = float(parts[debut + r])
                relie = np.isfinite(distance[r][d_noeud])
                masse += part * np.bincount(d_colonne[relie], weights=d_poids[relie], minlength=k)
                minutes += part * np.bincount(d_colonne[relie], weights=d_poids[relie] * distance[r][d_noeud[relie]], minlength=k)
                aval, colonne, somme = subtree_sums_by_column(parent[r], distance[r], d_noeud[relie], d_colonne[relie], d_poids[relie], k)
                amont = parent[r][aval].astype(np.int64)
                arete = np.searchsorted(e["cle"], np.minimum(aval, amont) * n + np.maximum(aval, amont))
                cles.append(colonne * m + arete)
                valeurs.append(part * somme)
            cle, valeur = _somme_par_cle(np.concatenate(cles), np.concatenate(valeurs))
    secondes = time.time() - t0
    provisoire = cible.with_suffix(".tmp.npz")
    np.savez(provisoire, partners=partenaires.astype(np.int32), key=cle, val=valeur, mass=masse, minutes=minutes, sources=len(noeuds), seconds=secondes)
    os.replace(provisoire, cible)
    return {"zone": i, "sources": int(len(noeuds)), "seconds": secondes, "repris": False}


def assign_flows(u, v, cost, length_m, n_nodes: int, village_edge, village_offset_m, village_zone, village_share, pair_volume, edge_zone,
                 work_dir: Path, processes: int = 1, batch: int = 16, signature: str = "", progress=None) -> dict:
    """Affecte les flux entre zones au réseau.

    village_* : villages rattachés (tronçon, distance depuis le nœud u, rang de la zone, part de la population de la zone).
    pair_volume[i, j] : flux échangé entre les zones i et j, les deux sens réunis (symétrique, diagonale nulle).
    edge_zone : rang de la zone où se trouve chaque tronçon (-1 hors de toute zone).
    Renvoie, par tronçon : flow (flux, maximum le long du tronçon), flow_km (flux × kilomètres), flow_zone (part due aux
    flux qui partent de la zone du tronçon ou y arrivent ; manquant hors de toute zone) ; et le volume affecté par zone.
    """
    try:
        from scipy import sparse
        from scipy.sparse.csgraph import connected_components
    except ImportError as erreur:                                  # pragma: no cover
        raise AssignmentError("scipy est nécessaire au calcul des plus courts chemins (pip install scipy)") from erreur

    u, v = np.asarray(u, dtype=np.int64), np.asarray(v, dtype=np.int64)
    volume = np.asarray(pair_volume, dtype=float)
    n_zones, n_edges = len(volume), len(u)
    village_zone, village_share = np.asarray(village_zone, dtype=np.int64), np.asarray(village_share, dtype=float)
    echange = volume.sum(axis=1) > 0
    utile = (village_share > 0) & echange[village_zone]            # un village sans population, ou d'une zone sans flux publié, ne porte rien
    s = split_edges(u, v, cost, length_m, n_nodes, np.asarray(village_edge)[utile], np.asarray(village_offset_m)[utile])
    ancre = np.zeros(s["n_nodes"], dtype=bool)
    ancre[s["village_node"]] = True
    g = reduce_graph(s["n_nodes"], s["a"], s["b"], s["cost"], ancre)
    n, m = g["n_nodes"], len(g["ca"])
    noeud = g["node_index"][s["village_node"]]
    zone, part = village_zone[utile], village_share[utile]
    graphe = sparse.coo_matrix((np.concatenate([g["ccost"], g["ccost"]]), (np.concatenate([g["ca"], g["cb"]]), np.concatenate([g["cb"], g["ca"]]))), shape=(n, n)).tocsr()
    cle = np.minimum(g["ca"], g["cb"]) * n + np.maximum(g["ca"], g["cb"])
    tri = np.argsort(cle)
    poids = sparse.coo_matrix((part, (zone, noeud)), shape=(n_zones, n)).tocsr()
    poids.sum_duplicates()
    sources = pd.DataFrame({"z": zone, "n": noeud, "p": part}).groupby(["z", "n"], as_index=False)["p"].sum().sort_values(["z", "n"])
    src_debut = np.concatenate([[0], np.cumsum(np.bincount(sources["z"].to_numpy(), minlength=n_zones))])

    # volume attendu : deux villages s'échangent leur flux s'ils sont sur le même morceau de réseau
    n_comp, comp = connected_components(graphe, directed=False)
    part_comp = sparse.coo_matrix((part, (zone, comp[noeud])), shape=(n_zones, n_comp)).tocsr()
    relie = np.asarray((part_comp @ part_comp.T).todense())        # relie[i, j] : part des couples de villages des zones i et j reliés par le réseau
    part_zone = np.bincount(zone, weights=part, minlength=n_zones)

    work_dir = Path(work_dir)
    marque = hashlib.sha256((signature + f"|{n}|{m}|{float(g['ccost'].sum()):.6f}|{float(volume.sum()):.6f}|{float(part.sum()):.9f}").encode()).hexdigest()[:16]
    temoin = work_dir / "signature.txt"
    if work_dir.exists() and (not temoin.exists() or temoin.read_text(encoding="utf-8") != marque):
        shutil.rmtree(work_dir)                                    # calcul précédent fait sur d'autres données : on repart de zéro
    work_dir.mkdir(parents=True, exist_ok=True)
    temoin.write_text(marque, encoding="utf-8")
    prepare = work_dir / "routage.npz"
    np.savez(prepare, n_nodes=n, cle=cle[tri], lot=batch, dossier=str(work_dir), g_data=graphe.data, g_indices=graphe.indices, g_indptr=graphe.indptr,
             w_data=poids.data, w_indices=poids.indices, w_indptr=poids.indptr, volume=volume, src_debut=src_debut,
             src_noeud=sources["n"].to_numpy(dtype=np.int64), src_part=sources["p"].to_numpy(dtype=float))

    taches = [int(i) for i in np.argsort(-np.diff(src_debut), kind="stable") if src_debut[i + 1] > src_debut[i] and echange[i]]
    total, fait, resultats = int(sum(src_debut[i + 1] - src_debut[i] for i in taches)), 0, {}
    debut = time.time()

    def note(r):
        nonlocal fait
        resultats[r["zone"]] = r
        fait += r["sources"]
        if progress:
            progress(fait, total, time.time() - debut)

    if processes <= 1 or len(taches) <= 1:
        _charger(str(prepare))
        for i in taches:
            note(_zone(i))
    else:
        with multiprocessing.get_context("spawn").Pool(processes, initializer=_charger, initargs=(str(prepare),)) as bassin:
            for r in bassin.imap_unordered(_zone, taches):
                note(r)

    # rassemblement : flux total (chaque paire de zones est portée une fois depuis chacune de ses deux zones) et flux propre à chaque zone
    rang = np.empty(m, dtype=np.int64)
    rang[tri] = np.arange(m)                                       # rang de chaque arête dans la liste triée des clés
    chaine = np.where(g["chain"] >= 0, rang[np.clip(g["chain"], 0, None)], -1)     # arête (dans l'ordre des clés) qui porte chaque morceau
    porte = chaine >= 0
    parent = s["parent"]
    total_arete = np.zeros(m)
    edge_zone = np.asarray(edge_zone, dtype=np.int64)
    calculee = np.zeros(n_zones + 1, dtype=bool)                   # zones dont les échanges ont été portés sur le réseau (la dernière case sert aux tronçons hors zone)
    calculee[taches] = True
    flow_zone = np.where(calculee[edge_zone], 0.0, np.nan)         # manquant hors de toute zone et dans une zone sans flux publié
    flow_zone_km = flow_zone.copy()
    zone_morceau = edge_zone[parent]
    ordre = np.argsort(zone_morceau, kind="stable")
    bornes = np.searchsorted(zone_morceau[ordre], np.arange(n_zones + 1))
    cotes, masse, minutes = {}, np.zeros((n_zones, n_zones)), np.zeros((n_zones, n_zones))
    for i in taches:
        with np.load(work_dir / f"zone_{i}.npz", allow_pickle=False) as z:
            partenaires, cle_i, val_i = z["partners"].astype(np.int64), z["key"], z["val"]
            masse[i, partenaires], minutes[i, partenaires] = z["mass"], z["minutes"]
        colonne, arete = cle_i // m, cle_i % m
        coupes = np.searchsorted(colonne, np.arange(len(partenaires) + 1))
        for c, j in enumerate(partenaires):                         # part de la paire (i, j) sur chaque arête, vue depuis les villages de i
            cotes[(i, int(j))] = (arete[coupes[c]:coupes[c + 1]], val_i[coupes[c]:coupes[c + 1]])
        dense = np.bincount(arete, weights=val_i * volume[i, partenaires][colonne], minlength=m)       # flux qui partent de la zone i ou y arrivent
        total_arete += dense
        locaux = ordre[bornes[i]:bornes[i + 1]]
        locaux = locaux[porte[locaux]]
        if len(locaux):
            propre = dense[chaine[locaux]]
            np.maximum.at(flow_zone, parent[locaux], propre)
            np.add.at(flow_zone_km, parent[locaux], propre * s["length_m"][locaux] / 1000.0)
    total_arete /= 2.0
    flux_morceau = np.where(porte, total_arete[np.clip(chaine, 0, None)], 0.0)
    flow = np.zeros(n_edges)
    np.maximum.at(flow, parent, flux_morceau)
    flow_km = np.bincount(parent, weights=flux_morceau * s["length_m"] / 1000.0, minlength=n_edges)
    flow_min = np.bincount(parent, weights=flux_morceau * s["cost"], minlength=n_edges)
    affecte_zone = (volume * masse).sum(axis=1)

    # ---- paires de zones : part du flux de la paire sur chaque arête (moyenne des deux côtés), temps et distance moyens
    utilisees = np.nonzero(total_arete > 0)[0]                      # arêtes du graphe de routage qui portent un flux
    rang_utile = np.full(m, -1, dtype=np.int64)
    rang_utile[utilisees] = np.arange(len(utilisees))
    morceaux = np.nonzero(porte)[0]
    morceaux = morceaux[rang_utile[chaine[morceaux]] >= 0]
    km_arete = np.bincount(rang_utile[chaine[morceaux]], weights=s["length_m"][morceaux] / 1000.0, minlength=len(utilisees))
    couples = np.unique(np.stack([rang_utile[chaine[morceaux]], parent[morceaux]], axis=1), axis=0) if len(morceaux) else np.zeros((0, 2), dtype=np.int64)   # arête de routage -> tronçons du réseau
    p_i, p_j, p_debut, p_arete, p_part = [], [], [0], [], []
    for i in range(n_zones):
        for j in range(i + 1, n_zones):
            if volume[i, j] <= 0 or ((i, j) not in cotes and (j, i) not in cotes):
                continue
            a, b = cotes.get((i, j), (np.zeros(0, dtype=np.int64), np.zeros(0))), cotes.get((j, i), (np.zeros(0, dtype=np.int64), np.zeros(0)))
            aretes, parts_paire = _somme_par_cle(np.concatenate([a[0], b[0]]), np.concatenate([a[1], b[1]]) / 2.0)
            p_i.append(i), p_j.append(j)
            p_arete.append(rang_utile[aretes]), p_part.append(parts_paire)
            p_debut.append(p_debut[-1] + len(aretes))
    p_i, p_j = np.array(p_i, dtype=np.int64), np.array(p_j, dtype=np.int64)
    p_arete = np.concatenate(p_arete) if p_arete else np.zeros(0, dtype=np.int64)
    p_part = np.concatenate(p_part) if p_part else np.zeros(0)
    relie_paire = (masse[p_i, p_j] + masse[p_j, p_i]) / 2.0
    with np.errstate(invalid="ignore", divide="ignore"):
        minutes_paire = np.where(relie_paire > 0, (minutes[p_i, p_j] + minutes[p_j, p_i]) / (masse[p_i, p_j] + masse[p_j, p_i]), np.nan)
        km_cumule = np.bincount(np.repeat(np.arange(len(p_i)), np.diff(p_debut)), weights=p_part * km_arete[p_arete], minlength=len(p_i))
        km_paire = np.where(relie_paire > 0, km_cumule / np.where(relie_paire > 0, relie_paire, 1.0), np.nan)
    paires = {"zone_i": p_i, "zone_j": p_j, "start": np.array(p_debut, dtype=np.int64), "chain": p_arete.astype(np.int32), "share": p_part.astype(np.float32), "connected_share": relie_paire,
              "mean_minutes": minutes_paire, "mean_km": km_paire, "chain_km": km_arete, "chain_flow": total_arete[utilisees],
              "chain_edge_chain": couples[:, 0].astype(np.int32), "chain_edge_edge": couples[:, 1].astype(np.int32)}
    return {"flow": flow, "flow_km": flow_km, "flow_minutes": flow_min, "flow_zone": np.minimum(flow_zone, flow), "flow_zone_km": np.minimum(flow_zone_km, flow_km), "routed_by_zone": affecte_zone,
            "expected_by_zone": (volume * relie).sum(axis=1), "connected_share": relie, "share_by_zone": part_zone, "pairs": paires,
            "graph": {"pieces": int(len(s["a"])), "village_points": int(s["n_nodes"] - n_nodes), "routing_nodes": int(n), "routing_edges": int(m), "components_with_villages": int(len(np.unique(comp[noeud]))),
                      "sources": total, "zones_routed": len(taches), "seconds": round(time.time() - debut, 1), "seconds_by_source": round((time.time() - debut) / max(total, 1), 4)}}


# ---------------------------------------------------------------------------------------------- exécution sur les fichiers du projet
def _quantiles(valeurs: np.ndarray) -> dict | None:
    return {f"p{q}": round(float(np.quantile(valeurs, q / 100)), 1) for q in (50, 75, 90, 95, 99)} if len(valeurs) else None


def run(settings: Settings, config: dict, log=None) -> dict:
    cfg = config.get("flow_assignment") or {}
    reseau, mobilite, population = settings.processed / "networks", settings.processed / "mobility", settings.processed / "population"
    entrees = {"graphe": reseau / "road_graph.npz", "poids": reseau / "edge_weights.npz", "aires": reseau / "areas_simplified.json", "villages": reseau / "village_attachment.csv",
               "population_villages": population / "population_villages.csv", "population_zones": population / "population_zones.csv",
               "flux": mobilite / "observed_flows.csv", "rapport_flux": mobilite / "observed_flows_report.json"}
    manquants = [str(p.relative_to(settings.root)) for p in entrees.values() if not p.exists()]
    if manquants:
        raise AssignmentError("entrées absentes : " + ", ".join(manquants))

    with np.load(entrees["graphe"], allow_pickle=False) as z:
        g = {k: z[k] for k in ("u", "v", "length_m", "class_code", "classes", "province_code", "provinces", "node_lon")}
    with np.load(entrees["poids"], allow_pickle=False) as z:
        temps, aire = z["travel_time_min"].astype(float), z["area_index"]
    aires = json.loads(entrees["aires"].read_text(encoding="utf-8"))
    n_edges, n_nodes, km = len(g["u"]), len(g["node_lon"]), g["length_m"].astype(float) / 1000.0
    couts = impute_costs(temps, g["length_m"], g["class_code"], g["province_code"], int(cfg.get("min_edges_for_median", 30)))

    # zones et flux publiés de la matrice de référence
    zones = pd.read_csv(entrees["population_zones"], usecols=["zs_id", "zs_name", "province_name", "population"]).sort_values(["province_name", "zs_name"]).reset_index(drop=True)
    rang_zone = {z: i for i, z in enumerate(zones["zs_id"])}
    rapport_flux = json.loads(entrees["rapport_flux"].read_text(encoding="utf-8"))
    reference = (rapport_flux.get("reference") or {}).get("file")
    if not reference:
        raise AssignmentError("aucune matrice de référence (config/mobility.yaml, observed_flows.reference) : relancer python -m src.mobility.observed_flows")
    flux = pd.read_csv(entrees["flux"])
    flux = flux[(flux["source_file"] == reference) & (flux["value_nature"] == OBSERVED) & (flux["origin_label"] != flux["destination_label"])]
    dedans = flux["origin_zs_id"].isin(rang_zone) & flux["destination_zs_id"].isin(rang_zone)
    hors, flux = flux[~dedans], flux[dedans & (flux["origin_zs_id"] != flux["destination_zs_id"])]
    if flux.empty:
        raise AssignmentError(f"aucun flux publié entre deux zones du périmètre dans {reference}")
    n_zones = len(zones)
    sortant = np.zeros((n_zones, n_zones))
    np.add.at(sortant, (flux["origin_zs_id"].map(rang_zone).to_numpy(), flux["destination_zs_id"].map(rang_zone).to_numpy()), flux["flow"].to_numpy(dtype=float))
    volume = sortant + sortant.T

    # villages : part de la population de leur zone, point d'accroche
    villages = pd.read_csv(entrees["villages"], usecols=["village_id", "zs_id", "edge_id", "edge_offset_m", "attachment_status"])
    villages = villages.merge(pd.read_csv(entrees["population_villages"], usecols=["village_id", "population"]), on="village_id", how="left")
    villages = villages[villages["zs_id"].isin(rang_zone)]
    villages["z"] = villages["zs_id"].map(rang_zone)
    pop_zone = zones["population"].to_numpy(dtype=float)
    total_zone = pop_zone[villages["z"].to_numpy()]
    villages["part"] = np.divide(villages["population"].fillna(0.0).to_numpy(), total_zone, out=np.zeros(len(villages)), where=np.isfinite(total_zone) & (total_zone > 0))
    rattache = villages[(villages["attachment_status"] == ATTACHED) & villages["edge_id"].notna()]
    part_villages = np.bincount(villages["z"], weights=villages["part"], minlength=n_zones)
    part_rattachee = np.bincount(rattache["z"], weights=rattache["part"], minlength=n_zones)
    zone_aire = np.array([rang_zone.get(a.get("zs_id"), -1) for a in aires] + [-1], dtype=np.int64)
    zone_troncon = zone_aire[aire]                                 # l'indice -1 (hors de toute aire) tombe sur la dernière case

    processus = int(cfg.get("processes") or 0) or max(1, (os.cpu_count() or 1))
    if log:
        log.info(f"Matrice affectée : {reference} ; {len(flux)} flux publiés entre zones du périmètre, total {flux['flow'].sum():,.0f} ; "
                 f"{len(rattache):,} villages rattachés ; {processus} processus".replace(",", " "))
    dernier = [0.0]

    def avance(fait, total, secondes):
        if log and (secondes - dernier[0] >= 60 or fait == total):
            dernier[0] = secondes
            log.info(f"   {fait:,} points de départ traités sur {total:,} ({100 * fait / max(total, 1):.0f} %) en {secondes / 60:.1f} min".replace(",", " "))

    signature = "|".join(f"{p.name}:{p.stat().st_size}:{int(p.stat().st_mtime)}" for p in entrees.values()) + f"|{cfg.get('min_edges_for_median', 30)}"
    travail = mobilite / "flow_assignment_work"
    r = assign_flows(g["u"], g["v"], couts["cost"], g["length_m"], n_nodes, rattache["edge_id"].to_numpy(dtype=np.int64), rattache["edge_offset_m"].to_numpy(dtype=float),
                     rattache["z"].to_numpy(), rattache["part"].to_numpy(), volume, zone_troncon, travail, processes=processus, batch=int(cfg.get("batch", 16)),
                     signature=signature, progress=avance)
    shutil.rmtree(travail, ignore_errors=True)                     # fichiers de travail du calcul

    # ---- bilan des volumes : affecté, non affecté et pourquoi
    relie = r["connected_share"]
    publie = float(sortant.sum())
    affecte = float((sortant * relie).sum())
    non_relie = float((sortant * (np.outer(r["share_by_zone"], r["share_by_zone"]) - relie)).sum())
    sans_accroche = publie - affecte - non_relie
    controle = float(r["routed_by_zone"].sum() / 2.0)
    if abs(controle - affecte) > 1e-6 * max(publie, 1.0):
        raise AssignmentError(f"contrôle de conservation en échec : {controle:.3f} affecté par les chemins contre {affecte:.3f} attendu")

    flow, flow_km, flow_zone, flow_zone_km = r["flow"], r["flow_km"], r["flow_zone"], r["flow_zone_km"]
    # ---- paires de zones : itinéraires empruntés et part du flux de la paire sur chacun
    q = r["pairs"]
    sortie_ij, sortie_ji = sortant[q["zone_i"], q["zone_j"]], sortant[q["zone_j"], q["zone_i"]]
    np.savez_compressed(mobilite / "pair_flows.npz", zone_ids=zones["zs_id"].to_numpy(dtype=str), zone_i=q["zone_i"].astype(np.int32), zone_j=q["zone_j"].astype(np.int32), start=q["start"],
                        chain=q["chain"], share=q["share"], connected_share=q["connected_share"], mean_minutes=q["mean_minutes"], mean_km=q["mean_km"], flow_ij=sortie_ij, flow_ji=sortie_ji,
                        chain_km=q["chain_km"].astype(np.float32), chain_flow=q["chain_flow"].astype(np.float32), chain_edge_chain=q["chain_edge_chain"], chain_edge_edge=q["chain_edge_edge"])
    par_paire = pd.DataFrame({
        "zs_id_a": zones["zs_id"].to_numpy()[q["zone_i"]], "zs_name_a": zones["zs_name"].to_numpy()[q["zone_i"]], "province_a": zones["province_name"].to_numpy()[q["zone_i"]],
        "zs_id_b": zones["zs_id"].to_numpy()[q["zone_j"]], "zs_name_b": zones["zs_name"].to_numpy()[q["zone_j"]], "province_b": zones["province_name"].to_numpy()[q["zone_j"]],
        "flow_a_to_b": sortie_ij, "flow_b_to_a": sortie_ji, "connected_share": np.round(q["connected_share"], 4), "routed_a_to_b": np.round(sortie_ij * q["connected_share"], 1),
        "routed_b_to_a": np.round(sortie_ji * q["connected_share"], 1), "mean_travel_minutes": np.round(q["mean_minutes"], 1), "mean_km": np.round(q["mean_km"], 1),
        "routing_edges": np.diff(q["start"]), "value_nature": "estimee"})
    par_paire.to_csv(mobilite / "flow_assignment_by_pair.csv", index=False)
    np.savez_compressed(reseau / "edge_flows.npz", flow=flow.astype(np.float32), flow_km=flow_km.astype(np.float32), flow_zone=flow_zone.astype(np.float32),
                        flow_zone_km=flow_zone_km.astype(np.float32),
                        routing_time_min=couts["cost"].astype(np.float32), time_imputed=couts["imputed"])

    # ---- tableaux par aire, zone et province (tronçons situés dans l'unité)
    avec = flow > 0
    table = pd.DataFrame({"aire": aire, "km": km, "km_flux": np.where(avec, km, 0.0), "flow_km": flow_km, "flow": flow, "flow_km_zone": flow_zone_km})
    table = table[table["aire"] >= 0]
    somme_ou_manquant = lambda x: x.sum(min_count=1)               # une zone sans flux publié garde un flux propre manquant, pas zéro
    par_aire = table.groupby("aire").agg(edges=("km", "size"), km=("km", "sum"), km_with_flow=("km_flux", "sum"), flow_km=("flow_km", "sum"), flow_km_zone=("flow_km_zone", somme_ou_manquant),
                                         flow_max=("flow", "max"))
    par_aire = par_aire.reindex(range(len(aires)))
    infos = pd.DataFrame([{"as_id": a.get("as_id"), "as_name": a.get("as_name"), "zs_id": a.get("zs_id"), "zs_name": a.get("zs_name"), "province_name": a.get("province_name")} for a in aires])
    par_aire = pd.concat([infos, par_aire.reset_index(drop=True)], axis=1)
    par_aire["edges"] = par_aire["edges"].fillna(0).astype(int)
    for c in ("km", "km_with_flow", "flow_km"):
        par_aire[c] = par_aire[c].fillna(0.0).round(3)
    par_aire["flow_km_zone"] = par_aire["flow_km_zone"].round(3)
    par_aire["flow_max"] = par_aire["flow_max"].round(1)
    par_aire["transit_share"] = (1 - par_aire["flow_km_zone"] / par_aire["flow_km"]).where(par_aire["flow_km"] > 0).clip(lower=0).round(4)
    par_aire["value_nature"] = "estimee"
    par_aire.to_csv(mobilite / "flow_assignment_by_area.csv", index=False)

    cumul = par_aire.groupby("zs_id").agg(edges=("edges", "sum"), km=("km", "sum"), km_with_flow=("km_with_flow", "sum"), flow_km=("flow_km", "sum"), flow_km_zone=("flow_km_zone", somme_ou_manquant),
                                          flow_max=("flow_max", "max"))
    par_zone = zones[["zs_id", "zs_name", "province_name"]].copy()
    par_zone["has_published_flows"] = (volume.sum(axis=1) > 0)
    par_zone["published_out"], par_zone["published_in"] = sortant.sum(axis=1), sortant.sum(axis=0)
    par_zone["population_share_attached"] = np.round(part_rattachee, 4)
    par_zone["population_share_not_attachable"] = np.round(part_villages - part_rattachee, 4)
    par_zone["population_share_without_village"] = np.round(np.clip(1 - part_villages, 0, None), 4)
    par_zone["routed_out"], par_zone["routed_in"] = np.round((sortant * relie).sum(axis=1), 1), np.round((sortant * relie).sum(axis=0), 1)
    par_zone["routed_share"] = ((par_zone["routed_out"] + par_zone["routed_in"]) / (par_zone["published_out"] + par_zone["published_in"])).where(par_zone["has_published_flows"]).round(4)
    par_zone = par_zone.merge(cumul.reset_index(), on="zs_id", how="left")
    par_zone["transit_share"] = (1 - par_zone["flow_km_zone"] / par_zone["flow_km"]).where(par_zone["flow_km"] > 0).clip(lower=0).round(4)
    par_zone["value_nature"] = "estimee"
    par_zone.to_csv(mobilite / "flow_assignment_by_zone.csv", index=False)

    def par(codes, noms):
        sortie = {}
        for j, nom in enumerate(noms):
            c = codes == j
            sortie[str(nom)] = {"km": round(float(km[c].sum()), 1), "km_with_flow": round(float(km[c & avec].sum()), 1), "flow_km": round(float(flow_km[c].sum())),
                                "flow_max": round(float(flow[c].max()), 1) if c.any() else None, "km_time_imputed_with_flow": round(float(km[c & avec & couts["imputed"]].sum()), 1)}
        return sortie

    total_km = float(flow_km.sum())
    rapport = {
        "generated_at": now_iso(), "status": "calcule", "value_nature": "estimee",
        "matrix": {"file": reference, "period_label": (rapport_flux.get("reference") or {}).get("period_label"), "provider": rapport_flux.get("provider"), "measure": rapport_flux.get("measure"),
                   "orientation_status": (rapport_flux.get("orientation") or {}).get("status"), "redaction_threshold": rapport_flux.get("redaction_threshold")},
        "method": {"disaggregation": "flux zone-zone réparti entre villages rattachés au prorata de la population (part dans la population de la zone)",
                   "path": "chemin le plus rapide (temps de parcours des tronçons), tout le flux d'une paire de villages sur un seul chemin",
                   "direction": "les deux sens sont réunis sur chaque tronçon", "missing_time": "vitesse médiane des tronçons de même province et de même classe",
                   "edge_value": "flux le plus élevé rencontré le long du tronçon (un tronçon peut être coupé par le point d'accroche d'un village)"},
        "volumes": {"published_pairs": int(len(flux)), "published": round(publie, 1), "routed": round(affecte, 1), "routed_share": round(affecte / publie, 4),
                    "not_routed_no_anchor": round(sans_accroche, 1), "not_routed_disconnected": round(non_relie, 1),
                    "outside_perimeter_pairs": int(len(hors)), "outside_perimeter": round(float(hors["flow"].sum()), 1),
                    "zones_with_published_flows": int((volume.sum(axis=1) > 0).sum()), "zones": int(n_zones)},
        "villages": {"attached": int(len(rattache)), "attached_with_population": int((rattache["part"] > 0).sum()), "starting_points": r["graph"]["sources"],
                     "population_share_attached": round(float(rattache["population"].sum() / zones["population"].sum()), 4)},
        "routing_graph": r["graph"],
        "travel_time": {"edges_imputed": int(couts["imputed"].sum()), "km_imputed": round(float(km[couts["imputed"]].sum()), 1),
                        "share_of_flow_km_on_imputed": round(float(flow_km[couts["imputed"]].sum() / total_km), 4) if total_km else None,
                        "imputation_levels": {"province_et_classe": int((couts["level"] == 1).sum()), "classe": int((couts["level"] == 2).sum()), "ensemble": int((couts["level"] == 3).sum())}},
        "edges": {"total": int(n_edges), "with_flow": int(avec.sum()), "km_with_flow": round(float(km[avec].sum()), 1), "share_of_km_with_flow": round(float(km[avec].sum() / km.sum()), 4),
                  "flow_km": round(total_km), "flow_hours": round(float(r["flow_minutes"].sum()) / 60), "mean_trip_km": round(total_km / affecte, 1) if affecte else None,
                  "flow_max": round(float(flow.max()), 1), "flow_quantiles_among_loaded": _quantiles(flow[avec])},
        "by_province": par(g["province_code"], g["provinces"]), "by_class": par(g["class_code"], g["classes"]),
        "pairs": {"pairs": int(len(par_paire)), "with_route": int((par_paire["connected_share"] > 0).sum()), "without_route": int((par_paire["connected_share"] <= 0).sum()),
                  "routing_edges_median": float(par_paire.loc[par_paire["connected_share"] > 0, "routing_edges"].median()) if (par_paire["connected_share"] > 0).any() else None,
                  "mean_km_median": float(par_paire["mean_km"].median()) if par_paire["mean_km"].notna().any() else None,
                  "mean_hours_median": round(float(par_paire["mean_travel_minutes"].median()) / 60, 1) if par_paire["mean_travel_minutes"].notna().any() else None},
        "outputs": {"networks/edge_flows.npz": int(n_edges), "mobility/flow_assignment_by_zone.csv": int(len(par_zone)), "mobility/flow_assignment_by_area.csv": int(len(par_aire)),
                    "mobility/flow_assignment_by_pair.csv": int(len(par_paire)), "mobility/pair_flows.npz": int(len(q["share"]))},
        "definitions": {
            "flow": "flux empruntant le tronçon, les deux sens réunis, dans l'unité de la matrice (changements de zone de résidence estimés par Flowminder)",
            "flow_km": "flux multiplié par les kilomètres parcourus sur le tronçon",
            "pair share": "part des couples de villages de deux zones, pondérés par leurs populations, dont le chemin emprunte le tronçon ; multipliée par le flux de la paire, elle donne son flux sur le tronçon",
            "flow_zone": "part du flux due aux échanges de la zone où se trouve le tronçon ; le reste est du transit",
            "routing_time_min": "temps utilisé pour chercher les chemins ; time_imputed dit s'il est imputé"},
        "limits": [
            "Les flux affectés sont des minimums : les cellules non publiées de la matrice (moins de 15) ne sont pas remplacées.",
            "La répartition entre villages suit la population ; elle sera remplacée par le modèle gravitaire calibré.",
            "Tout le flux d'une paire de villages emprunte le chemin le plus rapide ; aucune voie d'eau, aucun bac.",
            "Le sens de lecture de la matrice est « " + str((rapport_flux.get("orientation") or {}).get("status")) + " » ; les deux sens étant réunis sur les tronçons, il ne change pas le flux par tronçon."],
    }
    (mobilite / "flow_assignment_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    if log:
        v, e = rapport["volumes"], rapport["edges"]
        log.info(f"Flux affecté : {v['routed']:,.0f} sur {v['published']:,.0f} publiés ({100 * v['routed_share']:.1f} %) ; non affecté : {v['not_routed_no_anchor']:,.0f} sans point d'accroche, "
                 f"{v['not_routed_disconnected']:,.0f} entre morceaux de réseau non reliés ; {v['outside_perimeter']:,.0f} avec une zone hors périmètre".replace(",", " "))
        log.info(f"Tronçons empruntés : {e['with_flow']:,} sur {e['total']:,} ({e['km_with_flow']:,.0f} km) ; flux maximal {e['flow_max']:,.0f} ; trajet moyen {e['mean_trip_km']} km ; "
                 f"calcul en {r['graph']['seconds'] / 60:.1f} min".replace(",", " "))
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : affectation des flux observés au réseau routier (flux par tronçon)").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.mobility", settings.logs, prefix="flow_assignment")
    try:
        run(settings, load_yaml("mobility.yaml"), log=log)
    except AssignmentError as e:
        log.error(f"Affectation impossible : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
