"""Mobilité observée : matrices Flowminder mises au format origine-destination.

Chaque matrice carrée déposée dans data/raw/mobility est lue telle quelle, ses zones sont rattachées
au référentiel national des zones de santé, puis ses cellules deviennent des lignes
« zone de départ, zone d'arrivée, flux ». Rien n'est estimé ici :

- une valeur publiée est « observee » ;
- une cellule vide est « non_publie » (valeur sous le seuil de publication) : jamais remplacée par zéro ;
- un zéro vaut « nul » dans un fichier qui distingue les cellules vides, « non_publie_ou_nul » sinon ;
- une zone du périmètre absente du fichier est listée comme manquante.

Le sens de lecture (ligne = départ ou arrivée) vient de config/mobility.yaml. Le module compare les fichiers
entre eux pour dire si cette lecture est confirmée, contredite ou invérifiable avec les fichiers reçus.

Utilisation, depuis la racine du projet :  python -m src.mobility.observed_flows
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from src.ingestion.user_data_inventory import export_name_info
from src.utils.config import ProvinceRegistry, Settings, load_provinces, load_settings, load_yaml
from src.utils.logging import get_logger
from src.utils.metadata import now_iso
from src.utils.text import normalize

ROW_ORIGIN, ROW_DESTINATION = "row_origin", "row_destination"
OBSERVED, UNPUBLISHED, ZERO, ZERO_OR_UNPUBLISHED = "observee", "non_publie", "nul", "non_publie_ou_nul"
MATCHED, AMBIGUOUS, UNKNOWN = "rattachee", "ambigue", "inconnue"
IDENTICAL_SHARE = 0.99      # part de cellules identiques à partir de laquelle deux fichiers sont dits « du même mois »


class ObservedFlowsError(RuntimeError):
    """Import impossible (référentiel absent, aucun fichier lisible)."""


def read_matrix(path: Path) -> pd.DataFrame:
    """Matrice carrée indexée par zone, colonnes dans l'ordre des lignes ; ValueError si le fichier n'en est pas une."""
    m = pd.read_csv(path)
    if m.shape[1] < 3:
        raise ValueError("moins de trois colonnes : ce n'est pas une matrice")
    m = m.set_index(m.columns[0])
    m.index = m.index.astype(str).str.strip()
    m.columns = [str(c).strip() for c in m.columns]
    if m.index.has_duplicates or len(set(m.columns)) != len(m.columns):
        raise ValueError("libellés de zone en double")
    if set(m.index) != set(m.columns):
        raise ValueError("les libellés des lignes et des colonnes diffèrent : la matrice n'est pas carrée")
    return m.loc[:, list(m.index)].apply(pd.to_numeric, errors="coerce")


def match_labels(labels, national: pd.DataFrame) -> pd.DataFrame:
    """Rattache chaque libellé (« Nom » ou « Nom (Province) ») au référentiel national ; aucun rapprochement approximatif."""
    index = {}
    for ligne in national.itertuples(index=False):
        index.setdefault(normalize(ligne.zs_name), []).append(ligne)
    lignes = []
    for libelle in labels:
        base, _, reste = str(libelle).partition(" (")
        candidats = index.get(normalize(base), [])
        if reste:
            candidats = [c for c in candidats if normalize(c.province_name) == normalize(reste.rstrip(")"))]
        if len(candidats) == 1:
            c = candidats[0]
            lignes.append((libelle, c.zs_id, c.zs_name, c.province_name, MATCHED))
        else:
            lignes.append((libelle, None, None, None, AMBIGUOUS if candidats else UNKNOWN))
    return pd.DataFrame(lignes, columns=["label", "zs_id", "zs_name", "province_name", "match_status"])


def cell_natures(a: np.ndarray) -> np.ndarray:
    """Nature de chaque cellule ; le zéro n'est sûr que si le fichier distingue les cellules vides."""
    vide = np.isnan(a)
    nature = np.where(a > 0, OBSERVED, ZERO if vide.any() else ZERO_OR_UNPUBLISHED).astype(object)
    nature[vide] = UNPUBLISHED
    return nature


