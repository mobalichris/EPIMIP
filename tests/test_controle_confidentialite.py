"""Contrôle avant publication : les noms, téléphones et identifiants des listes nominatives sont cherchés dans les données de la page."""
from pathlib import Path

import pandas as pd
import pytest

from scripts import controle_confidentialite as C

NUMERO = "08" + "12345678"                                       # numéro factice, assemblé ici


def projet(tmp: Path, page: str) -> Path:
    racine = tmp / "projet"
    (racine / "data/raw/epidemiological").mkdir(parents=True)
    (racine / "data/processed/population").mkdir(parents=True)
    (racine / "app/data/reseau").mkdir(parents=True)
    (racine / "config").mkdir()
    pd.DataFrame({"MVE - Nom, post nom et prénom du cas ": ["Fictif Alpha Bravo", "FICTIVE Écho  Golf", "Hotel", "Kilo Etat Sud", "Non précisé", None],
                  "MVE - N° Téléphone ": ["+243 812 345 678", None, "12", None, None, None],
                  "MVE-N-Numéro d’identification de l’alerte": ["AL-2026-0001", "AL-2026-0002", "7", "2026-11-16", "16/11/2026", None],
                  "MVE - LAB - Nom Laboratoire": ["Laboratoire Central Fictif"] * 6,
                  "MVE-N-Nom de l’équipe / Investigateur ": ["Equipe Zoulou Fictive"] * 6}).to_csv(racine / "data/raw/epidemiological/LINELIST_01012026.csv", index=False)
    with pd.ExcelWriter(racine / "data/LISTE LINEAIRE ALERTE POE.xlsx") as classeur:              # en-têtes sur la troisième ligne, comme dans un classeur de terrain
        pd.DataFrame([["Liste des alertes", None, None], [None, None, None], ["N°", "Noms et post-noms", "Contact (téléphone)"],
                      [1, "Fictif India Juliett", NUMERO], [2, "Fictive Lima Mike", None]]).to_excel(classeur, sheet_name="ITURI", header=False, index=False)
    pd.DataFrame({"as_name": ["Kilo Etat Sud", "Bunia Cité"], "zs_name": ["Kilo", "Bunia"], "province_name": ["Ituri", "Ituri"]}).to_csv(racine / "data/processed/population/population_areas.csv", index=False)
    (racine / "config/surveillance.yaml").write_text('ages:\n  inconnu: "Âge non précisé"\n', encoding="utf-8")
    (racine / "app/data/emip_data.js").write_text(page, encoding="utf-8")
    (racine / "app/data/reseau/zone.js").write_text('window.EMIP_RESEAU = {"nom": "Kilo Etat Sud", "classes": ["living_street"]};', encoding="utf-8")
    return racine


def test_rien_de_nominatif_dans_la_page(tmp_path, capsys):
    racine = projet(tmp_path, 'window.EMIP_DATA = {"semaines": ["2026-11-16", "16/11/2026"], "zones": [["Bunia", 12], ["Kilo Etat Sud", 3]], "ages": [["Âge non précisé", 2]], "labo": "Laboratoire Central Fictif", "equipe": "Hotel"};')
    b = C.verifier(racine)
    assert b["fait"] and b["sources"] == ["LINELIST_01012026.csv", "LISTE LINEAIRE ALERTE POE.xlsx"] and b["fichiers_page"] == 2
    # noms de personnes à deux mots au moins (ni laboratoire, ni équipe), téléphones ramenés à leurs neuf derniers chiffres, identifiants d'au moins six signes ;
    # une date saisie dans la colonne de l'identifiant (elle coïncide avec une semaine de la page) n'est pas un identifiant
    assert b["releves"] == {"noms": 6, "telephones": 1, "identifiants": 2}
    # « Kilo Etat Sud » (aire de santé) et « Non précisé » (libellé du projet) figurent dans la colonne du nom : coïncidences, non comptées
    assert b["retrouves"] == {"noms": 0, "telephones": 0, "identifiants": 0} and b["coincidences"] == 2
    texte = C.phrase(b)
    assert "aucun dans les 2 fichiers de données de la page" in texte and "2 valeur(s) de la colonne du nom" in texte
    for valeur in ("Fictif", "Alpha", "India", NUMERO, "812", "AL-2026", "Kilo", "précisé"):       # le compte rendu ne répète aucune valeur
        assert valeur not in texte


@pytest.mark.parametrize("page, attendu", [
    ('window.EMIP_DATA = {"alertes": [["fictif alpha bravo", "M", 34]]};', {"noms": 1, "telephones": 0, "identifiants": 0}),
    ('window.EMIP_DATA = {"alertes": [["Mme Fictive ECHO-GOLF (Bunia)", 34]]};', {"noms": 1, "telephones": 0, "identifiants": 0}),      # casse, accents, tirets
    ('window.EMIP_DATA = {"note": "vu par Fictive Lima Mike"};', {"noms": 1, "telephones": 0, "identifiants": 0}),                       # nom venu du classeur des alertes
    ('window.EMIP_DATA = {"contact": "0812 345 678"};', {"noms": 0, "telephones": 1, "identifiants": 0}),                               # même numéro, autre écriture
    ('window.EMIP_DATA = {"contact": "%s"};' % NUMERO, {"noms": 0, "telephones": 1, "identifiants": 0}),
    ('window.EMIP_DATA = {"alertes": ["al-2026-0002"]};', {"noms": 0, "telephones": 0, "identifiants": 1}),
    ('window.EMIP_DATA = {"x": ["Fictif Alpha", "Bravo", "Hotel", "12", "7", 812345678]};', {"noms": 0, "telephones": 0, "identifiants": 0}),   # ni prénom seul, ni morceau, ni nombre hors texte
])
def test_valeur_nominative_retrouvee(tmp_path, page, attendu):
    b = C.verifier(projet(tmp_path, page))
    assert b["fait"] and b["retrouves"] == attendu
    texte = C.phrase(b)
    assert ("RETROUVÉS" in texte) == any(attendu.values())
    for valeur in ("Fictif", "Fictive", "Lima", NUMERO, "al-2026"):
        assert valeur not in texte


def test_sans_liste_nominative_le_controle_le_dit(tmp_path):
    racine = projet(tmp_path, "window.EMIP_DATA = {};")
    (racine / "data/raw/epidemiological/LINELIST_01012026.csv").unlink()
    (racine / "data/LISTE LINEAIRE ALERTE POE.xlsx").unlink()
    b = C.verifier(racine)
    assert not b["fait"] and "NON FAIT (aucune liste nominative trouvée dans data/)" in C.phrase(b)


def test_role_des_colonnes():
    roles = {e: C.role(e) for e in ("MVE - Nom, post nom et prénom du cas ", "107 - MVE - S4 - MA-1 - Nom du malade potentiel", "Noms et post-noms", "MVE - N° Téléphone ",
                                    "MVE-N-Numéro d’identification de l’alerte", "127c - MVE - S4 - MA-1 - Si Cas Ebola,  Numéro d'identification",
                                    "MVE - LAB - Nom Laboratoire", "MVE-N-Nom de l’équipe / Investigateur ", "Nom de la zone de santé", "Nom du PoC", "Date de rapportage ")}
    assert list(roles.values()) == ["noms", "noms", "noms", "telephones", "identifiants", "identifiants", None, None, None, None, None]
