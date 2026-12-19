"""Inventaire des données fournies : structure, confidentialité, rattachement géographique."""
import json

import numpy as np
import pandas as pd
import pytest

from src.ingestion import user_data_inventory as inv
from src.utils.config import build_registry, build_settings

REGISTRE = build_registry({"country": {"iso3": "COD"}, "provinces": [
    {"name": "Ituri", "iso": "CD-IT", "active": True},
    {"name": "Nord-Kivu", "iso": "CD-NK", "active": True, "aliases": ["North Kivu"]},
    {"name": "Bas-Uele", "iso": "CD-BU", "active": True},
    {"name": "Nord-Ubangi", "iso": "CD-NU", "active": True},
    {"name": "Kinshasa", "iso": "CD-KN", "active": False}]})

ZONES = pd.DataFrame({
    "name": ["Beni", "Oicha", "Nia-Nia", "Bili", "Bili", "Gombe", "Lubunga", "Lubunga"],
    "province_name": ["Nord-Kivu", "Nord-Kivu", "Ituri", "Bas-Uele", "Nord-Ubangi", "Kinshasa", "Tshopo", "Kasaï-Central"],
    "in_study_area": [True, True, True, True, True, False, False, False]})


# ---------------------------------------------------------------- noms de colonnes

def test_niveau_geographique_et_colonnes_sensibles():
    assert inv.geographic_level("Zone de santé de résidence") == "health_zone"
    assert inv.geographic_level("ZS_notif") == "health_zone" and inv.geographic_level("AS") == "health_area"
    assert inv.geographic_level("Aire_de_Sante") == "health_area"        # « santé » ne suffit pas à dire « zone »
    assert inv.geographic_level("Province") == "province" and inv.geographic_level("Classification") is None
    for nom in ("Nom et postnom", "N° téléphone", "Adresse", "ID_patient", "Latitude", "epid", "Commentaires"):
        assert inv.is_sensitive(nom), nom
    for nom in ("Sexe", "Age", "Classification", "Date_notification", "Numero_semaine", "Statut"):
        assert not inv.is_sensitive(nom), nom


def test_colonnes_reelles_de_la_liste_des_alertes():
    # noms relevés dans l'export du 16/12/2026
    sensibles = ["MVE-N-Numéro d’identification de l’alerte", "MVE - Nom, post nom et prénom du cas ",
                 "MVE - Adresse complète (Village/Rue n°/Quartier/AS/ZS)", "MVE - N° Téléphone ",
                 "MVE-N-Nom de l’équipe / Investigateur ", "182.1 - MVE - S5 - Identifiant Labo",
                 "107 - MVE - S4 - MA-1 - Nom du malade potentiel",
                 "127c - MVE - S4 - MA-1 - Si Cas Ebola,  Numéro d'identification"]
    ouvertes = ["MVE-N-Sexe", "MVE-N-Source de l'alerte", "MVE-N Etat de santé actuel", "MVE-N Nature de l'Alerte",
                "MVE-N-Conclusion de l'alerte", "MVE - Classification finale du cas ", "Date de rapportage ",
                "MVE - Age(ans)", "Organisation unit name hierarchy", "MVE - DDS (Date de début des symptômes)",
                "106 - MVE - S4 - 1. Il y a-t-il eu contacts avec un malade Ebola, connu/suspect, ou simplement avec une personne malade?"]
    for nom in sensibles:
        assert inv.is_sensitive(nom), nom
    for nom in ouvertes:
        assert not inv.is_sensitive(nom), nom
    assert inv.geographic_level("MVE - S1 -  Lieu de Résidence Permanente : Aire de Santé") == "health_area"
    # une adresse cite l'aire et la zone : c'est du texte libre, pas une colonne de noms
    assert inv.geographic_level("MVE - Adresse complète (Village/Rue n°/Quartier/AS/ZS)") is None
    assert inv.geographic_level("MVE-N Etat de santé actuel") is None


