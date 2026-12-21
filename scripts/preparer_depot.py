"""Prépare la version statique du projet destinée au dépôt GitHub (dossier « EPIMIP », à côté du projet).

    python scripts/preparer_depot.py                  # version statique : la page, ses chiffres, le code
    python scripts/preparer_depot.py --sans-chiffres  # le code seul, sans aucun chiffre
    python scripts/preparer_depot.py --liste          # montre ce qui partirait, sans rien écrire
    python scripts/preparer_depot.py --sortie CHEMIN  # autre dossier (par exemple un clone du dépôt)

Deux versions de l'outil (décision de l'utilisateur, 19 décembre 2026) :
  - la version dynamique reste sur l'ordinateur : le projet complet, qui recalcule à partir des données ;
  - la version statique va sur GitHub : la page avec ses chiffres figés à la dernière préparation, que GitHub Pages sert
    à une adresse publique. Elle est refaite par cette commande, puis envoyée par « git push », à chaque mise à jour.

Ce qui part (liste blanche) : la page et le code, et, sauf --sans-chiffres, les données préparées pour la page
(app/data/emip_data.js, app/data/reseau/, app/data/od/, app/data/axes/ : des comptes par zone, aire, semaine et point de contrôle,
et le tracé des axes routiers entre zones).
Ce qui ne part jamais : data/ (liste linéaire, liste nominative des alertes, classeurs, rasters, résultats), logs/, .env,
la clé Google de app/carte_cles.js, les images de app/assets/ autres que l'emblème de l'en-tête, les documents de travail.

Contrôles avant d'écrire : type, taille, texte lisible, ni clé ni mot de passe dans chaque fichier ; pour les chiffres,
recherche des noms, téléphones et identifiants des listes nominatives (scripts/controle_confidentialite.py). Un seul
échec arrête tout, sans rien écrire. Le script ne supprime jamais rien et n'appelle pas git : l'envoi reste un geste
de l'utilisateur.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

NOM_SORTIE = "EPIMIP"
PUBLIER_CHIFFRES = True                                          # décision de l'utilisateur du 19/12/2026 : « tout, comme en local », sur un dépôt public

# Fichiers copiés tels quels (chemins depuis la racine du projet).
FICHIERS = (
    "README.md", "requirements.txt", ".gitignore", ".env.example", "Ouvrir EMIP.command", "Partager EMIP.command", "index.html",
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
# Emblème de l'en-tête : la seule image qui part (elle fait partie de la page).
IMAGES = ("app/assets/embleme.png",)
TAILLE_MAX_IMAGE = 500_000
# Chiffres de la page : seuls ces fichiers de app/data/ peuvent partir, et seulement dans la version statique.
CHIFFRES = re.compile(r"^app/data/(emip_data\.js|reseau/[A-Za-z0-9_.\-]+\.js|od/[A-Za-z0-9_.\-]+\.js|axes/[A-Za-z0-9_.\-]+\.js)$")
HORS_PAGE = ("app/data/reseau/index.json",)                     # index de travail de l'export, que la page ne lit pas : laissé sans le signaler
DEBUT_CHIFFRES = {"app/data/emip_data.js": "window.EMIP_DATA", "app/data/reseau/": "window.EMIP_", "app/data/od/": "window.EMIP_OD", "app/data/axes/": "window.EMIP_AXE"}
# Écrits par le script dans la version (absents du projet).
ECRITS = {".nojekyll": b""}                                      # GitHub Pages sert alors les fichiers tels quels
# Jamais copiés, même si une liste ci-dessus venait à les nommer.
INTERDITS = (".env", "app/carte_cles.js")
PREFIXES_INTERDITS = ("data/", "app/data/", "logs/", "_a_supprimer/", ".git/")
NOTICES = ("data/LISEZMOI.txt", "app/data/LISEZMOI.txt")          # seules exceptions aux préfixes ci-dessus (avec les chiffres de la page)

# Ce qui reste sur l'ordinateur, avec la raison donnée dans le compte rendu.
LAISSES = (
    ("data", "données brutes et traitées : liste linéaire, liste des alertes, classeurs, rasters, résultats"),
    ("app/data", "données préparées pour la page (version demandée sans chiffres)"),
    ("logs", "journaux d'import et rapports, code du lien de partage"),
    (".env", "adresse et mot de passe de la base de données"),
    ("app/carte_cles.js", "fichier de la clé Google"),
    ("app/assets", "autres images déposées (logo Google) ; seuls l'emblème de l'en-tête et la notice sont copiés"),
    ("documentation/methodology.md", "document de travail"),
    ("documentation/architecture.md", "document de travail"),
    ("_a_supprimer", "ancienne interface"),
    ("collecte_donnees_mobilite.py", "ancien script, remplacé par src/ingestion"),
)

EXTENSIONS = {".py", ".js", ".cjs", ".css", ".html", ".md", ".txt", ".yaml", ".yml", ".csv", ".command", ".example", ".gitignore", ".nojekyll"}
EXTENSIONS_DE_DONNEES = {".xlsx", ".xls", ".xlsm", ".csv", ".gpkg", ".shp", ".dbf", ".geojson", ".tif", ".tiff", ".npz", ".npy",
                         ".parquet", ".feather", ".pkl", ".sqlite", ".db", ".zip", ".gz"}
TAILLE_MAX = 1_000_000                                            # octets ; le plus gros fichier de code fait environ 350 Ko
TAILLE_MAX_CHIFFRES = 50_000_000                                  # au-delà, GitHub avertit, puis refuse à 100 Mo
PASSES = {"__pycache__", ".pytest_cache", ".DS_Store"}

SECRETS = (
    ("une clé Google", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
    ("un jeton GitHub", re.compile(r"\b(?:gh[pousr]_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{30,})")),
    ("une clé privée", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
ADRESSE_BASE = re.compile(r"postgres(?:ql)?(?:\+\w+)?://[^:/@\s]+:([^@\s]+)@")
MOTS_DE_PASSE_FACTICES = {"CHANGEZ_MOI", "p"}                     # .env.example et tests
CLE_DU_MODELE = re.compile(r"google\s*:\s*\"([^\"]*)\"")
COLONNE_SENSIBLE = re.compile(r"(?i)t[ée]l[ée]phone|post[ -]?nom|pr[ée]nom|adresse compl")
TELEPHONE = re.compile(r"\"[^\"]*(?<![0-9])(?:\+?243|0)[89][0-9]{8}(?![0-9])[^\"]*\"")
IGNORE_APP_DATA = ("app/data/*", "!app/data/LISEZMOI.txt")        # lignes du .gitignore du projet qui écartent les chiffres


def _type(relatif: str) -> str:
    nom = relatif.rsplit("/", 1)[-1]
    if nom.startswith(".") and "." not in nom[1:]:
        return nom                                                # .gitignore, .nojekyll
    return os.path.splitext(nom)[1].lower()


def _texte(octets: bytes) -> str | None:
    if b"\0" in octets:
        return None
    try:
        return octets.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _secret(texte: str) -> str | None:
    for quoi, motif in SECRETS:
        if motif.search(texte):
            return f"contient ce qui ressemble à {quoi}"
    for passe in ADRESSE_BASE.findall(texte):
        if passe not in MOTS_DE_PASSE_FACTICES:
            return "contient une adresse de base de données avec un mot de passe"
    return None


def controler(relatif: str, octets: bytes, taille: int | None = None, liste_blanche: bool = True) -> str | None:
    """Raison pour laquelle ce fichier de code ne peut pas entrer dans le dépôt, ou None s'il le peut.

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
    texte = _texte(octets)
    if texte is None:
        return "n'est pas un fichier texte lisible (UTF-8)" if b"\0" not in octets else "n'est pas un fichier texte"
    raison = _secret(texte)
    if raison:
        return raison
    if relatif.rsplit("/", 1)[-1].startswith("carte_cles"):
        if any(valeur.strip() for valeur in CLE_DU_MODELE.findall(texte)):
            return "le modèle des clés n'est pas vide"
    return None


