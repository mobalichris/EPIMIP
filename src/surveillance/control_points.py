"""Points d'entrée (PoE) et points de contrôle (PoC) : registre, activité quotidienne, alertes détectées.

Trois classeurs du programme sont lus là où ils ont été déposés (config/surveillance.yaml) :

- la cartographie des points par coordination provinciale : nom, catégorie, nature, zone et aire de santé, coordonnées,
  statut d'activation, cabane, briefing, kit d'activation, équipements de gestion des données, date d'activation, partenaire ;
- la base de mobilité des coordinations : par jour et par point, voyageurs passés, dépistés, ayant lavé les mains,
  sensibilisés, refus, alertes et corps sans vie ;
- la liste des alertes détectées aux points. C'est une liste nominative : seuls des comptes en sortent. Les noms,
  téléphones, identifiants, lieux de résidence et observations ne sont écrits nulle part.

Règles : une cellule vide ou illisible reste manquante (jamais zéro) ; un total est recalculé à partir de son détail quand
le détail existe ; une ligne strictement répétée n'est comptée qu'une fois ; rien n'est corrigé en silence, chaque écart
est compté dans le rapport. Les noms de zones sont rapprochés du référentiel par écriture identique (sans casse ni
accents) ou par une ligne de config/control_point_aliases.csv.

Utilisation, depuis la racine du projet :  python -m src.surveillance.control_points
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from src.utils.config import ProvinceRegistry, Settings, load_provinces, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso
from src.utils.text import normalize

MATCHED, ALIAS, OTHER_PROVINCE, AMBIGUOUS, UNKNOWN, MISSING, OUTSIDE = "rattachee", "alias", "autre_province", "ambigue", "inconnue", "absente", "hors_perimetre"
MEASURES = ("passed", "screened", "washed", "sensitized")
COUNTS = ["passed_m", "passed_f", "passed", "screened_m", "screened_f", "screened", "refused_screening", "washed", "refused_washing", "sensitized", "alerts_alive", "bodies"]
RATES = ["screened", "washed", "sensitized", "refused_screening", "refused_washing"]      # rapportés aux passages des seules journées où les deux valeurs sont renseignées
DETAIL = ["passed_in", "passed_out", "passed_under5", "passed_over5", "screened_in", "screened_out", "screened_under5", "screened_over5"]
SYMPTOMS = ["fever", "bloody_diarrhoea", "headache", "rash", "fatigue", "muscle_pain", "abdominal_pain", "vomiting"]
LAT_RANGE, LON_RANGE = (-14.0, 6.0), (12.0, 32.0)        # emprise du pays : au-delà, la coordonnée est une erreur de saisie


class ControlPointsError(RuntimeError):
    """Import impossible (aucun fichier, référentiel absent, bibliothèque manquante)."""


# ---------------------------------------------------------------------------------------------- lecture élémentaire
def text(v) -> str | None:
    """Texte d'une cellule, espaces réduits ; None si la cellule est vide."""
    if v is None:
        return None
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s or None


def number(v) -> float:
    """Nombre d'une cellule ; manquant (NaN) pour une cellule vide ou un texte qui n'est pas un nombre."""
    if isinstance(v, bool) or v is None:
        return np.nan
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("\u202f", "").replace("\u00a0", "").replace(" ", "")
    return float(s) if re.fullmatch(r"\d+", s) else np.nan


def day(v) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return None


def yes_no(v) -> bool | None:
    """Oui/Non d'une cellule ; None pour vide, « RAS », « ND » ou toute autre valeur."""
    n = normalize(v)
    return True if n == "oui" else False if n == "non" else None


def read_workbook(path: Path) -> dict:
    """Feuilles d'un classeur : {nom: lignes de valeurs}. Les formules sont lues par leur dernier résultat enregistré."""
    try:
        import openpyxl
    except ImportError as erreur:                                  # pragma: no cover
        raise ControlPointsError("openpyxl est nécessaire pour lire les classeurs Excel (pip install openpyxl)") from erreur
    classeur = openpyxl.load_workbook(path, read_only=True, data_only=True)
    feuilles = {}
    for ws in classeur.worksheets:
        lignes = [list(r) for r in ws.iter_rows(values_only=True)]
        largeur = max((len(r) for r in lignes), default=0)
        feuilles[ws.title] = [r + [None] * (largeur - len(r)) for r in lignes]
    classeur.close()
    return feuilles


def find_file(settings: Settings, folders: list, pattern: str) -> Path | None:
    """Fichier le plus récent dont le nom suit `pattern`, dans le premier dossier qui en contient un."""
    data = settings.raw.parent
    for dossier in folders:
        d = data if dossier in (".", "") else data / dossier
        if not d.exists():
            continue
        trouves = [f for f in d.iterdir() if f.is_file() and not f.name.startswith(("~", ".")) and fnmatch.fnmatch(f.name.lower(), pattern.lower())]
        if trouves:
            return max(trouves, key=lambda f: f.stat().st_mtime)
    return None


def resolve_columns(header: list, roles: dict) -> tuple:
    """Rôle -> indice de colonne, d'après les en-têtes (comparaison normalisée) ; et la liste des rôles introuvables."""
    cles = [normalize(h) for h in header]
    trouve, manquants = {}, []
    for role, nom in roles.items():
        n = normalize(nom)
        if n in cles:
            trouve[role] = cles.index(n)
        else:
            manquants.append(role)
    return trouve, manquants


def iso_week(d: dt.date) -> tuple:
    """(année ISO, semaine ISO, lundi de la semaine)."""
    a, s, j = d.isocalendar()
    return a, s, d - dt.timedelta(days=j - 1)


def week_start(year: int, week: int) -> dt.date | None:
    try:
        return dt.date.fromisocalendar(int(year), int(week), 1)
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------------------------- noms de points et de zones
def point_key(name) -> str:
    """Clé de rapprochement d'un nom de point : sans casse, accents ni ponctuation, sans le mot « PoC » ou « PoE » en tête."""
    s = re.sub(r"^\s*(po[ce]s?)\b[\s:/-]*", "", text(name) or "", flags=re.I)
    return normalize(s)


def zone_base(label) -> str:
    """Nom de zone sans le préfixe « Zone de santé de », « ZS »…"""
    s = text(label) or ""
    s = re.sub(r"^(zone de sant[ée]|zs\s*de|zsde|zs|z\.s\.?)\b\s*(d['’]|des?\b|du\b|de la\b)?\s*", "", s, flags=re.I)
    return s.strip(" -:'’")


class ZoneIndex:
    """Rapproche un nom de zone de santé du référentiel des provinces suivies."""

    def __init__(self, zones: pd.DataFrame, aliases: pd.DataFrame | None, registry: ProvinceRegistry):
        self.registry = registry
        self.active = {p.name for p in registry.active}
        self.par_cle: dict = {}
        for z in zones.itertuples(index=False):
            self.par_cle.setdefault(normalize(z.zs_name), []).append((z.zs_id, z.zs_name, z.province_name))
        self.alias: dict = {}
        if aliases is not None:
            for a in aliases.itertuples(index=False):
                self.alias[(normalize(a.province_name), normalize(zone_base(a.source_name)))] = (normalize(a.reference_name), str(getattr(a, "status", "") or ""))
        self.alias_used: Counter = Counter()

    def province(self, label) -> str | None:
        p = self.registry.match(label)
        return p.name if p else None

    def match(self, label, province: str | None) -> dict:
        vide = {"zs_id": None, "zs_name": None, "zone_province": None}
        brut = text(label)
        if not brut:
            return {**vide, "zone_match": MISSING}
        if province and province not in self.active:
            return {**vide, "zone_match": OUTSIDE}
        cle, statut = normalize(zone_base(brut)), MATCHED
        if (normalize(province), cle) in self.alias:
            self.alias_used[(province, brut)] += 1
            cle, statut = self.alias[(normalize(province), cle)][0], ALIAS
        candidats = self.par_cle.get(cle, [])
        ici = [c for c in candidats if c[2] == province]
        if len(ici) == 1:
            return {"zs_id": ici[0][0], "zs_name": ici[0][1], "zone_province": ici[0][2], "zone_match": statut}
        if len(ici) > 1 or (not ici and len(candidats) > 1):
            return {**vide, "zone_match": AMBIGUOUS}
        if len(candidats) == 1:                                    # zone d'une autre province suivie que celle de la feuille
            return {"zs_id": candidats[0][0], "zs_name": candidats[0][1], "zone_province": candidats[0][2], "zone_match": OTHER_PROVINCE}
        if statut == MATCHED:                                      # écriture connue par une correspondance d'une autre province (ligne rangée dans la mauvaise feuille)
            ailleurs = {v[0] for (prov, k), v in self.alias.items() if k == cle and prov != normalize(province)}
            cibles = [c for a in ailleurs for c in self.par_cle.get(a, [])]
            if len(ailleurs) == 1 and len(cibles) == 1:
                self.alias_used[(cibles[0][2], brut)] += 1
                return {"zs_id": cibles[0][0], "zs_name": cibles[0][1], "zone_province": cibles[0][2], "zone_match": OTHER_PROVINCE}
        return {**vide, "zone_match": UNKNOWN}


