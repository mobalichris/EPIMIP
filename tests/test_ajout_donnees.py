"""Ajout de données depuis l'outil local : contrôle du fichier, rangement sans rien écraser, calculs relancés, retour en arrière."""
import datetime as dt
import http.client
import io
import json
import shutil
import threading
import time
import zipfile
from pathlib import Path

import pytest

from scripts import ajout_donnees as A
from scripts import serveur_local as L

RACINE = Path(__file__).resolve().parents[1]
ENTETE = "Organisation unit name hierarchy,Date de rapportage,MVE - Classification finale du cas\n"
LISTE = (ENTETE + "RDC / Ituri / Bunia / Aire A,2026-12-01,CC\n").encode("utf-8")
MATRICE = b"zone,Bunia,Nizi\nBunia,0,120\nNizi,150,0\n"
TOUT = {"pandas": True, "yaml": True, "openpyxl": True, "scipy": True, "geopandas": True, "pyogrio": True}


def classeur(texte: str = "alertes") -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("xl/workbook.xml", f"<workbook>{texte}</workbook>")
    return tampon.getvalue()


def projet(tmp: Path) -> Path:
    racine = tmp / "projet"
    (racine / "config").mkdir(parents=True)
    for nom in ("epidemiology.yaml", "surveillance.yaml", "mobility.yaml"):
        shutil.copy(RACINE / "config" / nom, racine / "config" / nom)
    (racine / "data/raw/epidemiological").mkdir(parents=True)
    (racine / "data/raw/mobility").mkdir(parents=True)
    (racine / "data/raw/epidemiological/LINELIST_16122026.csv").write_bytes(LISTE)
    (racine / "data/LISTE LINEAIRE ALERTE POE.xlsx").write_bytes(classeur("ancien"))
    (racine / "data/raw/mobility/flowminder__outflow_202604__static.matrix (1).csv").write_bytes(MATRICE)
    (racine / "data/raw/mobility/flowminder__inflow__static.matrix.csv").write_bytes(MATRICE)
    return racine


class Lanceur:
    """Tient lieu des calculs : note les modules lancés, échoue pour ceux qu'on lui désigne."""

    def __init__(self, echecs=(), une_fois=False):
        self.echecs, self.une_fois, self.appels = set(echecs), une_fois, []

    def __call__(self, racine, module, options, delai, suivre):
        self.appels.append(module.rsplit(".", 1)[-1])
        suivre("ligne du calcul")
        if module.rsplit(".", 1)[-1] in self.echecs:
            if self.une_fois:
                self.echecs.discard(module.rsplit(".", 1)[-1])
            return 1, ["Traceback…", "ValueError : colonne illisible"]
        return 0, ["fait"]


def ajouter(atelier, emplacement, nom, contenu, **options):
    travail = atelier.recevoir(emplacement, nom, io.BytesIO(contenu), len(contenu), {k: str(v) for k, v in options.items()})
    atelier.fil.join(10)
    return travail, atelier.etat()["travail"]


# ------------------------------------------------------------------ état affiché
def test_etat_dit_ce_que_chaque_import_lit(tmp_path):
    racine = projet(tmp_path)
    etat = A.Atelier(racine, Lanceur(), lambda: TOUT).etat()
    assert [p["libelle"] for p in etat["places"]] == ["Épidémiologie", "Mobilité"] and etat["possibles"]["ajout"] and etat["possibles"]["reference"]
    e = {x["cle"]: x for x in etat["emplacements"]}
    assert [(x["cle"], x["place"]) for x in etat["emplacements"]] == [("linelist", "epidemiologie"), ("alertes_points", "epidemiologie"), ("flowminder", "mobilite")]
    assert e["linelist"]["actuel"]["nom"] == "LINELIST_16122026.csv" and e["linelist"]["actuel"]["date"] == "2026-12-16" and e["linelist"]["actuel"]["dossier"] == "data/raw/epidemiological"
    assert e["alertes_points"]["actuel"]["nom"] == "LISTE LINEAIRE ALERTE POE.xlsx" and e["alertes_points"]["actuel"]["dossier"] == "data"
    assert [(m["nom"].split("__")[1], m["sens"], m["mois"], m["reference"]) for m in e["flowminder"]["matrices"]] == [("inflow", "inflow", None, False), ("outflow_202604", "outflow", "2026-04", True)]
    assert etat["travail"] is None and "LISTE" not in json.dumps(etat).replace("LISTE LINEAIRE ALERTE POE.xlsx", "")       # des noms de fichiers, jamais leur contenu


