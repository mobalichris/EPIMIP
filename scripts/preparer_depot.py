"""Prépare la version du projet destinée au dépôt GitHub : le code, sans aucune donnée.

    python scripts/preparer_depot.py                  # écrit le dossier « EPIMIP », à côté du dossier du projet
    python scripts/preparer_depot.py --sortie CHEMIN  # autre dossier (par exemple un clone du dépôt)
    python scripts/preparer_depot.py --liste          # montre ce qui partirait, sans rien écrire

Principe : une liste blanche. Seuls les fichiers nommés ici sont copiés. Tout le reste du projet reste sur
cet ordinateur : data/ (liste linéaire, liste des alertes, classeurs, rasters, résultats), app/data/ (comptes
préparés pour la page), logs/, .env, la clé Google de app/carte_cles.js, les images déposées dans app/assets/,
les documents qui citent des résultats. Chaque fichier retenu est contrôlé avant la copie : type, taille,
texte lisible, absence de clé ou de mot de passe. Un seul fichier retenu qui échoue arrête tout, sans rien écrire.

Le script ne supprime jamais rien et n'appelle pas git : l'envoi au dépôt reste un geste de l'utilisateur.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

NOM_SORTIE = "EPIMIP"

# Fichiers copiés tels quels (chemins depuis la racine du projet).
FICHIERS = (
    "README.md", "requirements.txt", ".gitignore", ".env.example", "Ouvrir EMIP.command",
    "app/index.html", "app/emip.js", "app/emip.css", "app/lib/d3.min.js", "app/carte_cles.exemple.js",
    "app/assets/LISEZMOI.txt", "app/data/LISEZMOI.txt", "data/LISEZMOI.txt",
    "documentation/cahier_des_charges.md",
)
# Dossiers de code : tout leur contenu, pour les seuls types de fichier indiqués.
DOSSIERS = {
    "config": (".yaml", ".yml", ".csv"),
    "src": (".py",),
    "scripts": (".py",),
    "tests": (".py", ".cjs"),
}
# Jamais copiés, même si une liste ci-dessus venait à les nommer.
INTERDITS = (".env", "app/carte_cles.js")
PREFIXES_INTERDITS = ("data/", "app/data/", "logs/", "_a_supprimer/", ".git/")
NOTICES = ("data/LISEZMOI.txt", "app/data/LISEZMOI.txt")          # seules exceptions aux préfixes ci-dessus

# Ce qui reste sur l'ordinateur, avec la raison donnée dans le compte rendu.
LAISSES = (
    ("data", "données brutes et traitées : liste linéaire, liste des alertes, classeurs, rasters, résultats"),
    ("app/data", "données préparées pour la page : comptes par zone, aire et semaine, cartes par zone"),
    ("logs", "journaux d'import et rapports"),
    (".env", "adresse et mot de passe de la base de données"),
    ("app/carte_cles.js", "fichier de la clé Google"),
    ("app/assets", "images déposées (emblème, logo) ; seule la notice est copiée"),
    ("documentation/methodology.md", "document de travail qui cite des résultats"),
    ("documentation/architecture.md", "document de travail qui cite des résultats"),
    ("_a_supprimer", "ancienne interface"),
    ("collecte_donnees_mobilite.py", "ancien script, remplacé par src/ingestion"),
)

EXTENSIONS = {".py", ".js", ".cjs", ".css", ".html", ".md", ".txt", ".yaml", ".yml", ".csv", ".command", ".example", ".gitignore"}
EXTENSIONS_DE_DONNEES = {".xlsx", ".xls", ".xlsm", ".csv", ".gpkg", ".shp", ".dbf", ".geojson", ".tif", ".tiff", ".npz", ".npy",
                         ".parquet", ".feather", ".pkl", ".sqlite", ".db", ".zip", ".gz"}
TAILLE_MAX = 1_000_000                                            # octets ; le plus gros fichier de code fait environ 350 Ko
PASSES = {"__pycache__", ".pytest_cache", ".DS_Store"}

SECRETS = (
    ("une clé Google", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
    ("un jeton GitHub", re.compile(r"\b(?:gh[pousr]_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{30,})")),
    ("une clé privée", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
ADRESSE_BASE = re.compile(r"postgres(?:ql)?(?:\+\w+)?://[^:/@\s]+:([^@\s]+)@")
MOTS_DE_PASSE_FACTICES = {"CHANGEZ_MOI", "p"}                     # .env.example et tests
CLE_DU_MODELE = re.compile(r"google\s*:\s*\"([^\"]*)\"")


def _type(relatif: str) -> str:
    nom = relatif.rsplit("/", 1)[-1]
    if nom.startswith(".") and "." not in nom[1:]:
        return nom                                                # .gitignore
    return os.path.splitext(nom)[1].lower()


def controler(relatif: str, octets: bytes, taille: int | None = None, liste_blanche: bool = True) -> str | None:
    """Raison pour laquelle ce fichier ne peut pas entrer dans le dépôt, ou None s'il le peut.

    liste_blanche=True : pour un fichier que le script copie (seuls les types de code passent).
    liste_blanche=False : pour un fichier déjà présent dans le dossier de sortie (une licence ajoutée sur GitHub,
    par exemple) : il n'est signalé que s'il ressemble à des données ou à un secret.
    """
    taille = len(octets) if taille is None else taille
    if relatif in INTERDITS or (relatif.startswith(PREFIXES_INTERDITS) and relatif not in NOTICES):
        return "emplacement réservé aux données ou aux secrets"
    if liste_blanche and _type(relatif) not in EXTENSIONS:
        return "type de fichier non prévu dans le dépôt"
    if _type(relatif) in EXTENSIONS_DE_DONNEES and not (relatif.startswith("config/") and relatif.count("/") == 1):
        return "fichier de données"
    if taille > TAILLE_MAX:
        return f"fichier trop gros pour du code ({taille / 1e6:.1f} Mo)".replace(".", ",")
    if b"\0" in octets:
        return "n'est pas un fichier texte"
    try:
        texte = octets.decode("utf-8")
    except UnicodeDecodeError:
        return "n'est pas un fichier texte lisible (UTF-8)"
    for quoi, motif in SECRETS:
        if motif.search(texte):
            return f"contient ce qui ressemble à {quoi}"
    for passe in ADRESSE_BASE.findall(texte):
        if passe not in MOTS_DE_PASSE_FACTICES:
            return "contient une adresse de base de données avec un mot de passe"
    if relatif.rsplit("/", 1)[-1].startswith("carte_cles"):
        if any(valeur.strip() for valeur in CLE_DU_MODELE.findall(texte)):
            return "le modèle des clés n'est pas vide"
    return None


def lister(racine: Path) -> dict:
    """Ce qui partirait dans le dépôt : fichiers retenus (avec leur contenu), refusés, absents."""
    racine = Path(racine)
    retenus: dict[str, bytes] = {}
    refuses: list[tuple[str, str, bool]] = []                     # (chemin, raison, bloquant)
    absents: list[str] = []

    def examiner(relatif: str) -> None:
        chemin = racine / relatif
        if chemin.is_symlink():
            refuses.append((relatif, "lien vers un autre emplacement", True))
            return
        octets = chemin.read_bytes()
        raison = controler(relatif, octets)
        if raison:
            refuses.append((relatif, raison, True))
        else:
            retenus[relatif] = octets

    for relatif in FICHIERS:
        if (racine / relatif).is_file() or (racine / relatif).is_symlink():
            examiner(relatif)
        else:
            absents.append(relatif)
    for dossier, types in DOSSIERS.items():
        base = racine / dossier
        if not base.is_dir():
            absents.append(dossier + "/")
            continue
        for ici, sous, noms in os.walk(base):                     # os.walk ne suit pas les liens vers des dossiers
            sous[:] = sorted(d for d in sous if d not in PASSES)
            for nom in sorted(noms):
                if nom in PASSES or nom.endswith(".pyc"):
                    continue
                relatif = (Path(ici) / nom).relative_to(racine).as_posix()
                if _type(relatif) in types:
                    examiner(relatif)
                else:                                             # un classeur glissé dans src/, par exemple : laissé, signalé
                    refuses.append((relatif, f"type de fichier non prévu dans {dossier}/", False))
    return {"retenus": retenus, "refuses": refuses, "absents": absents}


def _contenu(dossier: Path) -> list[str]:
    """Fichiers présents dans un dossier, hors historique git."""
    trouves = []
    for ici, sous, noms in os.walk(dossier):
        sous[:] = sorted(d for d in sous if d != ".git")
        for nom in sorted(noms):
            trouves.append((Path(ici) / nom).relative_to(dossier).as_posix())
    return sorted(trouves)


def preparer(racine: Path, sortie: Path | None = None, ecrire: bool = True) -> dict:
    """Écrit la version sans données dans « sortie » et rend le compte rendu. N'efface rien."""
    racine = Path(racine).resolve()
    sortie = (Path(sortie) if sortie else racine.parent / NOM_SORTIE).expanduser().resolve()
    if sortie == racine or racine in sortie.parents:
        raise SystemExit("Le dossier de sortie doit être en dehors du dossier du projet (les données y sont).")
    if sortie in racine.parents:
        raise SystemExit("Le dossier de sortie ne peut pas contenir le dossier du projet.")
    deja = _contenu(sortie) if sortie.is_dir() else []
    if deja and not (sortie / ".git").exists() and "scripts/preparer_depot.py" not in deja:
        raise SystemExit(f"« {sortie} » existe et contient autre chose qu'une version EMIP : choisir un autre dossier.")

    etat = lister(racine)
    bloquants = [(c, r) for c, r, b in etat["refuses"] if b]
    bilan = {
        "sortie": sortie, "copies": sorted(etat["retenus"]), "octets": sum(len(o) for o in etat["retenus"].values()),
        "refuses": etat["refuses"], "bloquants": bloquants, "absents": etat["absents"],
        "laisses": [(c, r) for c, r in LAISSES if (racine / c).exists()],
        "ecrits": [], "en_trop": [], "suspects": [], "ecrit": False,
    }
    if bloquants or not ecrire:
        return bilan

    for relatif, octets in etat["retenus"].items():
        cible = sortie / relatif
        cible.parent.mkdir(parents=True, exist_ok=True)
        if not cible.is_file() or cible.read_bytes() != octets:
            cible.write_bytes(octets)
            bilan["ecrits"].append(relatif)
        mode = (racine / relatif).stat().st_mode & 0o777          # garde le droit d'exécution du lanceur
        if cible.stat().st_mode & 0o777 != mode:
            try:
                cible.chmod(mode)
            except OSError:
                pass
    # Relecture du dossier écrit : tout ce qui s'y trouve doit être dans la liste et passer le contrôle.
    for relatif in _contenu(sortie):
        if relatif in etat["retenus"]:
            continue
        bilan["en_trop"].append(relatif)                          # une licence ajoutée sur GitHub, un fichier resté d'un essai…
        taille = (sortie / relatif).stat().st_size
        octets = (sortie / relatif).read_bytes() if taille <= TAILLE_MAX else b""
        raison = controler(relatif, octets, taille=taille, liste_blanche=False)
        if raison:
            bilan["suspects"].append((relatif, raison))
    bilan["ecrit"] = True
    return bilan


