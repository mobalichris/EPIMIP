"""Version pour le dépôt GitHub : seul le code part, jamais une donnée, une clé ou un mot de passe."""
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


def projet(tmp: Path) -> Path:
    """Petit projet factice : du code, et tout ce qui ne doit pas sortir."""
    racine = tmp / "EMIP projet"
    fichiers = {
        "README.md": "# EMIP\n", "requirements.txt": "pyyaml\n", ".gitignore": (RACINE / ".gitignore").read_text(encoding="utf-8"),
        ".env.example": "EMIP_DATABASE_URL=postgresql+psycopg://emip:CHANGEZ_MOI@localhost:5432/emip\n",
        "Ouvrir EMIP.command": "#!/bin/bash\n", "app/index.html": "<html></html>\n", "app/emip.js": "var a = 1;\n", "app/emip.css": "p{}\n",
        "app/lib/d3.min.js": "d3\n", "app/carte_cles.exemple.js": 'window.EMIP_CLES = {\n  google: ""\n};\n',
        "app/assets/LISEZMOI.txt": "notice\n", "app/data/LISEZMOI.txt": "notice\n", "data/LISEZMOI.txt": "notice\n",
        "documentation/cahier_des_charges.md": "# Cahier\n",
        "config/provinces.yaml": "active: []\n", "config/unit_aliases.csv": "level,zone_name\n",
        "src/__init__.py": "", "src/module.py": "x = 1\n", "scripts/__init__.py": "", "scripts/preparer_depot.py": "# script\n",
        "tests/test_module.py": "def test_x():\n    assert True\n", "tests/render_page.cjs": "// rendu\n",
        # --- ce qui doit rester sur l'ordinateur
        ".env": "EMIP_DATABASE_URL=" + ADRESSE % "vraimotdepasse" + "\n",
        "app/carte_cles.js": 'window.EMIP_CLES = {\n  google: "%s"\n};\n' % CLE,
        "app/data/emip_data.js": "CONTENU-PAGE\n", "app/data/od/zone.js": "CONTENU-PAGE\n", "app/assets/embleme.png": "CONTENU-IMAGE\n",
        "data/LISTE LINEAIRE ALERTE POE.xlsx": "CONTENU-CLASSEUR\n", "data/raw/epidemiological/LINELIST.csv": "nom;age\nTESTEUR ALPHA;34\n",
        "data/friction.tif": "CONTENU-RASTER\n", "logs/import.log": "CONTENU-JOURNAL\n", "documentation/methodology.md": "CONTENU-RESULTATS\n",
        "documentation/architecture.md": "CONTENU-RESULTATS\n", "_a_supprimer/app.py": "CONTENU-ANCIEN\n", "collecte_donnees_mobilite.py": "CONTENU-ANCIEN\n",
        "src/__pycache__/module.cpython-313.pyc": "x", "src/classeur_oublie.xlsx": "CONTENU-CLASSEUR\n", "tests/essai.json": "CONTENU-PAGE\n",
    }
    for relatif, texte in fichiers.items():
        chemin = racine / relatif
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(texte, encoding="utf-8")
    os.chmod(racine / "Ouvrir EMIP.command", 0o755)
    return racine


ATTENDUS = sorted([
    "README.md", "requirements.txt", ".gitignore", ".env.example", "Ouvrir EMIP.command", "app/index.html", "app/emip.js", "app/emip.css",
    "app/lib/d3.min.js", "app/carte_cles.exemple.js", "app/assets/LISEZMOI.txt", "app/data/LISEZMOI.txt", "data/LISEZMOI.txt",
    "documentation/cahier_des_charges.md", "config/provinces.yaml", "config/unit_aliases.csv", "src/__init__.py", "src/module.py",
    "scripts/__init__.py", "scripts/preparer_depot.py", "tests/test_module.py", "tests/render_page.cjs",
])


