"""Import des alertes MVE et agrégation par aire et par zone de santé (catégorie C).

Lit la liste linéaire la plus récente de data/raw/epidemiological et écrit,
dans data/processed/epidemiology :

    cases_by_area_week.csv     alertes et cas par aire de santé et par semaine
    cases_by_zone_week.csv     les mêmes, sommés par zone de santé
    care_by_zone_week.csv      prise en charge (CTE) : admissions et sorties par zone de santé
    unmatched_units.csv        unités de l'export que le référentiel ne reconnaît pas
    epidemiology_report.json   définitions appliquées, contrôles, totaux

Confidentialité : le fichier est lu sur le poste. Seules les colonnes citées
dans config/epidemiology.yaml sont gardées en mémoire. Aucun nom, téléphone,
adresse ni identifiant n'est écrit : les sorties ne contiennent que des
comptes par unité géographique et par semaine.

Utilisation, depuis la racine du projet :

    python -m src.epidemiology.alerts_import
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import re
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from src.ingestion.user_data_inventory import HIERARCHY_SEPARATOR, clean_unit_name, clean_values, read_tables
from src.utils.config import ProvinceRegistry, Settings, load_provinces, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import OBSERVED, now_iso, sha256_file
from src.utils.text import normalize

CLASS_OTHER = "autre"
CLASS_NONE = "non_classe"

ZONE_MATCHED = "rattachee"
ZONE_OUTSIDE = "hors_zone_etude"
ZONE_UNKNOWN = "inconnue"
ZONE_AMBIGUOUS = "ambigue"
ZONE_OTHER_PROVINCE = "autre_province"
ZONE_ABSENT = "absente"

AREA_MATCHED = "rattachee"
AREA_UNKNOWN = "inconnue"
AREA_OTHER_ZONE = "autre_zone"
AREA_AMBIGUOUS = "ambigue"
AREA_ABSENT = "absente"
AREA_NOT_APPLICABLE = "sans_objet"

ZONE_KEYS = ["province_name", "zs_id", "zs_name", "zone_status"]
AREA_KEYS = ZONE_KEYS + ["as_id", "as_name", "area_status"]
WEEK_KEYS = ["iso_year", "iso_week", "week_start"]


class AlertsImportError(Exception):
    pass


# --------------------------------------------------------------------------
# Fichier et colonnes
# --------------------------------------------------------------------------

def date_in_name(name: str):
    """Date portée par un nom de fichier : « LINELIST_16122026.csv » -> 2026-12-16 (ou None)."""
    m = re.search(r"(?<!\d)(\d{8})(?!\d)", name)
    if not m:
        return None
    for fmt in ("%d%m%Y", "%Y%m%d"):
        try:
            jour = dt.datetime.strptime(m.group(1), fmt).date()
        except ValueError:
            continue
        if 2000 <= jour.year <= 2100:
            return jour
    return None


def find_latest(folder: Path, pattern: str) -> Path:
    """Export le plus récent : d'après la date du nom, à défaut d'après la date de modification."""
    fichiers = sorted(folder.glob(pattern)) if folder.exists() else []
    if not fichiers:
        raise AlertsImportError(f"aucun fichier « {pattern} » dans {folder}")
    return max(fichiers, key=lambda p: (date_in_name(p.name) or dt.date.min, p.stat().st_mtime))


def resolve_columns(columns, roles: dict) -> dict:
    """Rôle -> nom réel de la colonne (comparaison sans casse, accents, espaces ni ponctuation)."""
    index = {}
    for c in columns:
        index.setdefault(normalize(c), c)
    return {role: index.get(normalize(nom)) for role, nom in roles.items()}


# --------------------------------------------------------------------------
# Classification, dates, semaines
# --------------------------------------------------------------------------

def classify(values: pd.Series, rules: dict) -> tuple:
    """Classe de chaque alerte d'après le libellé de sa classification.

    Retourne (classes, {libellé: classe}). Une alerte sans classification est
    « non_classe » ; un libellé qu'aucune règle ne reconnaît est « autre ».
    """
    propres = clean_values(values).astype(object)

    def classe(libelle: str) -> str:
        n = normalize(libelle)
        for nom, fragments in rules.items():
            for f in fragments:
                f = str(f)
                # « =CC » : le libellé entier doit être ce code ; sinon le fragment suffit n'importe où
                if (n == normalize(f[1:])) if f.startswith("=") else (normalize(f) in n):
                    return nom
        return CLASS_OTHER

    table = {x: classe(x) for x in pd.unique(propres) if isinstance(x, str)}
    classes = pd.Series([table[x] if isinstance(x, str) else CLASS_NONE for x in propres],
                        index=values.index, dtype=object)
    return classes, table


def parse_dates(values: pd.Series) -> tuple:
    """Dates d'une colonne de texte. Retourne (dates, lecture retenue).

    Deux lectures sont essayées sur les valeurs distinctes : ISO (année en
    premier), puis jour en premier. Celle qui reconnaît le plus de valeurs est
    retenue ; ce qui n'est pas une date reste manquant.
    """
    propres = clean_values(values).astype(object)
    distincts = [x for x in pd.unique(propres) if isinstance(x, str)]
    meilleur = (-1, None, None)
    for lecture, options in (("iso", {"format": "ISO8601"}), ("jour_en_premier", {"format": "mixed", "dayfirst": True})):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                d = pd.to_datetime(pd.Series(distincts, dtype=object), errors="coerce", **options)
        except (ValueError, TypeError):
            continue
        if getattr(d.dt, "tz", None) is not None:
            d = d.dt.tz_localize(None)
        if int(d.notna().sum()) > meilleur[0]:
            meilleur = (int(d.notna().sum()), lecture, d)
    if meilleur[2] is None:
        return pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]"), None
    table = dict(zip(distincts, meilleur[2]))
    dates = pd.to_datetime(pd.Series([table.get(x, pd.NaT) if isinstance(x, str) else pd.NaT for x in propres],
                                     index=values.index))
    return dates, meilleur[1]


def week_columns(dates: pd.Series) -> pd.DataFrame:
    """Semaine épidémiologique ISO (du lundi au dimanche) de chaque date ; manquant si la date l'est."""
    iso = dates.dt.isocalendar()
    lundi = dates.dt.normalize() - pd.to_timedelta(dates.dt.weekday, unit="D")
    return pd.DataFrame({"iso_year": iso["year"].astype("Int64"), "iso_week": iso["week"].astype("Int64"),
                         "week_start": lundi.dt.strftime("%Y-%m-%d").astype(object).where(dates.notna(), None)},
                        index=dates.index)


