"""Import des alertes : classification, semaines, rattachement des unités, agrégats, confidentialité."""
import datetime as dt
import json

import pandas as pd
import pytest

from src.epidemiology import alerts_import as ai
from src.utils.config import build_registry, build_settings, load_yaml

REGISTRE = build_registry({"country": {"iso3": "COD"}, "provinces": [
    {"name": "Ituri", "iso": "CD-IT", "active": True},
    {"name": "Nord-Kivu", "iso": "CD-NK", "active": True},
    {"name": "Bas-Uele", "iso": "CD-BU", "active": True},
    {"name": "Nord-Ubangi", "iso": "CD-NU", "active": True},
    {"name": "Kinshasa", "iso": "CD-KN", "active": False}]})
ZONES = pd.DataFrame({
    "zs_id": ["Z_BENI", "Z_OICHA", "Z_BILI_BU", "Z_BILI_NU", "Z_GOMBE", "Z_MONGB"],
    "zs_name": ["Beni", "Oicha", "Bili", "Bili", "Gombe", "Mongbalu"],
    "province_name": ["Nord-Kivu", "Nord-Kivu", "Bas-Uele", "Nord-Ubangi", "Kinshasa", "Ituri"],
    "in_study_area": [True, True, True, True, False, True]})
AIRES = pd.DataFrame({
    "as_id": ["A_BUTSILI", "A_NDINDI", "A_MABOLIO", "A_BILI"],
    "as_name": ["Butsili", "Ndindi", "Mabolio", "Bili Centre"],
    "as_name_alt": [None, "Ndindi-Mavivi", None, None],
    "zs_id": ["Z_BENI", "Z_BENI", "Z_OICHA", "Z_BILI_NU"]})
REGLES = load_yaml("epidemiology.yaml")["alerts"]["classification_labels"]
REFERENCE = ai.build_reference(ZONES, AIRES)


def chemin(code, province, zone, aire=None, structure=None):
    morceaux = ["République Démocratique du Congo", f"{code} {province} Province", f"{code} {zone} Zone de Santé"]
    if aire:
        morceaux.append(f"{code} {aire} Aire de Santé")
    if structure:
        morceaux.append(f"{code} {structure}")
    return " / ".join(morceaux)


# ---------------------------------------------------------------- fichier et colonnes

def test_export_le_plus_recent(tmp_path):
    assert ai.date_in_name("LINELIST_16122026.csv") == dt.date(2026, 12, 16)
    assert ai.date_in_name("LINELIST_20261216.csv") == dt.date(2026, 12, 16)
    assert ai.date_in_name("liste.csv") is None
    for nom in ("LINELIST_02122026.csv", "LINELIST_16122026.csv", "LINELIST_30112026.csv", "autre.csv"):
        (tmp_path / nom).write_text("a\n1\n")
    assert ai.find_latest(tmp_path, "LINELIST_*.csv").name == "LINELIST_16122026.csv"   # 16/12 après 02/12 et 30/11
    with pytest.raises(ai.AlertsImportError):
        ai.find_latest(tmp_path, "ALERTES_*.csv")


def test_colonnes_retrouvees_malgre_espaces_et_apostrophes():
    reelles = ["Organisation unit name hierarchy", "Date de rapportage ", "MVE - Classification finale du cas ",
               "MVE-N-Numéro d’identification de l’alerte", "MVE - PEC - Date d’admission", "MVE - Nom, post nom et prénom du cas "]
    roles = load_yaml("epidemiology.yaml")["alerts"]["columns"]
    c = ai.resolve_columns(reelles, roles)
    assert c["report_date"] == "Date de rapportage " and c["classification"] == "MVE - Classification finale du cas "
    assert c["alert_id"] == "MVE-N-Numéro d’identification de l’alerte" and c["admission_date"] == "MVE - PEC - Date d’admission"
    assert c["discharge_date"] is None                                   # colonne absente : signalée, pas inventée
    assert "MVE - Nom, post nom et prénom du cas " not in c.values()     # aucun rôle ne lit les noms