def controler_image(relatif: str, octets: bytes, taille: int | None = None) -> str | None:
    """Raison pour laquelle cette image ne peut pas partir, ou None si elle le peut : seul l'emblème de l'en-tête, en PNG."""
    taille = len(octets) if taille is None else taille
    if relatif not in IMAGES:
        return "image non prévue dans le dépôt"
    if taille > TAILLE_MAX_IMAGE:
        return f"image trop grosse ({taille / 1e3:.0f} Ko)"
    if not octets.startswith(b"\x89PNG\r\n\x1a\n"):
        return "n'est pas une image PNG"
    return None


def controler_chiffres(relatif: str, octets: bytes, taille: int | None = None) -> str | None:
    """Raison pour laquelle ce fichier de app/data/ ne peut pas partir avec la version statique, ou None s'il le peut."""
    taille = len(octets) if taille is None else taille
    if not CHIFFRES.match(relatif):
        return "n'est pas un fichier de données de la page"
    if taille > TAILLE_MAX_CHIFFRES:
        return f"fichier trop gros pour GitHub ({taille / 1e6:.0f} Mo)"
    texte = _texte(octets)
    if texte is None:
        return "n'est pas un fichier texte"
    attendu = next(debut for chemin, debut in DEBUT_CHIFFRES.items() if relatif.startswith(chemin))
    if not texte.lstrip().startswith(attendu):
        return "ne commence pas comme un fichier de données de la page"
    raison = _secret(texte)
    if raison:
        return raison
    if COLONNE_SENSIBLE.search(texte):
        return "contient un intitulé de colonne nominative (nom, téléphone, adresse)"
    if TELEPHONE.search(texte):
        return "contient ce qui ressemble à un numéro de téléphone"
    return None