# --------------------------------------------------------------------------
# Rattachement des unités au référentiel
# --------------------------------------------------------------------------

def build_reference(zones: pd.DataFrame, areas: pd.DataFrame, aliases: pd.DataFrame | None = None) -> dict:
    """Index de recherche. `zones` : zs_id, zs_name, province_name, in_study_area. `areas` : as_id, as_name, zs_id."""
    index_zones = {}
    for l in zones.itertuples():
        if isinstance(l.zs_name, str):
            index_zones.setdefault(normalize(l.zs_name), []).append(
                {"zs_id": l.zs_id, "zs_name": l.zs_name, "province_name": l.province_name,
                 "in_study_area": bool(l.in_study_area)})
    index_aires, noms_aires = {}, set()
    autres = [c for c in ("as_name_alt",) if c in areas.columns]
    for l in areas.itertuples():
        for nom in [l.as_name] + [getattr(l, c) for c in autres]:
            if isinstance(nom, str) and normalize(nom):
                cle = (l.zs_id, normalize(nom))
                if (l.as_id, l.as_name) not in index_aires.setdefault(cle, []):
                    index_aires[cle].append((l.as_id, l.as_name))
                noms_aires.add(normalize(nom))
    alias_zones, alias_aires = {}, {}
    if aliases is not None:
        for l in aliases.fillna("").itertuples():
            if l.level == "health_zone":
                alias_zones[normalize(l.source_name)] = l.reference_name
            elif l.level == "health_area":
                alias_aires[(normalize(l.zone_name), normalize(l.source_name))] = l.reference_name
    return {"zones": index_zones, "areas": index_aires, "area_names": noms_aires,
            "zone_alias": alias_zones, "area_alias": alias_aires}