# ---------------------------------------------------------------------------------------------- coordonnées
_DMS = re.compile(r"([NSEWO])?\s*(\d{1,3})\s*°\s*(\d{1,2})\s*'\s*(\d{1,2}(?:[.,]\d+)?)?\s*[\"']*\s*([NSEWO])?(?![A-Z])")
_DEC = re.compile(r"([NSEWO])?\s*(\d{1,3}(?:[.,]\d+)?)\s*[°\"']*\s*([NSEWO])?(?![A-Z])")


def parse_coordinate(v) -> tuple:
    """(degrés décimaux ou None, axe « lat », « lon » ou None) d'une cellule de coordonnée, quel que soit son format.

    Formats rencontrés : nombre, « 25.37°E », « 29°18'24.4''E », « N 01° 44' 08" ou 1.73556 », « E29°32'13,866'' ».
    L'axe vient de la lettre N, S, E, W ou O quand elle est écrite ; sinon il reste à déduire de la valeur.
    """
    if isinstance(v, bool):
        return None, None
    if isinstance(v, (int, float)):
        return (float(v), None) if np.isfinite(v) else (None, None)
    s = text(v)
    if not s:
        return None, None
    t = s.upper().replace("’", "'").replace("‘", "'").replace("′", "'").replace("″", '"').replace("”", '"').replace("“", '"').replace("''", '"').replace("º", "°")
    t = re.sub(r"(\d)\s*°\s*\.(\d)", r"\1.\2", t)                 # « 0°.287907 » : degré écrit au milieu du nombre
    avant, ou, apres = t.partition(" OU ")
    lettre = None
    if ou:                                                         # la valeur décimale est écrite en clair après « ou »
        m = _DEC.search(apres)
        valeur = float(m.group(2).replace(",", ".")) if m else None
        l = re.search(r"(?<![A-Z])([NSEWO])(?![A-Z])", avant) or re.search(r"(?<![A-Z])([NSEWO])(?![A-Z])", apres)
        lettre = l.group(1) if l else None
    else:
        m = _DMS.search(t)
        if m:
            valeur = float(m.group(2)) + float(m.group(3)) / 60 + (float(m.group(4).replace(",", ".")) / 3600 if m.group(4) else 0.0)
            lettre = m.group(1) or m.group(5)
        else:
            m = _DEC.search(t)
            valeur = float(m.group(2).replace(",", ".")) if m else None
            lettre = (m.group(1) or m.group(3)) if m else None
    if valeur is None:
        return None, None
    axe = "lat" if lettre in ("N", "S") else "lon" if lettre in ("E", "W", "O") else None
    return (-valeur if lettre in ("S", "W", "O") else valeur), axe


def parse_position(first, second) -> dict:
    """Longitude et latitude d'un point à partir de ses deux cellules (colonnes « longitude » puis « latitude » du fichier).

    Les deux colonnes sont souvent interverties : l'axe écrit (N, E…) fait foi, sinon l'emprise du pays tranche.
    coord_status : « lue », « inversee » (lue après échange des colonnes), « illisible », « absente ».
    """
    vide = {"lon": None, "lat": None}
    if text(first) is None and text(second) is None:
        return {**vide, "coord_status": "absente"}
    if normalize(first) in ("nd", "ras", "") and normalize(second) in ("nd", "ras", ""):
        return {**vide, "coord_status": "absente"}
    (a, xa), (b, xb) = parse_coordinate(first), parse_coordinate(second)
    if a is None or b is None or (xa and xa == xb):
        return {**vide, "coord_status": "illisible"}
    possible = lambda lon, lat: LON_RANGE[0] <= lon <= LON_RANGE[1] and LAT_RANGE[0] <= lat <= LAT_RANGE[1]
    if xa == "lat" or xb == "lon":
        lon, lat, statut = b, a, "inversee"
    elif xa == "lon" or xb == "lat":
        lon, lat, statut = a, b, "lue"
    elif possible(a, b):
        lon, lat, statut = a, b, "lue"
    elif possible(b, a):
        lon, lat, statut = b, a, "inversee"
    else:
        return {**vide, "coord_status": "illisible"}
    if not possible(lon, lat):
        return {**vide, "coord_status": "illisible"}
    return {"lon": round(lon, 6), "lat": round(lat, 6), "coord_status": statut}


# ---------------------------------------------------------------------------------------------- registre des points
_ETATS = {"status": ("active",), "cabin": ("construit", "contruit"), "briefing": ("realise",), "kit": ("dote",), "equipment": ("equipe", "equiipe")}


def _etat(v, mots: tuple) -> bool | None:
    n = normalize(v)
    if not n or not any(m in n for m in mots):
        return None
    return not n.startswith("non")


def _colonne_est(valeurs: list, mots: tuple) -> bool:
    connues = [normalize(v) for v in valeurs if text(v)]
    return bool(connues) and sum(any(m in n for m in mots) for n in connues) >= 0.8 * len(connues)


