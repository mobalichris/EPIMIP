"""Réseau routier et rattachement des villages (étape 2).

1. Lecture des voies OpenStreetMap (export HOT) des provinces actives, avec leur classe.
2. Graphe : un nœud à chaque extrémité de voie et à chaque sommet partagé par plusieurs voies ;
   un tronçon entre deux nœuds consécutifs d'une voie, avec sa longueur en mètres. Deux voies qui
   se croisent sans sommet commun (pont, passage supérieur) ne sont pas reliées.
3. Composantes connexes : le réseau cartographié est fait de morceaux ; chaque tronçon reçoit sa composante.
4. Chaque village est situé sur le réseau : point le plus proche, distance, tronçon, composante.
   Aucun centroïde n'est utilisé. Aucun village n'est supprimé : tant que la distance maximale de
   rattachement n'est pas fixée (config/model_parameters.yaml), tous gardent le statut « a_determiner ».

Les longueurs sont calculées sur l'ellipsoïde WGS84 (rayons de courbure locaux), sans projection.

Utilisation, depuis la racine du projet :  python -m src.network.road_network
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from src.utils import gpkg_light
from src.utils.config import ProvinceRegistry, Settings, load_model_parameters, load_provinces, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso

A_WGS84, E2_WGS84 = 6378137.0, 6.69437999014e-3
ECHELLE = 1e7                       # coordonnées entières au dix-millionième de degré (environ 1 cm)
TO_DECIDE, ATTACHED, NOT_ATTACHABLE, NO_COORDINATES = "a_determiner", "rattache", "non_rattachable", "sans_coordonnees"


class NetworkError(RuntimeError):
    """Construction impossible (fichier absent, aucune voie dans les provinces actives)."""


# ---------------------------------------------------------------- géodésie

def segment_lengths(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Longueur en mètres de chaque segment entre sommets consécutifs (degrés), sur l'ellipsoïde WGS84."""
    phi = np.radians((lat[:-1] + lat[1:]) / 2)
    w = 1 - E2_WGS84 * np.sin(phi) ** 2
    nord = A_WGS84 * (1 - E2_WGS84) / w ** 1.5 * np.radians(lat[1:] - lat[:-1])
    est = A_WGS84 / np.sqrt(w) * np.cos(phi) * np.radians(lon[1:] - lon[:-1])
    return np.hypot(nord, est)