def lister(racine: Path, chiffres: bool = False) -> dict:
    """Ce qui partirait dans le dépôt : fichiers retenus (avec leur contenu), refusés, absents."""
    racine = Path(racine)
    retenus: dict[str, bytes] = {}
    refuses: list[tuple[str, str, bool]] = []                     # (chemin, raison, bloquant)
    absents: list[str] = []
    donnees: list[str] = []

    def examiner(relatif: str, controle=controler) -> None:
        chemin = racine / relatif
        if chemin.is_symlink():
            refuses.append((relatif, "lien vers un autre emplacement", True))
            return
        octets = chemin.read_bytes()
        raison = controle(relatif, octets)
        if raison:
            refuses.append((relatif, raison, True))
        else:
            retenus[relatif] = octets

    for relatif in FICHIERS:
        if (racine / relatif).is_file() or (racine / relatif).is_symlink():
            examiner(relatif)
        else:
            absents.append(relatif)
    for relatif in IMAGES:                                        # absent : l'en-tête s'affiche sans emblème, ce n'est pas une erreur
        if (racine / relatif).is_file() or (racine / relatif).is_symlink():
            examiner(relatif, controler_image)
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
    if chiffres:
        base = racine / "app" / "data"
        for ici, sous, noms in os.walk(base) if base.is_dir() else ():
            sous[:] = sorted(d for d in sous if d not in PASSES)
            for nom in sorted(noms):
                relatif = (Path(ici) / nom).relative_to(racine).as_posix()
                if nom in PASSES or relatif in NOTICES or relatif in HORS_PAGE:
                    continue
                if CHIFFRES.match(relatif):
                    examiner(relatif, controler_chiffres)
                    donnees.append(relatif)
                else:
                    refuses.append((relatif, "fichier imprévu dans app/data/", False))
        if "app/data/emip_data.js" not in retenus and not any(c == "app/data/emip_data.js" for c, _, _ in refuses):
            refuses.append(("app/data/emip_data.js", "absent : lancer d'abord python -m src.monitoring.dashboard_export", True))
        if ".gitignore" in retenus:                               # dans la version statique, git doit prendre les chiffres de la page
            lignes = [l for l in retenus[".gitignore"].decode("utf-8").split("\n") if l.strip() not in IGNORE_APP_DATA]
            retenus[".gitignore"] = "\n".join(lignes).encode("utf-8")
        retenus.update(ECRITS)
    return {"retenus": retenus, "refuses": refuses, "absents": absents, "donnees": [d for d in donnees if d in retenus]}


def _contenu(dossier: Path) -> list[str]:
    """Fichiers présents dans un dossier, hors historique git."""
    trouves = []
    for ici, sous, noms in os.walk(dossier):
        sous[:] = sorted(d for d in sous if d != ".git")
        for nom in sorted(noms):
            trouves.append((Path(ici) / nom).relative_to(dossier).as_posix())
    return sorted(trouves)