def test_sans_pandas_aucun_ajout(tmp_path):
    racine = projet(tmp_path)
    atelier = A.Atelier(racine, Lanceur(), lambda: dict(TOUT, pandas=False))
    etat = atelier.etat()
    assert not etat["possibles"]["ajout"] and "pandas" in etat["possibles"]["raison"] and "Python du projet" in etat["possibles"]["raison"]
    with pytest.raises(A.Refus, match="pandas"):
        atelier.recevoir("linelist", "LINELIST_17122026.csv", io.BytesIO(LISTE), len(LISTE), {})
    assert sorted(p.name for p in (racine / "data/raw/epidemiological").iterdir()) == ["LINELIST_16122026.csv"]
    sans_scipy = A.Atelier(racine, Lanceur(), lambda: dict(TOUT, scipy=False))
    assert sans_scipy.etat()["possibles"]["ajout"] and not sans_scipy.etat()["possibles"]["reference"]
    with pytest.raises(A.Refus, match="SciPy"):
        sans_scipy.recevoir("flowminder", "flowminder__outflow_202611__static.matrix.csv", io.BytesIO(MATRICE), len(MATRICE), {"reference": "1"})


# ------------------------------------------------------------------ liste linéaire
def test_linelist_rangee_sous_sa_date_et_calculs_dans_l_ordre(tmp_path):
    racine = projet(tmp_path)
    lanceur = Lanceur()
    atelier = A.Atelier(racine, lanceur, lambda: TOUT)
    nouvelle = LISTE + b"RDC / Ituri / Nizi / Aire B,2026-12-18,CC\n"
    recu, fin = ajouter(atelier, "linelist", "export dhis2 (1).csv", nouvelle, date="2026-12-19")
    assert recu["statut"] == "en_cours" and fin["statut"] == "termine" and fin["fichier"] == "LINELIST_19122026.csv" and fin["range_dans"] == "data/raw/epidemiological"
    assert lanceur.appels == ["alerts_import", "risk_index", "risk_siting", "user_data_inventory", "dashboard_export"]
    assert [e["statut"] for e in fin["etapes"]] == ["faite"] * 5 and all(e["duree"] is not None for e in fin["etapes"])
    dossier = racine / "data/raw/epidemiological"
    assert sorted(p.name for p in dossier.iterdir()) == ["LINELIST_16122026.csv", "LINELIST_19122026.csv"]           # l'ancienne reste
    assert (dossier / "LINELIST_19122026.csv").read_bytes() == nouvelle and (dossier / "LINELIST_16122026.csv").read_bytes() == LISTE
    assert A.en_place(racine)["linelist"]["actuel"]["nom"] == "LINELIST_19122026.csv"                               # c'est elle que l'import lira
    assert not list((racine / "data/raw/.ajout").iterdir())                                                          # rien ne traîne
    import os
    vieux, recent = racine / "data/raw/.ajout/1-1.partiel", racine / "data/raw/.ajout/2-2.partiel"                   # restes d'envois interrompus
    vieux.write_bytes(b"x"); recent.write_bytes(b"x"); os.utime(vieux, (time.time() - 7200, time.time() - 7200))
    journal = (racine / "logs/ajouts.log").read_text(encoding="utf-8")
    assert "ajout linelist : LINELIST_19122026.csv" in journal and "étape alerts_import : faite" in journal and "Aire B" not in journal and "Ituri" not in journal
    # même date, contenu différent : rangée à côté, jamais par-dessus ; même contenu : rien de neuf, calculs relancés
    _, fin = ajouter(atelier, "linelist", "LINELIST_19122026.csv", nouvelle + b"RDC / Ituri / Nizi / Aire C,2026-12-19,CS\n")
    assert fin["fichier"] == "LINELIST_19122026_v2.csv" and A.date_du_nom(fin["fichier"]) == dt.date(2026, 12, 19)
    assert [p.name for p in (racine / "data/raw/.ajout").iterdir()] == ["2-2.partiel"]                               # le reste de plus d'une heure est retiré à l'ajout suivant
    assert A.en_place(racine)["linelist"]["actuel"]["nom"] == "LINELIST_19122026_v2.csv"
    _, fin = ajouter(atelier, "linelist", "LINELIST_19122026.csv", nouvelle)
    assert fin["statut"] == "termine" and fin["fichier"] == "LINELIST_19122026.csv" and "déjà en place" in fin["notes"][0]
    assert sorted(p.name for p in dossier.iterdir()) == ["LINELIST_16122026.csv", "LINELIST_19122026.csv", "LINELIST_19122026_v2.csv"]