def ecef(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Coordonnées cartésiennes (mètres) de points au sol : la distance en ligne droite y vaut la distance au sol à courte portée."""
    lam, phi = np.radians(lon), np.radians(lat)
    n = A_WGS84 / np.sqrt(1 - E2_WGS84 * np.sin(phi) ** 2)
    return np.column_stack([n * np.cos(phi) * np.cos(lam), n * np.cos(phi) * np.sin(lam), n * (1 - E2_WGS84) * np.sin(phi)])


# ---------------------------------------------------------------- lecture des voies

def osm_number(identifiant) -> int:
    """Numéro OpenStreetMap d'une voie : « way/679888683 » -> 679888683 ; -1 si l'identifiant manque ou n'a pas de numéro."""
    chiffres = re.search(r"(\d+)\s*$", "" if identifiant is None else str(identifiant))
    return int(chiffres.group(1)) if chiffres else -1


def read_ways(path: Path, layer: str, province_column: str, class_column: str, registry: ProvinceRegistry, excluded: set) -> dict:
    """Voies des provinces actives : sommets (entiers), bornes de chaque voie, classe, province, identifiant OSM."""
    if not Path(path).exists():
        raise NetworkError(f"fichier des voies absent : {path}")
    connexion = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        colonne_geom, srs = connexion.execute("select column_name, srs_id from gpkg_geometry_columns where table_name = ?", (layer,)).fetchone()
        if srs != 4326:
            raise NetworkError(f"{Path(path).name} : système de coordonnées {srs}, EPSG:4326 attendu")
        noms = [r[0] for r in connexion.execute(f'select distinct "{province_column}" from "{layer}"')]
        actives = {}
        for nom in noms:
            province = registry.match(nom) if nom else None
            if province is not None and province.active:
                actives[nom] = province.name
        if not actives:
            raise NetworkError("aucune voie dans les provinces actives (colonne de province non reconnue ?)")
        marques = ",".join("?" * len(actives))
        curseur = connexion.execute(f'select "{colonne_geom}", id, "{class_column}", "{province_column}" from "{layer}" where "{province_column}" in ({marques})', list(actives))
        lon, lat, tailles, classes, provinces, ids, ecartees, vides = [], [], [], [], [], [], {}, 0
        for blob, osm_id, classe, province in curseur:
            classe = classe or "non_renseignee"
            if classe in excluded:
                ecartees[classe] = ecartees.get(classe, 0) + 1
                continue
            geometrie = gpkg_light.geometry(blob)
            lignes = [l for l in (geometrie[1] if geometrie is not None and geometrie[0] == "lines" else []) if len(l) >= 2]
            if not lignes:
                vides += 1
                continue
            for ligne in lignes:
                lon.append(np.rint(ligne[:, 0] * ECHELLE).astype(np.int32))
                lat.append(np.rint(ligne[:, 1] * ECHELLE).astype(np.int32))
                tailles.append(len(ligne))
                classes.append(classe)
                provinces.append(actives[province])
                ids.append(osm_number(osm_id))
    finally:
        connexion.close()
    if not tailles:
        raise NetworkError("aucune voie lisible dans les provinces actives")
    cl, pr = pd.Categorical(classes), pd.Categorical(provinces)
    return {"lon": np.concatenate(lon), "lat": np.concatenate(lat), "offsets": np.concatenate([[0], np.cumsum(tailles)]).astype(np.int64),
            "class_code": cl.codes.astype(np.int16), "classes": np.array(cl.categories, dtype=str), "province_code": pr.codes.astype(np.int16),
            "provinces": np.array(pr.categories, dtype=str), "osm_id": np.array(ids, dtype=np.int64),
            "excluded": json.dumps(ecartees, ensure_ascii=False), "without_geometry": np.int64(vides)}


def load_ways(settings: Settings, registry: ProvinceRegistry, cfg: dict, log=None) -> dict:
    """Voies lues, avec un cache : la lecture du fichier brut n'est refaite que s'il a changé ou si le réglage a changé."""
    source = settings.raw / cfg["source"]
    cache = settings.processed / "networks" / "roads_extract.npz"
    exclues = set(cfg.get("excluded_classes") or [])
    if not source.exists():
        raise NetworkError(f"fichier des voies absent : {source}")
    signature = json.dumps({"source": cfg["source"], "bytes": source.stat().st_size, "mtime": int(source.stat().st_mtime), "excluded": sorted(exclues),
                            "provinces": sorted(p.name for p in registry.active)}, ensure_ascii=False)
    if cache.exists():
        with np.load(cache, allow_pickle=False) as z:
            if str(z["signature"]) == signature:
                if log:
                    log.info(f"Voies relues depuis le cache {cache.name}")
                return {k: z[k] for k in z.files}
    if log:
        log.info(f"Lecture de {source.name} (quelques dizaines de secondes)…")
    voies = read_ways(source, cfg["layer"], cfg["province_column"], cfg["class_column"], registry, exclues)
    voies["signature"] = np.array(signature)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, **voies)
    return voies


# ---------------------------------------------------------------- graphe