def detect_levels(paths: pd.Series, weights, reference: dict, registry: ProvinceRegistry) -> tuple:
    """Rang de la province, de la zone et de l'aire dans les chemins « A / B / C ».

    Pour chaque rang, part des lignes dont le nom (code de province et type
    d'unité retirés) est une province, une zone ou une aire connue. Un rang
    est retenu pour le référentiel qui reconnaît la majorité de ses lignes.
    """
    parties = paths.str.split(HIERARCHY_SEPARATOR, regex=False)
    poids = np.asarray(weights, dtype=float)
    niveaux, detail = {}, []
    for k in range(int(parties.str.len().max())):
        noms = parties.str[k]
        present = noms.notna().to_numpy()
        total = poids[present].sum()
        if total <= 0:
            continue
        propres = [clean_unit_name(n) for n in noms[present]]
        p = poids[present]
        parts = {
            "province": float(p[[registry.match(n) is not None for n in propres]].sum() / total),
            "health_zone": float(p[[normalize(n) in reference["zones"] or normalize(n) in reference["zone_alias"]
                                    for n in propres]].sum() / total),
            "health_area": float(p[[normalize(n) in reference["area_names"] for n in propres]].sum() / total),
        }
        meilleur = max(parts, key=parts.get)
        if parts[meilleur] >= 0.5:
            niveaux.setdefault(meilleur, k)
        detail.append({"level": k + 1, "share_of_rows_recognised": {n: round(v, 4) for n, v in parts.items()},
                       "retained_as": meilleur if niveaux.get(meilleur) == k else None})
    return niveaux, detail


def locate_units(paths, levels: dict, reference: dict, registry: ProvinceRegistry) -> pd.DataFrame:
    """Province, zone et aire de santé de chaque chemin distinct, avec l'état du rattachement.

    Rien n'est rapproché par ressemblance : un nom est reconnu s'il est celui
    du référentiel (casse, accents et ponctuation ignorés) ou s'il figure dans
    la table des correspondances validées. Une unité non reconnue garde son
    nom d'origine et son état ; elle n'est jamais écartée.
    """
    lignes = []
    for chemin in paths:
        morceaux = [m.strip() for m in str(chemin).split(HIERARCHY_SEPARATOR)]

        def partie(niveau):
            k = levels.get(niveau)
            return clean_unit_name(morceaux[k]) if k is not None and k < len(morceaux) and morceaux[k] else None

        prov_src, zs_src, as_src = partie("province"), partie("health_zone"), partie("health_area")
        province = registry.match(prov_src) if prov_src else None
        d = {"path": chemin, "province_name": province.name if province is not None else prov_src,
             "zs_id": None, "zs_name": zs_src, "as_id": None, "as_name": as_src,
             "zone_status": ZONE_ABSENT, "area_status": AREA_NOT_APPLICABLE}
        if zs_src:
            cherche = reference["zone_alias"].get(normalize(zs_src), zs_src)
            candidats = reference["zones"].get(normalize(cherche), [])
            if province is not None and candidats:
                memes = [c for c in candidats if c["province_name"] == province.name]
                if not memes:
                    d["zone_status"] = ZONE_OTHER_PROVINCE
                    lignes.append(d)
                    continue
                candidats = memes
            if not candidats:
                d["zone_status"] = ZONE_UNKNOWN
            elif len(candidats) > 1:
                d["zone_status"] = ZONE_AMBIGUOUS
            else:
                z = candidats[0]
                d.update(zs_id=z["zs_id"], zs_name=z["zs_name"], province_name=z["province_name"])
                if not z["in_study_area"]:
                    d["zone_status"] = ZONE_OUTSIDE
                else:
                    d["zone_status"] = ZONE_MATCHED
                    if not as_src:
                        d["area_status"] = AREA_ABSENT
                    else:
                        cherchee = reference["area_alias"].get((normalize(z["zs_name"]), normalize(as_src)), as_src)
                        trouvees = reference["areas"].get((z["zs_id"], normalize(cherchee)), [])
                        k = levels.get("health_area")
                        if not trouvees and k + 1 < len(morceaux):
                            # quelques aires portent le séparateur dans leur nom (« Iamba / Makobola 2 »)
                            compose = clean_unit_name(morceaux[k] + HIERARCHY_SEPARATOR + morceaux[k + 1])
                            trouvees = reference["areas"].get((z["zs_id"], normalize(compose)), [])
                        if len(trouvees) == 1:
                            d.update(as_id=trouvees[0][0], as_name=trouvees[0][1], area_status=AREA_MATCHED)
                        elif len(trouvees) > 1:
                            d["area_status"] = AREA_AMBIGUOUS
                        elif normalize(cherchee) in reference["area_names"]:
                            d["area_status"] = AREA_OTHER_ZONE
                        else:
                            d["area_status"] = AREA_UNKNOWN
        lignes.append(d)
    return pd.DataFrame(lignes).set_index("path")