@pytest.mark.parametrize("nom, contenu, options, raison", [
    ("LINELIST_19122026.xlsx", LISTE, {}, "attend un fichier .csv"),
    ("LINELIST_19122026.csv", b"", {}, "vide"),
    ("LINELIST_19122026.csv", b"zone,valeur\nBunia,3\n", {}, "ne ressemble pas à la liste linéaire"),
    ("LINELIST_19122026.csv", b"PK\x03\x04\x00\x00classeur renomme", {}, "n'est pas un fichier CSV"),
    ("export.csv", LISTE, {}, "Indiquer la date de l'export"),
    ("export.csv", LISTE, {"date": "2031-01-01"}, "dans le futur"),
])
def test_linelist_refusee_avant_tout_rangement(tmp_path, nom, contenu, options, raison):
    racine = projet(tmp_path)
    lanceur = Lanceur()
    atelier = A.Atelier(racine, lanceur, lambda: TOUT)
    if contenu:
        with pytest.raises(A.Refus, match=raison):
            atelier.recevoir("linelist", nom, io.BytesIO(contenu), len(contenu), options)
    else:
        with pytest.raises(A.Refus):
            atelier.recevoir("linelist", nom, io.BytesIO(contenu), 0, options)
    assert lanceur.appels == [] and (atelier.etat()["travail"] or {"statut": "refuse"})["statut"] == "refuse"
    assert sorted(p.name for p in (racine / "data/raw/epidemiological").iterdir()) == ["LINELIST_16122026.csv"]
    assert not (racine / "data/raw/.ajout").exists() or not list((racine / "data/raw/.ajout").iterdir())


def test_linelist_illisible_ecartee_et_donnees_precedentes_retablies(tmp_path):
    racine = projet(tmp_path)
    lanceur = Lanceur(echecs=["alerts_import"], une_fois=True)                                                       # l'import du nouveau fichier échoue
    atelier = A.Atelier(racine, lanceur, lambda: TOUT)
    _, fin = ajouter(atelier, "linelist", "LINELIST_19122026.csv", LISTE + b"ligne abimee\n")
    assert fin["statut"] == "refuse" and "écarté dans data/raw/ecartes" in fin["message"] and "données précédentes sont rétablies" in fin["message"] and "colonne illisible" in fin["message"]
    assert lanceur.appels == ["alerts_import", "alerts_import", "risk_index", "risk_siting", "user_data_inventory", "dashboard_export"]      # arrêt net, puis rétablissement complet
    assert sorted(p.name for p in (racine / "data/raw/epidemiological").iterdir()) == ["LINELIST_16122026.csv"]
    assert [p.name.split("_", 1)[1] for p in (racine / "data/raw/ecartes").iterdir()] == ["LINELIST_19122026.csv"]   # écarté, pas supprimé
    assert A.en_place(racine)["linelist"]["actuel"]["nom"] == "LINELIST_16122026.csv"
    assert [e["statut"] for e in fin["etapes"]] == ["echec", "attente", "attente", "attente", "attente", "faite", "faite", "faite", "faite", "faite"]
    assert all(e["libelle"].startswith("Rétablissement : ") for e in fin["etapes"][5:])


