"""Ponts et rivières d'OpenStreetMap, extraits pour le calcul des axes entre zones (src/network/zone_axes.py).

Deux lectures, sans bibliothèque géospatiale (sqlite3 et NumPy seulement, pour tourner sur tout poste) :

1. dans l'export des routes (HOT OSM), les voies qui portent l'attribut `bridge` (pont) : identifiant OSM de la voie,
   valeur de l'attribut, nom éventuel ;
2. dans l'export des cours d'eau, les lignes de type `river` (rivière) : tracé, identifiant OSM, nom éventuel.

Rien n'est interprété ni complété : une voie sans attribut `bridge` n'est pas un pont pour ce module, même si elle
franchit une rivière ; un cours d'eau de type `stream` (ruisseau) n'est pas une rivière. Les ponts d'OpenStreetMap sont
relevés de façon inégale selon les provinces : leur nombre est un minimum (voir le rapport d'extraction).

Sortie : data/processed/networks/osm_crossings_extract.npz (données publiques d'OpenStreetMap, aucune donnée du programme).
Utilisation, depuis la racine du projet :  python -m src.network.osm_crossings
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import struct
import sys
from pathlib import Path

import numpy as np

from src.utils.config import Settings, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso

SCALE = 1e7                                # degrés -> entiers, comme l'extrait des routes
NOT_A_BRIDGE = ("", "no")
ENVELOPE_BYTES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


class CrossingError(RuntimeError):
    """Fichier absent ou illisible."""


def gpkg_lines(blob: bytes) -> list:
    """Lignes d'une géométrie GeoPackage (LineString ou MultiLineString, avec ou sans Z/M) : liste de tableaux (n, 2) lon, lat.
    Toute autre géométrie (point, polygone) donne une liste vide."""
    if blob is None or len(blob) < 8 or blob[:2] != b"GP":
        return []
    flags = blob[3]
    if flags & 0x10:                           # géométrie vide
        return []
    pos = 8 + ENVELOPE_BYTES.get((flags >> 1) & 0x07, 0)

    def lire(p: int) -> tuple:
        ordre = "<" if blob[p] == 1 else ">"
        (code,) = struct.unpack_from(ordre + "I", blob, p + 1)
        p += 5
        if code & 0x20000000:                  # EWKB : identifiant de système de coordonnées
            p += 4
        dims = 2 + (1 if (code & 0x80000000) or 1000 <= (code & 0xFFFF) % 4000 < 2000 or (code & 0xFFFF) >= 3000 else 0) \
                 + (1 if (code & 0x40000000) or (code & 0xFFFF) >= 2000 else 0)
        genre = (code & 0xFFFF) % 1000
        if genre == 2:                         # LineString
            (n,) = struct.unpack_from(ordre + "I", blob, p)
            p += 4
            xy = np.frombuffer(blob, dtype=ordre + "f8", count=n * dims, offset=p).reshape(n, dims)[:, :2]
            return [xy.astype(np.float64)] if n >= 2 else [], p + 8 * n * dims
        if genre == 5:                         # MultiLineString
            (k,) = struct.unpack_from(ordre + "I", blob, p)
            p += 4
            lignes = []
            for _ in range(k):
                morceau, p = lire(p)
                lignes += morceau
            return lignes, p
        return [], len(blob)

    try:
        return lire(pos)[0]
    except (struct.error, ValueError, IndexError):
        return []


def _table(con: sqlite3.Connection) -> tuple:
    ligne = con.execute("select table_name, column_name from gpkg_geometry_columns").fetchone()
    if not ligne:
        raise CrossingError("aucune couche géométrique dans le fichier")
    return ligne


def _ouvrir(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise CrossingError(f"fichier absent : {path}")
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _way_id(texte) -> int | None:
    """« way/123 » -> 123 ; un identifiant de nœud ou de relation n'est pas une voie."""
    t = str(texte or "")
    if t.startswith("way/") and t[4:].isdigit():
        return int(t[4:])
    return int(t) if t.isdigit() else None


def bridges(roads: Path) -> dict:
    """Voies portant l'attribut bridge (hors « no ») : identifiant OSM, valeur, nom, province."""
    con = _ouvrir(roads)
    try:
        table, _ = _table(con)
        colonnes = {r[1] for r in con.execute(f'pragma table_info("{table}")')}
        if "bridge" not in colonnes or "id" not in colonnes:
            raise CrossingError(f"colonnes id et bridge attendues dans {roads.name}")
        nom = "name" if "name" in colonnes else "null"
        prov = "adm1_name" if "adm1_name" in colonnes else "null"
        lignes = con.execute(f'select id, bridge, {nom}, {prov} from "{table}" where bridge is not null').fetchall()
    finally:
        con.close()
    garde = [(w, str(b).strip(), (n or "").strip(), p or "") for (i, b, n, p) in lignes
             if str(b).strip().lower() not in NOT_A_BRIDGE and (w := _way_id(i)) is not None]
    garde.sort()
    return {"way": np.array([g[0] for g in garde], dtype=np.int64), "kind": np.array([g[1] for g in garde], dtype=str),
            "name": np.array([g[2] for g in garde], dtype=str), "province": np.array([g[3] for g in garde], dtype=str)}


