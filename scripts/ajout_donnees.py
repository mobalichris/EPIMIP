"""Ajout de données depuis l'outil local : le fichier choisi dans la page est rangé dans data/raw, puis les calculs
concernés sont relancés et la page est mise à jour.

Deux emplacements dans l'onglet Données de l'outil ouvert sur cet ordinateur (jamais dans la version en ligne) :
  - Épidémiologie : la liste linéaire (linelist, .csv) et la liste linéaire des points de contrôle (.xlsx) ;
  - Mobilité : une matrice Flowminder (.csv), ajoutée aux autres ou prise comme matrice de référence.

Règles :
  - le fichier ne quitte pas cet ordinateur : il passe du navigateur au lanceur local (127.0.0.1), qui l'écrit dans data/raw ;
  - rien n'est jamais supprimé ni écrasé : un fichier qui porte le nom d'un fichier différent est rangé à côté (« _v2 »), ou
    l'ancien est déplacé dans un sous-dossier « remplaces » (matrices) ;
  - le fichier est contrôlé avant d'être rangé (type, en-têtes attendus) ; si son import échoue ensuite, il est écarté dans
    data/raw/ecartes et les calculs sont relancés sur les données précédentes : la page ne reste jamais entre deux états ;
  - chaque ajout est noté dans logs/ajouts.log (nom, taille, empreinte, étapes) ; aucun contenu de fichier n'y est écrit.

Ce module ne se sert que de la bibliothèque standard ; les calculs sont lancés avec le Python qui fait tourner le lanceur,
qui doit disposer de pandas et de PyYAML (et de SciPy pour porter une nouvelle matrice de référence sur le réseau).
"""
from __future__ import annotations

import csv
import datetime as dt
import fnmatch
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import zipfile
from pathlib import Path

TAILLE_MAX = 2_000_000_000                       # octets
PLACES = (("epidemiologie", "Épidémiologie"), ("mobilite", "Mobilité"))

# Étapes de calcul : module lancé par « python -m », options, libellé affiché, bibliothèques nécessaires en plus du socle.
ETAPES = {
    "alerts_import": ("src.epidemiology.alerts_import", (), "Import de la liste linéaire", ()),
    "control_points": ("src.surveillance.control_points", (), "Import des points de contrôle", ("openpyxl",)),
    "observed_flows": ("src.mobility.observed_flows", (), "Lecture des matrices de mobilité", ()),
    "flow_assignment": ("src.mobility.flow_assignment", (), "Flux portés sur le réseau routier (le plus long : une vingtaine de minutes)", ("scipy",)),
    "hub_detection": ("src.network.hub_detection", (), "Zones carrefours", ()),
    "risk_index": ("src.epidemiology.risk_index", (), "Indices de risque", ()),
    "service_location": ("src.surveillance.service_location", (), "Emplacements proposés d'après les flux", ()),
    "risk_siting": ("src.surveillance.risk_siting", (), "Emplacements proposés d'après le risque", ()),
    "inventaire": ("src.ingestion.user_data_inventory", (), "Inventaire des fichiers fournis", ("geopandas", "pyogrio")),
    "dashboard_export": ("src.monitoring.dashboard_export", ("--no-open",), "Mise à jour de la page", ()),
}
SOCLE = ("pandas", "yaml")                       # sans eux, aucun calcul ne tourne
FACULTATIVES = ("inventaire",)                   # étape sautée, et dite, quand ses bibliothèques manquent
DELAIS = {"flow_assignment": 4 * 3600}           # secondes ; 30 minutes pour les autres étapes