def test_nom_d_unite_dhis2_nettoye():
    assert inv.clean_unit_name("nk Beni Zone de Santé") == "Beni"
    assert inv.clean_unit_name("it Nia-Nia Aire de Santé ") == "Nia-Nia"
    assert inv.clean_unit_name("nk Nord Kivu Province") == "Nord Kivu"
    assert inv.clean_unit_name("Beni") == "Beni" and inv.clean_unit_name("Aru Zone de Sante") == "Aru"


# ---------------------------------------------------------------- lecture et description

def test_lecture_point_virgule_et_encodage_windows(tmp_path):
    f = tmp_path / "liste.csv"
    f.write_bytes("Zone de santé;Âge;Issue\nBeni;34;Guéri\nOicha;;Décédé\n".encode("cp1252"))
    tableaux, lecture = inv.read_tables(f)
    df = tableaux[None]
    assert lecture["separator"] == ";" and lecture["encoding"] == "cp1252"
    assert list(df.columns) == ["Zone de santé", "Âge", "Issue"] and df.loc[0, "Issue"] == "Guéri"
    assert pd.isna(df.loc[1, "Âge"])                                     # une cellule vide reste manquante


def test_colonne_sensible_jamais_recopiee():
    noms = pd.Series(["Fictif Alpha"] * 8 + ["Fictif Bravo"] * 4, name="Nom et postnom")
    d = inv.profile_column(noms)
    assert d["values_hidden"] == "nom de colonne sensible" and "values" not in d
    assert d["filled"] == 12 and d["distinct"] == 2
    assert "Fictif" not in json.dumps(d, ensure_ascii=False)
    tel = inv.profile_column(pd.Series(["0000000001", "0000000002"], name="Téléphone"))
    assert "min" not in tel and "max" not in tel                         # pas d'étendue pour un numéro


def test_modalites_rares_masquees_dans_les_donnees_personnelles():
    s = pd.Series(["Confirmé"] * 9 + ["Probable"] * 6 + ["Suspect"] * 2 + ["  ", "NA", None], name="Classification")
    d = inv.profile_column(s, personal=True, min_count=5)
    assert d["values"] == {"Confirmé": 9, "Probable": 6}
    assert d["below_threshold"] == {"categories": 1, "rows": 2}
    assert d["filled"] == 17 and d["fill_rate"] == 0.85                  # vide et « NA » comptés manquants
    ouvert = inv.profile_column(s, personal=False)
    assert ouvert["values"]["Suspect"] == 2 and "below_threshold" not in ouvert


def test_nature_des_colonnes():
    dates = inv.profile_column(pd.Series(["12/05/2026", "03/06/2026", "28/04/2026", None], name="Date_debut"))
    assert dates["kind"] == "date" and dates["min"] == "2026-04-28" and dates["max"] == "2026-06-03"
    assert dates["date_reading"] == "jour_en_premier" and "values" not in dates
    iso = inv.profile_column(pd.Series(["2026-05-12", "2026-06-03 00:00:00"], name="Date_notification"))
    assert iso["kind"] == "date" and iso["date_reading"] == "iso" and iso["max"] == "2026-06-03"
    ages = inv.profile_column(pd.Series(["34", "2,5", "61", "inconnu"] + ["40"] * 30, name="Age"))
    assert ages["kind"] == "nombre" and ages["min"] == 2.5 and ages["max"] == 61 and ages["not_numeric"] == 1
    assert inv.profile_column(pd.Series([None, " "], name="Vide"))["kind"] == "vide"
    libre = inv.profile_column(pd.Series([f"profession {i}" for i in range(100)], name="Profession"))
    assert libre["values_hidden"] == "trop de modalités" and libre["kind"] == "texte"