# --------------------------------------------------------------------------
# Agrégation
# --------------------------------------------------------------------------

def _sum_by(frame: pd.DataFrame, keys: list, columns: list) -> pd.DataFrame:
    """Somme des colonnes d'indicateurs par clé ; une clé manquante forme son propre groupe (rien n'est écarté)."""
    if frame.empty:
        return pd.DataFrame(columns=keys + columns)
    g = frame.groupby(keys, dropna=False, sort=False)[columns].sum().reset_index()
    g[columns] = g[columns].astype(int)
    return g.sort_values(keys, na_position="last").reset_index(drop=True)


def count_by(table: pd.DataFrame, keys: list, classes: list, case_classes: list) -> pd.DataFrame:
    """Nombre d'alertes par clé et par classe. Un zéro signifie « aucune alerte de cette classe enregistrée »."""
    indicateurs = pd.DataFrame({c: (table["classe"] == c).astype(int) for c in classes}, index=table.index)
    indicateurs.insert(0, "alerts", 1)
    indicateurs["cases"] = table["classe"].isin(case_classes).astype(int)
    return _sum_by(pd.concat([table[keys], indicateurs], axis=1), keys, ["alerts"] + classes + ["cases"])


def care_by(table: pd.DataFrame, keys: list, case_classes: list) -> pd.DataFrame:
    """Admissions et sorties par clé et par semaine de l'événement (semaine d'admission, semaine de sortie)."""
    colonnes = ["admissions", "admissions_cases", "discharges"]
    morceaux = []
    for evenement, colonne in (("admissions", "admission"), ("discharges", "sortie")):
        if colonne not in table.columns:
            continue
        lignes = table[table[colonne].notna()]
        m = pd.concat([lignes[keys], week_columns(lignes[colonne])], axis=1)
        for c in colonnes:
            m[c] = 0
        m[evenement] = 1
        if evenement == "admissions":
            m["admissions_cases"] = lignes["classe"].isin(case_classes).astype(int)
        morceaux.append(m)
    if not morceaux:
        return pd.DataFrame(columns=keys + WEEK_KEYS + colonnes)
    return _sum_by(pd.concat(morceaux, ignore_index=True), keys + WEEK_KEYS, colonnes)