# Emplacements : place, libellé, types admis, dossier sous data/, chaîne de calcul, étapes dont l'échec fait écarter le fichier.
EMPLACEMENTS = {
    "linelist": {
        "place": "epidemiologie", "libelle": "Liste linéaire (linelist)", "extensions": (".csv",), "dossier": "raw/epidemiological",
        "aide": "Export DHIS2 de la liste linéaire des alertes, au format CSV. La date de l'export devient la date des données de l'outil.",
        "chaine": ("alerts_import", "risk_index", "risk_siting", "inventaire", "dashboard_export"), "critiques": ("alerts_import",),
    },
    "alertes_points": {
        "place": "epidemiologie", "libelle": "Liste linéaire des points de contrôle", "extensions": (".xlsx",), "dossier": "raw/surveillance",
        "aide": "Classeur Excel de la liste linéaire des alertes aux points d'entrée et de contrôle.",
        "chaine": ("control_points", "inventaire", "dashboard_export"), "critiques": ("control_points",),
    },
    "flowminder": {
        "place": "mobilite", "libelle": "Matrice Flowminder", "extensions": (".csv",), "dossier": "raw/mobility",
        "aide": "Matrice carrée de Flowminder, au format CSV, sous son nom d'origine (il annonce le sens, inflow ou outflow, et le mois).",
        "chaine": ("observed_flows", "hub_detection", "inventaire", "dashboard_export"), "critiques": ("observed_flows",),
        "chaine_reference": ("observed_flows", "flow_assignment", "hub_detection", "risk_index", "service_location", "risk_siting", "inventaire", "dashboard_export"),
        "critiques_reference": ("observed_flows", "flow_assignment"),
    },
}
MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()


class Refus(Exception):
    """Le fichier ou la demande ne peut pas être accepté : le message est montré tel quel à l'utilisateur."""


