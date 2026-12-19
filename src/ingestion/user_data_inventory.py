"""Inventaire des données fournies par le programme (catégories B et C).

Décrit la structure des fichiers déposés dans

    data/raw/mobility                   mobilité observée (Flowminder)
    data/raw/epidemiological            données épidémiologiques
    data/raw/geographic/surveillance    points de contrôle et de surveillance

et vérifie leur rattachement au référentiel géographique (provinces, zones et
aires de santé). Le traitement se fait sur le poste. Le rapport ne contient
aucune ligne des fichiers : seulement des noms de colonnes, des taux de
remplissage, des étendues et des effectifs par modalité.

Confidentialité (cahier des charges, §9.5), pour le dossier épidémiologique :
les valeurs des colonnes au nom sensible (nom, téléphone, adresse,
identifiant, coordonnées...) ne sont jamais écrites, et une modalité observée
moins de `privacy.min_count` fois n'est pas nommée.

Utilisation, depuis la racine du projet :

    python -m src.ingestion.user_data_inventory

Produit data/raw/user_data_inventory.json.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from src.utils.config import ProvinceRegistry, Settings, load_provinces, load_settings
from src.utils.logging import get_logger
from src.utils.metadata import now_iso, sha256_file
from src.utils.text import normalize

FOLDERS = {
    "mobility": {"role": "Mobilité observée (catégorie B)", "personal": False},
    "epidemiological": {"role": "Données épidémiologiques (catégorie C)", "personal": True},
    "geographic/surveillance": {"role": "Points de contrôle et de surveillance", "personal": False},
}
TABLE_SUFFIXES = {".csv", ".tsv", ".txt", ".xlsx", ".xls"}
VECTOR_SUFFIXES = {".gpkg", ".geojson", ".shp"}
IGNORED_NAMES = {"lisezmoi.txt", "readme.txt", ".gitkeep", ".ds_store"}
IGNORED_SUFFIXES = {".dbf", ".shx", ".prj", ".cpg", ".qmd", ".qpj", ".gpkg-wal", ".gpkg-shm"}
MISSING_MARKERS = {"", "nan", "none", "null", "na", "n/a", "nd", "-", "--", "?"}

LEVELS = (
    ("health_area", {"aire", "aires", "as", "airesante"}),
    ("health_zone", {"zone", "zones", "zs", "zonesante"}),
    ("province", {"province", "provinces", "prov", "dps"}),
)
SENSITIVE_TOKENS = {
    "nom", "noms", "prenom", "prenoms", "postnom", "name", "names", "surname", "firstname", "lastname",
    "tel", "telephone", "phone", "mobile", "adresse", "address", "email", "mail",
    "id", "identifiant", "identification", "epid", "code", "numero", "num", "parcelle", "avenue", "rue",
    "domicile", "investigateur",
    "gps", "lat", "latitude", "lon", "long", "longitude", "commentaire", "commentaires", "observation",
    "observations", "remarque", "remarques", "pere", "mere", "tuteur", "chef",
}
NEUTRAL_TOKENS = {"semaine", "week", "epiweek", "annee", "year", "mois", "month"}
ORGANISATION_TOKENS = {"organisation", "organization", "orgunit", "hierarchy", "hierarchie"}   # unités DHIS2
ADDRESS_TOKENS = {"adresse", "address", "rue", "domicile"}
IDENTIFIER_MAGNITUDE = 1e6                              # un « nombre » de cet ordre est un numéro, pas une mesure
NUMBER_SIGN = re.compile(r"\bn\s*[°º]")                 # « N° » : numéro d'ordre, de téléphone, de dossier
HIERARCHY_SEPARATOR = " / "                             # export DHIS2 : « Pays / Province / Zone / Aire / Structure »
UNIT_PREFIX = re.compile(r"^[a-z]{2}\s+(?=\S)")         # code de province DHIS2 : « nk Beni Zone de Santé »
UNIT_SUFFIX = re.compile(
    r"\s+(zone de sant[eé]|aire de sant[eé]|province|division provinciale de la sant[eé]|zs|as|dps)\s*$", re.I)
FREE_TEXT_DISTINCT = 5000                               # au-delà, une colonne « géographique » est du texte libre


class InventoryError(Exception):
    pass


# --------------------------------------------------------------------------
# Noms de colonnes
# --------------------------------------------------------------------------

def tokens(name) -> set:
    """Mots d'un nom de colonne : « ZoneSante_résidence » -> {zone, sante, residence}."""
    t = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(name))
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return set(re.findall(r"[a-z]+|\d+", t))


def geographic_level(name) -> str | None:
    """Niveau géographique qu'un nom de colonne désigne, s'il en désigne un seul.

    Une colonne d'adresse, ou qui cite plusieurs niveaux à la fois
    (« Village/Quartier/AS/ZS »), est du texte libre : elle n'a pas de niveau.
    """
    mots = tokens(name)
    if mots & ADDRESS_TOKENS:
        return None
    niveaux = [niveau for niveau, reperes in LEVELS if mots & reperes]
    return niveaux[0] if len(niveaux) == 1 else None