def _taille(octets: int) -> str:
    return (f"{octets / 1e6:.1f} Mo" if octets >= 1e6 else f"{octets / 1e3:.0f} Ko").replace(".", ",")


def compte_rendu(bilan: dict) -> str:
    lignes = []
    if bilan["bloquants"]:
        lignes.append("Version non écrite : un fichier du code ne peut pas entrer dans le dépôt.")
        lignes += [f"  {chemin} : {raison}" for chemin, raison in bilan["bloquants"]]
        lignes.append("Corriger ce fichier, puis relancer la commande.")
        return "\n".join(lignes)
    par_dossier: dict[str, int] = {}
    for relatif in bilan["copies"]:
        tete = relatif.split("/", 1)[0] + "/" if "/" in relatif else "(racine)"
        par_dossier[tete] = par_dossier.get(tete, 0) + 1
    detail = ", ".join(f"{d} {n}" for d, n in sorted(par_dossier.items()))
    if bilan["ecrit"]:
        lignes.append(f"Version pour le dépôt : {bilan['sortie']}")
        lignes.append(f"  {len(bilan['copies'])} fichiers, {_taille(bilan['octets'])} ({detail}) ; {len(bilan['ecrits'])} écrits ou mis à jour.")
    else:
        lignes.append(f"Rien n'est écrit (--liste). Partiraient vers {bilan['sortie']} :")
        lignes.append(f"  {len(bilan['copies'])} fichiers, {_taille(bilan['octets'])} ({detail}).")
        lignes += [f"    {relatif}" for relatif in bilan["copies"]]
    if bilan["absents"]:
        lignes.append("Attendus mais absents du projet : " + ", ".join(bilan["absents"]) + ".")
    autres = [(c, r) for c, r, b in bilan["refuses"] if not b]
    if autres:
        lignes.append("Fichiers des dossiers de code laissés de côté :")
        lignes += [f"  {chemin} : {raison}" for chemin, raison in autres]
    if bilan["laisses"]:
        lignes.append("Reste sur cet ordinateur, hors du dépôt :")
        lignes += [f"  {chemin} : {raison}" for chemin, raison in bilan["laisses"]]
    if bilan["en_trop"]:
        lignes.append("Présents dans le dossier de sortie sans faire partie de la version (non supprimés) :")
        lignes += [f"  {relatif}" for relatif in bilan["en_trop"]]
    if bilan["suspects"]:
        lignes.append("ATTENTION : parmi eux, à retirer avant tout envoi :")
        lignes += [f"  {chemin} : {raison}" for chemin, raison in bilan["suspects"]]
    elif bilan["ecrit"]:
        lignes.append("Contrôle du dossier écrit : aucune donnée, aucune clé, aucun mot de passe.")
    return "\n".join(lignes)


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description="Prépare la version du projet pour le dépôt GitHub : le code, sans aucune donnée.")
    lecteur.add_argument("--sortie", help=f"dossier à écrire (par défaut : « {NOM_SORTIE} », à côté du dossier du projet)")
    lecteur.add_argument("--liste", action="store_true", help="montrer ce qui partirait, sans rien écrire")
    choix = lecteur.parse_args(arguments)
    bilan = preparer(Path(__file__).resolve().parents[1], choix.sortie, ecrire=not choix.liste)
    print(compte_rendu(bilan))
    return 1 if bilan["bloquants"] or bilan["suspects"] else 0


if __name__ == "__main__":
    sys.exit(main())