def build_graph(lon_i: np.ndarray, lat_i: np.ndarray, offsets: np.ndarray) -> dict:
    """Nœuds (extrémités et sommets partagés) et tronçons (morceaux de voie entre deux nœuds), avec longueurs en mètres."""
    n = len(lon_i)
    cle = (lon_i.astype(np.int64) << 32) | (lat_i.astype(np.int64) & 0xFFFFFFFF)
    _, premier, inverse, effectif = np.unique(cle, return_index=True, return_inverse=True, return_counts=True)
    extremite = np.zeros(n, dtype=bool)
    extremite[offsets[:-1]] = True
    extremite[offsets[1:] - 1] = True
    est_noeud = extremite | (effectif[inverse] > 1)
    voie = np.repeat(np.arange(len(offsets) - 1), np.diff(offsets))
    lon, lat = lon_i / ECHELLE, lat_i / ECHELLE
    longueur = np.zeros(n)
    longueur[:-1] = segment_lengths(lon, lat)
    longueur[offsets[1:] - 1] = 0.0                                      # pas de segment entre la fin d'une voie et le début de la suivante
    cumul = np.concatenate([[0.0], np.cumsum(longueur)])                 # cumul[i] : longueur parcourue avant le sommet i
    position = np.nonzero(est_noeud)[0]
    meme_voie = voie[position[:-1]] == voie[position[1:]]
    debut, fin = position[:-1][meme_voie], position[1:][meme_voie]
    noeud_unique = np.zeros(len(premier), dtype=bool)
    noeud_unique[inverse[est_noeud]] = True
    rang = np.cumsum(noeud_unique) - 1
    u, v, metres = rang[inverse[debut]], rang[inverse[fin]], cumul[fin] - cumul[debut]
    garde = ~((u == v) & (metres == 0))                                  # sommets doublés : pas un tronçon
    sommet = premier[noeud_unique]
    return {"node_lon": lon[sommet], "node_lat": lat[sommet], "u": u[garde].astype(np.int32), "v": v[garde].astype(np.int32), "length_m": metres[garde],
            "way": voie[debut][garde].astype(np.int32), "start": debut[garde].astype(np.int64), "end": fin[garde].astype(np.int64), "cumulative_m": cumul}


def components(n_nodes: int, u: np.ndarray, v: np.ndarray, length_m: np.ndarray) -> dict:
    """Composante de chaque nœud, numérotée par longueur décroissante (0 = composante principale)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    _, etiquette = connected_components(coo_matrix((np.ones(len(u), dtype=np.int8), (u, v)), shape=(n_nodes, n_nodes)).tocsr(), directed=False)
    metres = np.bincount(etiquette[u], weights=length_m, minlength=etiquette.max() + 1)
    ordre = np.argsort(-metres, kind="stable")
    rang = np.empty(len(ordre), dtype=np.int32)
    rang[ordre] = np.arange(len(ordre))
    return {"node_component": rang[etiquette], "component_length_m": metres[ordre], "component_nodes": np.bincount(rang[etiquette])}


# ---------------------------------------------------------------- rattachement des villages

def snap_points(lon_p: np.ndarray, lat_p: np.ndarray, lon: np.ndarray, lat: np.ndarray, offsets: np.ndarray, spacing_m: float) -> dict:
    """Point du réseau le plus proche de chaque point : segment (indice de son premier sommet), fraction le long du segment, distance en mètres.

    Recherche en deux temps, exacte : le tracé est échantillonné tous les `spacing_m` au plus ; le plus proche échantillon donne une
    distance majorante d1 ; tout segment qui peut porter le vrai point le plus proche a un échantillon à moins de d1 + spacing_m / 2 ;
    le point est alors projeté exactement sur chacun de ces segments, dans un plan local en mètres.
    """
    from scipy.spatial import cKDTree

    n = len(lon)
    reel = np.ones(n - 1, dtype=bool)
    reel[offsets[1:-1] - 1] = False                                      # le « segment » entre deux voies n'existe pas
    seg = np.nonzero(reel)[0]
    ajout = np.floor(segment_lengths(lon, lat)[seg] / spacing_m).astype(np.int64)     # points intermédiaires sur les longs segments
    fins = offsets[1:] - 2                                               # l'extrémité de chaque voie est aussi un échantillon
    porteur = np.concatenate([seg, np.repeat(seg, ajout), fins])
    k = np.concatenate([np.arange(a) for a in ajout[ajout > 0]]) + 1 if ajout.any() else np.zeros(0)
    fraction = np.concatenate([np.zeros(len(seg)), k / (np.repeat(ajout, ajout) + 1), np.ones(len(fins))])
    arbre = cKDTree(ecef(lon[porteur] + fraction * (lon[porteur + 1] - lon[porteur]), lat[porteur] + fraction * (lat[porteur + 1] - lat[porteur])))
    points = ecef(lon_p, lat_p)
    d1, _ = arbre.query(points, k=1)
    voisins = arbre.query_ball_point(points, d1 * (1 + 1e-4) + spacing_m / 2 + 0.5)
    effectif = np.fromiter((len(v) for v in voisins), dtype=np.int64, count=len(voisins))
    paire = np.unique(np.repeat(np.arange(len(points), dtype=np.int64), effectif) * n + porteur[np.concatenate(voisins).astype(np.int64)])
    qui, s = paire // n, paire % n                                       # couples (point, segment candidat), triés par point
    phi = np.radians(lat_p[qui])                                         # plan local centré sur chaque point : mètres vers l'est et vers le nord
    w = 1 - E2_WGS84 * np.sin(phi) ** 2
    vers_est, vers_nord = A_WGS84 / np.sqrt(w) * np.cos(phi) * np.pi / 180, A_WGS84 * (1 - E2_WGS84) / w ** 1.5 * np.pi / 180
    ax, ay = (lon[s] - lon_p[qui]) * vers_est, (lat[s] - lat_p[qui]) * vers_nord
    dx, dy = (lon[s + 1] - lon[s]) * vers_est, (lat[s + 1] - lat[s]) * vers_nord
    carre = dx * dx + dy * dy
    t = np.clip(-(ax * dx + ay * dy) / np.where(carre > 0, carre, 1.0), 0.0, 1.0)
    d = np.hypot(ax + t * dx, ay + t * dy)
    ordre = np.lexsort((d, qui))                                         # par point, du plus proche au plus lointain
    premier = ordre[np.unique(qui[ordre], return_index=True)[1]]
    return {"segment": s[premier], "t": t[premier], "distance_m": d[premier]}


def read_villages(path: Path) -> pd.DataFrame:
    """Villages normalisés par l'import géographique, avec leurs coordonnées réelles."""
    if not Path(path).exists():
        raise NetworkError("villages.gpkg absent : lancer d'abord python -m src.ingestion.geographic_import")
    colonnes = ["village_id", "village_name", "as_id", "as_name", "zs_id", "zs_name", "province_name", "settlement_type"]
    lignes = []
    for attributs, geometrie in gpkg_light.read_layer(path):
        x, y = geometrie[1] if geometrie is not None and geometrie[0] == "point" and geometrie[1] is not None else (np.nan, np.nan)
        lignes.append({**{c: attributs.get(c) for c in colonnes}, "lon": x, "lat": y})
    return pd.DataFrame(lignes)