def is_sensitive(name) -> bool:
    """Vrai si le nom de colonne annonce une donnée identifiante."""
    mots = tokens(name)
    if mots & (NEUTRAL_TOKENS | ORGANISATION_TOKENS):
        return False
    return bool(mots & SENSITIVE_TOKENS) or bool(NUMBER_SIGN.search(str(name).lower()))


def clean_unit_name(name) -> str:
    """Nom d'unité sans le code de province ni le type : « nk Beni Zone de Santé » -> « Beni »."""
    return UNIT_SUFFIX.sub("", UNIT_PREFIX.sub("", str(name).strip())).strip()


# --------------------------------------------------------------------------
# Lecture des tableaux
# --------------------------------------------------------------------------

def sniff_separator(path: Path) -> str:
    """Séparateur d'un fichier texte, d'après sa première ligne."""
    with path.open("rb") as f:
        ligne = f.readline(1_000_000).decode("latin-1")
    comptes = {sep: ligne.count(sep) for sep in (",", ";", "\t", "|")}
    return max(comptes, key=comptes.get) if max(comptes.values()) else ","


def read_tables(path: Path) -> tuple:
    """Lit un fichier tabulaire en texte brut. Retourne ({feuille: tableau}, informations de lecture)."""
    if path.suffix.lower() in (".xlsx", ".xls"):
        feuilles = pd.read_excel(path, sheet_name=None, dtype=str)
        return {str(k): v for k, v in feuilles.items()}, {"format": "excel", "sheets": [str(k) for k in feuilles]}
    sep = sniff_separator(path)
    for encodage in ("utf-8-sig", "cp1252"):
        try:
            df = pd.read_csv(path, sep=sep, dtype=str, encoding=encodage, keep_default_na=False,
                             na_values=[""], low_memory=False)
        except UnicodeDecodeError:
            continue
        return {None: df}, {"format": "texte délimité", "separator": sep, "encoding": encodage}
    raise InventoryError("encodage non reconnu (ni UTF-8 ni Windows-1252)")


def clean_values(serie: pd.Series) -> pd.Series:
    """Texte sans espaces superflus ; les marques de valeur manquante deviennent des manquants."""
    s = serie.astype("string").str.replace(" ", " ", regex=False).str.strip()
    return s.mask(s.str.lower().isin(MISSING_MARKERS).fillna(False))


# --------------------------------------------------------------------------
# Description d'une colonne et d'un tableau
# --------------------------------------------------------------------------

def _numbers(valeurs: pd.Index) -> pd.Series:
    texte = pd.Series(valeurs.astype(str))
    return pd.to_numeric(texte.str.replace(" ", "", regex=False).str.replace(",", ".", regex=False), errors="coerce")


def infer_kind(effectifs: pd.Series) -> tuple:
    """Nature d'une colonne d'après ses valeurs distinctes (index) et leurs effectifs."""
    if effectifs.empty:
        return "vide", {}
    total = int(effectifs.sum())
    poids = effectifs.to_numpy()
    nombres = _numbers(effectifs.index)
    reconnus = int(poids[nombres.notna().to_numpy()].sum())
    if reconnus >= 0.95 * total:
        return "nombre", {"min": float(nombres.min()), "max": float(nombres.max()), "not_numeric": total - reconnus}
    texte = pd.Series(effectifs.index.astype(str))
    for lecture, options in (("iso", {"format": "ISO8601"}), ("jour_en_premier", {"format": "mixed", "dayfirst": True})):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                dates = pd.to_datetime(texte, errors="coerce", **options)
        except (ValueError, TypeError):
            continue
        reconnus = int(poids[dates.notna().to_numpy()].sum())
        if reconnus >= 0.9 * total:
            mois = pd.Series(poids, index=dates.dt.strftime("%Y-%m").to_numpy())
            mois = mois[mois.index.notna()].groupby(level=0).sum().sort_index()
            return "date", {"min": str(dates.min().date()), "max": str(dates.max().date()),
                            "not_dates": total - reconnus, "date_reading": lecture,
                            "months": {str(k): int(v) for k, v in mois.items()}}
    return "texte", {"max_length": int(texte.str.len().max())}