def unmatched_table(units: pd.DataFrame, per_path: pd.DataFrame, reference: dict) -> pd.DataFrame:
    """Unités non reconnues, avec leur nombre d'alertes et le nom de référence le plus ressemblant (aide seulement)."""
    u = units.join(per_path, how="left").fillna({"alerts": 0, "cases": 0})
    noms_zones = {cle: v[0]["zs_name"] for cle, v in reference["zones"].items()}
    aires_par_zone = {}
    for (zs_id, cle), valeurs in reference["areas"].items():
        aires_par_zone.setdefault(zs_id, {})[cle] = valeurs[0][1]
    lignes = []
    z = u[~u["zone_status"].isin([ZONE_MATCHED, ZONE_OUTSIDE])]
    for (province, nom, etat), g in z.groupby(["province_name", "zs_name", "zone_status"], dropna=False):
        proche = difflib.get_close_matches(normalize(nom), list(noms_zones), n=1, cutoff=0.75) if isinstance(nom, str) else []
        lignes.append({"level": "health_zone", "province_name": province, "zone_name": nom, "source_name": nom,
                       "status": etat, "alerts": int(g["alerts"].sum()), "cases": int(g["cases"].sum()),
                       "closest_reference_name": noms_zones[proche[0]] if proche else None})
    a = u[(u["zone_status"] == ZONE_MATCHED) & u["area_status"].isin([AREA_UNKNOWN, AREA_OTHER_ZONE, AREA_AMBIGUOUS])]
    for (province, zs_id, zone, nom, etat), g in a.groupby(["province_name", "zs_id", "zs_name", "as_name", "area_status"], dropna=False):
        connues = aires_par_zone.get(zs_id, {})
        proche = difflib.get_close_matches(normalize(nom), list(connues), n=1, cutoff=0.75) if isinstance(nom, str) else []
        lignes.append({"level": "health_area", "province_name": province, "zone_name": zone, "source_name": nom,
                       "status": etat, "alerts": int(g["alerts"].sum()), "cases": int(g["cases"].sum()),
                       "closest_reference_name": connues[proche[0]] if proche else None})
    colonnes = ["level", "province_name", "zone_name", "source_name", "status", "alerts", "cases", "closest_reference_name"]
    return (pd.DataFrame(lignes, columns=colonnes).sort_values(["cases", "alerts"], ascending=False)
            .reset_index(drop=True))


# --------------------------------------------------------------------------
# Chaîne complète
# --------------------------------------------------------------------------

def load_reference_tables(settings: Settings, aliases_file: str | None) -> tuple:
    geo = settings.processed / "geographic"
    national = geo / "health_zones_national.csv"
    if not national.exists():
        raise AlertsImportError("health_zones_national.csv absent : lancer d'abord l'import géographique")
    zones = pd.read_csv(national, dtype=str)
    zones["in_study_area"] = zones["in_study_area"].str.lower().eq("true")
    if (geo / "health_areas.gpkg").exists():
        try:
            import pyogrio
            aires = pyogrio.read_dataframe(geo / "health_areas.gpkg", read_geometry=False)
        except ImportError:                       # sans pyogrio : la table d'attributs est lue directement (un GeoPackage est une base SQLite)
            from src.utils.gpkg_light import read_attributes
            aires = pd.DataFrame(read_attributes(geo / "health_areas.gpkg"))
    else:
        raise AlertsImportError("health_areas.gpkg absent : lancer d'abord l'import géographique")
    chemin_alias = settings.root / "config" / aliases_file if aliases_file else None
    alias = pd.read_csv(chemin_alias, dtype=str) if chemin_alias is not None and chemin_alias.exists() else None
    return zones, aires, alias


