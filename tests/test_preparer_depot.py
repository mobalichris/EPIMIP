"""Version pour le dépôt GitHub : la page, le code et (version statique) les chiffres de la page ; jamais une donnée brute, une clé ou un mot de passe."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import preparer_depot as depot

RACINE = Path(__file__).resolve().parents[1]
CLE = "AI" + "za" + "Sy" + "B" * 33                              # fabriquée ici : aucune vraie clé, et le motif n'est pas écrit en clair
JETON = "gh" + "p_" + "a1" * 20
ADRESSE = "postgresql+psycopg://emip:" + "%s" + "@localhost:5432/emip"                        # le mot de passe factice est ajouté à l'exécution
NUMERO = "09" + "91234567"                                        # numéro factice, assemblé ici
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 17                       # début d'une image PNG : assez pour le contrôle
LISTE = ('"MVE - Nom, post nom et prénom du cas ",MVE - N° Téléphone ,MVE-N-Numéro d’identification de l’alerte\n'
         "Fictif Alpha Bravo,%s,AL-2026-0001\nFictive Charlie Delta,,AL-2026-0002\n" % NUMERO)


def projet(tmp: Path) -> Path:
    """Petit projet factice : la page, du code, des chiffres préparés, et tout ce qui ne doit pas sortir."""
    racine = tmp / "EMIP projet"
    fichiers = {
        "README.md": "# EMIP\n", "requirements.txt": "pyyaml\n", ".gitignore": (RACINE / ".gitignore").read_text(encoding="utf-8"),
        ".env.example": "EMIP_DATABASE_URL=postgresql+psycopg://emip:CHANGEZ_MOI@localhost:5432/emip\n",
        "Ouvrir EMIP.command": "#!/bin/bash\n", "Partager EMIP.command": "#!/bin/bash\n", "index.html": "<html></html>\n",
        "app/index.html": "<html></html>\n", "app/emip.js": "var a = 1;\n", "app/emip.css": "p{}\n",
        "app/lib/d3.min.js": "d3\n", "app/carte_cles.exemple.js": 'window.EMIP_CLES = {\n  google: ""\n};\n',
        "app/assets/LISEZMOI.txt": "notice\n", "app/data/LISEZMOI.txt": "notice\n", "data/LISEZMOI.txt": "notice\n",
        "documentation/cahier_des_charges.md": "# Cahier\n",
        "config/provinces.yaml": "active: []\n", "config/unit_aliases.csv": "level,zone_name\n",
        "src/__init__.py": "", "src/module.py": "x = 1\n", "scripts/__init__.py": "", "scripts/preparer_depot.py": "# script\n",
        "tests/test_module.py": "def test_x():\n    assert True\n", "tests/render_page.cjs": "// rendu\n",
        # --- chiffres préparés pour la page : ne partent qu'avec la version statique
        "app/data/emip_data.js": 'window.EMIP_DATA = {"zones": [["Bunia", 12], ["Beni", 3]], "points": ["Poste Alpha"]};\n',
        "app/data/od/zone.js": 'window.EMIP_OD = window.EMIP_OD || {};\nwindow.EMIP_OD["z"] = {"p": [1, 2]};\n',
        "app/data/axes/axes.js": 'window.EMIP_AXES = {"v": 1, "l": [], "z": {}, "r": ["Lowa"]};\n',
        "app/data/axes/zone.js": 'window.EMIP_AXE = window.EMIP_AXE || {};\nwindow.EMIP_AXE["z"] = {"t": [1, 0, 0]};\n',
        "app/data/reseau/zone.js": 'window.EMIP_RESEAU = window.EMIP_RESEAU || {};\nwindow.EMIP_RESEAU["z"] = {"nom": "Bunia"};\n',
        "app/data/notes.txt": "CONTENU-IMPREVU\n", "app/data/reseau/index.json": '{"CONTENU-INDEX": 1}\n',
        # --- ce qui doit rester sur l'ordinateur
        ".env": "EMIP_DATABASE_URL=" + ADRESSE % "vraimotdepasse" + "\n",
        "app/carte_cles.js": 'window.EMIP_CLES = {\n  google: "%s"\n};\n' % CLE, "app/assets/google_logo.png": "CONTENU-IMAGE\n",
        "data/LISTE LINEAIRE ALERTE POE.xlsx.txt": "CONTENU-CLASSEUR\n", "data/raw/epidemiological/LINELIST_01012026.csv": LISTE,
        "data/friction.tif": "CONTENU-RASTER\n", "logs/import.log": "CONTENU-JOURNAL\n", "documentation/methodology.md": "CONTENU-RESULTATS\n",
        "documentation/architecture.md": "CONTENU-RESULTATS\n", "_a_supprimer/app.py": "CONTENU-ANCIEN\n", "collecte_donnees_mobilite.py": "CONTENU-ANCIEN\n",
        "src/__pycache__/module.cpython-313.pyc": "x", "src/classeur_oublie.xlsx": "CONTENU-CLASSEUR\n", "tests/essai.json": "CONTENU-PAGE\n",
    }
    for relatif, texte in fichiers.items():
        chemin = racine / relatif
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(texte, encoding="utf-8")
    (racine / "app/assets/embleme.png").write_bytes(PNG)                                             # l'emblème de l'en-tête : la seule image qui part
    os.chmod(racine / "Ouvrir EMIP.command", 0o755)
    return racine


CODE = sorted([
    "README.md", "requirements.txt", ".gitignore", ".env.example", "Ouvrir EMIP.command", "Partager EMIP.command", "index.html", "app/index.html",
    "app/emip.js", "app/emip.css", "app/lib/d3.min.js", "app/carte_cles.exemple.js", "app/assets/LISEZMOI.txt", "app/assets/embleme.png", "app/data/LISEZMOI.txt", "data/LISEZMOI.txt",
    "documentation/cahier_des_charges.md", "config/provinces.yaml", "config/unit_aliases.csv", "src/__init__.py", "src/module.py",
    "scripts/__init__.py", "scripts/preparer_depot.py", "tests/test_module.py", "tests/render_page.cjs",
])
CHIFFRES = ["app/data/emip_data.js", "app/data/axes/axes.js", "app/data/axes/zone.js", "app/data/od/zone.js", "app/data/reseau/zone.js"]      # dans l'ordre de lecture : le fichier principal, puis les dossiers
STATIQUE = sorted(CODE + CHIFFRES + [".nojekyll"])
JAMAIS = (CLE, "vraimotdepasse", "Fictif Alpha", NUMERO, "AL-2026-0001", "CONTENU-")


def tout(sortie: Path) -> str:
    return b"".join((sortie / r).read_bytes() for r in depot._contenu(sortie)).decode("utf-8", errors="replace")


def git_prend(dossier: Path, chemin: str) -> bool:
    code = subprocess.run(["git", "check-ignore", "-q", "--no-index", chemin], cwd=dossier, capture_output=True).returncode
    assert code in (0, 1), f"git check-ignore a échoué pour {chemin}"
    return code == 1


def test_version_statique_la_page_part_avec_ses_chiffres(tmp_path):
    racine = projet(tmp_path)
    bilan = depot.preparer(racine)                                                                    # par défaut : la version statique (décision du 19/12/2026)
    sortie = tmp_path / "EPIMIP"
    assert bilan["sortie"] == sortie.resolve() and bilan["ecrit"] and bilan["chiffres"] and not bilan["bloquants"] and not bilan["suspects"]
    assert bilan["copies"] == STATIQUE and depot._contenu(sortie) == STATIQUE and bilan["donnees"] == CHIFFRES    # rien d'autre dans le dossier écrit
    for relatif in CHIFFRES + ["src/module.py", "index.html", "app/assets/embleme.png"]:
        assert (sortie / relatif).read_bytes() == (racine / relatif).read_bytes()
    assert (sortie / ".nojekyll").read_bytes() == b"" and os.access(sortie / "Ouvrir EMIP.command", os.X_OK)
    for interdit in JAMAIS:                                                                           # ni donnée brute, ni clé, ni mot de passe, ni nom, ni téléphone
        assert interdit not in tout(sortie)
    assert 'google: ""' in (sortie / "app/carte_cles.exemple.js").read_text(encoding="utf-8") and not (sortie / "app/carte_cles.js").exists()
    # le contrôle des listes nominatives a tourné et n'a rien retrouvé
    c = bilan["controle"]
    assert c["fait"] and c["releves"] == {"noms": 2, "telephones": 1, "identifiants": 2} and c["retrouves"] == {"noms": 0, "telephones": 0, "identifiants": 0}
    # compte rendu : les chiffres publiés sont dits, ce qui reste est nommé, les fichiers imprévus sont signalés sans bloquer
    assert [c for c, _ in bilan["laisses"]] == ["data", "logs", ".env", "app/carte_cles.js", "app/assets", "documentation/methodology.md",
                                               "documentation/architecture.md", "_a_supprimer", "collecte_donnees_mobilite.py"]
    assert sorted(c for c, _, bloquant in bilan["refuses"] if not bloquant) == ["app/data/notes.txt", "src/classeur_oublie.xlsx", "tests/essai.json"]
    texte = depot.compte_rendu(bilan)
    assert "Version statique" in texte and "31 fichiers" in texte and "PUBLIÉS avec la version : 5 fichiers" in texte
    assert "aucun dans les 5 fichiers de données de la page" in texte and "aucune donnée brute, aucune clé, aucun mot de passe" in texte
    assert all(interdit not in texte for interdit in JAMAIS)
    # le projet n'a pas bougé
    assert (racine / "app/carte_cles.js").read_text(encoding="utf-8").count(CLE) == 1 and (racine / "data/friction.tif").exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="git absent")
def test_version_statique_git_prend_les_chiffres_mais_rien_de_brut(tmp_path):
    racine = projet(tmp_path)
    depot.preparer(racine)
    sortie = tmp_path / "EPIMIP"
    if subprocess.run(["git", "init", "-q"], cwd=sortie, capture_output=True).returncode != 0:
        pytest.skip("git init impossible ici")
    assert all(git_prend(sortie, c) for c in STATIQUE)                                                # « git add . » prend toute la version, chiffres compris
    assert not any(git_prend(sortie, c) for c in (".env", "app/carte_cles.js", "data/LINELIST_16122026.csv", "data/classeur.xlsx", "logs/import.log",
                                                    "app/assets/google_logo.png", "app/assets/autre.png", "ailleurs/export.csv", "documentation/methodology.md"))


def test_version_sans_chiffres_seul_le_code_part(tmp_path):
    racine = projet(tmp_path)
    bilan = depot.preparer(racine, chiffres=False)
    sortie = tmp_path / "EPIMIP"
    assert bilan["ecrit"] and not bilan["chiffres"] and bilan["copies"] == CODE and depot._contenu(sortie) == CODE and bilan["donnees"] == [] and bilan["controle"] is None
    assert (sortie / ".gitignore").read_bytes() == (racine / ".gitignore").read_bytes()
    for interdit in JAMAIS + ("window.EMIP_DATA", "EMIP_OD", "EMIP_RESEAU"):
        assert interdit not in tout(sortie)
    assert "app/data" in [c for c, _ in bilan["laisses"]]
    texte = depot.compte_rendu(bilan)
    assert "Version sans chiffres (code seul)" in texte and "25 fichiers" in texte and "PUBLIÉS" not in texte
    # une version statique écrite auparavant au même endroit : ses chiffres sont signalés, pas supprimés
    depot.preparer(racine)
    bilan = depot.preparer(racine, chiffres=False)
    assert bilan["en_trop"] == sorted(CHIFFRES + [".nojekyll"]) and sorted(c for c, _ in bilan["suspects"]) == sorted(CHIFFRES) and (sortie / CHIFFRES[0]).exists()


@pytest.mark.parametrize("contenu, raison", [
    ('window.EMIP_DATA = {"alertes": [["Fictif Alpha Bravo", 34]]};\n', "des valeurs des listes nominatives y sont retrouvées (détail ci-dessous)"),
    ('window.EMIP_DATA = {"alertes": [["FICTIVE  Charlie-Delta", 34]]};\n', "des valeurs des listes nominatives y sont retrouvées (détail ci-dessous)"),
    ('window.EMIP_DATA = {"alertes": [["al-2026-0002", 34]]};\n', "des valeurs des listes nominatives y sont retrouvées (détail ci-dessous)"),
    ('window.EMIP_DATA = {"contact": "appeler le %s"};\n' % NUMERO, "contient ce qui ressemble à un numéro de téléphone"),
    ('window.EMIP_DATA = {"colonnes": ["Nom, post nom et prénom"]};\n', "contient un intitulé de colonne nominative (nom, téléphone, adresse)"),
    ('var x = {"zones": []};\n', "ne commence pas comme un fichier de données de la page"),
    ('window.EMIP_DATA = {"cle": "%s"};\n' % CLE, "contient ce qui ressemble à une clé Google"),
])
def test_version_statique_une_fuite_dans_les_chiffres_arrete_tout(tmp_path, contenu, raison):
    racine = projet(tmp_path)
    (racine / "app/data/emip_data.js").write_text(contenu, encoding="utf-8")
    bilan = depot.preparer(racine)
    assert [r for _, r in bilan["bloquants"]] == [raison] and not bilan["ecrit"] and not (tmp_path / "EPIMIP").exists()
    texte = depot.compte_rendu(bilan)
    assert texte.startswith("Version non écrite") and all(interdit not in texte for interdit in JAMAIS + ("Charlie", "al-2026"))   # le compte rendu ne répète aucune valeur
    assert depot.preparer(racine, chiffres=False)["ecrit"]                                           # la version sans chiffres reste possible


def test_version_statique_sans_donnees_preparees_ou_sans_controle(tmp_path, monkeypatch):
    racine = projet(tmp_path)
    (racine / "app/data/emip_data.js").unlink()
    bilan = depot.preparer(racine)
    assert bilan["bloquants"] == [("app/data/emip_data.js", "absent : lancer d'abord python -m src.monitoring.dashboard_export")] and not bilan["ecrit"]
    racine = projet(tmp_path / "b")
    faux = {"fait": False, "raison": "bibliothèque absente (pandas) : lancer la commande avec le Python du projet", "retrouves": {}, "phrase": "Contrôle … NON FAIT"}
    monkeypatch.setattr(depot, "_controle_des_noms", lambda r: dict(faux))
    bilan = depot.preparer(racine)                                                                    # sans contrôle des noms, aucun chiffre ne part
    assert [c for c, _ in bilan["bloquants"]] == ["app/data/"] and "n'a pas pu tourner" in bilan["bloquants"][0][1] and not (tmp_path / "b" / "EPIMIP").exists()
    monkeypatch.undo()
    for liste in (racine / "data").rglob("LINELIST_*.csv"):                                          # un clone sans liste nominative : rien à chercher, la version s'écrit et le dit
        liste.unlink()
    bilan = depot.preparer(racine)
    assert bilan["ecrit"] and not bilan["controle"]["fait"] and "NON FAIT (aucune liste nominative trouvée dans data/)" in depot.compte_rendu(bilan)


def test_relance_sans_rien_effacer_et_signale_ce_qui_traine(tmp_path):
    racine = projet(tmp_path)
    sortie = tmp_path / "EPIMIP"
    depot.preparer(racine)
    (sortie / "LICENSE").write_text("Licence\n", encoding="utf-8")                                   # ajoutée sur GitHub : signalée, pas suspecte
    (sortie / "export_cas.xlsx").write_text("classeur\n", encoding="utf-8")                          # resté d'un essai : suspect
    (sortie / "app/carte_cles.js").write_text('window.EMIP_CLES = { google: "%s" };\n' % CLE, encoding="utf-8")
    (sortie / "app/data/od/ancienne.js").write_text('window.EMIP_OD = window.EMIP_OD || {};\n', encoding="utf-8")   # zone d'une version précédente : signalée, pas suspecte
    (sortie / ".git").mkdir()
    (sortie / ".git/config").write_text("[core]\n", encoding="utf-8")
    (racine / "src/module.py").write_text("x = 2\n", encoding="utf-8")
    (racine / "app/data/emip_data.js").write_text('window.EMIP_DATA = {"zones": [["Bunia", 13]]};\n', encoding="utf-8")
    bilan = depot.preparer(racine)
    assert bilan["ecrits"] == ["src/module.py", "app/data/emip_data.js"]                              # seuls les fichiers modifiés sont réécrits
    assert bilan["en_trop"] == ["LICENSE", "app/carte_cles.js", "app/data/od/ancienne.js", "export_cas.xlsx"]      # l'historique git n'est pas parcouru
    assert dict(bilan["suspects"]) == {"app/carte_cles.js": "emplacement réservé aux données ou aux secrets", "export_cas.xlsx": "fichier de données"}
    assert (sortie / "LICENSE").exists() and (sortie / "export_cas.xlsx").exists()                   # rien n'est supprimé
    texte = depot.compte_rendu(bilan)
    assert "ATTENTION" in texte and "export_cas.xlsx : fichier de données" in texte and "aucune donnée brute, aucune clé" not in texte


@pytest.mark.parametrize("relatif, contenu, raison", [
    ("src/module.py", 'CLE = "%s"\n' % CLE, "contient ce qui ressemble à une clé Google"),
    ("app/emip.js", "var jeton = '%s';\n" % JETON, "contient ce qui ressemble à un jeton GitHub"),
    ("config/provinces.yaml", "base: " + ADRESSE % "secret123" + "\n", "contient une adresse de base de données avec un mot de passe"),
    ("scripts/preparer_depot.py", "-----BEGIN " + "RSA PRIVATE KEY-----\n", "contient ce qui ressemble à une clé privée"),
    ("app/carte_cles.exemple.js", 'window.EMIP_CLES = {\n  google: "une-cle"\n};\n', "le modèle des clés n'est pas vide"),
    ("app/emip.js", "x" * (depot.TAILLE_MAX + 1), "fichier trop gros pour du code (1,0 Mo)"),
])
def test_un_secret_dans_le_code_arrete_tout(tmp_path, relatif, contenu, raison):
    racine = projet(tmp_path)
    (racine / relatif).write_text(contenu, encoding="utf-8")
    for chiffres in (True, False):
        bilan = depot.preparer(racine, chiffres=chiffres)
        assert bilan["bloquants"] == [(relatif, raison)] and not bilan["ecrit"]
        assert not (tmp_path / "EPIMIP").exists()                                                     # rien n'est écrit, pas même les autres fichiers
        texte = depot.compte_rendu(bilan)
        assert texte.startswith("Version non écrite") and relatif in texte and CLE not in texte and JETON not in texte


def test_seul_l_embleme_part_comme_image(tmp_path):
    racine = projet(tmp_path)
    (racine / "app/assets/embleme.png").write_text("ceci n'est pas une image", encoding="utf-8")
    bilan = depot.preparer(racine)
    assert bilan["bloquants"] == [("app/assets/embleme.png", "n'est pas une image PNG")] and not (tmp_path / "EPIMIP").exists()
    (racine / "app/assets/embleme.png").unlink()                                                     # sans emblème : la version s'écrit, l'en-tête sera sans image
    bilan = depot.preparer(racine)
    assert bilan["ecrit"] and "app/assets/embleme.png" not in bilan["copies"] and not (tmp_path / "EPIMIP/app/assets/embleme.png").exists()
    assert depot.controler_image("app/assets/google_logo.png", PNG) == "image non prévue dans le dépôt"
    assert depot.controler_image("app/assets/embleme.png", PNG, taille=depot.TAILLE_MAX_IMAGE + 1).startswith("image trop grosse")
    (tmp_path / "EPIMIP/app/assets/google_logo.png").write_bytes(PNG)                                # une autre image restée dans le dossier de sortie : signalée
    bilan = depot.preparer(racine)
    assert bilan["en_trop"] == ["app/assets/google_logo.png"] and [c for c, _ in bilan["suspects"]] == ["app/assets/google_logo.png"]


def test_fichier_binaire_ou_lien_refuse(tmp_path):
    racine = projet(tmp_path)
    (racine / "src/module.py").write_bytes(b"PK\x03\x04\x00\x00classeur renomme")
    (racine / "tests/test_module.py").unlink()
    os.symlink(racine / "data/raw/epidemiological/LINELIST_01012026.csv", racine / "tests/test_module.py")   # un lien vers la liste linéaire
    (racine / "app/data/od/zone.js").unlink()
    os.symlink(racine / "data/raw/epidemiological/LINELIST_01012026.csv", racine / "app/data/od/zone.js")    # même ruse dans les chiffres de la page
    bilan = depot.preparer(racine)
    assert dict(bilan["bloquants"]) == {"src/module.py": "n'est pas un fichier texte", "tests/test_module.py": "lien vers un autre emplacement",
                                        "app/data/od/zone.js": "lien vers un autre emplacement"}
    assert not (tmp_path / "EPIMIP").exists()


def test_emplacements_interdits_meme_nommes(monkeypatch, tmp_path):
    racine = projet(tmp_path)
    monkeypatch.setattr(depot, "FICHIERS", depot.FICHIERS + ("app/carte_cles.js", ".env", "app/data/emip_data.js", "data/raw/epidemiological/LINELIST_01012026.csv"))
    bilan = depot.preparer(racine, chiffres=False)
    assert sorted(c for c, _ in bilan["bloquants"]) == [".env", "app/carte_cles.js", "app/data/emip_data.js", "data/raw/epidemiological/LINELIST_01012026.csv"]
    assert {r for _, r in bilan["bloquants"]} == {"emplacement réservé aux données ou aux secrets"} and not bilan["ecrit"]
    # même dans la version statique, seuls les fichiers de la page passent : jamais data/, jamais un autre nom dans app/data/
    for chemin in ("data/raw/epidemiological/LINELIST_01012026.csv", "app/data/alertes.csv", "app/data/od/../../carte_cles.js", "app/data/emip_data.js.bak", "app/carte_cles.js", "logs/x.js"):
        assert depot.controler_chiffres(chemin, b"window.EMIP_DATA = {};") == "n'est pas un fichier de données de la page"
    assert depot.controler_chiffres("app/data/reseau/flux.js", b"window.EMIP_FLUX = {};") is None
    assert depot.controler_chiffres("app/data/reseau/flux.js", b"", taille=depot.TAILLE_MAX_CHIFFRES + 1).startswith("fichier trop gros pour GitHub")


def test_dossier_de_sortie_refuse(tmp_path):
    racine = projet(tmp_path)
    for mauvais in (racine, racine / "data" / "depot", tmp_path):                                    # le projet, un dossier du projet, un dossier qui le contient
        with pytest.raises(SystemExit):
            depot.preparer(racine, mauvais)
    autre = tmp_path / "Mes documents"
    autre.mkdir()
    (autre / "rapport.docx").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):                                                                  # dossier non vide qui n'est ni un clone ni une version EMIP
        depot.preparer(racine, autre)
    assert sorted(p.name for p in autre.iterdir()) == ["rapport.docx"]
    clone = tmp_path / "clone"
    (clone / ".git").mkdir(parents=True)
    (clone / "README.md").write_text("# EPIMIP\n", encoding="utf-8")                                 # dépôt créé avec un README : un clone est accepté
    bilan = depot.preparer(racine, clone)
    assert bilan["ecrit"] and (clone / "README.md").read_text(encoding="utf-8") == "# EMIP\n" and not bilan["en_trop"]


def test_liste_sans_ecrire(tmp_path):
    racine = projet(tmp_path)
    bilan = depot.preparer(racine, ecrire=False)
    assert bilan["copies"] == STATIQUE and not bilan["ecrit"] and not (tmp_path / "EPIMIP").exists()
    assert "Rien n'est écrit" in depot.compte_rendu(bilan)


def test_le_vrai_projet_passe_le_controle():
    """Le code du projet lui-même : rien de bloquant, aucun chemin de données, clé du modèle vide."""
    etat = depot.lister(RACINE)
    assert [(c, r) for c, r, bloquant in etat["refuses"] if bloquant] == []
    retenus = sorted(etat["retenus"])
    for attendu in ("app/emip.js", "app/assets/embleme.png", "index.html", "scripts/preparer_depot.py", "scripts/controle_confidentialite.py", "tests/test_preparer_depot.py", "Partager EMIP.command"):
        assert attendu in retenus
    for relatif in retenus:
        assert relatif in depot.NOTICES or not relatif.startswith(("data/", "app/data/", "logs/"))
        assert relatif not in (".env", "app/carte_cles.js", "documentation/methodology.md", "documentation/architecture.md")
    if "app/carte_cles.exemple.js" in etat["retenus"]:
        assert b'google: ""' in etat["retenus"]["app/carte_cles.exemple.js"]
    assert b"app/index.html" in etat["retenus"]["index.html"]                                        # la page d'entrée du site conduit à l'outil


@pytest.mark.skipif(shutil.which("git") is None, reason="git absent")
def test_gitignore_protege_le_dossier_du_projet(tmp_path):
    """Si git est lancé dans le dossier du projet lui-même, les données et les secrets restent ignorés."""
    shutil.copy(RACINE / ".gitignore", tmp_path / ".gitignore")
    if subprocess.run(["git", "init", "-q"], cwd=tmp_path, capture_output=True).returncode != 0:
        pytest.skip("git init impossible ici")
    ignores = ["data/LISTE LINEAIRE ALERTE POE.xlsx", "data/raw/epidemiological/LINELIST_16122026.csv", "data/processed/epidemiological/cas.parquet",
               "data/friction.tif", "data/outputs/resultats.json", "app/data/emip_data.js", "app/data/od/zone.js", "app/data/reseau/zone.js",
               "logs/import.log", "logs/environment_report.json", "logs/partage_acces.txt", ".env", "app/carte_cles.js", "app/assets/autre_image.png", "app/assets/google_logo.png",
               "_a_supprimer/app.py", "documentation/methodology.md", "documentation/architecture.md", "collecte_donnees_mobilite.py",
               "ailleurs/classeur.xlsx", "src/couche.gpkg", "export.csv", "src/__pycache__/a.pyc", ".DS_Store"]
    gardes = ["README.md", "index.html", "src/network/road_network.py", "config/unit_aliases.csv", "config/provinces.yaml", "data/LISEZMOI.txt", "app/data/LISEZMOI.txt",
              "app/assets/LISEZMOI.txt", "app/assets/embleme.png", "app/carte_cles.exemple.js", "app/emip.js", ".env.example", "tests/render_page.cjs", "Ouvrir EMIP.command", "Partager EMIP.command",
              "documentation/cahier_des_charges.md"]
    assert [c for c in ignores if git_prend(tmp_path, c)] == []
    assert [c for c in gardes if not git_prend(tmp_path, c)] == []