def distance_summary(d: pd.Series, candidates: list) -> dict:
    d = d.dropna()
    if d.empty:
        return {"villages": 0}
    q = d.quantile([0.05, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99])
    return {"villages": int(len(d)), "quantiles_m": {f"p{int(round(k * 100))}": round(float(v), 1) for k, v in q.items()}, "max_m": round(float(d.max()), 1),
            "beyond_m": {str(int(c)): int((d > c).sum()) for c in candidates}}


# ---------------------------------------------------------------- exécution

def run(settings: Settings, registry: ProvinceRegistry, config: dict, parameters: dict, log=None) -> dict:
    cfg = config.get("road_network") or {}
    seuil = ((parameters.get("village_network_matching") or {}).get("max_snap_distance_m") or {}).get("value")
    candidats = [float(c) for c in cfg.get("candidate_snap_distances_m") or []]
    voies = load_ways(settings, registry, cfg, log)
    lon_i, lat_i, offsets = voies["lon"], voies["lat"], voies["offsets"]
    g = build_graph(lon_i, lat_i, offsets)
    c = components(len(g["node_lon"]), g["u"], g["v"], g["length_m"])
    classe_troncon, province_troncon = voies["class_code"][g["way"]], voies["province_code"][g["way"]]
    composante_troncon = c["node_component"][g["u"]]
    total = float(g["length_m"].sum())
    if log:
        log.info(f"Graphe : {len(g['node_lon']):,} nœuds, {len(g['u']):,} tronçons, {total / 1000:,.0f} km ; {len(c['component_length_m']):,} composantes, "
                 f"la principale porte {100 * c['component_length_m'][0] / total:.1f} % de la longueur".replace(",", " "))

    villages = read_villages(settings.processed / "geographic" / "villages.gpkg")
    situes = villages["lon"].notna() & villages["lat"].notna()
    lon, lat = lon_i / ECHELLE, lat_i / ECHELLE
    s = snap_points(villages.loc[situes, "lon"].to_numpy(float), villages.loc[situes, "lat"].to_numpy(float), lon, lat, offsets, float(cfg.get("sample_spacing_m", 50)))
    k = np.searchsorted(g["start"], s["segment"], side="right") - 1          # tronçon qui contient le segment
    dans = (k >= 0) & (s["segment"] < g["end"][np.clip(k, 0, None)])
    segment_m = segment_lengths(lon, lat)
    table = villages.copy()
    for nom in ("snap_distance_m", "snap_lon", "snap_lat", "edge_offset_m", "edge_length_m"):
        table[nom] = np.nan
    for nom in ("edge_id", "node_u", "node_v", "component"):
        table[nom] = pd.array([pd.NA] * len(table), dtype="Int64")
    table["edge_class"] = None
    i = np.nonzero(situes.to_numpy())[0][dans]
    seg, t, kk = s["segment"][dans], s["t"][dans], k[dans]
    col = {n: table.columns.get_loc(n) for n in table.columns}
    table.iloc[i, col["snap_distance_m"]] = np.round(s["distance_m"][dans], 1)
    table.iloc[i, col["snap_lon"]] = np.round(lon[seg] + t * (lon[seg + 1] - lon[seg]), 6)
    table.iloc[i, col["snap_lat"]] = np.round(lat[seg] + t * (lat[seg + 1] - lat[seg]), 6)
    table.iloc[i, col["edge_offset_m"]] = np.round(g["cumulative_m"][seg] - g["cumulative_m"][g["start"][kk]] + t * segment_m[seg], 1)
    table.iloc[i, col["edge_length_m"]] = np.round(g["length_m"][kk], 1)
    table.iloc[i, col["edge_id"]], table.iloc[i, col["node_u"]], table.iloc[i, col["node_v"]] = kk, g["u"][kk], g["v"][kk]
    table.iloc[i, col["component"]] = composante_troncon[kk]
    table.iloc[i, col["edge_class"]] = voies["classes"][classe_troncon[kk]]
    table["in_main_component"] = (table["component"] == 0).astype("boolean").where(table["component"].notna())
    if seuil is None:
        table["attachment_status"] = np.where(table["snap_distance_m"].notna(), TO_DECIDE, NO_COORDINATES)
    else:
        table["attachment_status"] = np.where(table["snap_distance_m"].isna(), NO_COORDINATES, np.where(table["snap_distance_m"] <= float(seuil), ATTACHED, NOT_ATTACHABLE))
    table["value_nature"] = "calculee"

    def resume(cles):
        t_ = table.groupby(cles, dropna=False).agg(villages=("village_id", "size"), located=("snap_distance_m", "count"), median_snap_m=("snap_distance_m", "median"),
                                                   p90_snap_m=("snap_distance_m", lambda x: x.quantile(0.9)), max_snap_m=("snap_distance_m", "max"),
                                                   in_main_component=("in_main_component", lambda x: int(x.fillna(False).sum()))).reset_index()
        for cand in candidats:
            plus_loin = table.assign(_loin=table["snap_distance_m"] > cand).groupby(cles, dropna=False)["_loin"].sum().reset_index(drop=True)
            t_[f"beyond_{int(cand)}_m"] = plus_loin.astype(int)
        return t_.round({"median_snap_m": 1, "p90_snap_m": 1, "max_snap_m": 1})

    sortie = settings.processed / "networks"
    sortie.mkdir(parents=True, exist_ok=True)
    table.to_csv(sortie / "village_attachment.csv", index=False)
    par_zone = resume(["province_name", "zs_id", "zs_name"])
    par_zone.to_csv(sortie / "village_attachment_by_zone.csv", index=False)
    resume(["province_name", "zs_id", "zs_name", "as_id", "as_name"]).to_csv(sortie / "village_attachment_by_area.csv", index=False)
    np.savez_compressed(sortie / "road_graph.npz", node_lon=g["node_lon"], node_lat=g["node_lat"], node_component=c["node_component"], u=g["u"], v=g["v"],
                        length_m=g["length_m"].astype(np.float32), way=g["way"], start=g["start"], end=g["end"], class_code=classe_troncon, classes=voies["classes"],
                        province_code=province_troncon, provinces=voies["provinces"], osm_id=voies["osm_id"][g["way"]])

    def par(codes, noms):
        km = np.bincount(codes, weights=g["length_m"], minlength=len(noms)) / 1000
        nb = np.bincount(codes, minlength=len(noms))
        principale = np.bincount(codes, weights=g["length_m"] * (composante_troncon == 0), minlength=len(noms)) / 1000
        return {str(n): {"edges": int(nb[j]), "km": round(float(km[j]), 1), "km_in_main_component": round(float(principale[j]), 1)} for j, n in enumerate(noms)}

    tailles = c["component_length_m"] / 1000
    rapport = {
        "generated_at": now_iso(), "source": cfg["source"], "provinces": [p.name for p in registry.active],
        "ways": {"read": int(len(offsets) - 1), "excluded_by_class": json.loads(str(voies["excluded"])), "without_geometry": int(voies["without_geometry"]), "vertices": int(len(lon_i))},
        "graph": {"nodes": int(len(g["node_lon"])), "edges": int(len(g["u"])), "km": round(total / 1000, 1), "by_class": par(classe_troncon, voies["classes"]), "by_province": par(province_troncon, voies["provinces"])},
        "components": {"count": int(len(tailles)), "main_km": round(float(tailles[0]), 1), "main_share_of_length": round(float(tailles[0] / tailles.sum()), 4),
                       "largest_km": [round(float(x), 1) for x in tailles[:10]], "under_1_km": int((tailles < 1).sum()), "from_1_to_10_km": int(((tailles >= 1) & (tailles < 10)).sum()),
                       "from_10_to_100_km": int(((tailles >= 10) & (tailles < 100)).sum()), "over_100_km": int((tailles >= 100).sum())},
        "villages": {"total": int(len(table)), "without_coordinates": int((~situes).sum()), "in_main_component": int(table["in_main_component"].fillna(False).sum()),
                     "max_snap_distance_m": seuil, "status_counts": table["attachment_status"].value_counts().to_dict(),
                     "distance_to_network": distance_summary(table["snap_distance_m"], candidats),
                     "by_province": {str(p): {**distance_summary(d["snap_distance_m"], candidats), "in_main_component": int(d["in_main_component"].fillna(False).sum())}
                                     for p, d in table.groupby("province_name")}},
        "method": {"lengths": "ellipsoïde WGS84, rayons de courbure locaux", "nodes": "extrémités de voie et sommets partagés par plusieurs voies",
                   "snapping": "point le plus proche sur le tracé des voies (projection sur le segment), villages à leurs coordonnées réelles",
                   "sample_spacing_m": cfg.get("sample_spacing_m", 50)},
        "limits": ["Voies d'eau, bacs et liaisons lacustres non intégrés : le graphe est routier.",
                   "Réseau limité aux voies des provinces actives : les liaisons qui passent par une province voisine manquent.",
                   "Les composantes séparées peuvent venir d'une cartographie incomplète (voies non raccordées dans OpenStreetMap) et non d'une absence de route.",
                   "Aucune vitesse n'est appliquée : les tronçons portent une longueur, pas un temps de parcours."],
        "outputs": ["road_graph.npz", "village_attachment.csv", "village_attachment_by_zone.csv", "village_attachment_by_area.csv"],
    }
    (sortie / "network_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    if log:
        r = rapport["villages"]["distance_to_network"]
        log.info(f"Villages : {r['villages']} situés sur le réseau ; distance médiane {r['quantiles_m']['p50']} m, 90 % à moins de {r['quantiles_m']['p90']} m, maximum {r['max_m']} m ; "
                 f"{rapport['villages']['in_main_component']} sur la composante principale")
        log.info("Villages plus loin du réseau que : " + " ; ".join(f"{int(float(k_)):,} m : {v_:,}".replace(",", " ") for k_, v_ in r["beyond_m"].items()))
        log.info(f"Distance maximale de rattachement : {'non fixée, aucun village classé' if seuil is None else str(seuil) + ' m'}. Sorties dans {sortie}")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : réseau routier et rattachement des villages").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.network", settings.logs, prefix="road_network")
    try:
        run(settings, load_provinces(), load_yaml("network.yaml"), load_model_parameters(), log=log)
    except NetworkError as e:
        log.error(f"Construction impossible : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