def profile_column(serie: pd.Series, personal: bool = True, min_count: int = 5, max_categories: int = 60) -> dict:
    """Décrit une colonne sans jamais recopier une ligne du fichier."""
    nom = str(serie.name)
    effectifs = clean_values(serie).dropna().value_counts()
    n, rempli = len(serie), int(effectifs.sum())
    nature, details = infer_kind(effectifs)
    niveau = geographic_level(nom)
    d = {"name": nom, "kind": nature, "filled": rempli, "fill_rate": round(rempli / n, 4) if n else None,
         "distinct": int(len(effectifs))}
    if niveau:
        d["geographic_level"] = niveau
    if personal and niveau is None and is_sensitive(nom):
        d["values_hidden"] = "nom de colonne sensible"
        return d
    seuil = min_count if personal else 1
    mois = details.pop("months", None)
    if personal and nature == "nombre" and max(abs(details["min"]), abs(details["max"])) >= IDENTIFIER_MAGNITUDE:
        details = {"not_numeric": details["not_numeric"], "extent_hidden": "valeurs de l'ordre d'un numéro"}
    d.update(details)
    if mois is not None and len(mois) <= 120:           # effectifs par mois, mois rares regroupés
        d["months"] = {k: v for k, v in mois.items() if v >= seuil}
        if len(d["months"]) < len(mois):
            d["months_below_threshold"] = {"months": len(mois) - len(d["months"]),
                                           "rows": sum(v for v in mois.values() if v < seuil)}
    if nature in ("date", "vide"):
        return d
    if len(effectifs) > (600 if niveau else max_categories):
        d["values_hidden"] = "trop de modalités"
        return d
    d["values"] = {str(k): int(v) for k, v in effectifs[effectifs >= seuil].items()}
    sous = effectifs[effectifs < seuil]
    if len(sous):
        d["below_threshold"] = {"categories": int(len(sous)), "rows": int(sous.sum())}
    return d


def profile_table(df: pd.DataFrame, personal: bool = True, min_count: int = 5, max_categories: int = 60) -> dict:
    return {"rows": int(len(df)), "n_columns": int(df.shape[1]),
            "duplicate_rows": int(df.astype("string").duplicated().sum()) if len(df) else 0,
            "columns": [profile_column(df[c], personal, min_count, max_categories) for c in df.columns]}


# --------------------------------------------------------------------------
# Matrices origine-destination
# --------------------------------------------------------------------------

def matrix_profile(df: pd.DataFrame) -> dict | None:
    """Décrit un tableau carré « étiquettes en lignes et en colonnes », ou retourne None."""
    if df.shape[1] < 3 or df.empty:
        return None
    lignes = clean_values(df.iloc[:, 0]).fillna("").tolist()
    colonnes = [str(c).strip() for c in df.columns[1:]]
    communs = set(lignes) & set(colonnes)
    if len(communs) < 0.9 * max(len(set(lignes)), len(set(colonnes))):
        return None
    valeurs = df.iloc[:, 1:].apply(lambda c: _numbers(pd.Index(clean_values(c).fillna("nan"))).to_numpy())
    a = valeurs.to_numpy(dtype=float)
    brut = df.iloc[:, 1:].apply(clean_values)
    positifs = a[a > 0]
    carre = pd.DataFrame(a, index=lignes, columns=colonnes)
    ordre = [x for x in dict.fromkeys(lignes) if x in communs]
    carre = carre.loc[~carre.index.duplicated(), ~carre.columns.duplicated()].loc[ordre, ordre].to_numpy()
    plein = np.nan_to_num(a)
    return {
        "labels_column": str(df.columns[0]), "n_rows": len(lignes), "n_columns": len(colonnes),
        "labels_in_both": len(communs),
        "rows_only": sorted(set(lignes) - communs), "columns_only": sorted(set(colonnes) - communs),
        "duplicate_labels": int(len(lignes) - len(set(lignes))),
        "same_order": lignes == colonnes,
        "cells": int(a.size), "empty_cells": int(brut.isna().to_numpy().sum()),
        "not_numeric_cells": int((np.isnan(a) & brut.notna().to_numpy()).sum()),
        "zero_cells": int((a == 0).sum()), "positive_cells": int(len(positifs)),
        "negative_cells": int((a < 0).sum()),
        "min_positive": float(positifs.min()) if len(positifs) else None,
        "max": float(positifs.max()) if len(positifs) else None,
        "total": float(np.nansum(a)),
        "all_integers": bool(len(positifs) and np.allclose(positifs, np.round(positifs))),
        "diagonal_non_zero": int((np.nan_to_num(np.diag(carre)) != 0).sum()),
        "symmetric": bool(np.allclose(np.nan_to_num(carre), np.nan_to_num(carre.T))),
        "rows_without_value": int((plein == 0).all(axis=1).sum()),
        "columns_without_value": int((plein == 0).all(axis=0).sum()),
        "labels": lignes,
    }


def export_name_info(name: str) -> dict:
    """Sens et mois annoncés par le nom d'un export : « flowminder__outflow_202604__static.matrix.csv »."""
    n = str(name).lower()
    sens = "inflow" if "inflow" in n else ("outflow" if "outflow" in n else None)
    mois = re.search(r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)", n)
    return {"declared_direction": sens, "declared_period": f"{mois.group(1)}-{mois.group(2)}" if mois else None}


def matrix_margins(df: pd.DataFrame) -> pd.DataFrame:
    """Total de la ligne et de la colonne de chaque étiquette (sans présumer du sens des flux)."""
    lignes = clean_values(df.iloc[:, 0]).fillna("").tolist()
    a = df.iloc[:, 1:].apply(lambda c: _numbers(pd.Index(clean_values(c).fillna("nan"))).to_numpy()).to_numpy(float)
    en_ligne = pd.Series(np.nansum(a, axis=1), index=lignes).groupby(level=0).sum()
    en_colonne = pd.Series(np.nansum(a, axis=0), index=[str(c).strip() for c in df.columns[1:]]).groupby(level=0).sum()
    return pd.DataFrame({"row_total": en_ligne, "column_total": en_colonne}).fillna(0.0)


