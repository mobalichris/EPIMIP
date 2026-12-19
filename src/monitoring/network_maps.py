"""Cartes du réseau pour le tableau de bord : un fichier par zone de santé, chargé à la demande par la page.

Chaque fichier porte les tronçons de la zone (tracé allégé pour l'affichage, classe, longueur, temps de parcours,
population rattachée, flux de mobilité, aire de santé), les limites simplifiées de ses aires et ses villages.
Un fichier d'ensemble (flux.js) porte les tronçons les plus empruntés de toutes les provinces suivies.
Aucun calcul analytique ici : les valeurs viennent de road_network, de edge_weights et de flow_assignment.
Une valeur manquante reste manquante (null).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from src.network.road_network import ECHELLE, segment_lengths

PRECISION = 1e5                      # coordonnées entières au cent-millième de degré (environ 1 m)
VERSION = 4                          # change quand le contenu des fichiers de carte change
ENTREES = ("roads_extract.npz", "road_graph.npz", "edge_weights.npz", "areas_simplified.json", "village_attachment.csv")
FLUX = "edge_flows.npz"              # facultatif : flux par tronçon (src.mobility.flow_assignment)
ENSEMBLE = "flux.js"                 # carte d'ensemble : tous les tronçons empruntés, et les arêtes de routage qui les regroupent
PAIRES = "pair_flows.npz"            # facultatif : itinéraires par paire de zones (data/processed/mobility)


def file_name(zs_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(zs_id)) + ".js"


def _entier(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else int(round(float(v)))


def _dixiemes(v):
    """Flux en dixièmes, entier ; None si la valeur manque."""
    return None if v is None or np.isnan(v) else int(round(float(v) * 10))


def _traces(lon, lat, offsets, debut, fin, step_m):
    """Tracé allégé : extrémités de tronçon, plus un sommet chaque fois que la distance parcourue franchit un multiple du pas."""
    metres = np.zeros(len(lon))
    metres[:-1] = segment_lengths(lon, lat)
    metres[offsets[1:] - 1] = 0.0
    palier = np.floor(np.concatenate([[0.0], np.cumsum(metres)])[:-1] / step_m)
    garde = np.zeros(len(lon), dtype=bool)
    garde[debut] = garde[fin] = True
    garde[1:] |= palier[1:] != palier[:-1]
    sommets = np.nonzero(garde)[0]
    x, y = np.rint(lon[sommets] * PRECISION).astype(np.int64), np.rint(lat[sommets] * PRECISION).astype(np.int64)
    return x.tolist(), y.tolist(), np.diff(x, prepend=0).tolist(), np.diff(y, prepend=0).tolist(), np.searchsorted(sommets, debut).tolist(), np.searchsorted(sommets, fin, side="right").tolist()


def write_overview(sortie: Path, lon, lat, offsets, g: dict, flux: np.ndarray, province_ok: np.ndarray, min_flow: float, step_m: float, paires: dict | None = None) -> dict:
    """Écrit la carte d'ensemble : tous les tronçons empruntés, tracé très allégé, du moins chargé au plus chargé.

    La page ne trace, pour la vue d'ensemble, que les tronçons portant au moins `min_flow` (« seuil ») ; les autres servent
    aux itinéraires entre deux zones. Si les itinéraires par paire sont calculés, le fichier porte aussi, pour chaque arête de
    routage, la liste de ses tronçons (« cd » : début de chaque liste dans « ce ») et sa longueur en mètres (« ck »).
    """
    choisis = np.nonzero((flux > 0) & province_ok)[0]
    choisis = choisis[np.argsort(flux[choisis], kind="stable")]
    x, y, dx, dy, a, b = _traces(lon, lat, offsets, g["start"][choisis], g["end"][choisis], step_m)
    lignes = []
    for i, k in enumerate(choisis.tolist()):
        ligne = [int(g["province_code"][k]), int(g["class_code"][k]), _dixiemes(flux[k]), int(round(float(g["length_m"][k]))), x[a[i]], y[a[i]]]
        for q in range(a[i] + 1, b[i]):
            ligne += (dx[q], dy[q])
        lignes.append(ligne)
    contenu = {"seuil": min_flow, "pas": step_m, "provinces": [str(p) for p in g["provinces"]], "classes": [str(c) for c in g["classes"]], "e": lignes}
    au_seuil = np.rint(flux[choisis] * 10) >= min_flow * 10                  # même arrondi au dixième que dans le fichier : la page compte les mêmes tronçons
    if paires is not None:
        position = np.full(len(flux), -1, dtype=np.int64)
        position[choisis] = np.arange(len(choisis))
        arete, troncon = paires["chain_edge_chain"].astype(np.int64), position[paires["chain_edge_edge"].astype(np.int64)]
        garde = troncon >= 0                                               # un tronçon d'une province non suivie n'est pas tracé
        ordre = np.argsort(arete[garde], kind="stable")
        arete, troncon = arete[garde][ordre], troncon[garde][ordre]
        contenu["cd"] = np.searchsorted(arete, np.arange(len(paires["chain_km"]) + 1)).tolist()
        contenu["ce"] = troncon.tolist()
        contenu["ck"] = np.rint(paires["chain_km"].astype(float) * 1000).astype(np.int64).tolist()
    (sortie / ENSEMBLE).write_text("window.EMIP_FLUX = " + json.dumps(contenu, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    return {"file": ENSEMBLE, "edges": int(au_seuil.sum()), "km": round(float(g["length_m"][choisis][au_seuil].sum()) / 1000, 1), "min_flow": min_flow, "step_m": step_m,
            "all_edges": len(lignes), "all_km": round(float(g["length_m"][choisis].sum()) / 1000, 1)}


def write_pairs(root: Path, paires: dict, actives: set, zones: dict) -> dict:
    """Écrit app/data/od/<zone>.js : pour chaque zone, ses zones partenaires, leurs flux et la part de chaque paire sur chaque arête de routage.

    `zones` : {zs_id: province}. Par partenaire : [zone, flux zone -> partenaire, flux partenaire -> zone, part des couples de
    villages reliés par le réseau, minutes moyennes, kilomètres moyens, [arête, part en dix-millièmes, arête, part…]] ; les arêtes
    sont écrites par écarts successifs. Renvoie {zs_id: {file, partners}}.
    """
    sortie = Path(root) / "app" / "data" / "od"
    sortie.mkdir(parents=True, exist_ok=True)
    ids = [str(z) for z in paires["zone_ids"]]
    debut, arete, part = paires["start"], paires["chain"].astype(np.int64), paires["share"].astype(float)
    par_zone: dict = {}
    for n, (i, j) in enumerate(zip(paires["zone_i"].tolist(), paires["zone_j"].tolist())):
        if zones.get(ids[i]) not in actives or zones.get(ids[j]) not in actives:
            continue
        a, dix = arete[debut[n]:debut[n + 1]], np.rint(part[debut[n]:debut[n + 1]] * 10000).astype(np.int64)
        utile = dix > 0                                                    # moins d'un vingt-millième du flux de la paire : non tracé
        a, dix = a[utile], dix[utile]
        chemin = np.column_stack([np.diff(a, prepend=0), dix]).ravel().tolist()
        commun = [None if np.isnan(v) else round(float(v), d) for v, d in ((paires["connected_share"][n], 4), (paires["mean_minutes"][n], 1), (paires["mean_km"][n], 1))]
        par_zone.setdefault(ids[i], []).append([ids[j], _entier(paires["flow_ij"][n]), _entier(paires["flow_ji"][n])] + commun + [chemin])
        par_zone.setdefault(ids[j], []).append([ids[i], _entier(paires["flow_ji"][n]), _entier(paires["flow_ij"][n])] + commun + [chemin])
    index = {}
    for zs, partenaires in par_zone.items():
        partenaires.sort(key=lambda p: -((p[1] or 0) + (p[2] or 0)))
        nom = file_name(zs)
        (sortie / nom).write_text("window.EMIP_OD = window.EMIP_OD || {};\nwindow.EMIP_OD[" + json.dumps(zs) + "] = "
                                  + json.dumps({"zs": zs, "p": partenaires}, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
        index[zs] = {"file": nom, "partners": len(partenaires)}
    return index


def write_maps(root: Path, actives: set, step_m: float = 60.0, overview_min_flow: float = 15.0, overview_step_m: float = 400.0) -> dict | None:
    """Écrit app/data/reseau/<zone>.js (et flux.js si les flux sont calculés) ; renvoie {zs_id: {file, edges, km…}} ou None si le réseau ou ses poids manquent.

    La carte d'ensemble est décrite par overview_info (None tant que les flux ne sont pas calculés).
    """
    reseau = Path(root) / "data" / "processed" / "networks"
    sortie = Path(root) / "app" / "data" / "reseau"
    if not all((reseau / f).exists() for f in ENTREES):
        return None
    index_fichier = sortie / "index.json"
    avec_flux = (reseau / FLUX).exists()
    fichier_paires = Path(root) / "data" / "processed" / "mobility" / PAIRES
    avec_paires = avec_flux and fichier_paires.exists()
    recent = max([(reseau / f).stat().st_mtime for f in ENTREES + ((FLUX,) if avec_flux else ())] + ([fichier_paires.stat().st_mtime] if avec_paires else []))
    reglages = {"step_m": step_m, "flows": avec_flux, "pairs": avec_paires, "overview_min_flow": overview_min_flow if avec_flux else None, "overview_step_m": overview_step_m if avec_flux else None}
    if index_fichier.exists() and index_fichier.stat().st_mtime >= recent:
        index = json.loads(index_fichier.read_text(encoding="utf-8"))
        if index.get("version") == VERSION and index.get("settings") == reglages and all((sortie / z["file"]).exists() for z in index["zones"].values()):
            return index["zones"]

    with np.load(reseau / "roads_extract.npz", allow_pickle=False) as z:
        lon, lat, offsets = z["lon"] / ECHELLE, z["lat"] / ECHELLE, z["offsets"]
    with np.load(reseau / "road_graph.npz", allow_pickle=False) as z:
        debut, fin, longueur, classe, classes = z["start"], z["end"], z["length_m"], z["class_code"], [str(c) for c in z["classes"]]
        graphe = {k: z[k] for k in ("start", "end", "length_m", "class_code", "classes", "province_code", "provinces")}
    with np.load(reseau / "edge_weights.npz", allow_pickle=False) as z:
        temps, population, villages, aire = z["travel_time_min"], z["population_attached"], z["villages_attached"], z["area_index"]
    aires = json.loads((reseau / "areas_simplified.json").read_text(encoding="utf-8"))
    flux = flux_zone = flux_km = flux_zone_km = None
    if avec_flux:
        with np.load(reseau / FLUX, allow_pickle=False) as z:
            flux, flux_zone, flux_km, flux_zone_km = z["flow"], z["flow_zone"], z["flow_km"].astype(float), z["flow_zone_km"].astype(float)
    x, y, dx, dy, a, b = _traces(lon, lat, offsets, debut, fin, step_m)

    zone_aire = np.array([str(z_["zs_id"]) for z_ in aires] + [""], dtype=object)
    province_aire = [z_["province_name"] for z_ in aires]
    zone_troncon = zone_aire[aire]                                        # l'indice -1 (hors de toute aire) tombe sur la chaîne vide
    ordre = np.argsort(zone_troncon, kind="stable")
    bornes = np.nonzero(np.concatenate([[True], zone_troncon[ordre][1:] != zone_troncon[ordre][:-1], [True]]))[0]

    v = pd.read_csv(reseau / "village_attachment.csv", usecols=["village_id", "village_name", "as_id", "zs_id", "lon", "lat", "snap_distance_m", "attachment_status"])
    pop_fichier = Path(root) / "data" / "processed" / "population" / "population_villages.csv"
    if pop_fichier.exists():
        v = v.merge(pd.read_csv(pop_fichier, usecols=["village_id", "population"]), on="village_id", how="left")
    else:
        v["population"] = np.nan
    villages_zone = {str(k): g for k, g in v.groupby("zs_id")}
    code_statut = {"rattache": 1, "non_rattachable": 0, "a_determiner": 2}

    sortie.mkdir(parents=True, exist_ok=True)
    index = {}
    for i in range(len(bornes) - 1):
        lot = ordre[bornes[i]:bornes[i + 1]]
        zs = str(zone_troncon[lot[0]])
        locales = [j for j, z_ in enumerate(aires) if str(z_["zs_id"]) == zs]
        if not zs or not locales or province_aire[locales[0]] not in actives:
            continue
        rang = {j: r for r, j in enumerate(locales)}
        troncons = []
        for k in lot.tolist():
            t = float(temps[k])
            ligne = [rang[int(aire[k])], int(classe[k]), int(round(float(longueur[k]))), None if np.isnan(t) else int(round(t * 100)), int(round(float(population[k]))), int(villages[k]),
                     None if flux is None else _dixiemes(flux[k]), None if flux is None else _dixiemes(flux_zone[k]), x[a[k]], y[a[k]]]
            for q in range(a[k] + 1, b[k]):
                ligne += (dx[q], dy[q])
            troncons.append(ligne)
        points = []
        for r in villages_zone.get(zs, pd.DataFrame()).itertuples(index=False):
            if pd.isna(r.lon) or pd.isna(r.lat):
                continue
            j = next((rang[q] for q in locales if aires[q]["as_id"] == r.as_id), None)
            points.append([int(round(r.lon * PRECISION)), int(round(r.lat * PRECISION)), r.village_name if isinstance(r.village_name, str) else None, j,
                           code_statut.get(r.attachment_status, 2), _entier(r.snap_distance_m), _entier(r.population)])
        bilan = {}
        if flux is not None:                                                  # par aire : kilomètres empruntés, flux × km, dont flux propre à la zone, flux maximal
            for j in locales:
                ici = lot[aire[lot] == j]
                propre = flux_zone_km[ici]
                bilan[j] = [round(float(longueur[ici][flux[ici] > 0].sum()) / 1000, 2), round(float(flux_km[ici].sum()), 1),
                            None if not len(ici) or np.isnan(propre).all() else round(float(np.nansum(propre)), 1), round(float(flux[ici].max()), 1) if len(ici) else 0.0]
        contenu = {"zs": zs, "nom": aires[locales[0]]["zs_name"], "classes": classes, "flux": flux is not None,
                   "aires": [[aires[j]["as_id"], aires[j]["as_name"], [[np.rint(np.asarray(an) * PRECISION).astype(int).ravel().tolist() for an in pol] for pol in aires[j]["polygons"]], bilan.get(j)]
                             for j in locales],
                   "e": troncons, "v": points}
        nom = file_name(zs)
        (sortie / nom).write_text("window.EMIP_RESEAU = window.EMIP_RESEAU || {};\nwindow.EMIP_RESEAU[" + json.dumps(zs) + "] = "
                                  + json.dumps(contenu, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
        connu = ~np.isnan(temps[lot])
        index[zs] = {"file": nom, "edges": len(troncons), "km": round(float(longueur[lot].sum()) / 1000, 1), "km_time": round(float(longueur[lot][connu].sum()) / 1000, 1),
                     "hours": round(float(temps[lot][connu].sum()) / 60, 1), "population": int(round(float(population[lot].sum())))}
    ensemble, od = None, None
    if flux is not None:
        paires = None
        if avec_paires:
            with np.load(fichier_paires, allow_pickle=False) as z:
                paires = {k: z[k] for k in z.files}
        province_ok = np.isin(graphe["province_code"], [j for j, p in enumerate(graphe["provinces"]) if str(p) in actives])
        ensemble = write_overview(sortie, lon, lat, offsets, graphe, flux, province_ok, overview_min_flow, overview_step_m, paires)
        if paires is not None:
            od = write_pairs(root, paires, set(actives), {str(a_["zs_id"]): a_["province_name"] for a_ in aires})
    index_fichier.write_text(json.dumps({"version": VERSION, "settings": reglages, "zones": index, "overview": ensemble, "pairs": od}, ensure_ascii=False), encoding="utf-8")
    return index


def overview_info(root: Path) -> dict | None:
    """Description de la carte d'ensemble écrite par write_maps ({file, edges, km, min_flow, step_m}), ou None."""
    index_fichier = Path(root) / "app" / "data" / "reseau" / "index.json"
    if not index_fichier.exists():
        return None
    ensemble = json.loads(index_fichier.read_text(encoding="utf-8")).get("overview")
    return ensemble if ensemble and (index_fichier.parent / ensemble["file"]).exists() else None


def pairs_info(root: Path) -> dict | None:
    """Fichiers d'itinéraires par zone écrits par write_maps ({zs_id: {file, partners}}), ou None."""
    index_fichier = Path(root) / "app" / "data" / "reseau" / "index.json"
    if not index_fichier.exists():
        return None
    od = json.loads(index_fichier.read_text(encoding="utf-8")).get("pairs")
    dossier = Path(root) / "app" / "data" / "od"
    return od if od and all((dossier / z["file"]).exists() for z in od.values()) else None