def to_flows(m: pd.DataFrame, orientation: str, zones: pd.DataFrame, dans_perimetre: np.ndarray) -> pd.DataFrame:
    """Lignes départ-arrivée : toutes les paires entre zones du périmètre, et les flux publiés vers ou depuis l'extérieur."""
    a = m.to_numpy(dtype=float)
    nature = cell_natures(a)
    hors_diagonale = ~np.eye(len(a), dtype=bool)
    dedans = dans_perimetre[:, None] & dans_perimetre[None, :]
    touche = dans_perimetre[:, None] | dans_perimetre[None, :]
    ligne, colonne = np.nonzero(hors_diagonale & (dedans | (touche & (a > 0))))
    depart, arrivee = (ligne, colonne) if orientation == ROW_ORIGIN else (colonne, ligne)
    z = zones.reset_index(drop=True)
    table = {}
    for prefixe, position in (("origin", depart), ("destination", arrivee)):
        for champ in ("label", "zs_id", "zs_name", "province_name"):
            table[f"{prefixe}_{champ}"] = z[champ].to_numpy()[position]
        table[f"{prefixe}_in_study_area"] = dans_perimetre[position]
    table["flow"] = np.where(a[ligne, colonne] > 0, a[ligne, colonne], np.nan)      # seule une valeur publiée est écrite
    table["value_nature"] = nature[ligne, colonne]
    return pd.DataFrame(table)


def zone_totals(m: pd.DataFrame, orientation: str, zones: pd.DataFrame, dans_perimetre: np.ndarray) -> pd.DataFrame:
    """Départs et arrivées publiés de chaque zone du périmètre. Ce sont des minimums dès qu'une cellule n'est pas publiée."""
    a = m.to_numpy(dtype=float).copy()
    np.fill_diagonal(a, 0.0)
    distingue = bool(np.isnan(a).any())
    publie = np.where(a > 0, a, 0.0)

    def marge(axe):
        sans_valeur = np.isnan(a).sum(axis=axe).astype(float) if distingue else np.full(len(a), np.nan)
        return publie.sum(axis=axe), (a > 0).sum(axis=axe), sans_valeur

    en_ligne, en_colonne = marge(1), marge(0)
    departs, arrivees = (en_ligne, en_colonne) if orientation == ROW_ORIGIN else (en_colonne, en_ligne)
    t = zones.reset_index(drop=True)[["zs_id", "zs_name", "province_name"]].copy()
    t["outflow_published"], t["outflow_links"], t["outflow_unpublished_cells"] = departs
    t["inflow_published"], t["inflow_links"], t["inflow_unpublished_cells"] = arrivees
    t["net_published"] = t["inflow_published"] - t["outflow_published"]
    return t[dans_perimetre].reset_index(drop=True)


def _od(m: pd.DataFrame, orientation: str, communs: list) -> np.ndarray:
    a = m.loc[communs, communs].to_numpy(dtype=float)
    return a if orientation == ROW_ORIGIN else a.T