# --------------------------------------------------------------------------
# Rapprochement avec le référentiel géographique
# --------------------------------------------------------------------------

def split_qualifier(name: str) -> tuple:
    """« Bili (Bas-Uele) » -> (« Bili », « Bas-Uele ») ; sans parenthèse -> (nom, None)."""
    m = re.fullmatch(r"\s*(.+?)\s*\(([^()]+)\)\s*", str(name))
    return (m.group(1), m.group(2)) if m else (str(name).strip(), None)


def match_names(effectifs: pd.Series, reference: pd.DataFrame, listed: int = 500, min_rows: int = 1) -> dict:
    """Rapproche des noms (index) et leurs effectifs avec un référentiel de noms uniques par province.

    `reference` : colonnes name, province_name, in_study_area. La comparaison
    ignore la casse, les accents et la ponctuation. Un nom porté par plusieurs
    unités du référentiel est « ambigu », sauf s'il précise sa province entre
    parenthèses. Aucun rapprochement approximatif n'est appliqué : le nom le
    plus ressemblant n'est donné qu'à titre d'aide.
    """
    index, originaux = {}, {}
    for nom, province, dedans in zip(reference["name"], reference["province_name"], reference["in_study_area"]):
        if nom is None or nom != nom:
            continue
        cle = normalize(nom)
        index.setdefault(cle, []).append((str(province), bool(dedans)))
        originaux.setdefault(cle, str(nom))
    bilan = {"distinct": 0, "in_study_area": 0, "outside_study_area": 0, "ambiguous": [],
             "unmatched_count": 0, "unmatched": [],
             "rows": {"in_study_area": 0, "outside_study_area": 0, "ambiguous": 0, "unmatched": 0}}
    reconnus = set()
    cles = list(index)
    for nom, effectif in effectifs.items():
        nom, effectif = str(nom), int(effectif)
        bilan["distinct"] += 1
        base, precision = split_qualifier(nom)
        cle = normalize(nom) if normalize(nom) in index else normalize(base)
        candidats = index.get(cle, [])
        if precision is not None and cle == normalize(base):
            candidats = [c for c in candidats if normalize(c[0]) == normalize(precision)]
        if not candidats:
            bilan["unmatched_count"] += 1
            bilan["rows"]["unmatched"] += effectif
            if effectif >= min_rows and len(bilan["unmatched"]) < listed:
                proche = difflib.get_close_matches(normalize(base), cles, n=1, cutoff=0.8)
                bilan["unmatched"].append({"name": nom, "closest": originaux[proche[0]] if proche else None})
        elif len(candidats) > 1:
            bilan["ambiguous"].append({"name": nom, "provinces": sorted(c[0] for c in candidats)})
            bilan["rows"]["ambiguous"] += effectif
        else:
            province, dedans = candidats[0]
            etat = "in_study_area" if dedans else "outside_study_area"
            bilan[etat] += 1
            bilan["rows"][etat] += effectif
            if dedans:
                reconnus.add((cle, province))
    attendus = reference[reference["in_study_area"].astype(bool) & reference["name"].notna()]
    absents = sorted((str(p), str(n)) for n, p in zip(attendus["name"], attendus["province_name"])
                     if (normalize(n), str(p)) not in reconnus)
    bilan["study_units"] = {"expected": int(len(attendus)), "present": int(len(attendus) - len(absents)),
                            "absent": [f"{n} ({p})" for p, n in absents]}
    absents_par_province = pd.Series([p for p, _ in absents], dtype=object).value_counts()
    bilan["study_units"]["absent_by_province"] = {str(k): int(v) for k, v in absents_par_province.items()}
    return bilan


def match_existence(effectifs: pd.Series, names, examples: int = 50, min_rows: int = 1) -> dict:
    """Part des noms connus du référentiel, pour un niveau où les homonymes sont nombreux (aires de santé).

    Seuls les noms inconnus observés au moins `min_rows` fois sont donnés en exemple.
    """
    originaux = {}
    for n in names:
        if n is not None and n == n:
            originaux.setdefault(normalize(n), str(n))
    cles = list(originaux)
    connus = [normalize(split_qualifier(str(n))[0]) in originaux for n in effectifs.index]
    poids = effectifs.to_numpy()
    inconnus = [str(n) for n, ok in zip(effectifs.index, connus) if not ok]
    montrables = [str(n) for n, ok, e in zip(effectifs.index, connus, poids) if not ok and e >= min_rows]
    return {"distinct": int(len(effectifs)), "known": int(sum(connus)), "unknown": len(inconnus),
            "rows": {"known": int(poids[np.asarray(connus, dtype=bool)].sum()) if len(poids) else 0,
                     "unknown": int(poids[~np.asarray(connus, dtype=bool)].sum()) if len(poids) else 0},
            "unknown_examples": [{"name": n, "closest": (originaux[p[0]] if (p := difflib.get_close_matches(
                normalize(n), cles, n=1, cutoff=0.8)) else None)} for n in montrables[:examples]]}