# ---------------------------------------------------------------- classification, dates, semaines

def test_classification():
    s = pd.Series(["Cas confirmé", "confirmé", "Cas probable", "Cas suspect", "Non cas", "Non-cas", "Cas non confirmé",
                   "En attente", None, "  "])
    classes, table = ai.classify(s, REGLES)
    assert classes.tolist() == ["confirme", "confirme", "probable", "suspect", "non_cas", "non_cas", "non_cas",
                                "autre", "non_classe", "non_classe"]
    assert table["En attente"] == "autre" and table["Cas non confirmé"] == "non_cas"
    # codes de l'export réel : le libellé entier est le code
    codes, _ = ai.classify(pd.Series(["CC", "cp", " CS ", "NC", "CCX", None]), REGLES)
    assert codes.tolist() == ["confirme", "probable", "suspect", "non_cas", "autre", "non_classe"]


def test_dates_et_semaines():
    iso, lecture = ai.parse_dates(pd.Series(["2026-03-01 00:00:00.0", "2026-03-02", None, "n'importe quoi"]))
    assert lecture == "iso" and iso.dt.strftime("%Y-%m-%d").tolist()[:2] == ["2026-03-01", "2026-03-02"] and iso.isna().sum() == 2
    fr, lecture = ai.parse_dates(pd.Series(["01/03/2026", "13/03/2026"]))
    assert lecture == "jour_en_premier" and fr.dt.strftime("%Y-%m-%d").tolist() == ["2026-03-01", "2026-03-13"]
    w = ai.week_columns(pd.Series(pd.to_datetime(["2026-03-01", "2026-03-02", "2027-01-01", None])))
    # dimanche 1er mars = fin de la semaine 9 ; lundi 2 mars = début de la semaine 10 ; 1er janvier 2027 = semaine 53 de 2026
    assert w["iso_week"].tolist()[:3] == [9, 10, 53] and w["iso_year"].tolist()[:3] == [2026, 2026, 2026]
    assert w["week_start"].tolist() == ["2026-02-23", "2026-03-02", "2026-12-28", None]
    assert pd.isna(w["iso_week"].iloc[3])


# ---------------------------------------------------------------- unités

def test_rangs_detectes_dans_les_chemins():
    chemins = pd.Series([chemin("nk", "Nord Kivu", "Beni", "Butsili", "Butsili Centre de Santé"),
                         chemin("nk", "Nord Kivu", "Oicha", "Mabolio"), chemin("it", "Ituri", "Mongbalu", "Inconnue")])
    niveaux, detail = ai.detect_levels(chemins, [10, 5, 2], REFERENCE, REGISTRE)
    assert niveaux == {"province": 1, "health_zone": 2, "health_area": 3}
    assert detail[0]["retained_as"] is None and detail[4]["retained_as"] is None      # pays et structure : aucun référentiel
    assert detail[3]["share_of_rows_recognised"]["health_area"] == round(15 / 17, 4)