def _controle_des_noms(racine: Path) -> dict:
    """Recherche des noms, téléphones et identifiants des listes nominatives dans les chiffres de la page."""
    try:
        from scripts import controle_confidentialite
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from scripts import controle_confidentialite
    bilan = controle_confidentialite.verifier(racine)
    bilan["phrase"] = controle_confidentialite.phrase(bilan)
    return bilan


def preparer(racine: Path, sortie: Path | None = None, ecrire: bool = True, chiffres: bool | None = None) -> dict:
    """Écrit la version dans « sortie » et rend le compte rendu. N'efface rien."""
    racine = Path(racine).resolve()
    chiffres = PUBLIER_CHIFFRES if chiffres is None else chiffres
    sortie = (Path(sortie) if sortie else racine.parent / NOM_SORTIE).expanduser().resolve()
    if sortie == racine or racine in sortie.parents:
        raise SystemExit("Le dossier de sortie doit être en dehors du dossier du projet (les données y sont).")
    if sortie in racine.parents:
        raise SystemExit("Le dossier de sortie ne peut pas contenir le dossier du projet.")
    deja = _contenu(sortie) if sortie.is_dir() else []
    if deja and not (sortie / ".git").exists() and "scripts/preparer_depot.py" not in deja:
        raise SystemExit(f"« {sortie} » existe et contient autre chose qu'une version EMIP : choisir un autre dossier.")

    etat = lister(racine, chiffres)
    bloquants = [(c, r) for c, r, b in etat["refuses"] if b]
    controle = None
    if chiffres and not bloquants:
        controle = _controle_des_noms(racine)
        if controle["fait"] and any(controle["retrouves"].values()):
            bloquants.append(("app/data/", "des valeurs des listes nominatives y sont retrouvées (détail ci-dessous)"))
        elif not controle["fait"] and "bibliothèque absente" in controle["raison"]:
            bloquants.append(("app/data/", "le contrôle des noms n'a pas pu tourner : " + controle["raison"]))
    bilan = {
        "sortie": sortie, "chiffres": chiffres, "copies": sorted(etat["retenus"]), "octets": sum(len(o) for o in etat["retenus"].values()),
        "donnees": etat["donnees"], "octets_donnees": sum(len(etat["retenus"][d]) for d in etat["donnees"]), "controle": controle,
        "refuses": etat["refuses"], "bloquants": bloquants, "absents": etat["absents"],
        "laisses": [(c, r) for c, r in LAISSES if (racine / c).exists() and not (chiffres and c == "app/data")],
        "ecrits": [], "en_trop": [], "suspects": [], "ecrit": False,
    }
    if bloquants or not ecrire:
        return bilan

    for relatif, octets in etat["retenus"].items():
        cible = sortie / relatif
        cible.parent.mkdir(parents=True, exist_ok=True)
        if not cible.is_file() or cible.stat().st_size != len(octets) or cible.read_bytes() != octets:
            cible.write_bytes(octets)
            bilan["ecrits"].append(relatif)
        if (racine / relatif).is_file():
            mode = (racine / relatif).stat().st_mode & 0o777      # garde le droit d'exécution des lanceurs
            if cible.stat().st_mode & 0o777 != mode:
                try:
                    cible.chmod(mode)
                except OSError:
                    pass
    # Relecture du dossier écrit : tout ce qui s'y trouve doit être dans la liste, ou au moins passer le contrôle.
    for relatif in _contenu(sortie):
        if relatif in etat["retenus"]:
            continue
        bilan["en_trop"].append(relatif)                          # une licence ajoutée sur GitHub, un fichier resté d'une version précédente…
        taille = (sortie / relatif).stat().st_size
        if relatif in IMAGES:
            raison = controler_image(relatif, (sortie / relatif).read_bytes() if taille <= TAILLE_MAX_IMAGE else b"", taille)
        elif chiffres and CHIFFRES.match(relatif):
            raison = controler_chiffres(relatif, (sortie / relatif).read_bytes() if taille <= TAILLE_MAX_CHIFFRES else b"", taille)
        else:
            raison = controler(relatif, (sortie / relatif).read_bytes() if taille <= TAILLE_MAX else b"", taille=taille, liste_blanche=False)
        if raison:
            bilan["suspects"].append((relatif, raison))
    bilan["ecrit"] = True
    return bilan