def match_provinces(effectifs: pd.Series, registry: ProvinceRegistry) -> dict:
    bilan = {"active": {}, "inactive": {}, "unmatched": {}}
    for nom, effectif in effectifs.items():
        p = registry.match(nom)
        cle = "unmatched" if p is None else ("active" if p.active else "inactive")
        etiquette = str(nom) if p is None else p.name
        bilan[cle][etiquette] = bilan[cle].get(etiquette, 0) + int(effectif)
    return bilan


def load_reference(settings: Settings) -> dict:
    """Noms de référence issus de l'import géographique (zones de santé du pays, aires des provinces actives)."""
    geo = settings.processed / "geographic"
    reference = {}
    national = geo / "health_zones_national.csv"
    if national.exists():
        z = pd.read_csv(national, dtype=str)
        reference["health_zone"] = pd.DataFrame({
            "name": z["zs_name"], "province_name": z["province_name"],
            "in_study_area": z["in_study_area"].str.lower().eq("true")})
    try:
        import pyogrio
    except ImportError:
        return reference
    if "health_zone" not in reference and (geo / "health_zones.gpkg").exists():
        z = pyogrio.read_dataframe(geo / "health_zones.gpkg", read_geometry=False)
        reference["health_zone"] = pd.DataFrame({"name": z["zs_name"], "province_name": z["province_name"],
                                                 "in_study_area": True})
        reference["health_zone_scope"] = "provinces actives seulement"
    if (geo / "health_areas.gpkg").exists():
        a = pyogrio.read_dataframe(geo / "health_areas.gpkg", read_geometry=False)
        reference["health_area"] = pd.DataFrame({"name": a["as_name"], "zs_name": a["zs_name"],
                                                 "province_name": a["province_name"]})
    return reference


def match_column(serie: pd.Series, niveau: str, reference: dict, registry: ProvinceRegistry,
                 min_rows: int = 1) -> dict | None:
    effectifs = clean_values(serie).dropna().value_counts()
    if effectifs.empty:
        return None
    if len(effectifs) > FREE_TEXT_DISTINCT:              # texte libre : aucun nom n'en est extrait
        return {"skipped": "trop de valeurs distinctes pour une colonne de noms", "distinct": int(len(effectifs))}
    if niveau == "province":
        return match_provinces(effectifs, registry)
    if niveau == "health_zone" and "health_zone" in reference:
        return match_names(effectifs, reference["health_zone"], min_rows=min_rows)
    if niveau == "health_area" and "health_area" in reference:
        return match_existence(effectifs, reference["health_area"]["name"], min_rows=min_rows)
    return None


# --------------------------------------------------------------------------
# Colonnes hiérarchiques (unités d'organisation DHIS2)
# --------------------------------------------------------------------------

def is_hierarchy(serie: pd.Series) -> bool:
    """Vrai si presque toutes les valeurs ont la forme « A / B / C » (au moins trois niveaux)."""
    valeurs = clean_values(serie).dropna()
    if valeurs.empty or is_sensitive(serie.name) or ADDRESS_TOKENS & tokens(serie.name):
        return False
    return float((valeurs.str.count(re.escape(HIERARCHY_SEPARATOR)) >= 2).mean()) >= 0.9