# ------------------------------------------------------------------ petits outils
def norme(texte) -> str:
    sans = "".join(c for c in unicodedata.normalize("NFKD", str(texte)) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", sans.lower())


def nom_sur(nom: str) -> str:
    """Nom de fichier sans dossier ni signe gênant (le nom vient du navigateur : il n'est jamais employé comme chemin)."""
    nom = unicodedata.normalize("NFC", str(nom or "")).replace("\\", "/").rsplit("/", 1)[-1]
    nom = re.sub(r"[^\w .()\-]", "_", nom, flags=re.UNICODE).strip(" .")
    if not nom or nom.startswith("."):
        raise Refus("Nom de fichier illisible.")
    racine, ext = os.path.splitext(nom)
    return racine[:110] + ext.lower()


def empreinte_fichier(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as flux:
        for bloc in iter(lambda: flux.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def date_du_nom(nom: str):
    """Date portée par un nom de fichier (JJMMAAAA ou AAAAMMJJ), comme la lit l'import des alertes."""
    m = re.search(r"(?<!\d)(\d{8})(?!\d)", nom)
    for forme in ("%d%m%Y", "%Y%m%d") if m else ():
        try:
            jour = dt.datetime.strptime(m.group(1), forme).date()
        except ValueError:
            continue
        if 2000 <= jour.year <= 2100:
            return jour
    return None


def annonce_flowminder(nom: str) -> dict:
    """Sens et mois annoncés par le nom d'une matrice : « flowminder__outflow_202604__static.matrix.csv »."""
    n = nom.lower()
    sens = "inflow" if "inflow" in n else ("outflow" if "outflow" in n else None)
    mois = re.search(r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)", n)
    return {"sens": sens, "mois": f"{mois.group(1)}-{mois.group(2)}" if mois else None}


def bibliotheques() -> dict:
    """Bibliothèques dont dispose le Python qui fait tourner le lanceur (les calculs sont lancés avec lui)."""
    noms = set(SOCLE) | {b for _, _, _, plus in ETAPES.values() for b in plus}
    return {n: importlib.util.find_spec(n) is not None for n in sorted(noms)}


def _entetes_csv(chemin: Path) -> list[str]:
    with open(chemin, "rb") as flux:
        debut = flux.read(1 << 18)
    if b"\0" in debut:
        raise Refus("Ce fichier n'est pas un fichier CSV (texte) : l'exporter au format CSV.")
    texte = debut.decode("utf-8-sig", errors="replace")
    ligne = texte.split("\n", 1)[0]
    separateur = max(",;\t", key=ligne.count)
    return next(csv.reader(io.StringIO(texte), delimiter=separateur), [])


def _reglages(racine: Path, fichier: str) -> dict:
    import yaml                                   # présent dès que les calculs sont possibles (SOCLE)
    return yaml.safe_load((racine / "config" / fichier).read_text(encoding="utf-8")) or {}


# ------------------------------------------------------------------ fichiers en place
def _dernier_linelist(dossier: Path, motif: str):
    fichiers = [f for f in dossier.glob(motif)] if dossier.is_dir() else []
    return max(fichiers, key=lambda p: (date_du_nom(p.name) or dt.date.min, p.stat().st_mtime)) if fichiers else None


def _dernier_classeur(donnees: Path, dossiers, motif: str):
    for dossier in dossiers:
        d = donnees if dossier in (".", "") else donnees / dossier
        if d.is_dir():
            trouves = [f for f in d.iterdir() if f.is_file() and not f.name.startswith(("~", ".")) and fnmatch.fnmatch(f.name.lower(), motif.lower())]
            if trouves:
                return max(trouves, key=lambda f: f.stat().st_mtime)
    return None


def _fiche(chemin, donnees: Path) -> dict | None:
    if chemin is None:
        return None
    s = chemin.stat()
    return {"nom": chemin.name, "dossier": "data/" + chemin.parent.relative_to(donnees).as_posix() if chemin.parent != donnees else "data",
            "taille": s.st_size, "modifie": dt.datetime.fromtimestamp(s.st_mtime).isoformat(timespec="minutes")}


def en_place(racine: Path) -> dict:
    """Fichier que chaque import lit aujourd'hui (nom, dossier, taille, date) : mêmes règles de choix que les modules."""
    donnees = racine / "data"
    epi, surv, mob = _reglages(racine, "epidemiology.yaml"), _reglages(racine, "surveillance.yaml"), _reglages(racine, "mobility.yaml")
    liste = _dernier_linelist(donnees / "raw" / "epidemiological", (epi.get("alerts") or {}).get("file_pattern", "LINELIST_*.csv"))
    cp = surv.get("control_points") or {}
    alertes = _dernier_classeur(donnees, cp.get("search_folders") or ["raw/surveillance", "."], ((cp.get("alerts") or {}).get("file_pattern")) or "LISTE LINEAIRE ALERTE*.xlsx")
    motif = str(((mob.get("observed_flows") or {}).get("reference") or {}).get("file_contains") or "").lower()
    matrices = sorted((donnees / "raw" / "mobility").glob("*.csv")) if (donnees / "raw" / "mobility").is_dir() else []
    fiche_liste = _fiche(liste, donnees)
    if fiche_liste:
        jour = date_du_nom(liste.name)
        fiche_liste["date"] = jour.isoformat() if jour else None
    return {
        "linelist": {"actuel": fiche_liste},
        "alertes_points": {"actuel": _fiche(alertes, donnees)},
        "flowminder": {"matrices": [dict(_fiche(m, donnees), reference=bool(motif) and motif in m.name.lower(), **annonce_flowminder(m.name)) for m in matrices]},
    }


# ------------------------------------------------------------------ contrôle et rangement
def controler(racine: Path, emplacement: str, chemin: Path, nom: str, options: dict) -> dict:
    """Vérifie le fichier reçu et rend son nom de rangement ; lève Refus avec la raison sinon. Rien n'est encore rangé."""
    regle = EMPLACEMENTS[emplacement]
    nom = nom_sur(nom)
    ext = os.path.splitext(nom)[1]
    if ext not in regle["extensions"]:
        raise Refus(f"« {regle['libelle']} » attend un fichier {' ou '.join(regle['extensions'])} ; ce fichier est en « {ext or 'sans extension'} ».")
    taille = chemin.stat().st_size
    if taille == 0:
        raise Refus("Le fichier est vide.")
    if emplacement == "linelist":
        colonnes = (_reglages(racine, "epidemiology.yaml").get("alerts") or {}).get("columns") or {}
        presentes = {norme(c) for c in _entetes_csv(chemin)}
        manquantes = [colonnes[r] for r in ("organisation_unit", "report_date") if r in colonnes and norme(colonnes[r]) not in presentes]
        if manquantes:
            raise Refus("Ce fichier ne ressemble pas à la liste linéaire : colonne(s) introuvable(s) dans sa première ligne : " + ", ".join(f"« {c} »" for c in manquantes) + ".")
        try:
            jour = dt.date.fromisoformat(str(options.get("date") or ""))
        except ValueError:
            jour = date_du_nom(nom)
        if jour is None:
            raise Refus("Indiquer la date de l'export : elle devient la date des données de l'outil.")
        if jour > dt.date.today() + dt.timedelta(days=1):
            raise Refus(f"La date de l'export ({jour.strftime('%d/%m/%Y')}) est dans le futur.")
        return {"nom": f"LINELIST_{jour.strftime('%d%m%Y')}.csv", "date": jour.isoformat(), "taille": taille}
    if emplacement == "alertes_points":
        try:
            with zipfile.ZipFile(chemin) as z:
                classeur = "xl/workbook.xml" in z.namelist()
        except (zipfile.BadZipFile, OSError):
            classeur = False
        if not classeur:
            raise Refus("Ce fichier n'est pas un classeur Excel (.xlsx) lisible.")
        motif = ((_reglages(racine, "surveillance.yaml").get("control_points") or {}).get("alerts") or {}).get("file_pattern") or "LISTE LINEAIRE ALERTE*.xlsx"
        if not fnmatch.fnmatch(nom.lower(), motif.lower()):       # l'import reconnaît le classeur à son nom
            nom = motif.split("*", 1)[0].strip() + " - " + nom
        return {"nom": nom, "taille": taille}
    annonce = annonce_flowminder(nom)
    if not annonce["sens"] or not annonce["mois"]:
        raise Refus("Le nom du fichier doit annoncer le sens (inflow ou outflow) et le mois (par exemple 202611), comme les fichiers "
                    "de Flowminder : « flowminder__outflow_202611__static.matrix.csv ». Garder le nom d'origine.")
    entetes = _entetes_csv(chemin)
    if len(entetes) < 3:
        raise Refus("Ce fichier ne ressemble pas à une matrice : sa première ligne compte moins de trois colonnes.")
    return {"nom": nom, "taille": taille, **annonce}


def _libre(dossier: Path, nom: str) -> Path:
    racine, ext = os.path.splitext(nom)
    for n in range(2, 1000):
        candidat = dossier / f"{racine}_v{n}{ext}"
        if not candidat.exists():
            return candidat
    raise Refus("Trop de fichiers portent déjà ce nom.")


def ranger(racine: Path, emplacement: str, chemin: Path, fiche: dict) -> dict:
    """Range le fichier contrôlé dans data/raw. Rend {chemin, nouveau, deplace} ; n'écrase ni ne supprime rien."""
    dossier = racine / "data" / EMPLACEMENTS[emplacement]["dossier"]
    dossier.mkdir(parents=True, exist_ok=True)
    cible, deplace = dossier / fiche["nom"], None
    if cible.exists():
        if cible.stat().st_size == chemin.stat().st_size and empreinte_fichier(cible) == empreinte_fichier(chemin):
            try:
                chemin.unlink()                       # même fichier déjà en place : seuls les calculs sont relancés
            except OSError:
                pass
            os.utime(cible, None)                     # il redevient le plus récent de son dossier
            return {"chemin": cible, "nouveau": False, "deplace": None}
        if emplacement == "flowminder":               # deux matrices du même nom seraient lues toutes les deux : l'ancienne est mise de côté
            deplace = dossier / "remplaces" / f"{dt.datetime.now():%Y%m%d-%H%M%S}_{cible.name}"
            deplace.parent.mkdir(parents=True, exist_ok=True)
            os.replace(cible, deplace)
        else:
            cible = _libre(dossier, fiche["nom"])
    os.replace(chemin, cible)
    os.utime(cible, None)
    return {"chemin": cible, "nouveau": True, "deplace": deplace}


# ------------------------------------------------------------------ matrice de référence
REFERENCE = re.compile(r"""^(\s*file_contains:\s*)("[^"]*"|'[^']*'|\S+)(.*)$""", re.M)
LIBELLE = re.compile(r"^(\s*period_label:\s*)(.*)$", re.M)


def changer_reference(racine: Path, nom_matrice: str | None, ancien: tuple | None = None) -> tuple:
    """Inscrit la matrice de référence dans config/mobility.yaml (ou rétablit l'ancienne). Rend l'ancienne valeur (texte, libellé)."""
    fichier = racine / "config" / "mobility.yaml"
    texte = fichier.read_text(encoding="utf-8")
    m, l = REFERENCE.search(texte), LIBELLE.search(texte)
    if not m or not l:
        raise Refus("Le réglage de la matrice de référence est introuvable dans config/mobility.yaml (observed_flows.reference).")
    avant = (m.group(2), l.group(2))
    if ancien is not None:
        valeur, libelle = ancien
    else:
        annonce = annonce_flowminder(nom_matrice)
        an, mois = annonce["mois"].split("-")
        valeur = os.path.splitext(nom_matrice)[0]
        valeur = valeur if re.fullmatch(r"[\w.\-]+", valeur) else json.dumps(valeur, ensure_ascii=False)
        libelle = f"{MOIS[int(mois) - 1]} {an} (matrice choisie dans l'outil le {dt.date.today():%d/%m/%Y})"
    texte = REFERENCE.sub(lambda x: x.group(1) + valeur + ("   # matrice de référence : celle dont le nom contient ce texte" if ancien is None else x.group(3)), texte, count=1)
    texte = LIBELLE.sub(lambda x: x.group(1) + libelle, texte, count=1)
    fichier.write_text(texte, encoding="utf-8")
    return avant


# ------------------------------------------------------------------ calculs
def lancer_module(racine: Path, module: str, options, delai: float, suivre) -> tuple:
    """Lance « python -m module » dans le dossier du projet ; rend (code de retour, dernières lignes écrites)."""
    lignes: list[str] = []
    environnement = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    procede = subprocess.Popen([sys.executable, "-m", module, *options], cwd=str(racine), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace", env=environnement)
    garde = threading.Timer(delai, procede.kill)
    garde.start()
    try:
        for ligne in procede.stdout:
            ligne = ligne.rstrip()
            if ligne:
                lignes.append(ligne)
                del lignes[:-40]
                suivre(ligne)
        code = procede.wait()
    finally:
        garde.cancel()
    return code, lignes


class Atelier:
    """Reçoit les fichiers ajoutés depuis la page et conduit les calculs, un ajout à la fois."""

    def __init__(self, racine, lanceur=lancer_module, biblio=bibliotheques):
        self.racine = Path(racine)
        self.lanceur, self.biblio = lanceur, biblio
        self.verrou = threading.Lock()
        self.travail: dict | None = None
        self.fil: threading.Thread | None = None

    # ---- ce que la page affiche
    def possibles(self) -> dict:
        b = self.biblio()
        manque = [n for n in SOCLE if not b.get(n)]
        if manque:
            return {"ajout": False, "reference": False, "bibliotheques": b,
                    "raison": "Le Python qui a ouvert l'outil n'a pas " + " ni ".join("PyYAML" if n == "yaml" else n for n in manque)
                              + " : les calculs ne peuvent pas tourner. Ouvrir l'outil avec le Python du projet (dans le terminal de PyCharm : python scripts/serveur_local.py)."}
        return {"ajout": True, "reference": bool(b.get("scipy")), "bibliotheques": b, "raison": "",
                "raison_reference": "" if b.get("scipy") else "SciPy est absent de ce Python : une nouvelle matrice de référence ne peut pas être portée sur le réseau routier."}

    def etat(self) -> dict:
        possibles = self.possibles()
        fichiers = {}
        if possibles["ajout"]:
            try:
                fichiers = en_place(self.racine)
            except Exception as erreur:               # réglage illisible : dit, sans empêcher l'affichage
                possibles = dict(possibles, ajout=False, raison=f"Réglages illisibles : {erreur}")
        with self.verrou:
            travail = json.loads(json.dumps(self.travail)) if self.travail else None
        return {"possibles": possibles, "places": [{"cle": c, "libelle": l} for c, l in PLACES], "travail": travail,
                "emplacements": [dict(cle=c, place=e["place"], libelle=e["libelle"], extensions=list(e["extensions"]), aide=e["aide"], **fichiers.get(c, {}))
                                 for c, e in EMPLACEMENTS.items()]}

    def occupe(self) -> bool:
        with self.verrou:
            return bool(self.travail and self.travail["statut"] == "en_cours")

    # ---- réception d'un fichier
    def recevoir(self, emplacement: str, nom: str, flux, longueur: int, options: dict) -> dict:
        """Écrit le fichier reçu, le contrôle, le range et lance les calculs. Rend l'état du travail ; lève Refus sinon."""
        if emplacement not in EMPLACEMENTS:
            raise Refus("Emplacement inconnu.")
        possibles = self.possibles()
        if not possibles["ajout"]:
            raise Refus(possibles["raison"])
        reference = emplacement == "flowminder" and str(options.get("reference") or "") in ("1", "true", "oui")
        if reference and not possibles["reference"]:
            raise Refus(possibles["raison_reference"])
        if not 0 < longueur <= TAILLE_MAX:
            raise Refus("Fichier vide ou trop gros (2 Go au plus).")
        with self.verrou:
            if self.travail and self.travail["statut"] == "en_cours":
                raise Refus("Un ajout est déjà en cours : attendre la fin des calculs.")
            self.travail = {"statut": "en_cours", "emplacement": emplacement, "libelle": EMPLACEMENTS[emplacement]["libelle"], "fichier": nom_sur(nom),
                            "debut": time.time(), "fin": None, "message": "Réception du fichier…", "etapes": [], "reference": reference, "notes": []}
        attente = self.racine / "data" / "raw" / ".ajout"
        partiel = attente / f"{os.getpid()}-{int(time.time() * 1000)}.partiel"
        try:
            attente.mkdir(parents=True, exist_ok=True)
            for vieux in attente.glob("*.partiel"):       # reste d'un envoi interrompu ou d'un arrêt brutal : retiré au bout d'une heure
                try:
                    if time.time() - vieux.stat().st_mtime > 3600:
                        vieux.unlink()
                except OSError:
                    pass
            reste = longueur
            with open(partiel, "wb") as sortie:
                while reste > 0:
                    bloc = flux.read(min(1 << 20, reste))
                    if not bloc:
                        raise Refus("L'envoi du fichier s'est interrompu.")
                    sortie.write(bloc)
                    reste -= len(bloc)
            fiche = controler(self.racine, emplacement, partiel, nom, options)
            rangement = ranger(self.racine, emplacement, partiel, fiche)
        except BaseException as erreur:
            if partiel.exists():
                try:
                    partiel.unlink()
                except OSError:
                    pass
            message = str(erreur) if isinstance(erreur, Refus) else f"Le fichier n'a pas pu être reçu : {erreur}"
            self._clore("refuse", message)
            if isinstance(erreur, Refus):
                raise
            raise Refus(message) from erreur
        with self.verrou:
            self.travail.update(fichier=rangement["chemin"].name, range_dans="data/" + EMPLACEMENTS[emplacement]["dossier"], taille=fiche["taille"],
                                message="Fichier rangé. Calculs en cours…")
            if not rangement["nouveau"]:
                self.travail["notes"].append("Ce fichier était déjà en place : seuls les calculs sont relancés.")
            if rangement["deplace"]:
                self.travail["notes"].append(f"L'ancienne matrice du même nom est mise de côté dans data/raw/mobility/remplaces ({rangement['deplace'].name}).")
        self._journal(f"ajout {emplacement} : {rangement['chemin'].name} ({fiche['taille']} octets, sha256 {empreinte_fichier(rangement['chemin'])[:16]}…)"
                      + (" ; matrice de référence demandée" if reference else "") + ("" if rangement["nouveau"] else " ; déjà en place"))
        with self.verrou:
            recu = json.loads(json.dumps(self.travail))       # état rendu à la page : fichier rangé, calculs sur le point de partir
        self.fil = threading.Thread(target=self._conduire, args=(emplacement, rangement, reference), daemon=True)
        self.fil.start()
        return recu

    # ---- conduite des calculs
    def _journal(self, ligne: str) -> None:
        try:
            (self.racine / "logs").mkdir(exist_ok=True)
            with open(self.racine / "logs" / "ajouts.log", "a", encoding="utf-8") as journal:
                journal.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  {ligne}\n")
        except OSError:
            pass

    def _clore(self, statut: str, message: str) -> None:
        with self.verrou:
            if self.travail:
                self.travail.update(statut=statut, message=message, fin=time.time())
        self._journal(f"{statut} : {message}")

    def _chaine(self, cles) -> list:
        b = self.biblio()
        etapes = []
        for cle in cles:
            module, options, libelle, plus = ETAPES[cle]
            manque = [n for n in plus if not b.get(n)]
            etapes.append({"cle": cle, "libelle": libelle, "statut": "sautee" if manque and cle in FACULTATIVES else "attente",
                           "message": ("bibliothèque absente de ce Python : " + ", ".join(manque)) if manque else "", "duree": None})
        return etapes

    def _derouler(self, etapes: list, critiques) -> str | None:
        """Lance les étapes dans l'ordre. Rend la clé de l'étape critique en échec, ou None ; les autres échecs n'arrêtent pas la suite."""
        for etape in etapes:
            if etape["statut"] == "sautee":
                continue
            module, options, _, _ = ETAPES[etape["cle"]]
            debut = time.time()
            with self.verrou:
                etape["statut"] = "en_cours"
                self.travail["message"] = etape["libelle"] + "…"

            def suivre(ligne, etape=etape):
                with self.verrou:
                    etape["message"] = ligne[-300:]
            try:
                code, lignes = self.lanceur(self.racine, module, options, DELAIS.get(etape["cle"], 1800), suivre)
            except Exception as erreur:
                code, lignes = 1, [f"{type(erreur).__name__} : {erreur}"]
            with self.verrou:
                etape["duree"] = round(time.time() - debut, 1)
                etape["statut"] = "faite" if code == 0 else "echec"
                etape["message"] = "" if code == 0 else " | ".join(lignes[-3:])[-600:]
            self._journal(f"  étape {etape['cle']} : {'faite' if code == 0 else 'ÉCHEC'} en {etape['duree']} s" + ("" if code == 0 else " ; " + " | ".join(lignes[-3:])[-600:]))
            if code != 0 and etape["cle"] in critiques:
                return etape["cle"]
        return None

    def _conduire(self, emplacement: str, rangement: dict, reference: bool) -> None:
        regle = EMPLACEMENTS[emplacement]
        ancienne = None
        try:
            if reference:
                ancienne = changer_reference(self.racine, rangement["chemin"].name)
                self._journal(f"  matrice de référence : {ancienne[0]} -> {rangement['chemin'].name}")
            etapes = self._chaine(regle["chaine_reference"] if reference else regle["chaine"])
            with self.verrou:
                self.travail["etapes"] = etapes
            echec = self._derouler(etapes, regle["critiques_reference"] if reference else regle["critiques"])
            if echec is None:
                ratees = [e["libelle"] for e in etapes if e["statut"] == "echec"]
                sautees = [e["libelle"] for e in etapes if e["statut"] == "sautee"]
                with self.verrou:
                    if sautees:
                        self.travail["notes"].append("Étape(s) non lancée(s), leurs résultats ne sont pas mis à jour : " + " ; ".join(sautees) + ".")
                if ratees:
                    self._clore("reserve", "Fichier ajouté et page mise à jour, mais ces calculs ont échoué et gardent leurs anciens résultats : " + " ; ".join(ratees) + ".")
                else:
                    self._clore("termine", "Fichier ajouté, calculs refaits, page mise à jour.")
                return
            # ---- l'import du nouveau fichier a échoué : il est écarté et l'état précédent est rétabli
            raison = next(e["message"] for e in etapes if e["cle"] == echec)
            ecarte = None
            if not rangement["nouveau"] and ancienne is None:      # fichier déjà en place : rien à écarter, rien à rétablir
                self._clore("echec", "Les calculs ont échoué sur le fichier déjà en place ; la page n'est pas mise à jour. Raison : " + (raison or "erreur du calcul."))
                return
            if rangement["nouveau"]:
                ecarte = self.racine / "data" / "raw" / "ecartes" / f"{dt.datetime.now():%Y%m%d-%H%M%S}_{rangement['chemin'].name}"
                ecarte.parent.mkdir(parents=True, exist_ok=True)
                os.replace(rangement["chemin"], ecarte)
                if rangement["deplace"]:
                    os.replace(rangement["deplace"], rangement["chemin"])
            if ancienne is not None:
                changer_reference(self.racine, None, ancien=ancienne)
            retablir = [c for c in (regle["chaine_reference"] if reference else regle["chaine"]) if not (reference and c == "flow_assignment")]
            suite = self._chaine(retablir)
            for e in suite:
                e["libelle"] = "Rétablissement : " + e["libelle"]
            with self.verrou:
                self.travail["etapes"] = etapes + suite
            self._derouler(suite, ())
            ratees = [e["libelle"] for e in suite if e["statut"] == "echec"]
            self._clore("refuse", "Le fichier n'a pas pu être importé" + (f" ; il est écarté dans data/raw/ecartes ({ecarte.name})" if ecarte else "")
                        + (". Les données précédentes sont rétablies" if not ratees else ". Le rétablissement des données précédentes a lui-même échoué pour : " + " ; ".join(ratees))
                        + (" (matrice de référence remise)" if ancienne is not None else "") + ". Raison : " + (raison or "erreur du calcul."))
        except Exception as erreur:                   # imprévu : dit tel quel, rien n'est masqué
            self._clore("echec", f"Arrêt imprévu : {type(erreur).__name__} : {erreur}. Voir logs/ajouts.log.")