def test_calcul_derive_en_echec_la_page_est_mise_a_jour_et_le_dit(tmp_path):
    racine = projet(tmp_path)
    lanceur = Lanceur(echecs=["risk_index"])
    atelier = A.Atelier(racine, lanceur, lambda: dict(TOUT, geopandas=False))
    _, fin = ajouter(atelier, "linelist", "LINELIST_19122026.csv", LISTE + b"x,2026-12-19,CC\n")
    assert fin["statut"] == "reserve" and "Indices de risque" in fin["message"] and "anciens résultats" in fin["message"]
    assert lanceur.appels == ["alerts_import", "risk_index", "risk_siting", "dashboard_export"]                       # la suite tourne, l'inventaire est sauté
    assert [(e["cle"], e["statut"]) for e in fin["etapes"]] == [("alerts_import", "faite"), ("risk_index", "echec"), ("risk_siting", "faite"), ("inventaire", "sautee"), ("dashboard_export", "faite")]
    assert "Inventaire des fichiers fournis" in fin["notes"][-1] and (racine / "data/raw/epidemiological/LINELIST_19122026.csv").exists()


# ------------------------------------------------------------------ liste linéaire des points de contrôle
def test_classeur_des_points_range_la_ou_l_import_le_prend_d_abord(tmp_path):
    racine = projet(tmp_path)
    lanceur = Lanceur()
    atelier = A.Atelier(racine, lanceur, lambda: TOUT)
    _, fin = ajouter(atelier, "alertes_points", "alertes poe 19 dec.xlsx", classeur("nouveau"))
    assert fin["statut"] == "termine" and fin["fichier"] == "LISTE LINEAIRE ALERTE - alertes poe 19 dec.xlsx" and lanceur.appels == ["control_points", "user_data_inventory", "dashboard_export"]
    assert (racine / "data/LISTE LINEAIRE ALERTE POE.xlsx").read_bytes() == classeur("ancien")                       # l'ancien classeur n'a pas bougé
    en_place = A.en_place(racine)["alertes_points"]["actuel"]
    assert en_place["nom"] == fin["fichier"] and en_place["dossier"] == "data/raw/surveillance"
    with pytest.raises(A.Refus, match="classeur Excel"):
        atelier.recevoir("alertes_points", "LISTE LINEAIRE ALERTE POE.xlsx", io.BytesIO(b"pas un classeur"), 15, {})
    with pytest.raises(A.Refus, match="attend un fichier .xlsx"):
        atelier.recevoir("alertes_points", "LISTE LINEAIRE ALERTE POE.csv", io.BytesIO(LISTE), len(LISTE), {})
    assert A.en_place(racine)["alertes_points"]["actuel"]["nom"] == fin["fichier"]