def profile_hierarchy(serie: pd.Series, reference: dict, registry: ProvinceRegistry,
                      personal: bool = True, min_count: int = 5) -> dict:
    """Décrit chaque niveau d'une colonne hiérarchique et le rapproche du référentiel.

    Les noms sont comparés après retrait du code de province et du type
    d'unité (`clean_unit_name`). Le référentiel retenu pour un niveau est celui
    que la majorité de ses lignes reconnaît ; en dessous, aucun n'est retenu.
    """
    seuil = min_count if personal else 1
    effectifs = clean_values(serie).dropna().value_counts()
    chemins = pd.DataFrame({"chemin": effectifs.index.astype(str), "lignes": effectifs.to_numpy()})
    parties = chemins["chemin"].str.split(HIERARCHY_SEPARATOR, regex=False)
    chemins["profondeur"] = parties.str.len()
    total = int(chemins["lignes"].sum())
    zones = reference.get("health_zone")
    aires = reference.get("health_area")
    cles_zones = set(zones["name"].dropna().map(normalize)) if zones is not None else set()
    cles_aires = set(aires["name"].dropna().map(normalize)) if aires is not None else set()
    niveaux, retenus = [], {}
    for k in range(int(chemins["profondeur"].max())):
        noms = parties.str[k].str.strip()
        present = noms.notna() & (noms != "")
        eff = chemins.loc[present, "lignes"].groupby(noms[present]).sum().sort_values(ascending=False)
        propres = pd.Series([clean_unit_name(n) for n in eff.index], index=eff.index)
        eff_propres = eff.groupby(propres.to_numpy()).sum().sort_values(ascending=False)
        lignes = int(eff.sum())
        cles = eff_propres.index.map(normalize)
        parts = {
            "province": float(eff_propres[[registry.match(n) is not None for n in eff_propres.index]].sum()) / lignes,
            "health_zone": float(eff_propres[cles.isin(cles_zones)].sum()) / lignes,
            "health_area": float(eff_propres[cles.isin(cles_aires)].sum()) / lignes,
        }
        d = {"level": k + 1, "rows": lignes, "distinct": int(len(eff)),
             "share_of_rows_recognised": {n: round(p, 4) for n, p in parts.items()}}
        mots = pd.Series([" ".join(str(n).split()[-2:]).lower() for n in eff.index], index=eff.index)
        fins = eff.groupby(mots.to_numpy()).sum().sort_values(ascending=False)
        d["most_frequent_endings"] = {str(a): int(b) for a, b in fins[fins >= seuil].head(8).items()}
        codes = pd.Series([str(n).split()[0] if UNIT_PREFIX.match(str(n)) else "" for n in eff.index], index=eff.index)
        debuts = eff.groupby(codes.to_numpy()).sum()
        debuts = debuts[(debuts.index != "") & (debuts >= seuil)].sort_values(ascending=False)
        if len(debuts):
            d["leading_codes"] = {str(a): int(b) for a, b in debuts.head(40).items()}
        if len(eff) <= 600:
            d["values"] = {str(a): int(b) for a, b in eff[eff >= seuil].items()}
            if (eff < seuil).any():
                d["below_threshold"] = {"categories": int((eff < seuil).sum()), "rows": int(eff[eff < seuil].sum())}
        meilleur = max(parts, key=parts.get)
        if parts[meilleur] >= 0.5:
            d["reference"] = meilleur
            retenus.setdefault(meilleur, k)
            if meilleur == "province":
                d["matching"] = match_provinces(eff_propres, registry)
            elif meilleur == "health_zone":
                d["matching"] = match_names(eff_propres, zones, min_rows=seuil)
            else:
                d["matching"] = match_existence(eff_propres, aires["name"], min_rows=seuil)
        niveaux.append(d)
    bilan = {"separator": HIERARCHY_SEPARATOR, "rows": total, "distinct_paths": int(len(chemins)),
             "depths": {str(int(p)): int(n) for p, n in chemins.groupby("profondeur")["lignes"].sum().items()},
             "levels": niveaux}
    if "health_zone" in retenus and "health_area" in retenus and aires is not None:
        zone = parties.str[retenus["health_zone"]].map(lambda n: normalize(clean_unit_name(n)), na_action="ignore")
        aire = parties.str[retenus["health_area"]].map(lambda n: normalize(clean_unit_name(n)), na_action="ignore")
        couples = set(zip(aires["zs_name"].map(normalize), aires["name"].map(normalize)))
        renseigne = aire.notna() & (aire != "")
        dans_zone = pd.Series([(z, a) in couples for z, a in zip(zone, aire)], index=chemins.index)
        ailleurs = renseigne & ~dans_zone & aire.isin(cles_aires)
        bilan["area_within_declared_zone"] = {
            "rows_with_area": int(chemins.loc[renseigne, "lignes"].sum()),
            "known_in_declared_zone": int(chemins.loc[renseigne & dans_zone, "lignes"].sum()),
            "known_in_another_zone": int(chemins.loc[ailleurs, "lignes"].sum()),
            "unknown": int(chemins.loc[renseigne & ~dans_zone & ~ailleurs, "lignes"].sum())}
    return bilan


# --------------------------------------------------------------------------
# Couches de points
# --------------------------------------------------------------------------

def profile_vector(path: Path, settings: Settings, personal: bool, min_count: int, max_categories: int) -> dict:
    import geopandas as gpd
    import pyogrio

    geo = settings.processed / "geographic"
    couches = {}
    for couche in [str(n) for n, _ in pyogrio.list_layers(path)]:
        gdf = gpd.read_file(path, layer=couche)
        attributs = pd.DataFrame(gdf.drop(columns=gdf.geometry.name))
        info = profile_table(attributs, personal, min_count, max_categories)
        vides = gdf.geometry.isna() | gdf.geometry.is_empty
        info.update({"crs": gdf.crs.to_string() if gdf.crs else None,
                     "geometry_types": {str(k): int(v) for k, v in gdf.geom_type.value_counts().items()},
                     "empty_geometries": int(vides.sum())})
        points = gdf[~vides & (gdf.geom_type == "Point")]
        if gdf.crs is not None and len(points):
            points = points.to_crs(settings.crs_storage)
            info["bounds"] = [round(float(x), 5) for x in points.total_bounds]
            coords = pd.Series(list(zip(points.geometry.x.round(6), points.geometry.y.round(6))))
            info["duplicate_coordinates"] = int(coords.duplicated().sum())
            if (geo / "health_areas.gpkg").exists():
                info["location"] = locate_points(points, gpd.read_file(geo / "health_areas.gpkg"), personal)
        couches[couche] = info
    return {"layers": couches}