def test_rattachement_des_unites():
    niveaux = {"province": 1, "health_zone": 2, "health_area": 3}
    cas = {
        "ok": chemin("nk", "Nord Kivu", "Beni", "Butsili", "CS"),
        "autre_nom": chemin("nk", "Nord Kivu", "Beni", "Ndindi-Mavivi"),          # second nom GRID3 de l'aire
        "sans_aire": chemin("nk", "Nord Kivu", "Beni"),
        "aire_inconnue": chemin("nk", "Nord Kivu", "Beni", "Kanzulinzuli"),
        "aire_ailleurs": chemin("nk", "Nord Kivu", "Beni", "Mabolio"),             # existe, mais dans Oicha
        "homonyme": chemin("nu", "Nord Ubangi", "Bili", "Bili Centre"),            # deux zones Bili : la province tranche
        "hors_zone": chemin("kn", "Kinshasa", "Gombe", "Quelque part"),
        "zone_inconnue": chemin("it", "Ituri", "Mungwalu", "Abelkozo"),
        "autre_province": chemin("it", "Ituri", "Beni", "Butsili"),
        "vide": "",
    }
    u = ai.locate_units(list(cas.values()), niveaux, REFERENCE, REGISTRE)
    def etat(cle): return (u.loc[cas[cle], "zone_status"], u.loc[cas[cle], "area_status"])
    assert etat("ok") == ("rattachee", "rattachee") and u.loc[cas["ok"], "as_id"] == "A_BUTSILI"
    assert u.loc[cas["autre_nom"], "as_id"] == "A_NDINDI" and u.loc[cas["autre_nom"], "as_name"] == "Ndindi"
    assert etat("sans_aire") == ("rattachee", "absente") and u.loc[cas["sans_aire"], "zs_id"] == "Z_BENI"
    assert etat("aire_inconnue") == ("rattachee", "inconnue") and u.loc[cas["aire_inconnue"], "as_name"] == "Kanzulinzuli"
    assert etat("aire_ailleurs") == ("rattachee", "autre_zone") and pd.isna(u.loc[cas["aire_ailleurs"], "as_id"])
    assert etat("homonyme") == ("rattachee", "rattachee") and u.loc[cas["homonyme"], "zs_id"] == "Z_BILI_NU"
    assert etat("hors_zone") == ("hors_zone_etude", "sans_objet") and u.loc[cas["hors_zone"], "province_name"] == "Kinshasa"
    assert etat("zone_inconnue") == ("inconnue", "sans_objet") and u.loc[cas["zone_inconnue"], "zs_name"] == "Mungwalu"
    assert etat("autre_province") == ("autre_province", "sans_objet") and pd.isna(u.loc[cas["autre_province"], "zs_id"])
    assert etat("vide") == ("absente", "sans_objet")


def test_aire_dont_le_nom_contient_le_separateur():
    aires = pd.concat([AIRES, pd.DataFrame({"as_id": ["A_IAMBA"], "as_name": ["Iamba / Makobola 2"],
                                            "as_name_alt": [None], "zs_id": ["Z_BENI"]})], ignore_index=True)
    ref = ai.build_reference(ZONES, aires)
    niveaux = {"province": 1, "health_zone": 2, "health_area": 3}
    u = ai.locate_units([chemin("nk", "Nord Kivu", "Beni", "Iamba / Makobola 2", "Poste"),
                         chemin("nk", "Nord Kivu", "Beni", "Butsili", "Makobola 2")], niveaux, ref, REGISTRE)
    assert u["as_id"].tolist() == ["A_IAMBA", "A_BUTSILI"] and u["as_name"].tolist() == ["Iamba / Makobola 2", "Butsili"]


def test_correspondance_validee_appliquee():
    alias = pd.DataFrame({"level": ["health_zone", "health_area"], "zone_name": [None, "Beni"],
                          "source_name": ["Mungwalu", "Kanzulinzuli"], "reference_name": ["Mongbalu", "Butsili"]})
    ref = ai.build_reference(ZONES, AIRES, alias)
    u = ai.locate_units([chemin("it", "Ituri", "Mungwalu"), chemin("nk", "Nord Kivu", "Beni", "Kanzulinzuli")],
                        {"province": 1, "health_zone": 2, "health_area": 3}, ref, REGISTRE)
    assert u["zs_id"].tolist() == ["Z_MONGB", "Z_BENI"] and pd.isna(u["as_id"].iloc[0]) and u["as_id"].iloc[1] == "A_BUTSILI"


# ---------------------------------------------------------------- chaîne complète