def test_seul_le_code_part(tmp_path):
    racine = projet(tmp_path)
    bilan = depot.preparer(racine)
    sortie = tmp_path / "EPIMIP"
    assert bilan["sortie"] == sortie.resolve() and bilan["ecrit"] and not bilan["bloquants"] and not bilan["suspects"]
    assert bilan["copies"] == ATTENDUS and depot._contenu(sortie) == ATTENDUS                       # rien d'autre dans le dossier écrit
    assert (sortie / "src/module.py").read_bytes() == (racine / "src/module.py").read_bytes()
    assert os.access(sortie / "Ouvrir EMIP.command", os.X_OK)
    tout = b"".join((sortie / r).read_bytes() for r in ATTENDUS).decode("utf-8")
    for interdit in (CLE, "vraimotdepasse", "TESTEUR ALPHA", "CONTENU-"):
        assert interdit not in tout
    assert 'google: ""' in (sortie / "app/carte_cles.exemple.js").read_text(encoding="utf-8") and not (sortie / "app/carte_cles.js").exists()
    # compte rendu : ce qui reste est nommé, les fichiers imprévus des dossiers de code sont signalés sans bloquer
    laisses = [c for c, _ in bilan["laisses"]]
    assert laisses == ["data", "app/data", "logs", ".env", "app/carte_cles.js", "app/assets", "documentation/methodology.md",
                       "documentation/architecture.md", "_a_supprimer", "collecte_donnees_mobilite.py"]
    assert sorted(c for c, _, bloquant in bilan["refuses"] if not bloquant) == ["src/classeur_oublie.xlsx", "tests/essai.json"]
    texte = depot.compte_rendu(bilan)
    assert "22 fichiers" in texte and "aucune donnée, aucune clé, aucun mot de passe" in texte and "liste linéaire" in texte
    # le projet n'a pas bougé
    assert (racine / "app/carte_cles.js").read_text(encoding="utf-8").count(CLE) == 1 and (racine / "data/friction.tif").exists()


def test_relance_sans_rien_effacer_et_signale_ce_qui_traine(tmp_path):
    racine = projet(tmp_path)
    sortie = tmp_path / "EPIMIP"
    depot.preparer(racine)
    (sortie / "LICENSE").write_text("Licence\n", encoding="utf-8")                                   # ajoutée sur GitHub : signalée, pas suspecte
    (sortie / "export_cas.xlsx").write_text("classeur\n", encoding="utf-8")                          # resté d'un essai : suspect
    (sortie / "app/carte_cles.js").write_text('window.EMIP_CLES = { google: "%s" };\n' % CLE, encoding="utf-8")
    (sortie / ".git").mkdir()
    (sortie / ".git/config").write_text("[core]\n", encoding="utf-8")
    (racine / "src/module.py").write_text("x = 2\n", encoding="utf-8")
    bilan = depot.preparer(racine)
    assert bilan["ecrits"] == ["src/module.py"]                                                       # seul le fichier modifié est réécrit
    assert bilan["en_trop"] == ["LICENSE", "app/carte_cles.js", "export_cas.xlsx"]                    # l'historique git n'est pas parcouru
    assert dict(bilan["suspects"]) == {"app/carte_cles.js": "emplacement réservé aux données ou aux secrets", "export_cas.xlsx": "fichier de données"}
    assert (sortie / "LICENSE").exists() and (sortie / "export_cas.xlsx").exists()                   # rien n'est supprimé
    texte = depot.compte_rendu(bilan)
    assert "ATTENTION" in texte and "export_cas.xlsx : fichier de données" in texte and "aucune donnée, aucune clé" not in texte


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
    bilan = depot.preparer(racine)
    assert bilan["bloquants"] == [(relatif, raison)] and not bilan["ecrit"]
    assert not (tmp_path / "EPIMIP").exists()                                                         # rien n'est écrit, pas même les autres fichiers
    texte = depot.compte_rendu(bilan)
    assert texte.startswith("Version non écrite") and relatif in texte and CLE not in texte and JETON not in texte


def test_fichier_binaire_ou_lien_refuse(tmp_path):
    racine = projet(tmp_path)
    (racine / "src/module.py").write_bytes(b"PK\x03\x04\x00\x00classeur renomme")
    (racine / "tests/test_module.py").unlink()
    os.symlink(racine / "data/raw/epidemiological/LINELIST.csv", racine / "tests/test_module.py")   # un lien vers la liste linéaire
    bilan = depot.preparer(racine)
    assert dict(bilan["bloquants"]) == {"src/module.py": "n'est pas un fichier texte", "tests/test_module.py": "lien vers un autre emplacement"}
    assert not (tmp_path / "EPIMIP").exists()


