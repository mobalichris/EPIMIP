"""Contrôle avant publication : aucune valeur identifiante des listes nominatives dans les données de la page.

    python scripts/controle_confidentialite.py

Lit sur place, sans rien copier ni modifier : les listes linéaires (data/**/LINELIST_*.csv) et la liste des alertes aux
points (data/**/*ALERTE*.xlsx). Relève, dans les colonnes dont l'en-tête l'annonce, les noms de personnes, les téléphones
et les numéros d'identification, puis les cherche dans les textes de app/data/ (emip_data.js, reseau/, od/).

N'affiche que des comptes : jamais une valeur. Code de retour 1 si une valeur est retrouvée.

Coïncidences : dans les listes, la colonne du nom contient parfois un nom de lieu ou une mention (« non précisé »), et
certaines personnes portent le nom d'un village. Une valeur retrouvée dans la page n'est donc pas comptée quand elle se lit
mot pour mot dans un nom de lieu ou de point connu (aires, zones, villages, registre des points : fichiers de
data/processed/) ou dans un libellé écrit par le projet (config/, src/, app/emip.js) : la page l'affiche à bon droit.
Leur nombre est donné à part. Limite : les adresses ne sont pas cherchées (elles sont faites de noms de lieux).
"""
from __future__ import annotations

import csv
import json
import re
import sys
import unicodedata
from pathlib import Path

NOM = re.compile(r"(?i)\bnoms?\b|post[ -]?nom|pr[ée]nom")
PAS_UNE_PERSONNE = re.compile(r"(?i)laborat|[ée]quipe|investigat|structure|\bzone|\baire|province|village|\bpoint|\bpo[ce]\b|\bsite\b|fosa|formation|h[ôo]pital|centre|unit")
TELEPHONE = re.compile(r"(?i)t[ée]l[ée]phone|\bt[ée]l\b|phone|mobile")
IDENTIFIANT = re.compile(r"(?i)identification|identifiant|\bepid\b")
# Noms de lieux et de points connus : (fichier de data/processed/, colonnes). Aucun ne vient d'une colonne nominative.
REFERENCES = (
    ("population/population_areas.csv", ("as_name", "zs_name", "province_name")),
    ("population/population_villages.csv", ("village_name",)),
    ("geographic/health_zones_national.csv", ("zs_name", "province_name")),
    ("surveillance/control_points_registry.csv", ("name", "as_label", "zs_label", "zs_name", "partner")),
    ("surveillance/screening_by_point_week.csv", ("point_label", "zs_label")),
    ("surveillance/poe_alerts_by_point_week.csv", ("point_label", "zs_label")),
)
LIBELLES = ("config/*.yaml", "config/*.csv", "src/**/*.py", "app/emip.js")       # libellés écrits par le projet
LITTERAL = re.compile(r'"((?:[^"\\]|\\.)*)"')
DATE = re.compile(r"\d{4}-\d{2}-\d{2}([ T].*)?|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}")      # une date saisie dans une colonne d'identifiant n'identifie personne
SEPARATEURS = re.compile(r"[\s,;:()\[\]{}'\"|/]+")