def registry_sheet(lignes: list, province: str | None, feuille: str) -> tuple:
    """Points d'une feuille provinciale : liste de dictionnaires, et ce qui n'a pas pu être lu."""
    notes = {"sheet": feuille, "province": province, "rows": 0, "unlabelled_columns": []}
    h = next((i for i, r in enumerate(lignes[:12]) if normalize(r[0]) in ("n", "no") and len(r) > 1 and "poe" in normalize(r[1])), None)
    if h is None:
        notes["error"] = "en-tête introuvable (ligne « N°, PoE/PoC »)"
        return [], notes
    sous, groupe = [normalize(c) for c in lignes[h]], [normalize(c) for c in (lignes[h - 1] if h else [None] * len(lignes[h]))]
    donnees = [r for r in lignes[h + 1:] if text(r[1]) and normalize(r[1]) != "poepoc"]     # une liste recopiée plus bas répète sa ligne d'en-tête
    role: dict = {}
    for j, (s, g) in enumerate(zip(sous, groupe)):
        col = [r[j] for r in donnees]
        if j == 1:
            role[j] = "name"
        elif s == "categorie":
            role[j] = "category"
        elif s == "as":
            role[j] = "as_label"
        elif s == "zs":
            role[j] = "zs_label"
        elif s.startswith("longitude"):
            role[j] = "first"
        elif s.endswith("atitude"):
            role[j] = "second"
        elif g == "ptf" or s == "ptf":
            role[j] = "partner"
        elif "kilometrage" in g or "kilometrage" in s:
            role[j] = "distance_label"
        elif "date" in g or "date" in s or (any(day(v) for v in col) and not any(m in n for v in col for n in [normalize(v)] for m in ("equipe", "dote"))):
            role[j] = "activation"
        elif col and all(normalize(v) in ("poc", "poe") for v in col if text(v)) and any(text(v) for v in col):
            role[j] = "nature"
        elif _colonne_est(col, _ETATS["status"]):
            role[j] = "status"
        elif _colonne_est(col, _ETATS["cabin"]):
            role[j] = "cabin"
        elif _colonne_est(col, _ETATS["briefing"]):
            role[j] = "briefing"
        elif _colonne_est(col, _ETATS["equipment"]) or s in ("stralink", "starlink", "tablette", "kitphotovoltaique"):
            role[j] = {"stralink": "starlink", "starlink": "starlink", "tablette": "tablet", "kitphotovoltaique": "solar"}.get(s, "equipment")
        elif _colonne_est(col, _ETATS["kit"]):
            role[j] = "kit"
        elif j > 1 and any(text(v) for v in col) and s != "n":
            notes["unlabelled_columns"].append({"column": j + 1, "values": int(sum(1 for v in col if text(v)))})
    libres = [j for j, r_ in role.items() if r_ == "equipment"]     # équipements sans sous-titre : dans l'ordre du fichier
    for j, nom in zip(libres, [n for n in ("starlink", "tablet", "solar") if n not in role.values()]):
        role[j] = nom
    points = []
    j_un, j_deux = next((j for j, n in role.items() if n == "first"), None), next((j for j, n in role.items() if n == "second"), None)
    for r in donnees:
        p = {"province_name": province, "sheet": feuille, "name": text(r[1])}
        for j, nom in role.items():
            v = r[j]
            if nom in ("category", "as_label", "zs_label", "partner", "distance_label"):
                p[nom] = text(v)
            elif nom == "nature":
                p[nom] = {"poc": "PoC", "poe": "PoE"}.get(normalize(v))
            elif nom in ("status", "cabin", "briefing", "kit"):
                p[nom] = _etat(v, _ETATS[nom])
            elif nom in ("starlink", "tablet", "solar"):
                p[nom] = _etat(v, _ETATS["equipment"])
            elif nom == "activation":
                d = day(v)
                p["activation_date"] = d.isoformat() if d else None
                p["activation_note"] = None if d else text(v)
        p.update(parse_position(None if j_un is None else r[j_un], None if j_deux is None else r[j_deux]))
        points.append(p)
    notes["rows"] = len(points)
    notes["columns"] = sorted(set(role.values()) - {"first", "second", "equipment"})
    return points, notes


def synthesis_sheet(lignes: list, registry: ProvinceRegistry) -> list:
    """Liste de synthèse : une section par province, puis N°, PoE/PoC, catégorie, nature, AS, ZS, statut."""
    points, province = [], None
    for r in lignes:
        titre = text(r[0])
        if titre and not text(r[1]) and "province" in normalize(titre):
            cites = registry.find_in(titre)
            province = cites[0].name if cites else None
            continue
        if not text(r[1]) or normalize(r[1]) == "poepoc":
            continue
        points.append({"province_name": province, "name": text(r[1]), "category": text(r[2]) if len(r) > 2 else None,
                       "nature": {"poc": "PoC", "poe": "PoE"}.get(normalize(r[3])) if len(r) > 3 else None, "as_label": text(r[4]) if len(r) > 4 else None,
                       "zs_label": text(r[5]) if len(r) > 5 else None, "status": _etat(r[6], _ETATS["status"]) if len(r) > 6 else None})
    return points


REGISTRY_COLUMNS = ["province_name", "zs_label", "zs_id", "zs_name", "zone_match", "as_label", "name", "point_key", "category", "category_group", "nature", "status", "status_source", "status_synthesis",
                    "cabin", "briefing", "kit", "starlink", "tablet", "solar", "activation_date", "activation_note", "partner", "distance_label", "lon", "lat", "coord_status",
                    "coord_source", "zs_position", "province_position", "in_sheet", "in_synthesis", "rows_merged", "sheet"]


def build_registry_table(feuilles: dict, cfg: dict, zones: ZoneIndex, registry: ProvinceRegistry) -> tuple:
    """Registre : une ligne par point distinct (province, zone, nom), feuilles provinciales et liste de synthèse réunies."""
    synthese_nom = cfg.get("synthesis_sheet") or "SYNTHESE"
    correspond = {normalize(k): v for k, v in (cfg.get("sheet_provinces") or {}).items()}
    lus, notes = [], []
    for nom, lignes in feuilles.items():
        if normalize(nom) == normalize(synthese_nom):
            continue
        court = re.sub(r"\bgps\b", "", nom, flags=re.I).strip()
        province = correspond.get(normalize(court)) or zones.province(court)
        points, n = registry_sheet(lignes, province, nom.strip())
        lus += points
        notes.append(n)
    table = pd.DataFrame(lus)
    for c in REGISTRY_COLUMNS:
        if c not in table.columns:
            table[c] = None

    def cles(t: pd.DataFrame) -> pd.DataFrame:
        rattache = [zones.match(z, p) for z, p in zip(t["zs_label"], t["province_name"])]
        for c in ("zs_id", "zs_name", "zone_match"):
            t[c] = [r[c] for r in rattache]
        t["point_key"] = [point_key(n) for n in t["name"]]
        t["zone_key"] = [i if i else normalize(zone_base(z)) for i, z in zip(t["zs_id"], t["zs_label"])]
        return t

    table = cles(table)
    table["in_sheet"], table["in_synthesis"], table["status_source"] = True, False, np.where(table["status"].notna(), "feuille provinciale", None)
    # un même point écrit plusieurs fois dans sa feuille : une seule ligne, chaque indicateur pris sur la première ligne qui le renseigne
    table["_ordre"] = table["status"].isna().astype(int)
    groupes, fusion = [], 0
    for _, g in table.sort_values("_ordre", kind="stable").groupby(["province_name", "zone_key", "point_key"], dropna=False, sort=False):
        ligne = g.iloc[0].copy()
        for c in g.columns:
            connus = g[c][g[c].notna()]
            if pd.isna(ligne[c]) and len(connus):
                ligne[c] = connus.iloc[0]
        if ligne["coord_status"] in ("absente", "illisible"):       # une autre ligne du même point peut porter ses coordonnées
            avec = g[g["lon"].notna()]
            if len(avec):
                ligne[["lon", "lat", "coord_status"]] = avec.iloc[0][["lon", "lat", "coord_status"]]
        ligne["rows_merged"] = len(g)
        fusion += len(g) - 1
        groupes.append(ligne)
    table = pd.DataFrame(groupes).reset_index(drop=True) if groupes else table.iloc[0:0]

    synthese = pd.DataFrame(synthesis_sheet(feuilles.get(next((n for n in feuilles if normalize(n) == normalize(synthese_nom)), ""), []), registry))
    bilan_synthese = {"points": int(len(synthese)), "poe": 0, "poc": 0, "by_province": {}, "status_differs": 0, "only_in_synthesis": 0, "only_in_sheets": 0}
    if len(synthese):
        synthese = cles(synthese)
        bilan_synthese.update(poe=int((synthese["nature"] == "PoE").sum()), poc=int((synthese["nature"] == "PoC").sum()),
                              by_province={str(p): {"points": int(len(g)), "activated": int((g["status"] == True).sum()), "not_activated": int((g["status"] == False).sum())}   # noqa: E712
                                           for p, g in synthese.groupby("province_name", dropna=False)})
        rang = {(p, z, k): i for i, (p, z, k) in enumerate(zip(table["province_name"], table["zone_key"], table["point_key"]))}
        ajouts = []
        for s in synthese.itertuples(index=False):
            i = rang.get((s.province_name, s.zone_key, s.point_key))
            if i is None:
                ajouts.append({**{c: getattr(s, c, None) for c in ("province_name", "zs_label", "zs_id", "zs_name", "zone_match", "as_label", "name", "point_key", "category", "nature", "status", "zone_key")},
                               "status_synthesis": s.status, "status_source": "liste de synthèse" if s.status is not None else None, "in_sheet": False, "in_synthesis": True,
                               "coord_status": "absente", "rows_merged": 1, "sheet": synthese_nom})
                continue
            table.at[i, "in_synthesis"], table.at[i, "status_synthesis"] = True, s.status
            if pd.isna(table.at[i, "status"]) and s.status is not None:
                table.at[i, "status"], table.at[i, "status_source"] = s.status, "liste de synthèse"
            elif s.status is not None and bool(table.at[i, "status"]) != bool(s.status):
                bilan_synthese["status_differs"] += 1
        bilan_synthese["only_in_synthesis"] = len(ajouts)
        communes = set(synthese["province_name"].dropna())
        bilan_synthese["only_in_sheets"] = int((~table["in_synthesis"].astype(bool) & table["province_name"].isin(communes)).sum())
        if ajouts:
            table = pd.concat([table, pd.DataFrame(ajouts)], ignore_index=True)
    table["coord_source"] = np.where(table["lon"].notna(), "cartographie", None)
    groupes_categorie = {normalize(k): g for g, mots in (cfg.get("category_groups") or {}).items() for k in mots}
    table["category_group"] = [None if c is None or (isinstance(c, float) and np.isnan(c)) else groupes_categorie.get(normalize(c), "autre") for c in table["category"]]
    return table, {"sheets": notes, "rows_read": int(len(lus)), "rows_merged": int(fusion), "synthesis": bilan_synthese,
                   "categories": {str(k): int(v) for k, v in table["category"].value_counts().items()}}