def _taille(octets: int) -> str:
    return (f"{octets / 1e6:.1f} Mo" if octets >= 1e6 else f"{octets / 1e3:.0f} Ko").replace(".", ",")


def compte_rendu(bilan: dict) -> str:
    lignes = []
    if bilan["bloquants"]:
        lignes.append("Version non écrite : un fichier ne peut pas entrer dans le dépôt.")
        lignes += [f"  {chemin} : {raison}" for chemin, raison in bilan["bloquants"]]
        if bilan["controle"]:
            lignes.append(bilan["controle"]["phrase"])
        lignes.append("Corriger, puis relancer la commande.")
        return "\n".join(lignes)
    code = [c for c in bilan["copies"] if c not in bilan["donnees"]]
    par_dossier: dict[str, int] = {}
    for relatif in code:
        tete = relatif.split("/", 1)[0] + "/" if "/" in relatif else "(racine)"
        par_dossier[tete] = par_dossier.get(tete, 0) + 1
    detail = ", ".join(f"{d} {n}" for d, n in sorted(par_dossier.items()))
    quoi = "Version statique (page, chiffres et code)" if bilan["chiffres"] else "Version sans chiffres (code seul)"
    if bilan["ecrit"]:
        lignes.append(f"{quoi} : {bilan['sortie']}")
        lignes.append(f"  {len(bilan['copies'])} fichiers, {_taille(bilan['octets'])} ; {len(bilan['ecrits'])} écrits ou mis à jour.")
    else:
        lignes.append(f"Rien n'est écrit (--liste). {quoi}, vers {bilan['sortie']} :")
        lignes.append(f"  {len(bilan['copies'])} fichiers, {_taille(bilan['octets'])}.")
    lignes.append(f"  Page et code : {len(code)} fichiers ({detail}).")
    if bilan["chiffres"]:
        lignes.append(f"  Chiffres de la page, PUBLIÉS avec la version : {len(bilan['donnees'])} fichiers de app/data/, {_taille(bilan['octets_donnees'])}.")
        lignes.append("  " + bilan["controle"]["phrase"])
    if not bilan["ecrit"]:
        lignes += [f"    {relatif}" for relatif in code]
    if bilan["absents"]:
        lignes.append("Attendus mais absents du projet : " + ", ".join(bilan["absents"]) + ".")
    autres = [(c, r) for c, r, b in bilan["refuses"] if not b]
    if autres:
        lignes.append("Fichiers laissés de côté :")
        lignes += [f"  {chemin} : {raison}" for chemin, raison in autres]
    if bilan["laisses"]:
        lignes.append("Reste sur cet ordinateur, hors du dépôt :")
        lignes += [f"  {chemin} : {raison}" for chemin, raison in bilan["laisses"]]
    if bilan["en_trop"]:
        lignes.append("Présents dans le dossier de sortie sans faire partie de la version (non supprimés) :")
        lignes += [f"  {relatif}" for relatif in bilan["en_trop"][:40]]
        if len(bilan["en_trop"]) > 40:
            lignes.append(f"  … et {len(bilan['en_trop']) - 40} autres")
    if bilan["suspects"]:
        lignes.append("ATTENTION : parmi eux, à retirer avant tout envoi :")
        lignes += [f"  {chemin} : {raison}" for chemin, raison in bilan["suspects"]]
    elif bilan["ecrit"]:
        lignes.append("Contrôle du dossier écrit : aucune donnée brute, aucune clé, aucun mot de passe.")
    return "\n".join(lignes)


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description="Prépare la version statique du projet pour le dépôt GitHub.")
    lecteur.add_argument("--sortie", help=f"dossier à écrire (par défaut : « {NOM_SORTIE} », à côté du dossier du projet)")
    lecteur.add_argument("--liste", action="store_true", help="montrer ce qui partirait, sans rien écrire")
    lecteur.add_argument("--sans-chiffres", action="store_true", help="le code seul : aucune donnée de la page")
    choix = lecteur.parse_args(arguments)
    bilan = preparer(Path(__file__).resolve().parents[1], choix.sortie, ecrire=not choix.liste, chiffres=False if choix.sans_chiffres else None)
    print(compte_rendu(bilan))
    return 1 if bilan["bloquants"] or bilan["suspects"] else 0


if __name__ == "__main__":
    sys.exit(main())