def compare_files(m1: pd.DataFrame, o1: str, m2: pd.DataFrame, o2: str) -> dict:
    """Deux fichiers lus dans le sens déclaré, puis l'un des deux retourné : lequel des deux arrangements concorde ?"""
    communs = [z for z in m1.index if z in m2.index]
    a, b = _od(m1, o1, communs), _od(m2, o2, communs)
    hors = ~np.eye(len(communs), dtype=bool)

    def accord(x, y):
        deux = hors & (x > 0) & (y > 0)
        n = int(deux.sum())
        if n == 0:
            return {"pairs_published_in_both": 0, "identical": 0, "identical_share": None, "median_relative_gap": None}
        return {"pairs_published_in_both": n, "identical": int((x[deux] == y[deux]).sum()), "identical_share": round(float((x[deux] == y[deux]).mean()), 4),
                "median_relative_gap": round(float(np.median(np.abs(x[deux] - y[deux]) / y[deux])), 4)}

    declare, retourne = accord(a, b), accord(a, b.T)
    quatre = np.triu(hors & (a > 0) & (a.T > 0) & (b > 0) & (b.T > 0), 1)
    i, j = np.nonzero(quatre)
    da, db = np.sign(a[i, j] - a[j, i]), np.sign(b[i, j] - b[j, i])
    part_d, part_r = declare["identical_share"] or 0.0, retourne["identical_share"] or 0.0
    if part_d >= IDENTICAL_SHARE > part_r:
        verdict = "confirmee"
    elif part_r >= IDENTICAL_SHARE > part_d:
        verdict = "contredite"
    else:
        verdict = "non_verifiable"
    return {"common_zones": len(communs), "declared_reading": declare, "reversed_reading": retourne,
            "asymmetric_pairs": {"compared": int(len(i)), "same_direction": int((da == db).sum() - ((da == 0) & (db == 0)).sum()), "opposite_direction": int((da == -db).sum() - ((da == 0) & (db == 0)).sum())},
            "verdict": verdict}