def test_emplacements_interdits_meme_nommes(monkeypatch, tmp_path):
    racine = projet(tmp_path)
    monkeypatch.setattr(depot, "FICHIERS", depot.FICHIERS + ("app/carte_cles.js", ".env", "app/data/emip_data.js", "data/raw/epidemiological/LINELIST.csv"))
    bilan = depot.preparer(racine)
    assert sorted(c for c, _ in bilan["bloquants"]) == [".env", "app/carte_cles.js", "app/data/emip_data.js", "data/raw/epidemiological/LINELIST.csv"]
    assert {r for _, r in bilan["bloquants"]} == {"emplacement réservé aux données ou aux secrets"} and not bilan["ecrit"]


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


def test_liste_sans_ecrire(tmp_path, capsys):
    racine = projet(tmp_path)
    bilan = depot.preparer(racine, ecrire=False)
    assert bilan["copies"] == ATTENDUS and not bilan["ecrit"] and not (tmp_path / "EPIMIP").exists()
    assert "Rien n'est écrit" in depot.compte_rendu(bilan)


def test_le_vrai_projet_passe_le_controle():
    """Le code du projet lui-même : rien de bloquant, aucun chemin de données, clé du modèle vide."""
    etat = depot.lister(RACINE)
    assert [(c, r) for c, r, bloquant in etat["refuses"] if bloquant] == []
    retenus = sorted(etat["retenus"])
    assert "app/emip.js" in retenus and "scripts/preparer_depot.py" in retenus and "tests/test_preparer_depot.py" in retenus
    for relatif in retenus:
        assert relatif in depot.NOTICES or not relatif.startswith(("data/", "app/data/", "logs/"))
        assert relatif not in (".env", "app/carte_cles.js", "documentation/methodology.md", "documentation/architecture.md")
    if "app/carte_cles.exemple.js" in etat["retenus"]:
        assert b'google: ""' in etat["retenus"]["app/carte_cles.exemple.js"]


@pytest.mark.skipif(shutil.which("git") is None, reason="git absent")
def test_gitignore_protege_le_dossier_du_projet(tmp_path):
    """Si git est lancé dans le dossier du projet lui-même, les données et les secrets restent ignorés."""
    shutil.copy(RACINE / ".gitignore", tmp_path / ".gitignore")
    if subprocess.run(["git", "init", "-q"], cwd=tmp_path, capture_output=True).returncode != 0:
        pytest.skip("git init impossible ici")

    def ignore(chemin: str) -> bool:
        return subprocess.run(["git", "check-ignore", "-q", "--no-index", chemin], cwd=tmp_path, capture_output=True).returncode == 0

    ignores = ["data/LISTE LINEAIRE ALERTE POE.xlsx", "data/raw/epidemiological/LINELIST_16122026.csv", "data/processed/epidemiological/cas.parquet",
               "data/friction.tif", "data/outputs/resultats.json", "app/data/emip_data.js", "app/data/od/zone.js", "app/data/reseau/zone.js",
               "logs/import.log", "logs/environment_report.json", ".env", "app/carte_cles.js", "app/assets/embleme.png", "app/assets/google_logo.png",
               "_a_supprimer/app.py", "documentation/methodology.md", "documentation/architecture.md", "collecte_donnees_mobilite.py",
               "ailleurs/classeur.xlsx", "src/couche.gpkg", "export.csv", "src/__pycache__/a.pyc", ".DS_Store"]
    gardes = ["README.md", "src/network/road_network.py", "config/unit_aliases.csv", "config/provinces.yaml", "data/LISEZMOI.txt", "app/data/LISEZMOI.txt",
              "app/assets/LISEZMOI.txt", "app/carte_cles.exemple.js", "app/emip.js", ".env.example", "tests/render_page.cjs", "Ouvrir EMIP.command",
              "documentation/cahier_des_charges.md"]
    assert [c for c in ignores if not ignore(c)] == []
    assert [c for c in gardes if ignore(c)] == []
