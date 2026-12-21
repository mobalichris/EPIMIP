"""Axes entre zones pour le tableau de bord (résultats de src.network.zone_axes) : chiffres par paire et tracés lus à la demande.

Aucun calcul analytique ici : la distance parcourue, le temps, les ponts et les rivières viennent de zone_axes.
Une paire sans axe garde des valeurs manquantes (null), jamais zéro.

Écrit dans app/data/axes/ :
- axes.js : les lignes du réseau empruntées par au moins un axe (tracé allégé pour l'affichage), le nœud de la localité de chaque
  zone et les noms de rivières ;
- <zone>.js : pour une zone de départ, l'arbre de ses axes (pour chaque nœud, le nœud précédent et la ligne qui y mène) et, par zone
  d'arrivée, les rivières nommées traversées, dans l'ordre du trajet.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.monitoring.network_maps import file_name

VERSION = 1
ENSEMBLE = "axes.js"
TABLEAUX = ("km", "minutes", "bridges", "rivers", "crossings", "crossings_on_bridge")


def _triangle(matrice: np.ndarray, relie: np.ndarray, decimales: int) -> list:
    """Paires i < j rangées ligne par ligne ; None quand aucun axe ne relie les deux zones."""
    i, j = np.triu_indices(matrice.shape[0], 1)
    valeurs, ok = matrice[i, j], relie[i, j]
    return [None if not o else (round(float(v), decimales) if decimales else int(round(float(v)))) for v, o in zip(valeurs.tolist(), ok.tolist())]


def export(root: Path, ancres, rapport: dict | None, extraction: dict | None, actives) -> dict | None:
    """Écrit les fichiers de tracé et renvoie le bloc `network.axes` des données de la page ; None si les axes ne sont pas calculés."""
    source = Path(root) / "data" / "processed" / "networks" / "zone_axes.npz"
    if ancres is None or not rapport or not source.exists():
        return None
    with np.load(source) as z:
        z = {k: z[k] for k in z.files}
    ids = [str(x) for x in z["zs_id"]]
    lieux = ancres.set_index("zs_id")
    garde = np.array([k for k, zs in enumerate(ids) if zs in lieux.index and lieux.loc[zs, "province_name"] in set(actives)], dtype=np.int64)
    if len(garde) < 2:
        return None
    retenues = [ids[k] for k in garde]
    relie = np.isfinite(z["km"])[np.ix_(garde, garde)]
    decimales = {"km": 1, "minutes": 0}
    bloc = {cle: _triangle(z[cle][np.ix_(garde, garde)].astype(float), relie, decimales.get(cle, 0)) for cle in TABLEAUX}

    def lieu(zs: str) -> list:
        l = lieux.loc[zs]
        autre = None if bool(l["most_populated"]) else str(l["most_populated_name"])
        part = None if l["component_population_share"] != l["component_population_share"] else round(float(l["component_population_share"]), 4)
        return [str(l["village_name"]), round(float(l["snap_lon"]), 5), round(float(l["snap_lat"]), 5), int(round(float(l["population"]))), bool(l["most_populated"]), autre, part, bool(l["in_main_component"])]

    # ---- fichiers de tracé
    sortie = Path(root) / "app" / "data" / "axes"
    sortie.mkdir(parents=True, exist_ok=True)
    debut, points = z["line_offsets"], z["line_points"].astype(np.int64)
    lignes = []
    for k in range(len(z["line_a"])):
        p = points[debut[k]:debut[k + 1]]
        ecarts = np.diff(p, axis=0, prepend=np.zeros((1, 2), dtype=np.int64)).ravel().tolist() if len(p) else []      # premier point, puis écarts successifs
        lignes.append([int(z["line_a"][k]), int(z["line_b"][k]), ecarts])
    bornes, noms_ids = z["pair_river_offsets"], z["pair_river_ids"]
    Z = len(ids)
    utiles = np.unique(np.concatenate([noms_ids[bornes[a * Z + b]:bornes[a * Z + b + 1]] for a in garde for b in garde] or [np.zeros(0, dtype=np.int64)]))
    rang_nom = {int(n): k for k, n in enumerate(utiles.tolist())}
    ensemble = {"v": VERSION, "l": lignes, "z": {ids[k]: int(z["anchor_node"][k]) for k in garde if int(z["anchor_node"][k]) >= 0}, "r": [str(z["river_names"][n]) for n in utiles.tolist()]}
    (sortie / ENSEMBLE).write_text("window.EMIP_AXES = " + json.dumps(ensemble, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    fichiers = {}
    for a in garde.tolist():
        d, f = int(z["tree_offsets"][a]), int(z["tree_offsets"][a + 1])
        arbre = np.column_stack([z["tree_child"][d:f], z["tree_parent"][d:f], z["tree_line"][d:f]]).ravel().tolist()
        rivieres = {}
        for b in garde.tolist():
            r = noms_ids[bornes[a * Z + b]:bornes[a * Z + b + 1]]
            if len(r):
                rivieres[ids[b]] = [rang_nom[int(n)] for n in r.tolist()]
        nom = file_name(ids[a])
        (sortie / nom).write_text("window.EMIP_AXE = window.EMIP_AXE || {};\nwindow.EMIP_AXE[" + json.dumps(ids[a]) + "] = "
                                  + json.dumps({"zs": ids[a], "t": arbre, "r": rivieres}, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
        fichiers[ids[a]] = nom

    paires, pts = rapport.get("pairs") or {}, rapport.get("anchors") or {}
    n = len(retenues)
    extr = extraction or {}
    return {
        "generated_at": rapport.get("generated_at"), "ids": retenues, "places": [lieu(zs) for zs in retenues],
        "km": bloc["km"], "minutes": bloc["minutes"], "bridges": bloc["bridges"], "rivers": bloc["rivers"], "crossings": bloc["crossings"], "on_bridge": bloc["crossings_on_bridge"],
        "index": ENSEMBLE, "files": fichiers,
        "pairs": {"total": n * (n - 1) // 2, "connected": int(sum(v is not None for v in bloc["km"])), "km_median": paires.get("km_median"), "km_max": paires.get("km_max"),
                  "hours_median": paires.get("hours_median"), "bridges_max": paires.get("bridges_max"), "rivers_max": paires.get("rivers_max"),
                  "with_crossing_off_bridge": paires.get("with_crossing_off_bridge")},
        "anchors": {"rule": pts.get("rule"), "changed": [c for c in (pts.get("not_the_most_populated") or []) if c.get("province") in set(actives)],
                    "cut_off": [c for c in (pts.get("outside_main_component_zones") or []) if c.get("province") in set(actives)]},
        "network": rapport.get("network"), "drawing": {"lines": len(lignes), "points": int(len(points)), "tolerance_deg": (rapport.get("drawing") or {}).get("simplify_tolerance_deg")},
        "osm": {"bridge_ways": (extr.get("bridges") or {}).get("ways_in_graph"), "bridges_by_province": (extr.get("bridges") or {}).get("by_province"),
                "rivers": (extr.get("rivers") or {}).get("features"), "rivers_named": (extr.get("rivers") or {}).get("named"), "river_kinds": (extr.get("rivers") or {}).get("kinds")},
        "method": rapport.get("method") or [], "limits": rapport.get("limits") or []}