def run_alerts_import(settings: Settings, registry: ProvinceRegistry, config: dict,
                      zones: pd.DataFrame | None = None, areas: pd.DataFrame | None = None,
                      aliases: pd.DataFrame | None = None, log=None) -> dict:
    log = log or get_logger("emip.epidemiology")
    conf = config.get("alerts") or {}
    if zones is None or areas is None:
        zones, areas, aliases = load_reference_tables(settings, config.get("unit_aliases_file"))
    fichier = find_latest(settings.raw / "epidemiological", conf.get("file_pattern", "*.csv"))
    log.info(f"Fichier : {fichier.name}")
    tableaux, lecture = read_tables(fichier)
    brut = next(iter(tableaux.values()))
    doubles = brut.astype("string").duplicated()
    brut = brut[~doubles.to_numpy()]

    # ---- colonnes : on ne garde que celles de la configuration
    colonnes = resolve_columns(brut.columns, conf.get("columns") or {})
    base_date = conf.get("date_basis", "report_date")
    for role in ("organisation_unit", "classification", base_date):
        if colonnes.get(role) is None:
            raise AlertsImportError(f"colonne « {role} » introuvable ({(conf.get('columns') or {}).get(role)!r})")
    n_colonnes = int(brut.shape[1])
    identifiants = clean_values(brut[colonnes["alert_id"]]) if colonnes.get("alert_id") else None
    repetes = identifiants.notna() & identifiants.duplicated(keep="first") if identifiants is not None else None
    donnees = brut[[c for c in dict.fromkeys(colonnes.values()) if c is not None and c != colonnes.get("alert_id")]]
    del brut, tableaux

    regles = conf.get("classification_labels") or {}
    cas = list(conf.get("case_classes") or [])
    inconnues = [c for c in cas if c not in regles]
    if inconnues or not cas:
        raise AlertsImportError(f"case_classes doit citer des classes de classification_labels (reçu : {cas})")
    ordre = ("confirme", "probable", "suspect", "non_cas")
    classes = ([c for c in ordre if c in regles] + [c for c in regles if c not in ordre]
               + [CLASS_OTHER, CLASS_NONE])
    classe, libelles = classify(donnees[colonnes["classification"]], regles)
    dates, lecture_dates = parse_dates(donnees[colonnes[base_date]])

    # ---- rattachement des unités
    reference = build_reference(zones, areas, aliases)
    chemins_bruts = clean_values(donnees[colonnes["organisation_unit"]]).astype(object)
    chemins_bruts = chemins_bruts.where(chemins_bruts.notna(), "")
    distincts = chemins_bruts.value_counts()
    niveaux, detail_niveaux = detect_levels(pd.Series(distincts.index.astype(str)), distincts.to_numpy(), reference, registry)
    if "health_zone" not in niveaux:
        raise AlertsImportError("zone de santé introuvable dans la colonne des unités : "
                                + json.dumps(detail_niveaux, ensure_ascii=False))
    unites = locate_units(distincts.index, niveaux, reference, registry)

    table = unites.loc[chemins_bruts.to_numpy()].reset_index(drop=True)
    table["classe"] = classe.to_numpy()
    table = pd.concat([table, week_columns(dates).reset_index(drop=True)], axis=1)
    for role, nom in (("admission_date", "admission"), ("discharge_date", "sortie")):
        if colonnes.get(role):
            table[nom] = parse_dates(donnees[colonnes[role]])[0].to_numpy()

    # ---- agrégats
    communs = {"value_nature": OBSERVED, "source_file": fichier.name}
    par_aire = count_by(table, AREA_KEYS + WEEK_KEYS, classes, cas).assign(**communs)
    par_zone = count_by(table, ZONE_KEYS + WEEK_KEYS, classes, cas).assign(**communs)
    soins = care_by(table, ZONE_KEYS, cas).assign(**communs)
    par_chemin = pd.DataFrame({"path": chemins_bruts.to_numpy(), "cas": classe.isin(cas).to_numpy()}).groupby("path").agg(
        alerts=("cas", "size"), cases=("cas", "sum"))
    non_reconnues = unmatched_table(unites, par_chemin, reference)

    sortie = settings.processed / "epidemiology"
    sortie.mkdir(parents=True, exist_ok=True)
    for nom, t in (("cases_by_area_week", par_aire), ("cases_by_zone_week", par_zone),
                   ("care_by_zone_week", soins), ("unmatched_units", non_reconnues)):
        t.to_csv(sortie / f"{nom}.csv", index=False, encoding="utf-8")

    # ---- rapport
    est_cas = table["classe"].isin(cas)

    def comptes(serie):
        return {str(k): int(v) for k, v in serie.value_counts(dropna=False).items()}

    par_province = count_by(table[table["zone_status"] == ZONE_MATCHED], ["province_name"], classes, cas)
    rapport = {
        "generated_at": now_iso(),
        "file": {"name": fichier.name, "sha256": sha256_file(fichier), "reading": lecture,
                 "date_in_name": str(date_in_name(fichier.name) or "")},
        "rows": {"read": int(len(doubles)), "exact_duplicates_removed": int(doubles.sum()), "kept": int(len(table)),
                 "repeated_alert_ids": None if repetes is None else int(repetes.sum()),
                 "repeated_alert_ids_among_cases": None if repetes is None else int((repetes.to_numpy() & est_cas.to_numpy()).sum())},
        "privacy": {"columns_in_file": n_colonnes, "columns_used": {r: c for r, c in colonnes.items() if c is not None},
                    "rule": "aucune ligne individuelle écrite ; les sorties ne contiennent que des comptes"},
        "definitions": {"case_classes": cas, "date_basis": base_date, "date_reading": lecture_dates,
                        "location_basis": conf.get("location_basis", "organisation_unit"), "week": "ISO, lundi à dimanche",
                        "case_level": conf.get("case_level"), "care_level": conf.get("care_level")},
        "classification": {"labels": {str(k): v for k, v in libelles.items()},
                           "rows_by_label": comptes(clean_values(donnees[colonnes["classification"]])),
                           "rows_by_class": comptes(table["classe"])},
        "dates": {"missing_or_unreadable": int(dates.isna().sum()),
                  "min": None if dates.notna().sum() == 0 else str(dates.min().date()),
                  "max": None if dates.notna().sum() == 0 else str(dates.max().date()),
                  "after_file_date": (int((dates.dt.normalize() > pd.Timestamp(date_in_name(fichier.name))).sum())
                                      if date_in_name(fichier.name) else None)},
        "organisation_units": {"distinct_paths": int(len(distincts)),
                               "levels": {k: v + 1 for k, v in niveaux.items()}, "detection": detail_niveaux},
        "location": {
            "alerts_by_zone_status": comptes(table["zone_status"]),
            "alerts_by_area_status": comptes(table["area_status"]),
            "cases_by_zone_status": comptes(table.loc[est_cas, "zone_status"]),
            "cases_by_area_status": comptes(table.loc[est_cas, "area_status"]),
            "unmatched_units": int(len(non_reconnues)),
        },
        "totals": {"alerts": int(len(table)), "cases": int(est_cas.sum()),
                   "by_province": {str(l.province_name): {c: int(getattr(l, c)) for c in ["alerts"] + classes + ["cases"]}
                                   for l in par_province.itertuples()},
                   "areas_with_cases": int(par_aire.loc[(par_aire["cases"] > 0) & par_aire["as_id"].notna(), "as_id"].nunique()),
                   "zones_with_cases": int(par_zone.loc[(par_zone["cases"] > 0) & par_zone["zs_id"].notna(), "zs_id"].nunique())},
        "care": {"admission_column": colonnes.get("admission_date"), "discharge_column": colonnes.get("discharge_date"),
                 "admissions": int(soins["admissions"].sum()), "admissions_cases": int(soins["admissions_cases"].sum()),
                 "discharges": int(soins["discharges"].sum()),
                 "zones_with_admissions": int(soins.loc[(soins["admissions"] > 0) & soins["zs_id"].notna(), "zs_id"].nunique())},
        "checks": {"alerts_conserved_by_area": bool(int(par_aire["alerts"].sum()) == len(table)),
                   "alerts_conserved_by_zone": bool(int(par_zone["alerts"].sum()) == len(table)),
                   "cases_conserved": bool(int(par_aire["cases"].sum()) == int(est_cas.sum()) == int(par_zone["cases"].sum()))},
        "outputs": {"cases_by_area_week.csv": int(len(par_aire)), "cases_by_zone_week.csv": int(len(par_zone)),
                    "care_by_zone_week.csv": int(len(soins)), "unmatched_units.csv": int(len(non_reconnues))},
        "limits": [
            "Le lieu est celui de la notification (unité DHIS2 de l'alerte), pas celui de la résidence.",
            "La semaine est celle de la date de rapportage, pas celle du début des symptômes.",
            "Une aire ou une semaine absente du tableau n'a aucune alerte enregistrée ; cela ne dit rien de la complétude de la notification.",
            "Un même numéro d'alerte peut figurer sur plusieurs lignes : ces lignes sont comptées, leur nombre est dans « rows ».",
        ],
    }
    (sortie / "epidemiology_report.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return rapport


def print_summary(rapport: dict, log) -> None:
    r, d, loc, t, s = rapport["rows"], rapport["definitions"], rapport["location"], rapport["totals"], rapport["care"]
    log.info(f"Lignes : {r['read']} lues, {r['exact_duplicates_removed']} doubles exacts retirés, {r['kept']} gardées ; "
             f"numéros d'alerte répétés : {r['repeated_alert_ids']} (dont cas : {r['repeated_alert_ids_among_cases']})")
    log.info(f"Colonnes : {len(rapport['privacy']['columns_used'])} utilisées sur {rapport['privacy']['columns_in_file']}")
    log.info(f"Classification, libellé -> classe : {rapport['classification']['labels']}")
    log.info(f"Alertes par classe : {rapport['classification']['rows_by_class']}")
    log.info(f"Cas = {d['case_classes']} ; date = {d['date_basis']} (lecture {d['date_reading']}), "
             f"du {rapport['dates']['min']} au {rapport['dates']['max']}, {rapport['dates']['missing_or_unreadable']} sans date")
    log.info(f"Unités : {rapport['organisation_units']['distinct_paths']} chemins ; rangs retenus {rapport['organisation_units']['levels']}")
    for n in rapport["organisation_units"]["detection"]:
        log.info(f"   rang {n['level']} : {n['share_of_rows_recognised']} -> {n['retained_as']}")
    log.info(f"Zones, alertes : {loc['alerts_by_zone_status']} ; cas : {loc['cases_by_zone_status']}")
    log.info(f"Aires, alertes : {loc['alerts_by_area_status']} ; cas : {loc['cases_by_area_status']}")
    log.info(f"Total : {t['alerts']} alertes, {t['cases']} cas, dans {t['areas_with_cases']} aires et {t['zones_with_cases']} zones rattachées")
    for province, c in t["by_province"].items():
        log.info(f"   {province:<12} alertes {c['alerts']:>7} | confirmés {c.get('confirme', 0):>5} | "
                 f"probables {c.get('probable', 0):>5} | suspects {c.get('suspect', 0):>6} | cas {c['cases']:>5}")
    log.info(f"Prise en charge : {s['admissions']} admissions (dont cas : {s['admissions_cases']}), "
             f"{s['discharges']} sorties, {s['zones_with_admissions']} zones")
    log.info(f"Contrôles : {rapport['checks']} ; unités non reconnues : {loc['unmatched_units']} (unmatched_units.csv)")


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : import et agrégation des alertes MVE").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.epidemiology", settings.logs, prefix="alerts_import")
    try:
        rapport = run_alerts_import(settings, load_provinces(), load_yaml("epidemiology.yaml"), log=log)
    except AlertsImportError as e:
        log.error(f"Import impossible : {e}")
        return 1
    print_summary(rapport, log)
    log.info(f"Rapport : {settings.processed / 'epidemiology' / 'epidemiology_report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
