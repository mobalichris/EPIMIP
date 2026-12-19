"""Poids des tronçons (étape 2) : temps de parcours, population rattachée, aire de santé.

Le cahier des charges demande de ne jamais confondre trois grandeurs ; ce module en calcule deux et laisse la troisième vide :

1. le coût de déplacement : `travel_time_min`, temps pour parcourir le tronçon, intégré le long de son tracé sur le
   raster de friction (minutes par mètre), d'où une vitesse équivalente ;
2. la population rattachée : `population_attached`, population des villages dont le point d'accroche est sur le tronçon.
   C'est une charge de desserte, pas un trafic ;
3. le volume qui emprunte le tronçon (flux) : non calculé ici, il viendra du modèle de mobilité.

Règles : un tronçon hors de l'emprise du raster n'a pas de temps (valeur manquante, jamais zéro) ; les mètres qui
tombent sur un pixel « barrière » (eau sous un pont, tracé décalé) reçoivent la friction moyenne du reste du tronçon
et sont comptés dans `barrier_m` ; un tronçon entièrement sur barrière n'a pas de temps.

Utilisation, depuis la racine du projet :  python -m src.network.edge_weights
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from src.network.road_network import ECHELLE, segment_lengths
from src.utils import gpkg_light
from src.utils.config import Settings, load_provinces, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso


class WeightsError(RuntimeError):
    """Calcul impossible (graphe absent, raster illisible)."""


# ---------------------------------------------------------------- raster de friction

def utm_forward(lon: np.ndarray, lat: np.ndarray, zone: int, north: bool = True):
    """Longitude et latitude WGS84 (degrés) -> est et nord UTM (mètres), par la série de Krüger à l'ordre 6.

    La série reste exacte au millimètre bien au-delà des six degrés d'un fuseau : elle sert ici à lire un raster livré
    dans un seul fuseau UTM pour tout le pays.
    """
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    n = f / (2 - f)
    grand_a = a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64 + n ** 6 / 256)
    alpha = (n / 2 - 2 * n ** 2 / 3 + 5 * n ** 3 / 16 + 41 * n ** 4 / 180 - 127 * n ** 5 / 288 + 7891 * n ** 6 / 37800,
             13 * n ** 2 / 48 - 3 * n ** 3 / 5 + 557 * n ** 4 / 1440 + 281 * n ** 5 / 630 - 1983433 * n ** 6 / 1935360,
             61 * n ** 3 / 240 - 103 * n ** 4 / 140 + 15061 * n ** 5 / 26880 + 167603 * n ** 6 / 181440,
             49561 * n ** 4 / 161280 - 179 * n ** 5 / 168 + 6601661 * n ** 6 / 7257600,
             34729 * n ** 5 / 80640 - 3418889 * n ** 6 / 1995840,
             212378941 * n ** 6 / 319334400)
    e = np.sqrt(f * (2 - f))
    phi, lam = np.radians(lat), np.radians(lon - (zone * 6 - 183))
    t = np.sinh(np.arctanh(np.sin(phi)) - e * np.arctanh(e * np.sin(phi)))
    xi, eta = np.arctan2(t, np.cos(lam)), np.arctanh(np.sin(lam) / np.sqrt(1 + t * t))
    est, nord = eta.copy(), xi.copy()
    for j, c in enumerate(alpha, start=1):
        est += c * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
        nord += c * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
    return 500000.0 + k0 * grand_a * est, (0.0 if north else 10000000.0) + k0 * grand_a * nord


def open_raster(path: Path) -> dict:
    """Ouvre un GeoTIFF à une bande de réels 32 bits sans bibliothèque géospatiale.

    Pris en charge : fichier en bandes ou en tuiles, non compressé ou compressé (LZW, Deflate : décodage par Pillow),
    coordonnées géographiques WGS84 ou fuseau UTM WGS84. Tout autre cas lève WeightsError.
    """
    with open(path, "rb") as f:
        tete = f.read(16)
        if tete[:2] not in (b"II", b"MM"):
            raise WeightsError(f"{Path(path).name} n'est pas un fichier TIFF")
        o = "<" if tete[:2] == b"II" else ">"
        grand = struct.unpack(o + "H", tete[2:4])[0] == 43
        f.seek(struct.unpack(o + ("Q" if grand else "I"), tete[8:16] if grand else tete[4:8])[0])
        n = struct.unpack(o + ("Q" if grand else "H"), f.read(8 if grand else 2))[0]
        taille = 20 if grand else 12
        brut = f.read(n * taille)
        types = {1: ("u1", 1), 2: (None, 1), 3: ("u2", 2), 4: ("u4", 4), 11: ("f4", 4), 12: ("f8", 8), 16: ("u8", 8)}
        balises = {}
        for i in range(n):
            e = brut[i * taille:(i + 1) * taille]
            balise, genre = struct.unpack(o + "HH", e[:4])
            combien = struct.unpack(o + ("Q" if grand else "I"), e[4:12] if grand else e[4:8])[0]
            valeur = e[12:20] if grand else e[8:12]
            if genre not in types:
                continue
            dtype, octets = types[genre]
            if combien * octets > len(valeur):
                f.seek(struct.unpack(o + ("Q" if grand else "I"), valeur)[0])
                donnees = f.read(combien * octets)
            else:
                donnees = valeur[:combien * octets]
            balises[balise] = donnees.decode("latin1").rstrip("\0") if dtype is None else np.frombuffer(donnees, dtype=o + dtype)
    nom = Path(path).name
    un = lambda b, defaut=None: int(balises[b][0]) if b in balises else defaut
    if un(258) != 32 or un(339, 1) != 3 or un(277, 1) != 1:
        raise WeightsError(f"{nom} : seul un raster à une bande de réels 32 bits est lu ici")
    if 33550 not in balises or 33922 not in balises:
        raise WeightsError(f"{nom} : géoréférencement absent")
    cles = {int(k): int(v) for k, _, _, v in np.asarray(balises.get(34735, np.zeros(4))).reshape(-1, 4)[1:]}
    projete = cles.get(3072)
    if projete is None and cles.get(2048, 4326) == 4326 and cles.get(1024, 2) == 2:
        crs = ("geographic",)
    elif projete is not None and (32601 <= projete <= 32660 or 32701 <= projete <= 32760):
        crs = ("utm", projete % 100, projete < 32700)
    else:
        raise WeightsError(f"{nom} : système de coordonnées non pris en charge (attendu : WGS84 géographique ou fuseau UTM WGS84)")
    largeur, hauteur = un(256), un(257)
    if 322 in balises:
        bloc_l, bloc_h, positions, tailles = un(322), un(323), balises[324], balises[325]
    else:
        bloc_l, bloc_h, positions, tailles = largeur, un(278, hauteur), balises[273], balises[279]
    absent = balises.get(42113)
    try:
        absent = None if absent is None or str(absent).strip().lower() == "nan" else np.float32(float(absent))
    except ValueError:
        absent = None
    return {"path": str(path), "name": nom, "order": o, "width": largeur, "height": hauteur, "block_w": bloc_l, "block_h": bloc_h, "blocks_per_row": -(-largeur // bloc_l),
            "offsets": positions.astype(np.int64), "counts": tailles.astype(np.int64), "compression": un(259, 1), "predictor": un(317, 1), "crs": crs,
            "x0": float(balises[33922][3]), "y0": float(balises[33922][4]), "dx": float(balises[33550][0]), "dy": float(balises[33550][1]), "nodata": absent,
            "cache": {}, "cache_blocks": max(16, int(300e6 // (bloc_l * bloc_h * 4))), "file": None, "non_positive": 0}


def _block(raster: dict, k: int) -> np.ndarray:
    """Bloc (tuile ou bande) numéro k, décodé ; les valeurs absentes, nulles ou négatives deviennent NaN (une friction nulle n'a pas de sens)."""
    cache = raster["cache"]
    if k in cache:
        return cache[k]
    if raster["file"] is None:
        raster["file"] = open(raster["path"], "rb")
    l = raster["block_w"]
    h = raster["block_h"] if l != raster["width"] else min(raster["block_h"], raster["height"] - k * raster["block_h"])       # la dernière bande peut être plus courte
    raster["file"].seek(int(raster["offsets"][k]))
    donnees = raster["file"].read(int(raster["counts"][k]))
    if raster["compression"] == 1:
        bloc = np.frombuffer(donnees, dtype=raster["order"] + "f4", count=l * h).reshape(h, l).astype(np.float32)
    else:
        try:
            from PIL import Image
        except ImportError as e:
            raise WeightsError(f"{raster['name']} est compressé : son décodage demande Pillow (pip install pillow)") from e
        import io

        longueur = len(donnees)
        donnees += b"\0" * (longueur % 2)
        o = raster["order"]
        entrees = [(256, 4, 1, l), (257, 4, 1, h), (258, 3, 1, 32), (259, 3, 1, raster["compression"]), (262, 3, 1, 1), (273, 4, 1, 8), (277, 3, 1, 1), (278, 4, 1, h), (279, 4, 1, longueur),
                   (317, 3, 1, raster["predictor"]), (339, 3, 1, 3)]
        champ = lambda t, g, c, v: struct.pack(o + "HHI", t, g, c) + (struct.pack(o + "HH", v, 0) if g == 3 else struct.pack(o + "I", v))
        mini = (b"II" if o == "<" else b"MM") + struct.pack(o + "HI", 42, 8 + len(donnees)) + donnees + struct.pack(o + "H", len(entrees)) + b"".join(champ(*e) for e in entrees) + struct.pack(o + "I", 0)
        try:
            bloc = np.array(Image.open(io.BytesIO(mini)), dtype=np.float32)
        except Exception as e:                                           # compression que Pillow ne sait pas lire, bloc abîmé
            raise WeightsError(f"{raster['name']} : bloc {k} illisible ({type(e).__name__})") from e
    if raster["nodata"] is not None:
        bloc[bloc == raster["nodata"]] = np.nan
    nuls = bloc <= 0
    if nuls.any():
        raster["non_positive"] += int(nuls.sum())
        bloc[nuls] = np.nan
    if len(cache) >= raster["cache_blocks"]:
        for ancien in list(cache)[:len(cache) // 2]:
            del cache[ancien]
    cache[k] = bloc
    return bloc


def _read(raster: dict, ligne: np.ndarray, colonne: np.ndarray) -> np.ndarray:
    dedans = (colonne >= 0) & (colonne < raster["width"]) & (ligne >= 0) & (ligne < raster["height"])
    sortie = np.full(len(ligne), np.nan, dtype=np.float32)
    ou = np.nonzero(dedans)[0]
    if not len(ou):
        return sortie
    l, c = ligne[ou], colonne[ou]
    bloc = (l // raster["block_h"]) * raster["blocks_per_row"] + c // raster["block_w"]
    ordre = np.argsort(bloc, kind="stable")
    bornes = np.nonzero(np.concatenate([[True], bloc[ordre][1:] != bloc[ordre][:-1], [True]]))[0]
    for i in range(len(bornes) - 1):
        lot = ordre[bornes[i]:bornes[i + 1]]
        sortie[ou[lot]] = _block(raster, int(bloc[lot[0]]))[l[lot] % raster["block_h"], c[lot] % raster["block_w"]]
    return sortie


def sample(raster: dict, lon: np.ndarray, lat: np.ndarray, tolerance_px: int = 0) -> np.ndarray:
    """Valeur du pixel sous chaque point ; NaN hors de l'emprise ou sans donnée.

    Avec `tolerance_px` = k, c'est la plus petite valeur des pixels à k pixels au plus du point : un tracé décalé d'un pixel
    par rapport à la route dessinée dans le raster reçoit ainsi la friction de cette route, et non celle du terrain voisin.
    """
    x, y = (lon, lat) if raster["crs"][0] == "geographic" else utm_forward(lon, lat, raster["crs"][1], raster["crs"][2])
    colonne = np.floor((x - raster["x0"]) / raster["dx"]).astype(np.int64)
    ligne = np.floor((raster["y0"] - y) / raster["dy"]).astype(np.int64)
    meilleur = np.full(len(lon), np.nan, dtype=np.float32)
    for dl in range(-tolerance_px, tolerance_px + 1):
        for dc in range(-tolerance_px, tolerance_px + 1):
            meilleur = np.fmin(meilleur, _read(raster, ligne + dl, colonne + dc))
    return meilleur


# ---------------------------------------------------------------- temps de parcours

def edge_travel_time(lon: np.ndarray, lat: np.ndarray, offsets: np.ndarray, start: np.ndarray, end: np.ndarray, raster: dict, spacing_m: float, barrier: float,
                     tolerance_px: int = 0, lot: int = 400_000) -> dict:
    """Temps de parcours de chaque tronçon : somme, le long du tracé, de la friction (minutes par mètre) multipliée par la longueur parcourue."""
    n, m = len(lon), len(start)
    reel = np.ones(n - 1, dtype=bool)
    reel[offsets[1:-1] - 1] = False
    tous = np.nonzero(reel)[0]
    longueur, metres_connus, metres_eau, metres_praticables, minutes = (np.zeros(m) for _ in range(5))
    echantillons = 0
    for debut in range(0, len(tous), lot):                                         # par lots de segments, pour borner la mémoire
        seg = tous[debut:debut + lot]
        metres = _longueurs(lon, lat, seg)
        parts = np.maximum(1, np.ceil(metres / spacing_m)).astype(np.int64)        # chaque segment est coupé en parts égales, échantillonnées en leur milieu
        porteur = np.repeat(np.arange(len(seg)), parts)
        rang = np.arange(len(porteur)) - np.repeat(np.cumsum(parts) - parts, parts)
        t = (rang + 0.5) / parts[porteur]
        s = seg[porteur]
        friction = sample(raster, lon[s] + t * (lon[s + 1] - lon[s]), lat[s] + t * (lat[s + 1] - lat[s]), tolerance_px)
        pas = metres[porteur] / parts[porteur]
        troncon = np.searchsorted(start, s, side="right") - 1
        dans = (troncon >= 0) & (s < end[np.clip(troncon, 0, None)])
        troncon, friction, pas = troncon[dans], friction[dans], pas[dans]
        connu, eau = ~np.isnan(friction), friction >= barrier
        praticable = connu & ~eau
        longueur += np.bincount(troncon, weights=pas, minlength=m)
        metres_connus += np.bincount(troncon, weights=pas * connu, minlength=m)
        metres_eau += np.bincount(troncon, weights=pas * eau, minlength=m)
        metres_praticables += np.bincount(troncon, weights=pas * praticable, minlength=m)
        minutes += np.bincount(troncon, weights=np.where(praticable, friction * pas, 0.0), minlength=m)
        echantillons += int(len(friction))
    complet = (metres_connus >= longueur * (1 - 1e-9)) & (metres_praticables > 0)      # tout le tracé est dans l'emprise, et pas seulement sur l'eau
    moyenne = np.divide(minutes, metres_praticables, out=np.full(m, np.nan), where=metres_praticables > 0)
    temps = np.where(complet, minutes + metres_eau * moyenne, np.nan)                  # les mètres sur barrière prennent la friction moyenne du reste
    return {"travel_time_min": temps, "friction_coverage": np.divide(metres_connus, longueur, out=np.zeros(m), where=longueur > 0), "barrier_m": np.where(complet, metres_eau, np.nan),
            "samples": echantillons}


def _longueurs(lon: np.ndarray, lat: np.ndarray, seg: np.ndarray) -> np.ndarray:
    """Longueur des segments d'indices `seg` (du sommet seg au sommet seg + 1)."""
    paires_lon, paires_lat = np.column_stack([lon[seg], lon[seg + 1]]).ravel(), np.column_stack([lat[seg], lat[seg + 1]]).ravel()
    return segment_lengths(paires_lon, paires_lat)[::2]


# ---------------------------------------------------------------- aires de santé

def simplified_areas(path: Path, tolerance: float) -> list:
    """Aires de santé avec leurs limites simplifiées : [{as_id, as_name, zs_id, zs_name, province_name, polygons}]."""
    aires = []
    for attributs, geometrie in gpkg_light.read_layer(path):
        if geometrie is None or geometrie[0] != "polygons":
            continue
        polygones = gpkg_light.simplify_polygons(geometrie[1], tolerance, decimales=5)
        if polygones:
            aires.append({**{c: attributs.get(c) for c in ("as_id", "as_name", "zs_id", "zs_name", "province_name")}, "polygons": polygones})
    return aires


def locate_in_areas(x: np.ndarray, y: np.ndarray, aires: list) -> np.ndarray:
    """Indice de l'aire qui contient chaque point (-1 si aucune), sur les limites simplifiées."""
    resultat = np.full(len(x), -1, dtype=np.int32)
    ordre = np.argsort(x, kind="stable")
    xs = x[ordre]
    for i, aire in enumerate(aires):
        for anneaux in aire["polygons"]:
            exterieur = np.asarray(anneaux[0])
            a, b = np.searchsorted(xs, [exterieur[:, 0].min(), exterieur[:, 0].max()])
            candidats = ordre[a:b]
            candidats = candidats[(y[candidats] >= exterieur[:, 1].min()) & (y[candidats] <= exterieur[:, 1].max()) & (resultat[candidats] < 0)]
            if not len(candidats):
                continue
            dedans = _dans_anneau(x[candidats], y[candidats], exterieur)
            for trou in anneaux[1:]:
                dedans &= ~_dans_anneau(x[candidats], y[candidats], np.asarray(trou))
            resultat[candidats[dedans]] = i
    return resultat


def _dans_anneau(x: np.ndarray, y: np.ndarray, anneau: np.ndarray) -> np.ndarray:
    dedans = np.zeros(len(x), dtype=bool)
    for (x1, y1), (x2, y2) in zip(anneau[:-1], anneau[1:]):
        if y1 == y2:
            continue
        traverse = (y1 > y) != (y2 > y)
        dedans ^= traverse & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    return dedans


# ---------------------------------------------------------------- exécution

def find_raster(settings: Settings, nom: str):
    for dossier in (settings.root / "data", settings.raw / "geographic" / "friction"):
        if (dossier / nom).exists():
            return dossier / nom
    return None


def run(settings: Settings, config: dict, log=None) -> dict:
    cfg = config.get("edge_weights") or {}
    dossier = settings.processed / "networks"
    if not (dossier / "road_graph.npz").exists() or not (dossier / "roads_extract.npz").exists():
        raise WeightsError("graphe absent : lancer d'abord python -m src.network.road_network")
    with np.load(dossier / "roads_extract.npz", allow_pickle=False) as z:
        lon, lat, offsets = z["lon"] / ECHELLE, z["lat"] / ECHELLE, z["offsets"]
    with np.load(dossier / "road_graph.npz", allow_pickle=False) as z:
        g = {k: z[k] for k in ("start", "end", "length_m", "class_code", "classes", "province_code", "provinces")}
    m = len(g["start"])
    rapport = {"generated_at": now_iso(), "edges": int(m), "km": round(float(g["length_m"].sum()) / 1000, 1)}

    # 1. temps de parcours
    chemin = find_raster(settings, cfg.get("friction_raster") or "")
    if chemin is None:
        temps = {"travel_time_min": np.full(m, np.nan), "friction_coverage": np.zeros(m), "barrier_m": np.full(m, np.nan)}
        rapport["travel_time"] = {"status": "raster de friction absent", "raster": cfg.get("friction_raster")}
        if log:
            log.warning(f"Raster de friction introuvable ({cfg.get('friction_raster')}) : aucun temps de parcours n'est calculé")
    else:
        raster = open_raster(chemin)
        seuil = float(cfg.get("barrier_threshold_min_per_m", 100))
        tolerance = int(cfg.get("friction_tolerance_px", 0))
        temps = edge_travel_time(lon, lat, offsets, g["start"], g["end"], raster, float(cfg.get("sample_spacing_m", 30)), seuil, tolerance)
        t, km = temps["travel_time_min"], g["length_m"] / 1000
        ok = ~np.isnan(t)
        vitesse = np.divide(km * 60, t, out=np.full(m, np.nan), where=ok & (t > 0))

        def par(codes, noms):
            sortie = {}
            for j, nom in enumerate(noms):
                c = (codes == j)
                d = c & ok
                sortie[str(nom)] = {"edges": int(c.sum()), "km": round(float(km[c].sum()), 1), "km_with_time": round(float(km[d].sum()), 1),
                                    "hours": round(float(t[d].sum()) / 60, 1), "speed_kmh": round(float(km[d].sum() * 60 / t[d].sum()), 2) if d.any() and t[d].sum() > 0 else None}
            return sortie

        rapport["travel_time"] = {
            "status": "calcule", "raster": raster["name"], "unit": cfg.get("friction_unit"), "pixel": raster["dx"],
            "crs": "WGS84 géographique (degrés)" if raster["crs"][0] == "geographic" else f"WGS84 / UTM fuseau {raster['crs'][1]}{'N' if raster['crs'][2] else 'S'} (mètres)",
            "extent": [raster["x0"], raster["y0"] - raster["dy"] * raster["height"], raster["x0"] + raster["dx"] * raster["width"], raster["y0"]],
            "non_positive_values_ignored": raster["non_positive"],
            "sample_spacing_m": cfg.get("sample_spacing_m", 30), "friction_tolerance_px": tolerance, "samples": temps["samples"], "barrier_threshold_min_per_m": seuil,
            "edges_with_time": int(ok.sum()), "km_with_time": round(float(km[ok].sum()), 1), "share_of_km_with_time": round(float(km[ok].sum() / km.sum()), 4),
            "edges_crossing_barrier": int((np.nan_to_num(temps["barrier_m"]) > 0).sum()), "barrier_km": round(float(np.nansum(temps["barrier_m"])) / 1000, 1),
            "speed_kmh_quantiles": {f"p{q}": round(float(np.nanquantile(vitesse, q / 100)), 2) for q in (5, 25, 50, 75, 95)} if ok.any() else None,
            "by_province": par(g["province_code"], g["provinces"]), "by_class": par(g["class_code"], g["classes"]),
        }
        if log:
            r = rapport["travel_time"]
            log.info(f"Temps de parcours : {r['edges_with_time']:,} tronçons sur {m:,} ({100 * r['share_of_km_with_time']:.1f} % de la longueur) ; "
                     f"vitesse équivalente médiane {r['speed_kmh_quantiles']['p50']} km/h ; {r['edges_crossing_barrier']:,} tronçons franchissent une barrière du raster".replace(",", " "))

    # 2. population rattachée (villages rattachés seulement, si la distance maximale est fixée)
    population, villages = np.zeros(m), np.zeros(m, dtype=np.int32)
    attache = pd.read_csv(dossier / "village_attachment.csv", usecols=["village_id", "edge_id", "attachment_status"])
    attache = attache[attache["edge_id"].notna() & (attache["attachment_status"] != "non_rattachable")]
    fichier_pop = settings.processed / "population" / "population_villages.csv"
    if fichier_pop.exists():
        pop = pd.read_csv(fichier_pop, usecols=["village_id", "population"])
        attache = attache.merge(pop, on="village_id", how="left")
        k = attache["edge_id"].to_numpy(dtype=np.int64)
        population = np.bincount(k, weights=attache["population"].fillna(0).to_numpy(), minlength=m)
        villages = np.bincount(k, minlength=m).astype(np.int32)
        rapport["population"] = {"status": "calcule", "villages_attached": int(len(attache)), "villages_without_population": int(attache["population"].isna().sum()),
                                 "population_attached": round(float(population.sum())), "edges_with_villages": int((villages > 0).sum())}
    else:
        rapport["population"] = {"status": "population_villages.csv absent : lancer python -m src.spatial.population_analysis"}

    # 3. aire de santé de chaque tronçon (milieu du tracé)
    aires, indice = [], np.full(m, -1, dtype=np.int32)
    fichier_aires = settings.processed / "geographic" / "health_areas.gpkg"
    if fichier_aires.exists():
        aires = simplified_areas(fichier_aires, float(cfg.get("area_tolerance_deg", 0.0003)))
        milieu = (g["start"] + g["end"]) // 2
        indice = locate_in_areas(lon[milieu], lat[milieu], aires)
        rapport["areas"] = {"areas": len(aires), "edges_located": int((indice >= 0).sum()), "edges_outside_areas": int((indice < 0).sum())}
        (dossier / "areas_simplified.json").write_text(json.dumps(aires, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    np.savez_compressed(dossier / "edge_weights.npz", travel_time_min=temps["travel_time_min"].astype(np.float32), friction_coverage=temps["friction_coverage"].astype(np.float32),
                        barrier_m=temps["barrier_m"].astype(np.float32), population_attached=population.astype(np.float32), villages_attached=villages, area_index=indice,
                        area_ids=np.array([a["as_id"] or "" for a in aires], dtype=str))
    rapport["definitions"] = {
        "travel_time_min": "minutes pour parcourir le tronçon : somme de friction × longueur le long du tracé ; manquant hors de l'emprise du raster",
        "population_attached": "population des villages rattachés dont le point d'accroche est sur le tronçon ; ce n'est pas un trafic",
        "flow_volume": "volume de mobilité empruntant le tronçon : calculé à part par src.mobility.flow_assignment (edge_flows.npz), jamais confondu avec les deux poids ci-dessus"}
    (dossier / "edge_weights_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    if log:
        log.info(f"Population rattachée : {rapport['population'].get('population_attached', 'non calculée')} ; tronçons situés dans une aire : {rapport.get('areas', {}).get('edges_located', 0)} sur {m}")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : poids des tronçons (temps de parcours, population rattachée)").parse_args(argv)
    settings = load_settings()
    load_provinces()
    log = get_logger("emip.network", settings.logs, prefix="edge_weights")
    try:
        run(settings, load_yaml("network.yaml"), log=log)
    except WeightsError as e:
        log.error(f"Calcul impossible : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