def locate_points(points, aires, personal: bool) -> dict:
    """Place des points dans les aires de santé et compare avec la zone et l'aire qu'ils déclarent."""
    import geopandas as gpd

    aires = aires[["as_name", "zs_name", "province_name", "geometry"]].to_crs(points.crs)
    joint = gpd.sjoin(points, aires, how="left", predicate="within")
    joint = joint[~joint.index.duplicated(keep="first")]
    dedans = joint["province_name"].notna()
    attributs = [c for c in points.columns if c != points.geometry.name]
    textes = {}
    for c in attributs:
        valeurs = clean_values(points[c]).dropna()
        if geographic_level(c) is None and len(valeurs) and _numbers(pd.Index(valeurs)).notna().mean() < 0.5:
            textes[c] = valeurs.nunique()
    etiquette = max(textes, key=textes.get) if textes else None

    def nommer(lignes):
        return [] if personal or etiquette is None else [str(x) for x in lignes[etiquette]]

    bilan = {"points": int(len(joint)), "inside_study_area": int(dedans.sum()),
             "outside_study_area": int((~dedans).sum()), "outside_labels": nommer(joint[~dedans]),
             "by_province": {str(k): int(v) for k, v in joint.loc[dedans, "province_name"].value_counts().items()},
             "label_column": etiquette}
    for niveau, trouve in (("health_zone", "zs_name"), ("health_area", "as_name")):
        colonne = next((c for c in attributs if geographic_level(c) == niveau), None)
        if colonne is None:
            continue
        declare = clean_values(joint[colonne])
        comparables = dedans & declare.notna()
        accord = comparables & pd.Series(
            [isinstance(x, str) and isinstance(y, str) and normalize(x) == normalize(y)
             for x, y in zip(declare.astype(object), joint[trouve].astype(object))], index=joint.index)
        ecarts = joint[comparables & ~accord]
        bilan[f"declared_{niveau}"] = {
            "column": colonne, "missing": int((dedans & declare.isna()).sum()),
            "agree": int(accord.sum()), "differ": int(len(ecarts)),
            "differences": [] if personal else [
                {"label": None if etiquette is None else str(l[etiquette]), "declared": str(l[colonne]),
                 "found": str(l[trouve]), "found_zone": str(l["zs_name"])} for _, l in ecarts.head(200).iterrows()]}
    return bilan


# --------------------------------------------------------------------------
# Inventaire
# --------------------------------------------------------------------------

def describe_file(path: Path, settings: Settings, reference: dict, registry: ProvinceRegistry,
                  personal: bool, min_count: int, max_categories: int) -> dict:
    suffixe = path.suffix.lower()
    if suffixe in VECTOR_SUFFIXES:
        return {"kind": "couche géographique", **profile_vector(path, settings, personal, min_count, max_categories)}
    if suffixe not in TABLE_SUFFIXES:
        return {"kind": "format non pris en charge"}
    tableaux, lecture = read_tables(path)
    feuilles = {}
    for nom, df in tableaux.items():
        matrice = None if personal else matrix_profile(df)
        if matrice is not None:
            entree = {"kind": "matrice", "file_name": export_name_info(path.name), "matrix": matrice}
            if "health_zone" in reference:
                marges = matrix_margins(df)
                entree["zone_matching"] = match_names(pd.Series(1, index=matrice["labels"]), reference["health_zone"])
                entree["zone_matching"].pop("rows")
                sans_ligne = sorted(str(x) for x in marges.index[(marges["row_total"] == 0) & (marges["column_total"] > 0)])
                sans_colonne = sorted(str(x) for x in marges.index[(marges["column_total"] == 0) & (marges["row_total"] > 0)])
                entree["labels_with_empty_row_only"] = sans_ligne
                entree["labels_with_empty_column_only"] = sans_colonne
        else:
            entree = {"kind": "tableau", **profile_table(df, personal, min_count, max_categories)}
            rapprochements, hierarchies = {}, {}
            for colonne in df.columns:
                niveau = geographic_level(colonne)
                bilan = match_column(df[colonne], niveau, reference, registry,
                                     min_count if personal else 1) if niveau else None
                if bilan is not None:
                    rapprochements[str(colonne)] = {"level": niveau, **bilan}
                elif niveau is None and is_hierarchy(df[colonne]):
                    hierarchies[str(colonne)] = profile_hierarchy(df[colonne], reference, registry, personal, min_count)
            if rapprochements:
                entree["geographic_matching"] = rapprochements
            if hierarchies:
                entree["hierarchies"] = hierarchies
        feuilles[nom or "_"] = entree
    return {"reading": lecture, "sheets": feuilles}