def test_dates_comptees_par_mois_et_numeros_sans_etendue():
    dates = pd.Series(["2026-03-02"] * 6 + ["2026-03-20"] * 2 + ["2026-04-01"] * 5 + ["2026-07-09"] * 2, name="Date de rapportage")
    d = inv.profile_column(dates, personal=True, min_count=5)
    assert d["months"] == {"2026-03": 8, "2026-04": 5} and d["months_below_threshold"] == {"months": 1, "rows": 2}
    assert inv.profile_column(dates, personal=False)["months"]["2026-07"] == 2
    # un grand nombre sans nom révélateur (numéro de dossier, de téléphone) : pas de minimum ni de maximum
    dossier = inv.profile_column(pd.Series(["820001234", "820004321", "820009999"], name="Dossier"))
    assert dossier["kind"] == "nombre" and "min" not in dossier and "extent_hidden" in dossier
    assert inv.profile_column(pd.Series(["22.5", "31"], name="Valeur CT"))["max"] == 31


def test_tableau_lignes_en_double():
    df = pd.DataFrame({"Sexe": ["F", "F", "M"], "Age": ["3", "3", "40"]})
    t = inv.profile_table(df, personal=False)
    assert t["rows"] == 3 and t["duplicate_rows"] == 1 and [c["name"] for c in t["columns"]] == ["Sexe", "Age"]


# ---------------------------------------------------------------- matrices

def matrice():
    # colonnes dans un autre ordre que les lignes ; 15 = plus petite valeur publiée
    return pd.DataFrame({"nom": ["Beni", "Oicha", "Gombe"],
                         "Oicha": ["763", "0", "0"], "Beni": ["0", "685", "20"], "Gombe": ["15", "0", "0"]})


def test_matrice_reconnue_et_decrite():
    m = inv.matrix_profile(matrice())
    assert m["n_rows"] == 3 and m["labels_in_both"] == 3 and m["same_order"] is False
    assert m["positive_cells"] == 4 and m["zero_cells"] == 5 and m["empty_cells"] == 0
    assert m["min_positive"] == 15 and m["max"] == 763 and m["total"] == 1483 and m["all_integers"] is True
    assert m["diagonal_non_zero"] == 0 and m["symmetric"] is False       # diagonale lue par nom, pas par position
    marges = inv.matrix_margins(matrice())
    assert marges.loc["Beni"].to_dict() == {"row_total": 778.0, "column_total": 705.0}
    assert inv.matrix_profile(pd.DataFrame({"Zone": ["Beni", "Oicha"], "Cas": ["3", "4"], "Deces": ["1", "0"]})) is None


def test_sens_et_mois_lus_dans_le_nom_du_fichier():
    assert inv.export_name_info("flowminder__outflow_202604__static.matrix (1).csv") == {
        "declared_direction": "outflow", "declared_period": "2026-04"}
    assert inv.export_name_info("flowminder__inflow__static.matrix.csv") == {
        "declared_direction": "inflow", "declared_period": None}
    assert inv.export_name_info("matrice_20261302.csv")["declared_period"] is None     # 13 n'est pas un mois


def test_matrice_cellules_vides_distinctes_des_zeros():
    df = matrice()
    df.loc[0, "Gombe"] = None
    df.loc[1, "Oicha"] = "x"
    m = inv.matrix_profile(df)
    assert m["empty_cells"] == 1 and m["not_numeric_cells"] == 1 and m["zero_cells"] == 4


# ---------------------------------------------------------------- rattachement géographique

def test_rapprochement_des_noms_de_zones():
    noms = pd.Series({"BENI": 40, " oïcha ": 12, "niania": 5, "Bili (Bas-Uele)": 3, "Gombe": 7,
                      "Lubunga": 2, "Lubunga (Tshopo)": 1, "Mungwalu": 6, "Oichaa": 1})
    b = inv.match_names(noms, ZONES)
    assert b["distinct"] == 9 and b["in_study_area"] == 4 and b["outside_study_area"] == 2
    assert b["ambiguous"] == [{"name": "Lubunga", "provinces": ["Kasaï-Central", "Tshopo"]}]
    assert b["unmatched"] == [{"name": "Mungwalu", "closest": None}, {"name": "Oichaa", "closest": "Oicha"}]
    assert b["unmatched_count"] == 2
    assert b["rows"] == {"in_study_area": 60, "outside_study_area": 8, "ambiguous": 2, "unmatched": 7}
    # zones de la zone d'étude absentes du fichier : l'autre Bili, pas celle que la parenthèse désigne
    assert b["study_units"] == {"expected": 5, "present": 4, "absent": ["Bili (Nord-Ubangi)"],
                                "absent_by_province": {"Nord-Ubangi": 1}}