# ------------------------------------------------------------------ matrices Flowminder
def test_matrice_ajoutee_sans_toucher_a_la_reference(tmp_path):
    racine = projet(tmp_path)
    reglage = (racine / "config/mobility.yaml").read_text(encoding="utf-8")
    lanceur = Lanceur()
    atelier = A.Atelier(racine, lanceur, lambda: TOUT)
    _, fin = ajouter(atelier, "flowminder", "flowminder__outflow_202611__static.matrix.csv", MATRICE + b"x\n")
    assert fin["statut"] == "termine" and not fin["reference"] and lanceur.appels == ["observed_flows", "hub_detection", "user_data_inventory", "dashboard_export"]
    assert (racine / "config/mobility.yaml").read_text(encoding="utf-8") == reglage
    assert [(m["mois"], m["reference"]) for m in A.en_place(racine)["flowminder"]["matrices"]] == [(None, False), ("2026-04", True), ("2026-11", False)]
    for nom, raison in (("matrice novembre.csv", "doit annoncer le sens"), ("flowminder__outflow__static.csv", "doit annoncer le sens"), ("flowminder__outflow_202611.xlsx", "attend un fichier .csv")):
        with pytest.raises(A.Refus, match=raison):
            atelier.recevoir("flowminder", nom, io.BytesIO(MATRICE), len(MATRICE), {})
    with pytest.raises(A.Refus, match="moins de trois colonnes"):
        atelier.recevoir("flowminder", "flowminder__outflow_202612__x.csv", io.BytesIO(b"zone,Bunia\nBunia,0\n"), 19, {})
    # même nom, autre contenu : l'ancienne matrice est mise de côté (deux matrices du même mois seraient lues toutes les deux)
    _, fin = ajouter(atelier, "flowminder", "flowminder__outflow_202611__static.matrix.csv", MATRICE + b"y\n")
    assert fin["statut"] == "termine" and "mise de côté" in fin["notes"][0]
    assert [p.name.split("_", 1)[1] for p in (racine / "data/raw/mobility/remplaces").iterdir()] == ["flowminder__outflow_202611__static.matrix.csv"]
    assert (racine / "data/raw/mobility/flowminder__outflow_202611__static.matrix.csv").read_bytes() == MATRICE + b"y\n"


def test_matrice_de_reference_calculs_longs_et_reglage(tmp_path):
    import yaml
    racine = projet(tmp_path)
    lanceur = Lanceur()
    atelier = A.Atelier(racine, lanceur, lambda: TOUT)
    _, fin = ajouter(atelier, "flowminder", "flowminder__outflow_202611__static.matrix.csv", MATRICE + b"x\n", reference=1)
    assert fin["statut"] == "termine" and fin["reference"]
    assert lanceur.appels == ["observed_flows", "flow_assignment", "hub_detection", "risk_index", "service_location", "risk_siting", "user_data_inventory", "dashboard_export"]
    ref = yaml.safe_load((racine / "config/mobility.yaml").read_text(encoding="utf-8"))["observed_flows"]["reference"]
    assert ref["file_contains"] == "flowminder__outflow_202611__static.matrix" and ref["period_label"].startswith("novembre 2026 (matrice choisie dans l'outil le ")
    assert [(m["mois"], m["reference"]) for m in A.en_place(racine)["flowminder"]["matrices"]] == [(None, False), ("2026-04", False), ("2026-11", True)]
    assert "matrice de référence : outflow_202604 -> flowminder__outflow_202611__static.matrix.csv" in (racine / "logs/ajouts.log").read_text(encoding="utf-8")


def test_matrice_de_reference_en_echec_tout_est_remis(tmp_path):
    racine = projet(tmp_path)
    reglage = (racine / "config/mobility.yaml").read_text(encoding="utf-8")
    lanceur = Lanceur(echecs=["flow_assignment"])
    atelier = A.Atelier(racine, lanceur, lambda: TOUT)
    _, fin = ajouter(atelier, "flowminder", "flowminder__outflow_202611__static.matrix.csv", MATRICE + b"x\n", reference=1)
    assert fin["statut"] == "refuse" and "matrice de référence remise" in fin["message"] and "données précédentes sont rétablies" in fin["message"]
    assert (racine / "config/mobility.yaml").read_text(encoding="utf-8") == reglage                                  # réglage rétabli à l'identique
    assert lanceur.appels == ["observed_flows", "flow_assignment", "observed_flows", "hub_detection", "risk_index", "service_location", "risk_siting", "user_data_inventory", "dashboard_export"]
    assert not (racine / "data/raw/mobility/flowminder__outflow_202611__static.matrix.csv").exists()
    assert [p.name.split("_", 1)[1] for p in (racine / "data/raw/ecartes").iterdir()] == ["flowminder__outflow_202611__static.matrix.csv"]
    assert [(m["mois"], m["reference"]) for m in A.en_place(racine)["flowminder"]["matrices"]] == [(None, False), ("2026-04", True)]


