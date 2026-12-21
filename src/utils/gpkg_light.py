"""Lecture légère d'un GeoPackage, sans bibliothèque géospatiale.

Le tableau de bord doit pouvoir être préparé sur n'importe quel poste : ce module lit les couches
de polygones et de points avec la bibliothèque standard (sqlite3) et numpy. Il sert à l'affichage
(limites simplifiées) et à situer des points dans des zones ; les traitements géographiques de la
plateforme continuent d'utiliser GeoPandas.

Limites assumées : couches en EPSG:4326 (longitude, latitude), géométries Point, LineString, Polygon
et leurs formes multiples. Tout autre cas lève GpkgError : rien n'est deviné.
"""
from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

import numpy as np

_ENVELOPPE = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


class GpkgError(ValueError):
    """Couche illisible par ce lecteur (autre système de coordonnées, type de géométrie non pris en charge)."""


def _wkb(b: bytes, pos: int = 0):
    """Décode une géométrie WKB : ("point", (x, y)), ("lines", [ligne, ...]) ou ("polygons", [[anneau extérieur, trous...], ...]), et la position suivante."""
    ordre = "<" if b[pos] == 1 else ">"
    code = struct.unpack_from(ordre + "I", b, pos + 1)[0]
    pos += 5
    drapeaux, code = code & 0xE0000000, code & 0x1FFFFFFF           # variante EWKB : dimensions dans les bits de poids fort
    if drapeaux & 0x20000000:                                       # identifiant de système de coordonnées intercalé
        pos += 4
    base, dim = code % 1000, 2 + {0: 0, 1: 1, 2: 1, 3: 2}[code // 1000]
    dim += bool(drapeaux & 0x80000000) + bool(drapeaux & 0x40000000)

    def anneaux(pos):
        n = struct.unpack_from(ordre + "I", b, pos)[0]
        pos += 4
        sortie = []
        for _ in range(n):
            k = struct.unpack_from(ordre + "I", b, pos)[0]
            pos += 4
            sortie.append(np.frombuffer(b, dtype=ordre + "f8", count=k * dim, offset=pos).reshape(k, dim)[:, :2].astype(float))
            pos += 8 * k * dim
        return sortie, pos

    if base == 1:
        xy = struct.unpack_from(ordre + "dd", b, pos)
        return ("point", xy), pos + 8 * dim
    if base == 2:
        k = struct.unpack_from(ordre + "I", b, pos)[0]
        ligne = np.frombuffer(b, dtype=ordre + "f8", count=k * dim, offset=pos + 4).reshape(k, dim)[:, :2].astype(float)
        return ("lines", [ligne] if k else []), pos + 4 + 8 * k * dim
    if base == 3:
        r, pos = anneaux(pos)
        return ("polygons", [r] if r else []), pos
    if base in (4, 5, 6):
        n = struct.unpack_from(ordre + "I", b, pos)[0]
        pos += 4
        parties, premier = [], None
        for _ in range(n):
            (nature, valeur), pos = _wkb(b, pos)
            if nature == "point":
                premier = premier or valeur
            else:
                parties += valeur
        return (("point", premier) if base == 4 else (("lines" if base == 5 else "polygons"), parties)), pos
    raise GpkgError(f"type de géométrie non pris en charge (code WKB {code})")


def geometry(blob):
    """Géométrie d'un blob GeoPackage ; None si elle est vide ou absente."""
    return _geometrie(blob)


def _geometrie(blob):
    if blob is None or len(blob) < 8 or blob[:2] != b"GP":
        return None
    drapeaux = blob[3]
    if drapeaux & 0x10:                                             # géométrie vide
        return None
    return _wkb(bytes(blob), 8 + _ENVELOPPE[(drapeaux >> 1) & 7])[0]


def read_layer(path: Path, table: str | None = None) -> list:
    """Lignes d'une couche : [(attributs, géométrie)] ; géométrie None si elle est vide.

    `table` : nom de la couche ; par défaut la première couche d'entités du fichier.
    """
    connexion = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        couches = connexion.execute("select table_name, column_name, srs_id from gpkg_geometry_columns").fetchall()
        if not couches:
            raise GpkgError(f"aucune couche d'entités dans {Path(path).name}")
        nom, colonne, srs = next((c for c in couches if c[0] == table), couches[0]) if table else couches[0]
        if table and nom != table:
            raise GpkgError(f"couche « {table} » absente de {Path(path).name}")
        if srs != 4326:
            raise GpkgError(f"{Path(path).name} : système de coordonnées {srs}, seul EPSG:4326 est lu par ce lecteur")
        curseur = connexion.execute(f'select * from "{nom}"')
        champs = [d[0] for d in curseur.description]
        lignes = []
        for ligne in curseur:
            attributs = dict(zip(champs, ligne))
            lignes.append((attributs, _geometrie(attributs.pop(colonne))))
        return lignes
    finally:
        connexion.close()


def read_attributes(path: Path, table: str | None = None) -> list:
    """Attributs d'une couche, sans la géométrie ni la clé interne : une liste de dictionnaires, dans l'ordre du fichier.

    Tient lieu de pyogrio.read_dataframe(..., read_geometry=False) là où pyogrio n'est pas installé : un GeoPackage est une
    base SQLite, sa table d'attributs se lit avec la bibliothèque standard. `table` : par défaut la première couche d'entités.
    """
    connexion = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        couches = connexion.execute("select table_name, column_name from gpkg_geometry_columns").fetchall()
        if not couches:
            raise GpkgError(f"aucune couche d'entités dans {Path(path).name}")
        nom, geometrie = next((c for c in couches if c[0] == table), couches[0]) if table else couches[0]
        if table and nom != table:
            raise GpkgError(f"couche « {table} » absente de {Path(path).name}")
        cle = {ligne[1] for ligne in connexion.execute(f'pragma table_info("{nom}")') if ligne[5]}       # colonne(s) de clé primaire (fid)
        curseur = connexion.execute(f'select * from "{nom}"')
        champs = [d[0] for d in curseur.description]
        gardes = [i for i, c in enumerate(champs) if c != geometrie and c not in cle]
        return [{champs[i]: ligne[i] for i in gardes} for ligne in curseur]
    finally:
        connexion.close()


def simplify_ring(points: np.ndarray, tolerance: float):
    """Douglas-Peucker sur un anneau fermé ; None si l'anneau se réduit à moins de quatre sommets."""
    n = len(points)
    if n < 4:
        return None
    garde = np.zeros(n, dtype=bool)
    garde[0] = garde[-1] = True
    pile, seuil = [(0, n - 1)], tolerance * tolerance
    while pile:
        i, j = pile.pop()
        if j <= i + 1:
            continue
        a, segment, milieu = points[i], points[j] - points[i], points[i + 1:j]
        longueur = float(segment @ segment)
        if longueur == 0.0:
            ecart = ((milieu - a) ** 2).sum(axis=1)
        else:
            t = np.clip(((milieu - a) @ segment) / longueur, 0.0, 1.0)
            ecart = ((milieu - (a + t[:, None] * segment)) ** 2).sum(axis=1)
        k = int(ecart.argmax())
        if ecart[k] > seuil:
            pile += [(i, i + 1 + k), (i + 1 + k, j)]
            garde[i + 1 + k] = True
    resultat = points[garde]
    return resultat if len(resultat) >= 4 else None


def simplify_polygons(polygones: list, tolerance: float, decimales: int = 4) -> list:
    """Polygones simplifiés pour l'affichage. Si tout disparaît, le plus grand anneau est gardé tel quel : une zone ne s'efface jamais."""
    sortie = []
    for anneaux in polygones:
        if not anneaux:
            continue
        exterieur = simplify_ring(anneaux[0], tolerance)
        if exterieur is None:
            continue
        trous = [t for t in (simplify_ring(a, tolerance) for a in anneaux[1:]) if t is not None]
        sortie.append([np.round(a, decimales).tolist() for a in [exterieur] + trous])
    if not sortie and polygones:
        plus_grand = max((a[0] for a in polygones if a), key=len, default=None)
        if plus_grand is not None and len(plus_grand) >= 4:
            sortie.append([np.round(plus_grand, decimales + 1).tolist()])
    return sortie


def _dans_anneau(x: float, y: float, anneau: np.ndarray) -> bool:
    x1, y1, x2, y2 = anneau[:-1, 0], anneau[:-1, 1], anneau[1:, 0], anneau[1:, 1]
    traverse = (y1 > y) != (y2 > y)
    if not traverse.any():
        return False
    x1, y1, x2, y2 = x1[traverse], y1[traverse], x2[traverse], y2[traverse]
    return bool(np.count_nonzero(x < (x2 - x1) * (y - y1) / (y2 - y1) + x1) % 2)


def contains(polygones: list, x: float, y: float) -> bool:
    """Vrai si le point est dans l'un des polygones (anneau extérieur, hors trous)."""
    return any(anneaux and _dans_anneau(x, y, anneaux[0]) and not any(_dans_anneau(x, y, t) for t in anneaux[1:]) for anneaux in polygones)


def bounds(polygones: list):
    """Emprise (xmin, ymin, xmax, ymax) ; None sans géométrie."""
    exterieurs = [a[0] for a in polygones if a]
    if not exterieurs:
        return None
    tout = np.vstack(exterieurs)
    return float(tout[:, 0].min()), float(tout[:, 1].min()), float(tout[:, 0].max()), float(tout[:, 1].max())