def run(settings: Settings, registry: ProvinceRegistry, config: dict, log=None) -> dict:
    cfg = config.get("observed_flows") or {}
    sens_declares = cfg.get("orientation") or {}
    seuil = cfg.get("redaction_threshold")
    reference_national = settings.processed / "geographic" / "health_zones_national.csv"
    if not reference_national.exists():
        raise ObservedFlowsError("health_zones_national.csv absent : lancer d'abord python -m src.ingestion.geographic_import")
    national = pd.read_csv(reference_national, dtype=str)
    actives = {p.name for p in registry.active}
    perimetre = national[national["province_name"].isin(actives)]
    dossier = settings.raw / "mobility"
    fichiers = sorted(dossier.glob("*.csv")) if dossier.exists() else []
    if not fichiers:
        raise ObservedFlowsError(f"aucune matrice dans {dossier}")

    lus, rapports, flux, totaux = {}, {}, [], []
    for f in fichiers:
        annonce = export_name_info(f.name)
        r = {"declared_direction": annonce["declared_direction"], "period": annonce["declared_period"]}
        rapports[f.name] = r
        try:
            m = read_matrix(f)
        except (ValueError, OSError) as e:
            r.update(status="illisible", reason=str(e))
            continue
        orientation = sens_declares.get(annonce["declared_direction"] or "")
        zones = match_labels(m.index, national)
        dans = (zones["match_status"].eq(MATCHED) & zones["province_name"].isin(actives)).to_numpy()
        a = m.to_numpy(dtype=float)
        hors = ~np.eye(len(a), dtype=bool)
        presentes = set(zones.loc[dans, "zs_id"])
        r.update(status="lu", zones=int(len(m)), zones_matched=int(zones["match_status"].eq(MATCHED).sum()),
                 labels_not_matched=zones.loc[~zones["match_status"].eq(MATCHED), ["label", "match_status"]].to_dict("records"),
                 study_zones_present=int(dans.sum()),
                 study_zones_missing=perimetre.loc[~perimetre["zs_id"].isin(presentes), ["zs_name", "province_name"]].sort_values(["province_name", "zs_name"]).to_dict("records"),
                 cells={"published": int((hors & (a > 0)).sum()), "empty": int((hors & np.isnan(a)).sum()), "zero": int((hors & (a == 0)).sum()),
                        "below_threshold": int((hors & (a > 0) & (a < seuil)).sum()) if seuil else None},
                 published_total=float(np.nansum(np.where(hors & (a > 0), a, 0.0))), distinguishes_empty_cells=bool(np.isnan(a).any()),
                 orientation=orientation, orientation_status=sens_declares.get("status") if orientation else None)
        if orientation not in (ROW_ORIGIN, ROW_DESTINATION):
            r["reason"] = "sens de lecture non déclaré pour ce fichier : aucune ligne départ-arrivée n'est écrite"
            continue
        lus[f.name] = (m, orientation)
        entete = {"source_file": f.name, "period": annonce["declared_period"]}
        flux.append(to_flows(m, orientation, zones, dans).assign(**entete, orientation=orientation))
        totaux.append(zone_totals(m, orientation, zones, dans).assign(**entete))
        r["flows_between_study_zones"] = int((flux[-1]["origin_in_study_area"] & flux[-1]["destination_in_study_area"]).sum())
    if not lus:
        raise ObservedFlowsError("aucune matrice lisible avec un sens de lecture déclaré (config/mobility.yaml)")

    noms = list(lus)
    comparaisons = [{"files": [x, y], **compare_files(*lus[x], *lus[y])} for i, x in enumerate(noms) for y in noms[i + 1:]]
    verdicts = {c["verdict"] for c in comparaisons}
    statut = "contredite" if "contredite" in verdicts else ("confirmee" if "confirmee" in verdicts else sens_declares.get("status") or "declaree")
    motif = (cfg.get("reference") or {}).get("file_contains")
    reference = next((n for n in noms if motif and str(motif).lower() in n.lower()), None)
    for nom in noms:
        rapports[nom]["orientation_status"] = statut
        rapports[nom]["reference"] = nom == reference

    sortie = settings.processed / "mobility"
    sortie.mkdir(parents=True, exist_ok=True)
    ordre = ["source_file", "period", "orientation"]
    table = pd.concat(flux, ignore_index=True)
    table["orientation_status"] = statut
    table[ordre + [c for c in table.columns if c not in ordre]].to_csv(sortie / "observed_flows.csv", index=False)
    marges = pd.concat(totaux, ignore_index=True)
    marges[["source_file", "period"] + [c for c in marges.columns if c not in ("source_file", "period")]].to_csv(sortie / "observed_zone_totals.csv", index=False)
    rapport = {
        "generated_at": now_iso(), "provider": cfg.get("provider"), "measure": cfg.get("measure"), "use": cfg.get("use"), "redaction_threshold": seuil,
        "orientation": {"declared": {k: v for k, v in sens_declares.items() if k != "status"}, "status": statut, "comparisons": comparaisons},
        "reference": {"file": reference, "period_label": (cfg.get("reference") or {}).get("period_label")},
        "study_zones": int(len(perimetre)), "files": rapports,
        "outputs": {"observed_flows.csv": int(len(table)), "observed_zone_totals.csv": int(len(marges))},
        "notes": ["Les totaux par zone additionnent les valeurs publiées : ce sont des minimums dès qu'une cellule n'est pas publiée.",
                  "Une cellule vide n'est jamais remplacée par zéro ; un zéro d'un fichier sans cellule vide peut cacher une valeur non publiée."],
    }
    (sortie / "observed_flows_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    if log:
        for nom, r in rapports.items():
            if r.get("status") != "lu":
                log.warning(f"{nom} : {r.get('status')} ({r.get('reason')})")
                continue
            log.info(f"{nom} : {r['zones']} zones, {r['study_zones_present']} du périmètre sur {len(perimetre)}, {r['cells']['published']} flux publiés, "
                     f"{r['cells']['empty']} cellules vides ; sens {r['orientation'] or 'non déclaré'}" + (" ; matrice de référence" if r.get("reference") else ""))
        for c in comparaisons:
            d, t = c["declared_reading"], c["reversed_reading"]
            log.info(f"Comparaison {c['files'][0]} / {c['files'][1]} : cellules identiques {d['identical']} sur {d['pairs_published_in_both']} dans le sens déclaré, "
                     f"{t['identical']} sur {t['pairs_published_in_both']} en retournant l'un des deux -> sens {c['verdict']}")
        log.info(f"Sens de lecture : {statut}. Sorties dans {sortie}")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : mobilité observée (matrices Flowminder)").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.mobility", settings.logs, prefix="observed_flows")
    try:
        run(settings, load_provinces(), load_yaml("mobility.yaml"), log=log)
    except ObservedFlowsError as e:
        log.error(f"Import impossible : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