def rivers(waterways: Path, bbox: tuple | None = None, kinds: tuple = ("river",)) -> dict:
    """Lignes des cours d'eau des types demandés (par défaut : rivières). bbox = (lon min, lat min, lon max, lat max) limite la lecture."""
    con = _ouvrir(waterways)
    try:
        table, geom = _table(con)
        colonnes = {r[1] for r in con.execute(f'pragma table_info("{table}")')}
        if "waterway" not in colonnes:
            raise CrossingError(f"colonne waterway attendue dans {waterways.name}")
        nom = "name" if "name" in colonnes else "null"
        ident = "id" if "id" in colonnes else "null"
        marques = ",".join("?" * len(kinds))
        lignes = con.execute(f'select {ident}, {nom}, waterway, "{geom}" from "{table}" where waterway in ({marques})', kinds)
        lon, lat, debut, de, ids, noms, genres = [], [], [0], [], [], [], []
        for (i, n, k, blob) in lignes:
            morceaux = gpkg_lines(blob)
            if bbox is not None:
                morceaux = [m for m in morceaux if m[:, 0].max() >= bbox[0] and m[:, 0].min() <= bbox[2] and m[:, 1].max() >= bbox[1] and m[:, 1].min() <= bbox[3]]
            if not morceaux:
                continue
            rang = len(ids)
            ids.append(_way_id(i) or 0)
            noms.append((n or "").strip())
            genres.append(k)
            for m in morceaux:
                lon.append(np.round(m[:, 0] * SCALE).astype(np.int32))
                lat.append(np.round(m[:, 1] * SCALE).astype(np.int32))
                debut.append(debut[-1] + len(m))
                de.append(rang)
    finally:
        con.close()
    vide = np.zeros(0, dtype=np.int32)
    return {"lon": np.concatenate(lon) if lon else vide, "lat": np.concatenate(lat) if lat else vide, "offsets": np.array(debut, dtype=np.int64),
            "part_feature": np.array(de, dtype=np.int32), "osm_id": np.array(ids, dtype=np.int64), "name": np.array(noms, dtype=str), "kind": np.array(genres, dtype=str)}


def signature(paths: list) -> str:
    return " | ".join(f"{p.name}:{p.stat().st_size}:{int(p.stat().st_mtime)}" for p in paths)


def run(settings: Settings, config: dict, log=None) -> dict:
    cfg = (config or {}).get("zone_axes") or {}
    brut = settings.root / "data" / "raw"
    routes = brut / cfg.get("roads_file", "geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg/roads.gpkg")
    eaux = brut / cfg.get("waterways_file", "geographic/hotosm/waterways/hotosm_cod_waterways_osm_gpkg/waterways.gpkg")
    sortie = settings.root / "data" / "processed" / "networks"
    graphe = sortie / "road_graph.npz"
    if not graphe.exists():
        raise CrossingError("réseau routier absent : lancer d'abord python -m src.network.road_network")
    with np.load(graphe) as g:
        marge = float(cfg.get("bbox_margin_deg", 0.05))
        bbox = (float(g["node_lon"].min()) - marge, float(g["node_lat"].min()) - marge, float(g["node_lon"].max()) + marge, float(g["node_lat"].max()) + marge)
        voies_du_graphe = np.unique(g["osm_id"])
    ponts = bridges(routes)
    dans = np.isin(ponts["way"], voies_du_graphe)                      # seules comptent les voies présentes dans le graphe
    rivieres = rivers(eaux, bbox, tuple(cfg.get("river_kinds", ["river"])))
    sig = signature([routes, eaux, graphe])
    np.savez_compressed(sortie / "osm_crossings_extract.npz", bridge_way=ponts["way"][dans], bridge_kind=ponts["kind"][dans], bridge_name=ponts["name"][dans],
                        river_lon=rivieres["lon"], river_lat=rivieres["lat"], river_offsets=rivieres["offsets"], river_part_feature=rivieres["part_feature"],
                        river_osm_id=rivieres["osm_id"], river_name=rivieres["name"], river_kind=rivieres["kind"], signature=np.array(sig))
    valeurs, comptes = np.unique(ponts["kind"][dans], return_counts=True)
    par_province = {}
    for p in ponts["province"][dans]:
        par_province[p] = par_province.get(p, 0) + 1
    rapport = {"generated_at": now_iso(), "signature": sig,
               "sources": {"roads": str(routes.relative_to(settings.root)), "waterways": str(eaux.relative_to(settings.root))},
               "bridges": {"ways_tagged_in_file": int(len(ponts["way"])), "ways_in_graph": int(dans.sum()), "named": int((ponts["name"][dans] != "").sum()),
                           "by_kind": {str(v): int(c) for v, c in zip(valeurs, comptes)}, "by_province": dict(sorted(par_province.items()))},
               "rivers": {"kinds": list(cfg.get("river_kinds", ["river"])), "features": int(len(rivieres["osm_id"])), "parts": int(len(rivieres["part_feature"])),
                          "points": int(len(rivieres["lon"])), "named": int((rivieres["name"] != "").sum()), "bbox": [round(b, 4) for b in bbox]},
               "limits": ["Un pont est une voie d'OpenStreetMap portant l'attribut bridge : les ponts non relevés ne sont pas comptés, et le relevé est inégal selon les provinces.",
                          "Une rivière est une ligne d'OpenStreetMap de type river ; les ruisseaux (stream) et les autres cours d'eau ne sont pas comptés.",
                          "Les noms sont ceux d'OpenStreetMap ; une rivière sans nom reste sans nom."]}
    (sortie / "osm_crossings_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    if log:
        log.info(f"Ponts : {rapport['bridges']['ways_in_graph']} voies du graphe ; rivières : {rapport['rivers']['features']} ({rapport['rivers']['named']} nommées)")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : ponts et rivières d'OpenStreetMap, extraits pour le calcul des axes entre zones").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.network", settings.logs, prefix="osm_crossings")
    try:
        run(settings, dict(load_yaml("network.yaml")), log=log)
    except CrossingError as e:
        log.error(f"Extraction impossible : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