def test_nom_ambigu_sans_precision():
    b = inv.match_names(pd.Series({"Bili": 4}), ZONES)
    assert b["ambiguous"] == [{"name": "Bili", "provinces": ["Bas-Uele", "Nord-Ubangi"]}] and b["in_study_area"] == 0
    assert b["study_units"]["present"] == 0                               # un nom ambigu ne compte pour aucune zone


def test_rapprochement_aires_et_provinces():
    aires = inv.match_existence(pd.Series({"Butsili": 10, "MABOLIO": 4, "Butsilli": 1}), ["Butsili", "Mabolio", "Ndindi"])
    assert aires["known"] == 2 and aires["unknown"] == 1 and aires["rows"] == {"known": 14, "unknown": 1}
    assert aires["unknown_examples"] == [{"name": "Butsilli", "closest": "Butsili"}]
    prov = inv.match_provinces(pd.Series({"NORD KIVU": 30, "North Kivu": 2, "Kinshasa": 1, "Kivu": 4}), REGISTRE)
    assert prov == {"active": {"Nord-Kivu": 32}, "inactive": {"Kinshasa": 1}, "unmatched": {"Kivu": 4}}


# ---------------------------------------------------------------- hiérarchie d'unités (export DHIS2)

AIRES = pd.DataFrame({"name": ["Butsili", "Mabolio", "Ndindi"], "zs_name": ["Beni", "Oicha", "Beni"],
                      "province_name": ["Nord-Kivu"] * 3})
CHEMINS = pd.Series(
    ["RDC / nk Nord Kivu Province / nk Beni Zone de Santé / nk Butsili Aire de Santé / nk Butsili Centre de Santé"] * 12
    + ["RDC / nk Nord Kivu Province / nk Oicha Zone de Santé / nk Mabolio Aire de Santé"] * 6
    + ["RDC / it Ituri Province / it Nia-Nia Zone de Santé / it Inconnue Aire de Santé / it Poste"] * 5
    + ["RDC / nk Nord Kivu Province / nk Beni Zone de Santé / nk Mabolio Aire de Santé / CS X"] * 2,
    name="Organisation unit name hierarchy")


def test_hierarchie_reconnue():
    assert inv.is_hierarchy(CHEMINS)
    assert not inv.is_hierarchy(pd.Series(["Beni", "Oicha / Mabolio"], name="Lieu"))
    assert not inv.is_hierarchy(CHEMINS.rename("Adresse complète"))        # jamais sur une colonne sensible


def test_hierarchie_decrite_niveau_par_niveau():
    h = inv.profile_hierarchy(CHEMINS, {"health_zone": ZONES, "health_area": AIRES}, REGISTRE, personal=True, min_count=5)
    assert h["rows"] == 25 and h["distinct_paths"] == 4 and h["depths"] == {"4": 6, "5": 19}
    pays, province, zone, aire, structure = h["levels"]
    assert pays["values"] == {"RDC": 25} and "reference" not in pays
    assert province["reference"] == "province" and province["matching"]["active"] == {"Nord-Kivu": 20, "Ituri": 5}
    assert zone["reference"] == "health_zone" and zone["matching"]["rows"]["in_study_area"] == 25
    assert zone["leading_codes"] == {"nk": 20, "it": 5} and zone["most_frequent_endings"] == {"de santé": 25}
    assert zone["values"]["nk Beni Zone de Santé"] == 14
    assert aire["reference"] == "health_area" and aire["share_of_rows_recognised"]["health_area"] == 0.8
    assert aire["matching"]["rows"] == {"known": 20, "unknown": 5}
    assert aire["matching"]["unknown_examples"] == [{"name": "Inconnue", "closest": None}]
    assert structure["rows"] == 19 and "reference" not in structure
    assert structure["values"] == {"nk Butsili Centre de Santé": 12, "it Poste": 5}       # l'unité rare n'est pas nommée
    assert structure["below_threshold"] == {"categories": 1, "rows": 2}
    # l'aire est-elle bien dans la zone que le chemin annonce ?
    assert h["area_within_declared_zone"] == {"rows_with_area": 25, "known_in_declared_zone": 18,
                                              "known_in_another_zone": 2, "unknown": 5}