@pytest.fixture()
def projet(tmp_path):
    settings = build_settings({}, tmp_path)
    (settings.raw / "epidemiological").mkdir(parents=True)
    beni = chemin("nk", "Nord Kivu", "Beni", "Butsili", "Butsili Centre de Santé")
    oicha = chemin("nk", "Nord Kivu", "Oicha", "Mabolio")
    inconnue = chemin("it", "Ituri", "Mungwalu", "Abelkozo")
    lignes = [
        # (unité, date de rapportage, classification, numéro, admission, sortie, nom)
        (beni, "2026-03-02", "Cas confirmé", "AL-1", "2026-03-03", "2026-03-20", "Fictif Alpha"),
        (beni, "2026-03-04", "Cas confirmé", "AL-2", "2026-03-09", None, "Fictif Bravo"),
        (beni, "2026-03-04", "Cas probable", "AL-3", None, None, "Fictif Charlie"),
        (beni, "2026-03-10", "Cas suspect", "AL-4", "2026-03-10", "2026-03-12", "Fictif Delta"),
        (beni, "2026-03-10", None, "AL-5", None, None, "Fictif Echo"),
        (beni, "2026-03-10", None, "AL-5", None, None, "Fictif Echo"),            # double exact : retiré
        (beni, "2026-03-11", "Non cas", "AL-5", None, None, "Fictif Echo"),       # même numéro, autre ligne : compté
        (oicha, "2026-03-03", "Cas confirmé", "AL-6", None, None, "Fictif Foxtrot"),
        (oicha, None, "Cas confirmé", "AL-7", None, None, "Fictif Golf"),         # sans date : gardé, sans semaine
        (inconnue, "2026-03-05", "Cas confirmé", "AL-8", "2026-03-06", None, "Fictif Hotel"),
    ]
    df = pd.DataFrame(lignes, columns=["Organisation unit name hierarchy", "Date de rapportage ",
                                       "MVE - Classification finale du cas ", "MVE-N-Numéro d’identification de l’alerte",
                                       "MVE - PEC - Date d’admission", "MVE - PEC - Date de sortie",
                                       "MVE - Nom, post nom et prénom du cas "])
    df["MVE - N° Téléphone "] = "0000000001"
    df["MVE - Adresse complète (Village/Rue n°/Quartier/AS/ZS)"] = "Q. Kasabinyole"
    df.to_csv(settings.raw / "epidemiological" / "LINELIST_16122026.csv", index=False)
    pd.DataFrame({"a": [1]}).to_csv(settings.raw / "epidemiological" / "LINELIST_01122026.csv", index=False)   # ancien export
    return settings