def norme(texte) -> str:
    """Minuscules, sans accents, mots séparés par une espace."""
    sans = "".join(c for c in unicodedata.normalize("NFKD", str(texte)) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", sans.lower()).strip()


def role(entete) -> str | None:
    entete = str(entete)
    if TELEPHONE.search(entete):
        return "telephones"
    if IDENTIFIANT.search(entete):
        return "identifiants"
    if NOM.search(entete) and not PAS_UNE_PERSONNE.search(entete):
        return "noms"
    return None


def retenir(valeurs: dict, quoi: str, serie) -> None:
    for brut in serie.dropna().astype(str):
        if quoi == "noms":
            v = norme(brut)
            if len(v.replace(" ", "")) >= 9 and " " in v:               # au moins deux mots : un prénom seul se confond avec trop de lieux
                valeurs[quoi].add(v)
        elif quoi == "telephones":
            chiffres = re.sub(r"\D", "", brut)
            if 9 <= len(chiffres) <= 13:
                valeurs[quoi].add(chiffres[-9:])
        else:
            v = brut.strip().upper()
            if len(v) >= 6 and any(c.isdigit() for c in v) and not DATE.fullmatch(v):
                valeurs[quoi].add(v)


def lire_sources(racine: Path) -> tuple[dict, list[str]]:
    """Valeurs identifiantes des listes nominatives (en mémoire seulement) et noms des fichiers lus."""
    import pandas as pd

    valeurs = {"noms": set(), "telephones": set(), "identifiants": set()}
    lus = []
    donnees = Path(racine) / "data"
    for fichier in sorted(donnees.rglob("LINELIST_*.csv")):
        colonnes = {c: role(c) for c in pd.read_csv(fichier, nrows=0).columns}
        utiles = [c for c, r in colonnes.items() if r]
        if utiles:
            table = pd.read_csv(fichier, usecols=utiles, dtype=str)
            for c in utiles:
                retenir(valeurs, colonnes[c], table[c])
        lus.append(fichier.name)
    for fichier in sorted(donnees.rglob("*ALERTE*.xlsx")):
        if fichier.name.startswith("~$"):
            continue
        for feuille in pd.read_excel(fichier, sheet_name=None, header=None, dtype=str).values():
            for rang in range(min(15, len(feuille))):                   # la ligne d'en-têtes n'est pas toujours la première
                roles = {c: role(v) for c, v in feuille.iloc[rang].items() if isinstance(v, str)}
                if "noms" in roles.values():
                    for c, r in roles.items():
                        if r:
                            retenir(valeurs, r, feuille[c].iloc[rang + 1:])
                    break
        lus.append(fichier.name)
    return valeurs, lus


def lire_page(dossier: Path) -> dict:
    """Ce que la page contient de texte : suites de mots, mots isolés, suites de chiffres."""
    litteraux: set[str] = set()
    fichiers = sorted(Path(dossier).rglob("*.js"))
    for fichier in fichiers:
        for brut in LITTERAL.findall(fichier.read_text(encoding="utf-8", errors="replace")):
            if len(brut) >= 6:
                try:
                    litteraux.add(json.loads('"' + brut + '"'))
                except ValueError:
                    litteraux.add(brut)
    normes = {norme(t) for t in litteraux}
    return {
        "fichiers": len(fichiers),
        "texte": " " + " | ".join(sorted(normes)) + " ",
        "mots": {m for t in normes for m in t.split()},
        "jetons": {j.upper() for t in litteraux for j in SEPARATEURS.split(t) if j},
        "chiffres": {s[-9:] for t in litteraux for s in re.findall(r"\d{9,}", re.sub(r"[ .\-]", "", t))},
    }


def lire_references(racine: Path) -> str:
    """Texte des noms de lieux et de points connus et des libellés du projet (mots séparés par une espace)."""
    morceaux: set[str] = set()
    for fichier, colonnes in REFERENCES:
        chemin = Path(racine) / "data" / "processed" / fichier
        if not chemin.is_file():
            continue
        with open(chemin, encoding="utf-8", newline="") as flux:
            for ligne in csv.DictReader(flux):
                morceaux.update(ligne[c] for c in colonnes if ligne.get(c))
    for motif in LIBELLES:
        for chemin in sorted(Path(racine).glob(motif)):
            morceaux.add(chemin.read_text(encoding="utf-8", errors="replace"))
    return " " + " | ".join(norme(m) for m in morceaux) + " "


def verifier(racine) -> dict:
    """Compte des valeurs identifiantes relevées et de celles retrouvées dans app/data. Aucune valeur n'est rendue."""
    racine = Path(racine)
    bilan = {"fait": False, "raison": "", "sources": [], "releves": {}, "retrouves": {}, "coincidences": 0, "fichiers_page": 0}
    try:
        valeurs, lus = lire_sources(racine)
    except ImportError as erreur:
        bilan["raison"] = f"bibliothèque absente ({erreur.name}) : lancer la commande avec le Python du projet"
        return bilan
    if not lus:
        bilan["raison"] = "aucune liste nominative trouvée dans data/"
        return bilan
    page = lire_page(racine / "app" / "data")
    noms = [n for n in valeurs["noms"] if all(m in page["mots"] for m in n.split()) and f" {n} " in page["texte"]]
    if noms:                                                              # nom de lieu, de point ou libellé connu : coïncidence, non comptée
        connus = lire_references(racine)
        bilan["coincidences"] = sum(1 for n in noms if f" {n} " in connus)
        noms = [n for n in noms if f" {n} " not in connus]
    bilan.update({
        "fait": True, "sources": lus, "fichiers_page": page["fichiers"],
        "releves": {k: len(v) for k, v in valeurs.items()},
        "retrouves": {"noms": len(noms), "telephones": len(valeurs["telephones"] & page["chiffres"]),
                      "identifiants": len(valeurs["identifiants"] & page["jetons"])},
    })
    return bilan


def phrase(bilan: dict) -> str:
    if not bilan["fait"]:
        return "Contrôle des noms, téléphones et identifiants : NON FAIT (" + bilan["raison"] + ")."
    r, t = bilan["releves"], bilan["retrouves"]
    releve = f"{r['noms']} noms, {r['telephones']} téléphones et {r['identifiants']} identifiants relevés dans {', '.join(bilan['sources'])}"
    if bilan["coincidences"]:
        releve += f" ; {bilan['coincidences']} valeur(s) de la colonne du nom sont en fait un nom de lieu, de point ou un libellé connus, non comptées"
    if any(t.values()):
        return (f"Contrôle des listes nominatives : {releve} ; RETROUVÉS dans les données de la page : {t['noms']} nom(s), "
                f"{t['telephones']} téléphone(s), {t['identifiants']} identifiant(s). À examiner avant tout envoi.")
    return f"Contrôle des listes nominatives : {releve} ; aucun dans les {bilan['fichiers_page']} fichiers de données de la page."


def main() -> int:
    bilan = verifier(Path(__file__).resolve().parents[1])
    print(phrase(bilan))
    return 1 if not bilan["fait"] or any(bilan["retrouves"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