# ---------------------------------------------------------------- inventaire complet

@pytest.fixture()
def projet(tmp_path):
    settings = build_settings({"privacy": {"min_count": 5, "max_categories": 60}}, tmp_path)
    for d in inv.FOLDERS:
        (settings.raw / d).mkdir(parents=True)
    (settings.raw / "mobility" / "LISEZMOI.txt").write_text("note")
    geo = settings.processed / "geographic"
    geo.mkdir(parents=True)
    ZONES.rename(columns={"name": "zs_name"}).assign(zs_id=[f"Z{i}" for i in range(len(ZONES))]).to_csv(
        geo / "health_zones_national.csv", index=False)
    return settings


def test_inventaire_sans_aucune_ligne_individuelle(projet):
    matrice().to_csv(projet.raw / "mobility" / "flux.csv", index=False)
    lignes = pd.DataFrame({
        "Nom": [f"Personne {i}" for i in range(20)], "Sexe": ["F"] * 11 + ["M"] * 9,
        "Zone de santé": ["Beni"] * 12 + ["Oicha"] * 5 + ["Mungwalu"] * 3,
        "Province": ["Nord-Kivu"] * 17 + ["Ituri"] * 3,
        "Date de notification": ["2026-11-0%d" % (1 + i % 9) for i in range(20)],
        "Profession": ["Cultivateur"] * 18 + ["Infirmier", "Chauffeur de taxi-moto"],
        "Adresse complète (Village/Rue n°/Quartier/AS/ZS)": ["Q. Kasabinyole, av. du Marché 12"] * 20,
        "Lieu de Résidence Permanente : Aire de Santé": ["Butsili"] * 14 + ["Hameau Vuhika"] * 2 + ["Buttsili"] * 4,
        "Organisation unit name hierarchy": CHEMINS.tolist()[:20]})
    lignes.to_csv(projet.raw / "epidemiological" / "linelist.csv", index=False, sep=";")
    (projet.raw.parent / "oublie.csv").write_text("a,b\n1,2\n")

    rapport = inv.run_inventory(projet, REGISTRE)
    ecrit = (projet.raw / "user_data_inventory.json").read_text(encoding="utf-8")
    assert json.loads(ecrit)["folders"].keys() == rapport["folders"].keys()
    for interdit in ("Personne 3", "Infirmier", "taxi-moto", "Kasabinyole", "Vuhika"):   # ni nom, ni adresse, ni modalité rare
        assert interdit not in ecrit
    assert rapport["files_in_data_root"] == ["oublie.csv"]
    assert rapport["folders"]["geographic/surveillance"]["files"] == []

    flux = rapport["folders"]["mobility"]["files"]
    assert [f["file"] for f in flux] == ["mobility/flux.csv"]            # la note LISEZMOI n'est pas un jeu de données
    feuille = flux[0]["sheets"]["_"]
    assert feuille["kind"] == "matrice" and feuille["matrix"]["min_positive"] == 15
    assert feuille["file_name"] == {"declared_direction": None, "declared_period": None}
    assert feuille["zone_matching"]["study_units"]["present"] == 2 and feuille["zone_matching"]["outside_study_area"] == 1
    assert feuille["labels_with_empty_row_only"] == [] and feuille["labels_with_empty_column_only"] == []

    liste = rapport["folders"]["epidemiological"]["files"][0]
    assert liste["reading"]["separator"] == ";" and len(liste["sha256"]) == 64
    t = liste["sheets"]["_"]
    assert t["kind"] == "tableau" and t["rows"] == 20
    colonnes = {c["name"]: c for c in t["columns"]}
    assert colonnes["Nom"]["values_hidden"] == "nom de colonne sensible"
    assert colonnes["Sexe"]["values"] == {"F": 11, "M": 9}
    assert colonnes["Profession"]["values"] == {"Cultivateur": 18}
    assert colonnes["Date de notification"]["kind"] == "date"
    zs = t["geographic_matching"]["Zone de santé"]
    assert zs["level"] == "health_zone" and zs["rows"]["in_study_area"] == 17 and zs["rows"]["unmatched"] == 3
    assert t["geographic_matching"]["Province"]["active"] == {"Nord-Kivu": 17, "Ituri": 3}
    assert not any("Adresse" in c for c in t["geographic_matching"])      # l'adresse n'est rapprochée de rien
    assert colonnes["Adresse complète (Village/Rue n°/Quartier/AS/ZS)"]["values_hidden"] == "nom de colonne sensible"
    assert t["hierarchies"]["Organisation unit name hierarchy"]["levels"][2]["reference"] == "health_zone"