# ---------------------------------------------------------------------------------------------- activité quotidienne
def _mesure(libelle: str) -> str | None:
    n = normalize(libelle)
    if "refus" in n:
        return "refused_screening" if "screen" in n else "refused_washing" if "lav" in n else None
    return "passed" if "pass" in n else "screened" if "screen" in n else "washed" if "lav" in n else "sensitized" if "sensibilis" in n else None


def detailed_sheet(lignes: list, province: str | None, feuille: str) -> tuple:
    """Feuille détaillée : quatre lignes d'en-tête (mesure, entrée ou sortie, âge, sexe), puis une ligne par jour et par point."""
    debut = next((i for i, r in enumerate(lignes) if day(r[0])), None)
    notes = {"sheet": feuille, "layout": "détaillée", "rows": 0, "text_in_numeric_cells": 0, "total_without_detail_not_used": 0}
    if debut is None or debut < 4:
        notes["error"] = "aucune ligne datée, ou en-têtes incomplets"
        return [], notes
    e_mesure, e_sens, e_age, e_sexe = lignes[debut - 4], lignes[debut - 3], lignes[debut - 2], lignes[debut - 1]
    base = {normalize(c): j for j, c in enumerate(e_mesure[:4])}
    colonnes = []
    for j in range(4, len(e_mesure)):
        mesure = _mesure(text(e_sens[j]) or "") if "refus" in normalize(e_sens[j]) else (_mesure(text(e_mesure[j]) or "") or _mesure(text(e_sens[j]) or ""))
        sens = "in" if normalize(e_sens[j]).startswith("entree") else "out" if normalize(e_sens[j]).startswith("sortie") else None
        brut_age = (text(e_age[j]) or "").replace(" ", "")
        age = "under5" if brut_age.startswith("<") else "over5" if brut_age.startswith(">") else "pct" if "%" in brut_age else "total"
        sexe = {"h": "m", "f": "f"}.get(normalize(e_sexe[j]))
        colonnes.append((j, mesure, sens, age, sexe))
    lus = []
    for r in lignes[debut:]:
        d = day(r[0])
        if not d:
            continue
        v = {"date": d, "province_name": province, "zs_label": text(r[base.get("zs", 1)]), "as_label": text(r[base.get("as", 2)]), "point_label": text(r[base.get("poepoc", 3)]), "sheet": feuille}
        cellules: dict = {}
        for j, mesure, sens, age, sexe in colonnes:
            if mesure is None or age == "pct":
                continue
            x = number(r[j])
            if np.isnan(x) and text(r[j]) is not None:
                notes["text_in_numeric_cells"] += 1
            cellules[(mesure, sens, age, sexe)] = x
        for m in MEASURES:
            detail = {k: x for k, x in cellules.items() if k[0] == m and k[1] and k[3]}
            connu = {k: x for k, x in detail.items() if not np.isnan(x)}
            declare = [x for k, x in cellules.items() if k[0] == m and not k[1] and not np.isnan(x)]
            if connu:
                v[m] = float(sum(connu.values()))
                if m in ("passed", "screened"):
                    v[m + "_m"], v[m + "_f"] = float(sum(x for k, x in connu.items() if k[3] == "m")), float(sum(x for k, x in connu.items() if k[3] == "f"))
                    v[m + "_in"], v[m + "_out"] = float(sum(x for k, x in connu.items() if k[1] == "in")), float(sum(x for k, x in connu.items() if k[1] == "out"))
                    v[m + "_under5"], v[m + "_over5"] = float(sum(x for k, x in connu.items() if k[2] == "under5")), float(sum(x for k, x in connu.items() if k[2] == "over5"))
            elif declare and m in ("washed", "sensitized"):         # aucun détail : le total écrit dans la feuille est repris (une seule colonne, sans ambiguïté)
                v[m] = float(declare[0])
            elif declare:                                           # passés, dépistés : les colonnes de total n'ont pas le même sens d'une feuille à l'autre ; non repris
                notes["total_without_detail_not_used"] += 1
        for m in ("refused_screening", "refused_washing"):
            x = [x for k, x in cellules.items() if k[0] == m and not np.isnan(x)]
            if x:
                v[m] = float(x[0])
        lus.append(v)
    notes["rows"] = len(lus)
    return lus, notes