def test_un_seul_ajout_a_la_fois_et_noms_surs(tmp_path):
    racine = projet(tmp_path)
    barriere = threading.Event()

    def lent(racine_, module, options, delai, suivre):
        barriere.wait(5)
        return 0, []
    atelier = A.Atelier(racine, lent, lambda: TOUT)
    atelier.recevoir("alertes_points", "LISTE LINEAIRE ALERTE POE.xlsx", io.BytesIO(classeur("a")), len(classeur("a")), {})
    assert atelier.occupe() and atelier.etat()["travail"]["etapes"][0]["statut"] in ("en_cours", "attente")
    with pytest.raises(A.Refus, match="déjà en cours"):
        atelier.recevoir("linelist", "LINELIST_19122026.csv", io.BytesIO(LISTE), len(LISTE), {})
    barriere.set()
    atelier.fil.join(10)
    assert atelier.etat()["travail"]["statut"] == "termine" and not atelier.occupe()
    with pytest.raises(A.Refus, match="Emplacement inconnu"):
        atelier.recevoir("../config", "x.csv", io.BytesIO(b"x"), 1, {})
    assert A.nom_sur("../../etc/passwd.csv") == "passwd.csv" and A.nom_sur("C:\\Users\\x\\Liste (v2).CSV") == "Liste (v2).csv" and A.nom_sur("a/b/c\x00d;e.csv") == "c_d_e.csv"
    assert A.nom_sur(".cache.csv") == "cache.csv"                                                                    # jamais de fichier caché
    for mauvais in ("", "..", "/", " . "):
        with pytest.raises(A.Refus):
            A.nom_sur(mauvais)


# ------------------------------------------------------------------ par le lanceur local
def _demande(port, methode, chemin, corps=None, entetes=None):
    liaison = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        liaison.request(methode, chemin, body=corps, headers=entetes or {})
        reponse = liaison.getresponse()
        brut = reponse.read()
        return reponse.status, (json.loads(brut) if reponse.getheader("Content-Type", "").startswith("application/json") else brut)
    finally:
        liaison.close()


def test_le_lanceur_recoit_le_fichier_de_la_page_et_de_personne_d_autre(tmp_path):
    racine = projet(tmp_path)
    (racine / "app").mkdir()
    (racine / "app/index.html").write_text("<p>EMIP</p>", encoding="utf-8")
    lanceur = Lanceur()
    atelier = A.Atelier(racine, lanceur, lambda: TOUT)
    serveur = L.demarrer(racine / "app", range(8880, 8884), atelier=atelier)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        port = serveur.server_address[1]
        statut, etat = _demande(port, "GET", "/api/etat")
        assert statut == 200 and etat["possibles"]["ajout"] and len(etat["emplacements"]) == 3
        bon = {"X-EMIP-Ajout": "1", "Content-Type": "application/octet-stream", "Origin": f"http://127.0.0.1:{port}"}
        adresse = "/api/ajouter?emplacement=linelist&nom=LINELIST_19122026.csv&date=2026-12-19"
        nouvelle = LISTE + b"x,2026-12-19,CC\n"
        # un autre site ouvert dans le navigateur, un autre nom d'hôte, une demande sans l'en-tête de la page : rien
        for entetes in (dict(bon, Origin="https://exemple.org"), dict(bon, Host="exemple.org"), {k: v for k, v in bon.items() if k != "X-EMIP-Ajout"}):
            assert _demande(port, "POST", adresse, nouvelle, entetes)[0] == 404
        assert _demande(port, "GET", "/api/etat", entetes={"Host": "exemple.org"})[0] == 404 and _demande(port, "POST", "/api/autre", b"x", bon)[0] == 404
        assert lanceur.appels == [] and not (racine / "data/raw/epidemiological/LINELIST_19122026.csv").exists()
        # un fichier refusé : la raison revient à la page, rien n'est rangé
        statut, reponse = _demande(port, "POST", adresse, b"zone,valeur\nBunia,3\n", bon)
        assert statut == 400 and not reponse["ok"] and "ne ressemble pas à la liste linéaire" in reponse["message"]
        # la page de l'outil : reçu, rangé, calculé
        statut, reponse = _demande(port, "POST", adresse, nouvelle, bon)
        assert statut == 200 and reponse["ok"] and reponse["travail"]["statut"] == "en_cours"
        atelier.fil.join(10)
        fin = _demande(port, "GET", "/api/etat")[1]["travail"]
        assert fin["statut"] == "termine" and fin["fichier"] == "LINELIST_19122026.csv" and (racine / "data/raw/epidemiological/LINELIST_19122026.csv").read_bytes() == nouvelle
        assert _demande(port, "GET", "/data/raw/epidemiological/LINELIST_19122026.csv")[0] == 404                   # le lanceur ne sert que app/
        assert _demande(port, "GET", "/../data/raw/epidemiological/LINELIST_19122026.csv")[0] == 404
    finally:
        serveur.shutdown()
        serveur.server_close()
    sans = L.demarrer(racine / "app", range(8880, 8884))                                                            # lanceur sans atelier : rien de proposé
    threading.Thread(target=sans.serve_forever, daemon=True).start()
    try:
        assert _demande(sans.server_address[1], "GET", "/api/etat")[0] == 404
    finally:
        sans.shutdown()
        sans.server_close()