def test_fichier_illisible_ne_bloque_pas_les_autres(projet):
    (projet.raw / "mobility" / "casse.xlsx").write_bytes(b"pas un classeur")
    matrice().to_csv(projet.raw / "mobility" / "flux.csv", index=False)
    rapport = inv.run_inventory(projet, REGISTRE)
    fichiers = {f["file"]: f for f in rapport["folders"]["mobility"]["files"]}
    assert "error" in fichiers["mobility/casse.xlsx"] and "sheets" in fichiers["mobility/flux.csv"]


def test_points_de_controle_places_dans_les_aires(projet):
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import Point, box

    geo = projet.processed / "geographic"
    gpd.GeoDataFrame({"as_name": ["Butsili", "Mabolio"], "zs_name": ["Beni", "Oicha"],
                      "province_name": ["Nord-Kivu", "Nord-Kivu"]},
                     geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=4326).to_file(
        geo / "health_areas.gpkg", layer="health_areas", driver="GPKG")
    gpd.GeoDataFrame({"PoE_PoC": ["Pont A", "Barrière B", "Port C", "Loin D"], "N°": [1, 2, 3, 4],
                      "ZS": [" BENI", "Zone de santé d'Oicha", "Oicha", "Beni"],
                      "AS": ["Butsili", None, "Mabolio", "Butsili"], "STATUT": ["Activé", "Activé", "Non activé", "Activé"]},
                     geometry=[Point(0.5, 0.5), Point(1.5, 0.5), Point(1.5, 0.5), Point(9, 9)], crs=4326).to_file(
        projet.raw / "geographic" / "surveillance" / "POC.gpkg", layer="fusion", driver="GPKG")

    rapport = inv.run_inventory(projet, REGISTRE)
    couche = rapport["folders"]["geographic/surveillance"]["files"][0]["layers"]["fusion"]
    assert couche["rows"] == 4 and couche["crs"] == "EPSG:4326" and couche["duplicate_coordinates"] == 1
    assert {c["name"]: c for c in couche["columns"]}["STATUT"]["values"] == {"Activé": 3, "Non activé": 1}
    lieu = couche["location"]
    assert lieu["inside_study_area"] == 3 and lieu["outside_labels"] == ["Loin D"] and lieu["label_column"] == "PoE_PoC"
    assert lieu["by_province"] == {"Nord-Kivu": 3}
    zs = lieu["declared_health_zone"]
    assert zs["column"] == "ZS" and zs["agree"] == 2 and zs["differ"] == 1
    assert zs["differences"][0] == {"label": "Barrière B", "declared": "Zone de santé d'Oicha",
                                    "found": "Oicha", "found_zone": "Oicha"}
    aires = lieu["declared_health_area"]
    assert aires["agree"] == 2 and aires["missing"] == 1 and aires["differ"] == 0