def run_inventory(settings: Settings, registry: ProvinceRegistry, log=None) -> dict:
    log = log or get_logger("emip.inventory")
    confidentialite = settings.raw_config.get("privacy") or {}
    min_count = int(confidentialite.get("min_count", 5))
    max_categories = int(confidentialite.get("max_categories", 60))
    reference = load_reference(settings)
    rapport = {
        "generated_at": now_iso(),
        "privacy": {"min_count": min_count, "max_categories": max_categories,
                    "rule": "aucune ligne recopiée ; colonnes sensibles et modalités rares masquées (dossier épidémiologique)"},
        "reference": {"health_zones": int(len(reference["health_zone"])) if "health_zone" in reference else None,
                      "health_zones_scope": (reference.get("health_zone_scope", "pays entier")
                                             if "health_zone" in reference else None),
                      "health_areas": int(len(reference["health_area"])) if "health_area" in reference else None},
        "folders": {},
    }
    for relatif, meta in FOLDERS.items():
        dossier = settings.raw / relatif
        fichiers = sorted(p for p in dossier.rglob("*") if p.is_file()
                          and p.name.lower() not in IGNORED_NAMES and not p.name.startswith("~$")
                          and p.suffix.lower() not in IGNORED_SUFFIXES) if dossier.exists() else []
        entrees = []
        for f in fichiers:
            log.info(f" - {relatif}/{f.name}")
            entree = {"file": f.relative_to(settings.raw).as_posix(), "bytes": int(f.stat().st_size),
                      "sha256": sha256_file(f)}
            try:
                entree.update(describe_file(f, settings, reference, registry, meta["personal"], min_count, max_categories))
            except Exception as e:                       # un fichier illisible ne bloque pas les autres
                entree["error"] = f"{type(e).__name__}: {str(e)[:160]}"
            entrees.append(entree)
        rapport["folders"][relatif] = {"role": meta["role"], "files": entrees}
    racine = settings.raw.parent
    rapport["files_in_data_root"] = sorted(
        p.name for p in racine.iterdir()
        if p.is_file() and p.suffix.lower() in TABLE_SUFFIXES | VECTOR_SUFFIXES and p.name.lower() not in IGNORED_NAMES
    ) if racine.exists() else []
    (settings.raw / "user_data_inventory.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return rapport


def print_summary(rapport: dict, log) -> None:
    for relatif, contenu in rapport["folders"].items():
        log.info(f"{contenu['role']} : {len(contenu['files'])} fichier(s)")
        for f in contenu["files"]:
            if "error" in f:
                log.error(f"   {f['file']} : lecture impossible ({f['error']})")
                continue
            for couche, info in (f.get("layers") or {}).items():
                lieu = info.get("location") or {}
                log.info(f"   {f['file']} / {couche} : {info['rows']} lignes, {info['n_columns']} colonnes ; "
                         f"dans la zone d'étude : {lieu.get('inside_study_area')}, hors zone : {lieu.get('outside_study_area')}")
                for niveau in ("health_zone", "health_area"):
                    d = lieu.get(f"declared_{niveau}")
                    if d:
                        log.info(f"      {d['column']} déclarée : {d['agree']} conformes à la position, "
                                 f"{d['differ']} différentes, {d['missing']} non renseignées")
            for feuille, info in (f.get("sheets") or {}).items():
                nom = f["file"] + ("" if feuille == "_" else f" / {feuille}")
                if info["kind"] == "matrice":
                    m, z, annonce = info["matrix"], info.get("zone_matching"), info["file_name"]
                    log.info(f"      nom du fichier : sens {annonce['declared_direction']}, mois {annonce['declared_period']}")
                    log.info(f"   {nom} : matrice {m['n_rows']} x {m['n_columns']}, {m['positive_cells']} valeurs positives "
                             f"(minimum {m['min_positive']}), {m['zero_cells']} zéros, {m['empty_cells']} cellules vides")
                    if z:
                        u = z["study_units"]
                        log.info(f"      zones de la zone d'étude présentes : {u['present']} sur {u['expected']} ; "
                                 f"noms non reconnus : {len(z['unmatched'])} ; ambigus : {len(z['ambiguous'])}")
                else:
                    log.info(f"   {nom} : {info['rows']} lignes, {info['n_columns']} colonnes, "
                             f"{info['duplicate_rows']} lignes en double")
                    for c in info["columns"]:
                        log.info(f"      {c['name']} : {c['kind']}, rempli à {round(100 * (c['fill_rate'] or 0))} %, "
                                 f"{c['distinct']} valeurs distinctes")
                    for colonne, r in (info.get("geographic_matching") or {}).items():
                        if "rows" in r:
                            log.info(f"      rattachement {colonne} : {r['rows']}")
                    for colonne, h in (info.get("hierarchies") or {}).items():
                        log.info(f"      hiérarchie {colonne} : {h['distinct_paths']} chemins, profondeurs {h['depths']}")
                        for n in h["levels"]:
                            log.info(f"         niveau {n['level']} : {n['distinct']} noms, référentiel "
                                     f"{n.get('reference', 'aucun')}, parts reconnues {n['share_of_rows_recognised']}")
                        if "area_within_declared_zone" in h:
                            log.info(f"         aire dans la zone déclarée : {h['area_within_declared_zone']}")
    if rapport["files_in_data_root"]:
        log.warning("Fichiers à la racine de data/ (non lus) : " + ", ".join(rapport["files_in_data_root"]))


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : inventaire des données fournies").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.inventory", settings.logs, prefix="user_data_inventory")
    rapport = run_inventory(settings, load_provinces(), log)
    print_summary(rapport, log)
    log.info(f"Rapport : {settings.raw / 'user_data_inventory.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