def test_en_partage_un_autre_appareil_ne_peut_rien_ajouter(tmp_path):
    racine = projet(tmp_path)
    (racine / "app").mkdir()
    (racine / "app/index.html").write_text("<p>EMIP</p>", encoding="utf-8")
    lanceur = Lanceur()
    code = "abcdefgh2345"
    serveur = L.demarrer(racine / "app", range(8885, 8889), partage=True, code=code, locaux=(), atelier=A.Atelier(racine, lanceur, lambda: TOUT))      # locaux=() : ce test est un autre appareil
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        port = serveur.server_address[1]
        entetes = {"X-EMIP-Ajout": "1", "Origin": f"http://127.0.0.1:{port}"}
        temoin = dict(entetes, Cookie=f"{L.TEMOIN}={code}")
        assert _demande(port, "GET", "/api/etat")[0] == 403 and _demande(port, "POST", "/api/ajouter?emplacement=linelist&nom=LINELIST_19122026.csv", LISTE, entetes)[0] == 403
        assert _demande(port, "GET", "/index.html", entetes={"Cookie": f"{L.TEMOIN}={code}"})[0] == 200           # il voit la page…
        assert _demande(port, "GET", "/api/etat", entetes=temoin)[0] == 404                                         # … mais ni l'état des fichiers, ni l'ajout
        assert _demande(port, "POST", "/api/ajouter?emplacement=linelist&nom=LINELIST_19122026.csv&date=2026-12-19", LISTE, temoin)[0] == 404
        assert lanceur.appels == [] and sorted(p.name for p in (racine / "data/raw/epidemiological").iterdir()) == ["LINELIST_16122026.csv"]
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_un_vrai_calcul_est_lance_dans_le_dossier_du_projet(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src/essai.py").write_text("import os, sys\nprint('dossier', os.path.basename(os.getcwd()))\nprint('options', sys.argv[1:])\nsys.exit(3 if '--echec' in sys.argv else 0)\n", encoding="utf-8")
    vues = []
    code, lignes = A.lancer_module(tmp_path, "src.essai", ("--no-open",), 30, vues.append)
    assert code == 0 and lignes == [f"dossier {tmp_path.name}", "options ['--no-open']"] and vues == lignes
    assert A.lancer_module(tmp_path, "src.essai", ("--echec",), 30, vues.append)[0] == 3
    (tmp_path / "src/lent.py").write_text("import time\nprint('debut', flush=True)\ntime.sleep(30)\n", encoding="utf-8")
    debut = time.time()
    code, lignes = A.lancer_module(tmp_path, "src.lent", (), 1.0, vues.append)                                        # délai dépassé : le calcul est arrêté
    assert code != 0 and lignes == ["debut"] and time.time() - debut < 10