def simple_sheet(lignes: list, roles: dict, province: str | None, feuille: str) -> tuple:
    """Feuille à une ligne d'en-tête : chaque rôle de config/surveillance.yaml désigne une colonne."""
    notes = {"sheet": feuille, "layout": "simple", "rows": 0, "text_in_numeric_cells": 0, "total_differs_from_detail": 0}
    h = next((i for i, r in enumerate(lignes[:8]) if len(resolve_columns(r, roles)[0]) >= max(3, len(roles) // 2)), None)
    if h is None:
        notes["error"] = "en-têtes attendus introuvables"
        return [], notes
    col, manquants = resolve_columns(lignes[h], roles)
    notes["missing_columns"] = manquants
    lus = []
    for r in lignes[h + 1:]:
        d = day(r[col["date"]]) if "date" in col else None
        if not d:
            continue
        v = {"date": d, "province_name": province, "sheet": feuille, "zs_label": text(r[col["zone"]]) if "zone" in col else None, "point_label": text(r[col["point"]]) if "point" in col else None}
        if "province" in col:
            v["province_label"] = text(r[col["province"]])
        if "week" in col:
            v["week_declared"] = number(r[col["week"]])
        for nom in ("passed_m", "passed_f", "screened_m", "screened_f", "refused_screening", "washed", "refused_washing", "sensitized", "alerts_alive", "bodies",
                    "completeness", "timeliness", "passed_declared", "screened_declared"):
            if nom in col:
                x = number(r[col[nom]])
                if np.isnan(x) and text(r[col[nom]]) is not None:
                    notes["text_in_numeric_cells"] += 1
                v[nom] = x
        for m in ("passed", "screened"):
            h_, f_, t_ = v.get(m + "_m", np.nan), v.get(m + "_f", np.nan), v.get(m + "_declared", np.nan)
            if not np.isnan(h_) and not np.isnan(f_):
                v[m] = h_ + f_
                if not np.isnan(t_) and abs(t_ - v[m]) > 0.5:
                    notes["total_differs_from_detail"] += 1
            elif not np.isnan(t_):
                v[m], v[m + "_from_total"] = t_, True
        lus.append(v)
    notes["rows"] = len(lus)
    return lus, notes


def build_activity_table(feuilles: dict, cfg: dict, zones: ZoneIndex) -> tuple:
    """Activité quotidienne : toutes les feuilles au même format, avec la marque des lignes retenues dans les totaux."""
    commune = next((n for n in feuilles if normalize(n) == normalize(cfg.get("unified_sheet") or "")), None)
    simples = {normalize(k): v for k, v in (cfg.get("simple_sheets") or {}).items()}
    lus, notes = [], []
    for nom, lignes in feuilles.items():
        if nom == commune:
            morceau, n = simple_sheet(lignes, cfg.get("unified_columns") or {}, None, nom)
            for v in morceau:
                v["province_name"] = zones.province(v.pop("province_label", None))
            n["layout"] = "base commune"
        elif normalize(nom) in simples:
            morceau, n = simple_sheet(lignes, simples[normalize(nom)], zones.province(nom), nom)
        else:
            morceau, n = detailed_sheet(lignes, zones.province(nom), nom)
        lus += morceau
        notes.append(n)
    t = pd.DataFrame(lus)
    for c in ["week_declared", "as_label", "completeness", "timeliness", "passed_from_total", "screened_from_total"] + COUNTS + DETAIL:
        if c not in t.columns:
            t[c] = np.nan
    if t.empty:
        return t, {"sheets": notes}
    rattache = [zones.match(z, p) for z, p in zip(t["zs_label"], t["province_name"])]
    for c in ("zs_id", "zs_name", "zone_match", "zone_province"):
        t[c] = [r[c] for r in rattache]
    autre = t["zone_match"] == OTHER_PROVINCE                       # zone d'une autre province que celle de la feuille : la zone fait foi
    t["sheet_province"] = t["province_name"]
    t.loc[autre, "province_name"] = t.loc[autre, "zone_province"]
    t["misplaced"] = autre.to_numpy()
    t["point_key"] = [point_key(p) for p in t["point_label"]]
    t["zone_key"] = [i if i else normalize(zone_base(z)) for i, z in zip(t["zs_id"], t["zs_label"])]
    semaines = [iso_week(d) for d in t["date"]]
    t["iso_year"], t["iso_week"], t["week_start"] = [s[0] for s in semaines], [s[1] for s in semaines], [s[2] for s in semaines]
    bilan = {"sheets": notes, "rows_read": int(len(t)), "rows_without_point": int((t["point_key"] == "").sum()),
             "week_differs_from_date": int((t["week_declared"].notna() & (t["week_declared"] != t["iso_week"])).sum())}
    # lignes strictement répétées dans une même feuille : une seule est gardée
    valeurs = [c for c in COUNTS + DETAIL + ["completeness", "timeliness"] if c in t.columns]
    cle = ["sheet", "date", "province_name", "zone_key", "point_key"]
    repetee = t.duplicated(cle + valeurs, keep="first")
    bilan["identical_rows_dropped"] = int(repetee.sum())
    t = t[~repetee].copy()
    # ligne rangée dans la feuille d'une autre province et déjà présente dans la feuille de sa propre province : écartée
    propre = set(zip(t.loc[~t["misplaced"], "date"], t.loc[~t["misplaced"], "province_name"], t.loc[~t["misplaced"], "zone_key"], t.loc[~t["misplaced"], "point_key"]))
    doublon = t["misplaced"] & pd.Series([k in propre for k in zip(t["date"], t["province_name"], t["zone_key"], t["point_key"])], index=t.index)
    bilan["misplaced_rows"] = {"total": int(t["misplaced"].sum()), "dropped_as_duplicates_of_their_own_sheet": int(doublon.sum())}
    t = t[~doublon].copy()
    meme_cle = t.duplicated(cle, keep=False)
    bilan["same_day_same_point_different_values"] = int(meme_cle.sum())
    # base commune à partir de sa première date ; feuilles provinciales avant
    t["source"] = np.where(t["sheet"] == commune, "base commune", "feuille provinciale")
    if commune is not None and (t["sheet"] == commune).any():
        depuis = t.loc[t["sheet"] == commune, "date"].min()
        t["in_totals"] = (t["sheet"] == commune) | (t["date"] < depuis)
        bilan["unified_from"] = depuis.isoformat()
        a, b = t[t["sheet"] == commune], t[(t["sheet"] != commune) & (t["date"] >= depuis)]
        compare = a.merge(b, on=["date", "province_name", "zone_key", "point_key"], suffixes=("_base", "_feuille")).drop_duplicates(["date", "province_name", "zone_key", "point_key"])
        bilan["overlap"] = {str(p): {"point_days_in_both": int(len(g)), "same_passed_total": int(np.isclose(g["passed_base"].fillna(-1), g["passed_feuille"].fillna(-1)).sum()),
                                     "passed_unified": float(g["passed_base"].sum()), "passed_provincial_sheet": float(g["passed_feuille"].sum())}
                            for p, g in compare.groupby("province_name", dropna=False)}
        bilan["provincial_rows_set_aside"] = int((~t["in_totals"]).sum())
    else:
        t["in_totals"] = True
    return t, bilan


# ---------------------------------------------------------------------------------------------- alertes aux points
def parse_age(v) -> tuple:
    """(âge en années ou NaN, mention « adulte », « enfant » ou None)."""
    if isinstance(v, bool) or v is None:
        return np.nan, None
    if isinstance(v, (int, float)):
        return (float(v), None) if 0 <= v <= 120 else (np.nan, None)
    n = normalize(v)
    if n in ("ad", "adulte", "adultes"):
        return np.nan, "adulte"
    if n in ("enf", "enfant"):
        return np.nan, "enfant"
    s = (text(v) or "").lower().replace(",", ".")
    ans = re.search(r"(\d+(?:\.\d+)?)\s*an", s)
    mois = re.search(r"(\d+(?:\.\d+)?)\s*mois", s)
    jours = re.search(r"(\d+(?:\.\d+)?)\s*j", s)
    if ans or mois or jours:
        a = (float(ans.group(1)) if ans else 0.0) + (float(mois.group(1)) / 12 if mois else 0.0) + (float(jours.group(1)) / 365 if jours and not (ans or mois) else 0.0)
        return (a, None) if a <= 120 else (np.nan, None)
    return np.nan, None


def age_group(age: float, mention: str | None, bornes: list) -> str:
    if np.isnan(age):
        return {"adulte": "adulte, âge non précisé", "enfant": "enfant, âge non précisé"}.get(mention, "non renseigné")
    precedente = 0
    for b in bornes:
        if age < b:
            return f"moins de {b} ans" if precedente == 0 else f"{precedente}-{b - 1} ans"
        precedente = b
    return f"{precedente} ans et plus"


def parse_temperature(v, intervalle: tuple) -> float:
    if isinstance(v, bool) or v is None:
        return np.nan
    if isinstance(v, (int, float)):
        x = float(v)
    else:
        m = re.search(r"\d{2}(?:[.,]\d+)?", str(v))
        if not m:
            return np.nan
        x = float(m.group(0).replace(",", "."))
    return x if intervalle[0] <= x <= intervalle[1] else np.nan


def build_alerts_table(lignes: list, cfg: dict, zones: ZoneIndex, annee: int) -> tuple:
    """Alertes : table de travail en mémoire (une ligne par alerte, sans nom ni téléphone) et bilan de lecture."""
    roles = cfg.get("columns") or {}
    h = next((i for i, r in enumerate(lignes[:8]) if len(resolve_columns(r, roles)[0]) >= max(3, len(roles) // 2)), None)
    bilan: dict = {"rows_read": 0}
    if h is None:
        bilan["error"] = "en-têtes attendus introuvables"
        return pd.DataFrame(), bilan
    col, manquants = resolve_columns(lignes[h], roles)
    bilan["missing_columns"] = manquants
    c = lambda r, nom: r[col[nom]] if nom in col else None
    intervalle, bornes = tuple(cfg.get("temperature_range") or (34, 43)), list(cfg.get("age_groups") or [5, 15, 25, 35, 45, 60])
    lus, vues, repetees = [], set(), 0
    for r in lignes[h + 1:]:
        if not any(text(x) for x in r):
            continue
        empreinte = tuple(str(x) for x in r[1:])                    # tout sauf le numéro d'ordre ; ne quitte pas la mémoire
        if empreinte in vues:
            repetees += 1
            continue
        vues.add(empreinte)
        d, semaine = day(c(r, "date")), number(c(r, "week"))
        if d and d.year == annee:
            a, s, lundi = iso_week(d)
            base_date = "date"
        elif not np.isnan(semaine) and week_start(annee, semaine):  # date absente ou d'une autre année : la semaine déclarée est reprise
            lundi, s, base_date = week_start(annee, semaine), int(semaine), "semaine déclarée"
        else:
            lundi, s, base_date = None, None, "sans date"
        province = zones.province(c(r, "province"))
        age, mention = parse_age(c(r, "age"))
        vital = normalize(c(r, "vital_status"))
        mvt = normalize(c(r, "movement"))
        resultat = normalize(c(r, "result"))
        t = parse_temperature(c(r, "temperature"), intervalle)
        v = {"week_start": lundi, "iso_week": s, "date_basis": base_date, "week_differs": bool(d and d.year == annee and not np.isnan(semaine) and int(semaine) != s),
             "province_name": province, "zs_label": text(c(r, "zone")), "point_label": text(c(r, "point")), "nature": {"poc": "PoC", "poe": "PoE"}.get(normalize(c(r, "nature"))),
             "vital": "vivante" if vital.startswith("vivant") else "décédée" if vital.startswith("decede") else None,
             "movement": "entrée" if mvt.startswith("entree") else "sortie" if mvt.startswith("sortie") else "départ" if mvt.startswith("depart") else None,
             "traffic": {"national": "national", "international": "international"}.get(normalize(c(r, "traffic"))),
             "sex": {"m": "M", "f": "F", "h": "M"}.get(normalize(c(r, "sex"))), "age": age, "age_group": age_group(age, mention, bornes),
             "transport": {"vehicule": "véhicule", "pieds": "à pied", "moto": "moto", "avion": "avion"}.get(normalize(c(r, "transport")), "bateau ou pirogue" if "bateau" in normalize(c(r, "transport")) else None),
             "vaccinated": yes_no(c(r, "vaccinated")), "temperature": t, "isolated": yes_no(c(r, "isolated")), "validated": yes_no(c(r, "validated")), "referred": yes_no(c(r, "referred")),
             "sampled": yes_no(c(r, "sampled")), "result": {"positif": "positif", "negatif": "négatif", "enattente": "en attente"}.get(resultat),
             "origin": text(c(r, "origin")), "destination": text(c(r, "destination")), "referral_place": text(c(r, "referral_place")),
             "temperature_unreadable": bool(text(c(r, "temperature")) is not None and np.isnan(t) and normalize(c(r, "temperature")) not in ("nd", "ras"))}
        for s_ in SYMPTOMS:
            v[s_] = yes_no(c(r, s_))
        lus.append(v)
    t = pd.DataFrame(lus)
    bilan.update(rows_read=int(len(lus) + repetees), identical_rows_dropped=int(repetees))
    if t.empty:
        return t, bilan
    rattache = [zones.match(z, p) for z, p in zip(t["zs_label"], t["province_name"])]
    for k in ("zs_id", "zs_name", "zone_match"):
        t[k] = [r[k] for r in rattache]
    t["point_key"] = [point_key(p) for p in t["point_label"]]
    bilan.update(alerts=int(len(t)), dated_by_declared_week=int((t["date_basis"] == "semaine déclarée").sum()), without_date=int((t["date_basis"] == "sans date").sum()),
                 week_differs_from_date=int(t["week_differs"].sum()), temperature_unreadable=int(t["temperature_unreadable"].sum()),
                 province_not_recognised=int(t["province_name"].isna().sum()))
    return t, bilan


def _compte(serie: pd.Series, ordre: list | None = None) -> list:
    """[[modalité, effectif]] ; les valeurs manquantes sont comptées sous « non renseigné »."""
    c = serie.map(lambda x: "non renseigné" if x is None or (isinstance(x, float) and np.isnan(x)) else ("oui" if x is True else "non" if x is False else str(x))).value_counts()
    cles = [k for k in (ordre or []) if k in c.index] + [k for k in c.index if k not in (ordre or [])]
    return [[k, int(c[k])] for k in cles]


def _frequentes(serie: pd.Series, seuil: int) -> dict:
    """Valeurs de texte libre citées au moins `seuil` fois (écriture ramenée aux majuscules) ; le reste est compté ensemble."""
    c = serie.dropna().map(lambda x: re.sub(r"\s+", " ", str(x)).strip().upper()).value_counts()
    c = c[~c.index.isin(["RAS", "ND", "NON", "-", ""])]
    return {"values": [[k, int(n)] for k, n in c[c >= seuil].items()], "others": int(c[c < seuil].sum()), "distinct_others": int((c < seuil).sum()), "missing": int(serie.isna().sum())}


def alert_distributions(t: pd.DataFrame, cfg: dict, seuil: int) -> dict:
    """Répartitions d'un ensemble d'alertes (ensemble du fichier, ou une province)."""
    bornes = list(cfg.get("age_groups") or [5, 15, 25, 35, 45, 60])
    groupes = [age_group(float(a), None, bornes) for a in [0] + bornes] + ["adulte, âge non précisé", "enfant, âge non précisé", "non renseigné"]
    fievre = float(cfg.get("fever_threshold", 38.0))
    temp = t["temperature"].dropna()
    pyramide = t.groupby(["age_group", "sex"], dropna=False).size()
    return {
        "alerts": int(len(t)), "vital": _compte(t["vital"], ["vivante", "décédée"]), "sex": _compte(t["sex"], ["M", "F"]), "nature": _compte(t["nature"], ["PoC", "PoE"]),
        "movement": _compte(t["movement"], ["entrée", "sortie", "départ"]), "traffic": _compte(t["traffic"], ["national", "international"]), "transport": _compte(t["transport"]),
        "age_groups": [[g, int(pyramide.get((g, "M"), 0)), int(pyramide.get((g, "F"), 0)), int(sum(n for (a, s), n in pyramide.items() if a == g and s not in ("M", "F")))] for g in groupes
                       if g in set(t["age_group"])],
        "age_median": round(float(t["age"].median()), 1) if t["age"].notna().any() else None, "age_known": int(t["age"].notna().sum()),
        "symptoms": [[s, int((t[s] == True).sum()), int((t[s] == False).sum()), int(t[s].isna().sum())] for s in SYMPTOMS],          # noqa: E712
        "temperature": {"measured": int(len(temp)), "fever_threshold": fievre, "at_or_above_threshold": int((temp >= fievre).sum()), "median": round(float(temp.median()), 1) if len(temp) else None},
        "vaccinated": _compte(t["vaccinated"], ["oui", "non"]), "isolated": _compte(t["isolated"], ["oui", "non"]), "validated": _compte(t["validated"], ["oui", "non"]),
        "referred": _compte(t["referred"], ["oui", "non"]), "sampled": _compte(t["sampled"], ["oui", "non"]), "result": _compte(t["result"], ["positif", "négatif", "en attente"]),
        "result_by_vital": [[v, int(((t["vital"] == v) & (t["result"] == "positif")).sum()), int(((t["vital"] == v) & (t["result"] == "négatif")).sum()),
                             int(((t["vital"] == v) & (t["result"] == "en attente")).sum()), int(((t["vital"] == v) & t["result"].isna()).sum())] for v in ("vivante", "décédée")],
        "origins": _frequentes(t["origin"], seuil), "destinations": _frequentes(t["destination"], seuil), "referral_places": _frequentes(t["referral_place"], seuil),
    }


# ---------------------------------------------------------------------------------------------- exécution
def _libelle(serie: pd.Series):
    """Écriture la plus fréquente d'un nom."""
    s = serie.dropna()
    return s.value_counts().index[0] if len(s) else None


def _somme(x: pd.Series):
    return x.sum(min_count=1)


def _noms_usuels(t: pd.DataFrame) -> pd.DataFrame:
    """Une seule écriture par point et par zone : la plus fréquente du fichier (« Iga Barrière », « IGA-BARRIERE » -> la même)."""
    t = t.copy()
    t["point_label"] = t.groupby(["province_name", "zone_key", "point_key"], dropna=False)["point_label"].transform(_libelle)
    t["zs_label"] = t.groupby(["province_name", "zone_key"], dropna=False)["zs_label"].transform(_libelle)
    return t


def _infos(path: Path, feuilles: dict) -> dict:
    return {"file": path.name, "folder": path.parent.name, "modified": dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d"), "bytes": path.stat().st_size,
            "sheets": {n: len([r for r in l if any(text(c) for c in r)]) for n, l in feuilles.items()}}


def run(settings: Settings, registry: ProvinceRegistry, config: dict, log=None) -> dict:
    cfg = config.get("control_points") or {}
    dossiers, annee, seuil = list(cfg.get("search_folders") or ["."]), int(cfg.get("year") or dt.date.today().year), int(cfg.get("small_count", 5))
    fichier_zones = settings.processed / "population" / "population_zones.csv"
    if not fichier_zones.exists():
        raise ControlPointsError("référentiel des zones absent (data/processed/population/population_zones.csv) : lancer d'abord l'import géographique et la population")
    referentiel = pd.read_csv(fichier_zones, usecols=["zs_id", "zs_name", "province_name"])
    fichier_alias = settings.root / "config" / str(cfg.get("aliases_file") or "control_point_aliases.csv")
    alias = pd.read_csv(fichier_alias) if fichier_alias.exists() else None
    zones = ZoneIndex(referentiel, alias, registry)
    actives = {p.name for p in registry.active}
    sortie = settings.processed / "surveillance"
    sortie.mkdir(parents=True, exist_ok=True)
    rapport: dict = {"generated_at": now_iso(), "year": annee, "small_count": seuil, "files": {}, "privacy": "comptes seulement : aucun nom, téléphone, identifiant, lieu de résidence ni observation n'est écrit"}
    chemins = {k: find_file(settings, dossiers, (cfg.get(k) or {}).get("file_pattern") or "") for k in ("registry", "activity", "alerts")}
    if not any(chemins.values()):
        raise ControlPointsError("aucun fichier des points de contrôle trouvé (config/surveillance.yaml, search_folders et file_pattern)")

    # ---- registre
    registre = None
    if chemins["registry"]:
        feuilles = read_workbook(chemins["registry"])
        registre, bilan = build_registry_table(feuilles, cfg.get("registry") or {}, zones, registry)
        # points sans coordonnées : repris de la couche de points déjà déposée quand le nom et la province concordent
        try:
            from src.monitoring.dashboard_data import locate_in_zones, surveillance_points
            couche = surveillance_points(settings.root)
        except Exception:                                           # couche absente ou illisible : le registre garde ses seules coordonnées
            couche = None
        repris = 0
        if couche is not None and len(couche):
            nom_c = next((c for c in couche.columns if any(f in normalize(c) for f in ("poepoc", "nom", "name"))), None)
            if nom_c and "province_position" in couche.columns:     # la province retenue est celle où le point se trouve
                index = {}
                for nom_point, province_point, x, y in zip(couche[nom_c], couche["province_position"], couche["lon"], couche["lat"]):
                    index.setdefault((province_point, point_key(nom_point)), []).append((float(x), float(y)))
                for i in registre.index[registre["lon"].isna()]:
                    trouve = index.get((registre.at[i, "province_name"], registre.at[i, "point_key"]), [])
                    if len(trouve) == 1:
                        registre.loc[i, ["lon", "lat", "coord_status", "coord_source"]] = [trouve[0][0], trouve[0][1], "lue", "couche de points (POC.gpkg)"]
                        repris += 1
        situes = registre[registre["lon"].notna()].copy()
        if len(situes):
            try:
                situes = locate_in_zones(situes, settings.processed / "geographic" / "health_zones.gpkg")
                if "zs_position" in situes.columns:
                    registre.loc[situes.index, "zs_position"], registre.loc[situes.index, "province_position"] = situes["zs_position"], situes["province_position"]
            except Exception:
                pass
        registre["in_study_area"] = registre["province_name"].isin(actives)
        position_connue = registre["lon"].notna() & registre["zs_position"].notna()
        registre["position_check"] = np.where(registre["lon"].isna(), None, np.where(~position_connue, "hors des zones suivies",
                                              np.where(registre["zs_position"] == registre["zs_name"], "dans la zone déclarée", "dans une autre zone")))
        registre = registre.sort_values(["province_name", "zs_label", "name"], na_position="last").reset_index(drop=True)
        registre[[c for c in REGISTRY_COLUMNS if c in registre.columns] + ["in_study_area", "position_check"]].to_csv(sortie / "control_points_registry.csv", index=False)
        dans = registre[registre["in_study_area"]]
        bilan.update(points=int(len(registre)), points_in_study_area=int(len(dans)), points_outside_study_area=int(len(registre) - len(dans)),
                     coordinates={"from_file": int((registre["coord_source"] == "cartographie").sum()), "from_point_layer": int(repris), "swapped_columns": int((registre["coord_status"] == "inversee").sum()),
                                  "unreadable": int((registre["coord_status"] == "illisible").sum()), "missing": int((registre["coord_status"] == "absente").sum()),
                                  "position_check": {str(k): int(v) for k, v in registre["position_check"].value_counts().items()}},
                     zone_match={str(k): int(v) for k, v in dans["zone_match"].value_counts().items()},
                     by_province={("non reconnue" if pd.isna(p) else str(p)): {"points": int(len(g)), "poe": int((g["nature"] == "PoE").sum()), "poc": int((g["nature"] == "PoC").sum()),
                                                                               "activated": int((g["status"] == True).sum()), "not_activated": int((g["status"] == False).sum()),   # noqa: E712
                                                                               "status_unknown": int(g["status"].isna().sum())} for p, g in registre.groupby("province_name", dropna=False)})
        rapport["files"]["registry"], rapport["registry"] = _infos(chemins["registry"], feuilles), bilan

    # ---- activité quotidienne
    if chemins["activity"]:
        feuilles = read_workbook(chemins["activity"])
        activite, bilan = build_activity_table(feuilles, cfg.get("activity") or {}, zones)
        if len(activite):
            activite["in_study_area"] = activite["province_name"].isin(actives)
            colonnes = ["date", "iso_year", "iso_week", "week_start", "week_declared", "province_name", "sheet_province", "zs_label", "zs_id", "zs_name", "zone_match", "as_label", "point_label", "point_key",
                        "sheet", "source", "in_totals", "in_study_area"] + COUNTS + DETAIL + ["completeness", "timeliness", "passed_from_total", "screened_from_total"]
            activite.sort_values(["date", "province_name", "zs_label", "point_label"])[colonnes].to_csv(sortie / "screening_daily.csv", index=False)
            retenu = _noms_usuels(activite[activite["in_totals"] & activite["in_study_area"]])
            for m in RATES:                                         # numérateur et dénominateur d'un taux : mêmes journées
                deux = retenu["passed"].notna() & retenu[m].notna()
                retenu["n_" + m], retenu["d_" + m] = retenu[m].where(deux), retenu["passed"].where(deux)
            sommes = {c: (c, _somme) for c in COUNTS + ["n_" + m for m in RATES] + ["d_" + m for m in RATES]}
            par = retenu.groupby(["province_name", "zone_key", "point_key", "week_start"], dropna=False).agg(
                zs_id=("zs_id", "first"), zs_name=("zs_name", "first"), zs_label=("zs_label", _libelle), zone_match=("zone_match", "first"), point_label=("point_label", _libelle), source=("source", "first"),
                days=("date", "nunique"), reports=("date", "size"), completeness_n=("completeness", "count"), completeness=("completeness", _somme), timeliness=("timeliness", _somme), **sommes).reset_index()
            par.drop(columns=["zone_key"]).to_csv(sortie / "screening_by_point_week.csv", index=False)
            # détail par sens et par âge : feuilles détaillées, à toutes leurs dates (indicateur à part, jamais mêlé aux totaux)
            detail = activite[activite["passed_in"].notna() & activite["in_study_area"]]
            par_detail = detail.groupby(["province_name", "week_start"], dropna=False).agg(reports=("date", "size"), points=("point_key", "nunique"), **{c: (c, _somme) for c in DETAIL}).reset_index()
            par_detail.to_csv(sortie / "screening_detail_by_province_week.csv", index=False)
            t = retenu
            bilan.update(rows_in_totals=int(len(t)), rows_outside_study_area=int((activite["in_totals"] & ~activite["in_study_area"]).sum()),
                         period={"start": t["date"].min().isoformat(), "end": t["date"].max().isoformat()} if len(t) else None,
                         points=int(t.groupby(["province_name", "zone_key", "point_key"], dropna=False).ngroups), zone_match={str(k): int(v) for k, v in t["zone_match"].value_counts().items()},
                         totals={c: (None if t[c].notna().sum() == 0 else float(t[c].sum())) for c in COUNTS},
                         rows_using_declared_total={m: int(t[m + "_from_total"].eq(True).sum()) for m in ("passed", "screened")},
                         by_province={str(p): {"rows": int(len(g)), "start": g["date"].min().isoformat(), "end": g["date"].max().isoformat(), "points": int(g["point_key"].nunique()),
                                               "passed": float(g["passed"].sum()), "screened": float(g["screened"].sum())} for p, g in t.groupby("province_name", dropna=False)},
                         detail={"rows": int(len(detail)), "period": {"start": detail["date"].min().isoformat(), "end": detail["date"].max().isoformat()} if len(detail) else None,
                                 "provinces": sorted(str(p) for p in detail["province_name"].dropna().unique())},
                         unmatched_zones=[[str(p), str(z), int(n)] for (p, z), n in t[~t["zone_match"].isin([MATCHED, ALIAS, OTHER_PROVINCE])].groupby(["province_name", "zs_label"], dropna=False).size().items()])
            if registre is not None:                                # points de l'activité retrouvés dans le registre (même province, même nom)
                connus = set(zip(registre["province_name"], registre["point_key"]))
                points = t.drop_duplicates(["province_name", "zone_key", "point_key"])
                bilan["points_found_in_registry"] = int(sum((p, k) in connus for p, k in zip(points["province_name"], points["point_key"])))
        rapport["files"]["activity"], rapport["activity"] = _infos(chemins["activity"], feuilles), bilan

    # ---- alertes aux points : seuls des comptes sont écrits
    if chemins["alerts"]:
        feuilles = read_workbook(chemins["alerts"])
        nom_feuille = max(feuilles, key=lambda n: len(feuilles[n]))
        alertes, bilan = build_alerts_table(feuilles[nom_feuille], cfg.get("alerts") or {}, zones, annee)
        if len(alertes):
            alertes["in_study_area"] = alertes["province_name"].isin(actives)
            a = alertes[alertes["in_study_area"]].copy()
            a["zone_key"] = [i if i else normalize(zone_base(z)) for i, z in zip(a["zs_id"], a["zs_label"])]
            drapeau = lambda cond: cond.astype(int)
            a = _noms_usuels(a)
            a = a.assign(n=1, alive=drapeau(a["vital"] == "vivante"), deceased=drapeau(a["vital"] == "décédée"), validated_n=drapeau(a["validated"] == True), referred_n=drapeau(a["referred"] == True),   # noqa: E712
                         sampled_n=drapeau(a["sampled"] == True), positive=drapeau(a["result"] == "positif"), negative=drapeau(a["result"] == "négatif"), pending=drapeau(a["result"] == "en attente"),   # noqa: E712
                         international=drapeau(a["traffic"] == "international"))
            mesures = ["n", "alive", "deceased", "validated_n", "referred_n", "sampled_n", "positive", "negative", "pending", "international"]
            par = a.groupby(["province_name", "zone_key", "point_key", "week_start"], dropna=False).agg(
                zs_id=("zs_id", "first"), zs_name=("zs_name", "first"), zs_label=("zs_label", _libelle), zone_match=("zone_match", "first"), point_label=("point_label", _libelle),
                nature=("nature", _libelle), **{m: (m, "sum") for m in mesures}).reset_index().rename(columns={"n": "alerts", "validated_n": "validated", "referred_n": "referred", "sampled_n": "sampled"})
            par.drop(columns=["zone_key"]).to_csv(sortie / "poe_alerts_by_point_week.csv", index=False)
            repartitions = {"all": alert_distributions(a, cfg.get("alerts") or {}, seuil), "by_province": {str(p): alert_distributions(g, cfg.get("alerts") or {}, seuil) for p, g in a.groupby("province_name")}}
            (sortie / "poe_alerts_distributions.json").write_text(json.dumps(repartitions, ensure_ascii=False, indent=1), encoding="utf-8")
            dates = a["week_start"].dropna()
            bilan.update(alerts_in_study_area=int(len(a)), alerts_outside_study_area=int(len(alertes) - len(a)), weeks={"first": dates.min().isoformat(), "last": dates.max().isoformat()} if len(dates) else None,
                         zone_match={str(k): int(v) for k, v in a["zone_match"].value_counts().items()}, points=int(a.groupby(["province_name", "zone_key", "point_key"], dropna=False).ngroups),
                         unmatched_zones=[[str(p), str(z), int(n)] for (p, z), n in a[~a["zone_match"].isin([MATCHED, ALIAS, OTHER_PROVINCE])].groupby(["province_name", "zs_label"], dropna=False).size().items()])
        rapport["files"]["alerts"], rapport["alerts"] = _infos(chemins["alerts"], feuilles), bilan
        rapport["files"]["alerts"]["sheets"] = {nom_feuille: rapport["files"]["alerts"]["sheets"].get(nom_feuille)}

    rapport["aliases"] = {"file": fichier_alias.name if alias is not None else None, "applied": [[p, z, int(n)] for (p, z), n in sorted(zones.alias_used.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1])))],
                          "status": "proposées par l'outil, à confirmer" if alias is not None and (alias.get("status") == "propose").any() else "validées"}
    rapport["not_found"] = [k for k, v in chemins.items() if v is None]
    (sortie / "control_points_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if log:
        for k, libelle in (("registry", "Registre"), ("activity", "Activité"), ("alerts", "Alertes")):
            if k not in rapport:
                log.warning(f"{libelle} : fichier introuvable ({(cfg.get(k) or {}).get('file_pattern')})")
        if "registry" in rapport:
            r = rapport["registry"]
            log.info(f"Registre : {r['points']} points distincts ({r['rows_read']} lignes lues, {r['rows_merged']} répétitions réunies), dont {r['points_in_study_area']} dans les provinces suivies ; "
                     f"coordonnées lues pour {r['coordinates']['from_file']}, reprises de la couche de points pour {r['coordinates']['from_point_layer']}")
        if "activity" in rapport and rapport["activity"].get("period"):
            r = rapport["activity"]
            log.info(f"Activité : {r['rows_in_totals']} lignes retenues du {r['period']['start']} au {r['period']['end']}, {r['points']} points ; "
                     f"{r['totals']['passed']:,.0f} voyageurs passés, {r['totals']['screened']:,.0f} dépistés ; {r['identical_rows_dropped']} lignes répétées écartées".replace(",", " "))
        if "alerts" in rapport and rapport["alerts"].get("alerts") is not None:
            r = rapport["alerts"]
            log.info(f"Alertes aux points : {r['alerts']} alertes ({r['identical_rows_dropped']} lignes répétées écartées), {r.get('alerts_in_study_area')} dans les provinces suivies ; seuls des comptes sont écrits")
        log.info(f"Sorties dans {sortie}")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : points d'entrée et de contrôle (registre, activité, alertes)").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.surveillance", settings.logs, prefix="control_points")
    try:
        run(settings, load_provinces(), load_yaml("surveillance.yaml"), log=log)
    except ControlPointsError as e:
        log.error(f"Import impossible : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