def test_import_des_alertes(projet):
    r = ai.run_alerts_import(projet, REGISTRE, load_yaml("epidemiology.yaml"), ZONES, AIRES)
    sortie = projet.processed / "epidemiology"

    assert r["file"]["name"] == "LINELIST_16122026.csv"
    assert r["rows"] == {"read": 10, "exact_duplicates_removed": 1, "kept": 9,
                         "repeated_alert_ids": 1, "repeated_alert_ids_among_cases": 0}
    assert r["definitions"]["case_classes"] == ["confirme"] and r["definitions"]["date_reading"] == "iso"
    assert r["classification"]["rows_by_class"] == {"confirme": 5, "probable": 1, "suspect": 1, "non_cas": 1, "non_classe": 1}
    assert r["organisation_units"]["levels"] == {"province": 2, "health_zone": 3, "health_area": 4}
    assert r["totals"]["alerts"] == 9 and r["totals"]["cases"] == 5
    assert r["totals"]["areas_with_cases"] == 2 and r["totals"]["zones_with_cases"] == 2
    assert r["totals"]["by_province"]["Nord-Kivu"]["cases"] == 4 and r["totals"]["by_province"]["Nord-Kivu"]["probable"] == 1
    assert r["location"]["cases_by_zone_status"] == {"rattachee": 4, "inconnue": 1}
    assert r["dates"]["missing_or_unreadable"] == 1 and r["dates"]["min"] == "2026-03-02"
    assert all(r["checks"].values())

    # --- cas par aire et par semaine : les confirmés sont les cas, probables et suspects restent à part
    aires = pd.read_csv(sortie / "cases_by_area_week.csv")
    b = aires[(aires["as_id"] == "A_BUTSILI")].set_index("iso_week")
    assert b.loc[10, ["alerts", "confirme", "probable", "suspect", "non_cas", "non_classe", "cases"]].tolist() == [3, 2, 1, 0, 0, 0, 2]
    assert b.loc[11, ["alerts", "confirme", "suspect", "non_cas", "non_classe", "cases"]].tolist() == [3, 0, 1, 1, 1, 0]
    assert b.loc[10, "week_start"] == "2026-03-02" and set(aires["value_nature"]) == {"observee"}
    o = aires[aires["as_id"] == "A_MABOLIO"]
    assert sorted(o["cases"].tolist()) == [1, 1] and o["iso_week"].isna().sum() == 1     # le cas sans date n'est pas perdu
    perdu = aires[aires["zone_status"] == "inconnue"].iloc[0]
    assert perdu["zs_name"] == "Mungwalu" and perdu["as_name"] == "Abelkozo" and perdu["cases"] == 1 and pd.isna(perdu["as_id"])
    assert aires["alerts"].sum() == 9 and aires["cases"].sum() == 5

    zones = pd.read_csv(sortie / "cases_by_zone_week.csv")
    assert zones[zones["zs_id"] == "Z_BENI"]["cases"].sum() == 2 and zones["cases"].sum() == 5

    # --- prise en charge par zone : semaine d'admission, semaine de sortie
    soins = pd.read_csv(sortie / "care_by_zone_week.csv")
    beni = soins[soins["zs_id"] == "Z_BENI"].set_index("iso_week")
    assert beni.loc[10, ["admissions", "admissions_cases", "discharges"]].tolist() == [1, 1, 0]
    assert beni.loc[11, ["admissions", "admissions_cases", "discharges"]].tolist() == [2, 1, 1]      # 9 et 10 mars ; sortie le 12
    assert beni.loc[12, ["admissions", "discharges"]].tolist() == [0, 1]                             # sortie le 20 mars
    assert r["care"]["admissions"] == 4 and r["care"]["discharges"] == 2 and r["care"]["zones_with_admissions"] == 1

    # --- unités non reconnues : listées pour être corrigées, avec le nom le plus proche à titre d'aide
    inconnues = pd.read_csv(sortie / "unmatched_units.csv")
    assert inconnues[["level", "source_name", "status", "alerts", "cases", "closest_reference_name"]].values.tolist() == [
        ["health_zone", "Mungwalu", "inconnue", 1, 1, "Mongbalu"]]

    # --- confidentialité : ni nom, ni téléphone, ni adresse, ni numéro d'alerte dans aucune sortie
    for f in sortie.iterdir():
        texte = f.read_text(encoding="utf-8")
        for interdit in ("Fictif", "Alpha", "Echo", "0000000001", "Kasabinyole", "AL-5"):
            assert interdit not in texte, (f.name, interdit)
    assert json.loads((sortie / "epidemiology_report.json").read_text(encoding="utf-8"))["totals"]["cases"] == 5


def test_definition_de_cas_modifiable(projet):
    config = load_yaml("epidemiology.yaml")
    config["alerts"]["case_classes"] = ["confirme", "probable", "suspect"]
    r = ai.run_alerts_import(projet, REGISTRE, config, ZONES, AIRES)
    assert r["totals"]["cases"] == 7
    config["alerts"]["case_classes"] = ["inexistante"]
    with pytest.raises(ai.AlertsImportError):
        ai.run_alerts_import(projet, REGISTRE, config, ZONES, AIRES)


def test_colonne_obligatoire_absente(projet):
    config = load_yaml("epidemiology.yaml")
    config["alerts"]["columns"]["classification"] = "Colonne qui n'existe pas"
    with pytest.raises(ai.AlertsImportError):
        ai.run_alerts_import(projet, REGISTRE, config, ZONES, AIRES)
