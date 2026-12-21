"""Points de contrôle : lecture du registre, de l'activité quotidienne et des alertes ; rien de nominatif ne sort."""
import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

openpyxl = pytest.importorskip("openpyxl")

from src.monitoring import dashboard_export as E
from src.surveillance import control_points as C
from src.utils.config import build_registry, build_settings

REGISTRE = build_registry({"provinces": [{"name": "Ituri", "active": True}, {"name": "Tshopo", "active": True}, {"name": "Nord-Kivu", "active": True, "aliases": ["Nord Kivu"]},
                                         {"name": "Kinshasa", "active": False}]})
ZONES = pd.DataFrame({"zs_id": ["Z1", "Z2", "Z3", "Z4"], "zs_name": ["Bunia", "Mongbwalu", "Makiso Kisangani", "Beni"], "province_name": ["Ituri", "Ituri", "Tshopo", "Nord-Kivu"]})
ALIAS = pd.DataFrame({"province_name": ["Ituri", "Tshopo"], "source_name": ["Mungwalu", "MAKISO KIS"], "reference_name": ["Mongbwalu", "Makiso Kisangani"], "status": ["propose", "propose"]})


def _classeur(chemin, feuilles):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for nom, lignes in feuilles.items():
        ws = wb.create_sheet(nom)
        for ligne in lignes:
            ws.append(list(ligne))
    chemin.parent.mkdir(parents=True, exist_ok=True)
    wb.save(chemin)


@pytest.mark.parametrize("a, b, attendu", [
    (25.337965, 0.481678, (25.337965, 0.481678, "lue")),
    (-0.35765, 25.43209, (25.43209, -0.35765, "inversee")),                                  # colonnes interverties : l'emprise du pays tranche
    ("25.372222°E", "0.465833°N", (25.372222, 0.465833, "lue")),
    ('N 01° 44\' 08" ou 1.73556', 'E 030° 18\' 14" ou 30.30389', (30.30389, 1.73556, "inversee")),     # la lettre N ou E fait foi
    ("29°18'24.4''E", "0°10'35.3''N", (29.306778, 0.176472, "lue")),
    ("E29°32'13,866''", "N 0°42'49,52412", (29.537185, 0.713757, "lue")),
    ("29,480818°E,0,0", "0,577134°N", (29.480818, 0.577134, "lue")),
    ("N 4°22'43.8''", "E 28°34'49.6''", (28.580444, 4.378833, "inversee")),
    ("29°18'E", "0°.287907''N", (29.3, 0.287907, "lue")),
    ("10°S", "25°E", (25.0, -10.0, "inversee")),
])
def test_coordonnees_de_tous_les_formats_rencontres(a, b, attendu):
    p = C.parse_position(a, b)
    assert (p["lon"], p["lat"], p["coord_status"]) == (pytest.approx(attendu[0], abs=1e-6), pytest.approx(attendu[1], abs=1e-6), attendu[2])


def test_coordonnees_absentes_ou_illisibles_restent_manquantes():
    assert C.parse_position(None, None) == {"lon": None, "lat": None, "coord_status": "absente"}
    assert C.parse_position("ND", "ND")["coord_status"] == "absente"
    assert C.parse_position("abc", "def")["coord_status"] == "illisible"
    assert C.parse_position(300, 5)["coord_status"] == "illisible"                           # hors de l'emprise du pays dans les deux sens
    assert C.parse_position("12°N", "3°N")["coord_status"] == "illisible"                    # deux latitudes
    assert C.parse_position(25.3, None)["coord_status"] == "illisible"


def test_rapprochement_des_zones():
    z = C.ZoneIndex(ZONES, ALIAS, REGISTRE)
    assert z.match("Zs Bunia", "Ituri")["zs_id"] == "Z1" and z.match("Zone de santé de Bunia", "Ituri")["zone_match"] == C.MATCHED
    assert z.match("BUNIA", "Ituri")["zs_name"] == "Bunia"
    m = z.match("Zs Mungwalu", "Ituri")
    assert (m["zs_id"], m["zone_match"]) == ("Z2", C.ALIAS) and z.alias_used[("Ituri", "Zs Mungwalu")] == 1
    ailleurs = z.match("Mungwalu", "Tshopo")                                                 # écriture connue pour une autre province : la zone est reconnue, la province signalée
    assert (ailleurs["zs_id"], ailleurs["zone_match"], ailleurs["zone_province"]) == ("Z2", C.OTHER_PROVINCE, "Ituri")
    autre = z.match("Beni", "Ituri")
    assert (autre["zs_id"], autre["zone_match"], autre["zone_province"]) == ("Z4", C.OTHER_PROVINCE, "Nord-Kivu")
    assert z.match("Biakato Mayi", "Ituri")["zone_match"] == C.UNKNOWN and z.match(None, "Ituri")["zone_match"] == C.MISSING
    assert z.match("Nsele", "Kinshasa")["zone_match"] == C.OUTSIDE
    assert z.province("NORD KIVU") == "Nord-Kivu" and z.province("Lualaba") is None


def test_nombres_dates_ages_temperatures():
    assert C.number(12) == 12 and C.number(" 1 250 ") == 1250 and np.isnan(C.number("ND")) and np.isnan(C.number(None)) and np.isnan(C.number(True))
    assert C.day(dt.datetime(2026, 9, 1, 8)) == dt.date(2026, 9, 1) and C.day("2026-09-01") is None
    assert C.parse_age(27) == (27.0, None) and C.parse_age("8 mois")[0] == pytest.approx(8 / 12) and C.parse_age("2 ans et 6 mois")[0] == pytest.approx(2.5)
    assert C.parse_age("Adulte") == (pytest.approx(np.nan, nan_ok=True), "adulte") and C.parse_age("ND")[1] is None and np.isnan(C.parse_age(450)[0])
    assert C.age_group(3, None, [5, 15, 60]) == "moins de 5 ans" and C.age_group(5, None, [5, 15, 60]) == "5-14 ans" and C.age_group(72, None, [5, 15, 60]) == "60 ans et plus"
    assert C.age_group(np.nan, "adulte", [5]) == "adulte, âge non précisé" and C.age_group(np.nan, None, [5]) == "non renseigné"
    assert C.parse_temperature("38,5°C", (34, 43)) == 38.5 and C.parse_temperature(39, (34, 43)) == 39 and np.isnan(C.parse_temperature(8, (34, 43))) and np.isnan(C.parse_temperature("RAS", (34, 43)))
    assert C.point_key("PoC  Iga-Barrière") == C.point_key("iga barriere") == "igabarriere" and C.zone_base("ZSde Wanie - Rukula") == "Wanie - Rukula"
    assert C.iso_week(dt.date(2026, 9, 1)) == (2026, 36, dt.date(2026, 8, 31)) and C.week_start(2026, 36) == dt.date(2026, 8, 31) and C.week_start(2026, 99) is None


def _registre():
    ituri = [["PILIER POC ET POE ITURI"],
             ["POC AU TOUR DE BUNIA", None, None, None, None, None, "Coordonées GPS", None, None, "Cabane", "Brieffing", "kit d'activation", "Equipement gestion des données", None, None, "PTF"],
             ["N°", "PoE/PoC", "CATEGORIE", "NATURE", "AS", "ZS", "LONGITUDE", "ATITUDE", "STATUT", "C/N", "R/N", None, "stralink", "tablette", "kit photovoltaique", None],
             [1, "Aéroport Bunia", "Aeroport", "PoE", "Ville", "Bunia", 'N 01° 34\' 01" ou 1.5669', 'E 030° 13\' 15" ou 30.2207', "Activé", "Contruit", "Réalisé", "Doté", "Equipé", "Equipé", "Non équipé", "OIM"],
             [2, "Iga-Barrière", "Terrestre", "PoC", "Iga", "Mungwalu", None, None, "Non Activé", "Non construit", "Non réalisé", "Non doté", "Non équipé", "Non equiipé", "Non équipé", None],
             [3, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None],
             ["N°", "PoE/PoC"],                                                              # liste recopiée plus bas : même point, sans statut
             [1, "AEROPORT BUNIA", "Aeroport", "PoE", "Ville", "BUNIA", None, None, None, None, None, None, None, None, None, None],
             [2, "Port Kasenyi", "Lacustre", "PoC", "Kasenyi", "Tchomia", "abc", "def", None, None, None, None, None, None, None, None]]
    tshopo = [["PILIER POC ET POE TSHOPO"],
              ["POC AU TOUR DE KISANGANI", None, None, None, None, None, "Coordonées GPS", None, "STATUT", "Cabane", "Brieffing", "kit d'activation", "Date d'activation du PoC"],
              ["N°", "PoE/PoC", "CATEGORIE", "STATUT", "AS", "ZS", "LONGITUDE", "ATITUDE", None, "C/N", "R/N", None, None],
              [1, "PK 23 RN4", "Routier", "PoC", "Lindi", "MAKISO KIS", 0.5, 25.2, "Activé", "Non construit", "Réalisé", "Doté", dt.datetime(2026, 7, 14)],
              [2, "Port ONATRA", "Fluvial", "PoC", "Ville", "Makiso Kisangani", None, None, "Non Activé", "Non construit", "Non réalisé", "Non doté", "Aout 2026"]]
    kinshasa = [["PILIER"], ["POC AU TOUR DE KINSHASA"], ["N°", "PoE/PoC", "CATEGORIE", "AS", "ZS", "LONGITUDE", "ATITUDE", "STATUT"], [1, "Beach Ngobila", "Fluviale", None, "Gombe", None, None, "Activé"]]
    synthese = [["LISTE DES PoE/PoC"], ["1. PROVINCE D'ITURI: 1 PoE + 2 PoC"], ["N°", "PoE/PoC", "CATEGORIE", "NATURE", "AS", "ZS", "Activé"],
                [1, "Aéroport Bunia", "Aeroport", "PoE", "Ville", "Bunia", "Non activé"], [2, "Port Kasenyi", "Lacustre", "PoC", "Kasenyi", "Tchomia", "Activé"],
                [3, "Mudzipela", "Terrestre", "PoC", "Mudzipela", "Bunia", "Activé"],
                ["2. PROVINCE DE LA TSHOPO: 2 PoC"], [1, "PK 23 RN4", "Routier", "PoC", "Lindi", "Makiso kisangani", "Activé"]]
    return {"GPS ITURI": ituri, " GPS TSHOPO": tshopo, "GPS KINSHASA": kinshasa, "SYNTHESE": synthese}


def test_registre_une_ligne_par_point_et_statuts_recoupes(tmp_path):
    _classeur(tmp_path / "c.xlsx", _registre())
    z = C.ZoneIndex(pd.concat([ZONES, pd.DataFrame({"zs_id": ["Z5"], "zs_name": ["Tchomia"], "province_name": ["Ituri"]})]), ALIAS, REGISTRE)
    t, bilan = C.build_registry_table(C.read_workbook(tmp_path / "c.xlsx"), {"synthesis_sheet": "SYNTHESE"}, z, REGISTRE)
    p = {(r.province_name, r.name): r for r in t.itertuples()}
    assert len(t) == 7 and bilan["rows_read"] == 7 and bilan["rows_merged"] == 1               # l'aéroport écrit deux fois dans la feuille : une ligne
    a = p[("Ituri", "Aéroport Bunia")]
    assert (a.nature, a.category, a.status, a.cabin, a.briefing, a.kit, a.starlink, a.tablet, a.solar, a.partner) == ("PoE", "Aeroport", True, True, True, True, True, True, False, "OIM")
    assert (a.lon, a.lat, a.coord_status, a.zs_id, a.rows_merged, a.in_synthesis, a.status_synthesis) == (30.2207, 1.5669, "inversee", "Z1", 2, True, False)
    assert bilan["synthesis"]["status_differs"] == 1 and a.status_source == "feuille provinciale"   # désaccord compté, la feuille provinciale est gardée
    i = p[("Ituri", "Iga-Barrière")]
    assert (i.status, i.cabin, i.kit, i.tablet, i.zs_id, i.zone_match, i.coord_status, i.in_synthesis) == (False, False, False, False, "Z2", C.ALIAS, "absente", False)
    k = p[("Ituri", "Port Kasenyi")]
    assert k.status is True and k.status_source == "liste de synthèse" and k.coord_status == "illisible" and pd.isna(k.lon)   # statut pris dans la synthèse, faute de mieux
    m = p[("Ituri", "Mudzipela")]
    assert (m.in_sheet, m.in_synthesis, m.status) == (False, True, True) and bilan["synthesis"]["only_in_synthesis"] == 1 and bilan["synthesis"]["only_in_sheets"] == 2
    r = p[("Tshopo", "PK 23 RN4")]
    assert (r.nature, r.status, r.activation_date, r.lon, r.lat, r.coord_status, r.zs_id, r.zone_match) == ("PoC", True, "2026-07-14", 25.2, 0.5, "inversee", "Z3", C.ALIAS)
    o = p[("Tshopo", "Port ONATRA")]
    assert pd.isna(o.activation_date) and o.activation_note == "Aout 2026" and o.status is False
    assert p[("Kinshasa", "Beach Ngobila")].zone_match == C.OUTSIDE and bilan["synthesis"]["by_province"]["Ituri"] == {"points": 3, "activated": 2, "not_activated": 1}


def _activite():
    j = lambda m, d: dt.datetime(2026, m, d)
    base = [["Dates", "SE", "Coordination", "ZS", "PoE/PoC", "Nb. per  passées M", "Nb. per  passées F", "Nb. pers screenés M", "Nb. pers screenés F", "Nb Pers refusé le screening", "%R1",
             "Nb. Pers lavé les mains", "Nb. pers refus lavage mains", "%R2", "Nb. Pers Sensi", "A. vivantes", "Corps sans vie", "total passé", "total screené"],
            [j(9, 1), 36, "ITURI", "Bunia", "Iga-Barrière", 60, 40, 55, 38, 7, None, 90, 3, None, 95, 1, 0, 100, 93],
            [j(9, 2), 36, "ITURI", "Mungwalu", "Dgrpi", None, None, None, None, None, None, 30, "ND", None, 30, 0, "RAS", 50, 45],          # sans détail : total repris, texte laissé manquant
            [j(9, 2), 36, "ITURI", "Mungwalu", "Dgrpi", None, None, None, None, None, None, 30, "ND", None, 30, 0, "RAS", 50, 45],          # ligne strictement répétée
            [j(9, 2), 36, "NORD KIVU", "Beni", "PK5", 10, 5, 10, 5, 0, None, 15, 0, None, 15, 0, 0, 15, 15]]
    ituri = [["Date", "SE", "ZS", "PoE/PoC", "Complétude", "Promptitude", "Voy M passés", "Voy F passées", "TOTAL Passés", "Voy M Screenés", "V F  Screenées", "Voy. lavés mains", "Voy. Sensibilisés"],
             [j(8, 30), 35, "BUNIA", "Iga Barrière", 1, 0, 20, 10, 31, 20, 9, 29, 30],                                                         # total écrit 31, détail 30 : le détail fait foi
             [j(9, 1), 36, "BUNIA", "Iga Barrière", 1, 1, 60, 40, 100, 55, 38, 90, 95]]                                                        # à partir de la base commune : écartée des totaux
    entete = [["Colonne%d" % (i + 1) for i in range(16)],
              ["Date", "ZS", "AS", "PoE/PoC"] + ["Nbre de voyageurs passés par le PoEs"] * 8 + [None, None, "Nbre de voyageurs ayant lavé les mains", None],
              [None, None, None, None, "Entrée", "Entrée", "Entrée", "Entrée", "Sortie", "Sortie", "Sortie", "Sortie", "V. passés", "V. passées", "V lavés mains", "Réfus lavage mains"],
              [None, None, None, None, "> 5ans", "> 5ans", "< 5 ans", "< 5 ans", "> 5ans", "> 5ans", "< 5 ans", "< 5 ans", "TOTAL", "TOTAL", "TOTAL", "TOTAL"],
              [None, None, None, None, "H", "F", "H", "F", "H", "F", "H", "F", "H", "F", "HF", "HF"]]
    kivu = entete + [[j(8, 31), "BENI", "Paida", "PK5", 10, 8, 1, 2, 7, 6, 0, 1, 999, 999, 30, 4],                                            # totaux écrits ignorés : 35 d'après le détail
                     [j(8, 31), "Makiso Kisangani", "Ville", "Port ONATRA", 3, 3, 0, 0, 2, 2, 0, 0, 5, 5, 9, 0],                              # ligne d'une autre province rangée ici
                     [j(9, 2), "BENI", "Paida", "PK5", 4, 4, 0, 0, 4, 3, 0, 0, 8, 7, 14, 1]]
    tshopo = entete + [[j(8, 31), "MAKISO KIS", "Ville", "PORT ONATRA", 3, 3, 0, 0, 2, 2, 0, 0, 5, 5, 9, 0],
                       [j(8, 30), "MAKISO KIS", "Ville", "PORT ONATRA", "ND", None, None, None, None, None, None, None, 6, 6, 11, None]]      # pas de détail : passés non repris, lavage repris
    return {"NOUVELLE BASE POUR TOUTES": base, "ITURI": ituri, "NORD KIVU": kivu, "TSHOPO": tshopo}


CFG = {"unified_sheet": "NOUVELLE BASE POUR TOUTES",
       "unified_columns": {"date": "Dates", "week": "SE", "province": "Coordination", "zone": "ZS", "point": "PoE/PoC", "passed_m": "Nb. per passées M", "passed_f": "Nb. per passées F",
                           "screened_m": "Nb. pers screenés M", "screened_f": "Nb. pers screenés F", "refused_screening": "Nb Pers refusé le screening", "washed": "Nb. Pers lavé les mains",
                           "refused_washing": "Nb. pers refus lavage mains", "sensitized": "Nb. Pers Sensi", "alerts_alive": "A. vivantes", "bodies": "Corps sans vie",
                           "passed_declared": "total passé", "screened_declared": "total screené"},
       "simple_sheets": {"ITURI": {"date": "Date", "week": "SE", "zone": "ZS", "point": "PoE/PoC", "completeness": "Complétude", "timeliness": "Promptitude", "passed_m": "Voy M passés",
                                   "passed_f": "Voy F passées", "passed_declared": "TOTAL Passés", "screened_m": "Voy M Screenés", "screened_f": "V F Screenées", "washed": "Voy. lavés mains",
                                   "sensitized": "Voy. Sensibilisés"}}}


def test_activite_base_commune_feuilles_provinciales_et_detail(tmp_path):
    _classeur(tmp_path / "a.xlsx", _activite())
    t, bilan = C.build_activity_table(C.read_workbook(tmp_path / "a.xlsx"), CFG, C.ZoneIndex(ZONES, ALIAS, REGISTRE))
    assert bilan["rows_read"] == 11 and bilan["identical_rows_dropped"] == 1 and bilan["unified_from"] == "2026-09-01"
    assert bilan["misplaced_rows"] == {"total": 1, "dropped_as_duplicates_of_their_own_sheet": 1}      # la ligne de Kisangani rangée au Nord-Kivu existe déjà dans la feuille Tshopo
    cle = lambda feuille, mois, jour, point: t[(t["sheet"] == feuille) & (t["date"] == dt.date(2026, mois, jour)) & (t["point_key"] == point)].iloc[0]
    b = cle("NOUVELLE BASE POUR TOUTES", 9, 1, "igabarriere")
    assert (b["passed"], b["screened"], b["refused_screening"], b["washed"], b["alerts_alive"], b["zs_id"], b["in_totals"], b["week_start"]) == (100, 93, 7, 90, 1, "Z1", True, dt.date(2026, 8, 31))
    d = cle("NOUVELLE BASE POUR TOUTES", 9, 2, "dgrpi")
    assert d["passed"] == 50 and d["passed_from_total"] is True and np.isnan(d["passed_m"]) and np.isnan(d["refused_washing"]) and np.isnan(d["bodies"]) and d["zone_match"] == C.ALIAS
    avant, apres = cle("ITURI", 8, 30, "igabarriere"), cle("ITURI", 9, 1, "igabarriere")
    assert (avant["passed"], avant["screened"], avant["completeness"], avant["timeliness"], avant["in_totals"]) == (30, 29, 1, 0, True) and apres["in_totals"] == False   # noqa: E712
    assert bilan["sheets"][1]["total_differs_from_detail"] == 1 and bilan["provincial_rows_set_aside"] == 2
    assert bilan["overlap"]["Ituri"] == {"point_days_in_both": 1, "same_passed_total": 1, "passed_unified": 100.0, "passed_provincial_sheet": 100.0}
    k = cle("NORD KIVU", 8, 31, "pk5")
    assert (k["passed"], k["passed_m"], k["passed_f"], k["passed_in"], k["passed_out"], k["passed_under5"], k["passed_over5"], k["washed"], k["refused_washing"]) == (35, 18, 17, 21, 14, 4, 31, 30, 4)
    assert k["province_name"] == "Nord-Kivu" and k["zs_id"] == "Z4" and k["in_totals"] == True and cle("NORD KIVU", 9, 2, "pk5")["in_totals"] == False   # noqa: E712
    o = cle("TSHOPO", 8, 30, "portonatra")
    assert np.isnan(o["passed"]) and o["washed"] == 11 and bilan["sheets"][3]["total_without_detail_not_used"] == 1 and bilan["sheets"][3]["text_in_numeric_cells"] == 1
    assert len(t[(t["point_key"] == "portonatra") & (t["date"] == dt.date(2026, 8, 31))]) == 1
    totaux = t[t["in_totals"]]
    assert totaux["passed"].sum() == 100 + 50 + 15 + 30 + 35 + 10 and totaux["screened"].sum(min_count=1) == 93 + 45 + 15 + 29


def _alertes():
    j = lambda m, d, a=2026: dt.datetime(a, m, d)
    entete = ["N°", "DATE", "SEM", "MOIS", "Province", "Nature", "Vivante/ décédée", "Zone de Santé", "Air de Santé", "Nom PoE/PoC", "Mvt passant", "TRAFIC", "Nom(s) & Postnom", "Sexe", "ID DHIS 2",
              "Âge (ans/mois/Jrs)", "Nationalité", "Lieu de résidence du passant", "Provenance", "Destination", "Télephone", "Moyen de transport", "Maladie", "Statut Vaccinal", "Compagnie",
              "Date début Symptômes", "Température", "Fièvre", "Diarrhée sanguinolante", "Céphalées", "Eruption", "Fatigue intense", "Douleurs musculaires et articulaires", "Douleurs abdominales",
              "Vomissements", "Autre à préciser", "Isolé", "Validée au dépistage Secondaire", "Référée", "Lieu de référencement", "Prélèvement RDC", "Résultat Final", "Date de rendu de résultat", "Observations"]

    def ligne(n, date, sem, province, zone, point, nom, sexe, age, vital="Vivante", temp=38.5, resultat="En attente", provenance="BENI", valide="Oui", preleve="Oui"):
        return [n, date, sem, "juin", province, "PoC", vital, zone, "As X", point, "Entrée", "National", nom, sexe, "ID-" + nom, age, "congolaise", "QUARTIER SECRET", provenance, "BUNIA",
                "0000-FICTIF", "Véhicule", "Fièvre hémorragique virale", "Non", "RAS", None, temp, "Oui", "Non", "Oui", "Non", "RAS", "Non", "Non", "Oui", "toux", "Oui", valide, "Oui", "HGR BUNIA",
                preleve, resultat if preleve == "Oui" else None, None, "NOTE CONFIDENTIELLE"]
    return {"LINE LISTE DES ALERTES VF": [entete,
            ligne(1, j(6, 15), 25, "ITURI", "Zs Bunia", "PoC Iga-Barrière", "TESTEUR ALPHA", "M", 34, resultat="Positif"),
            ligne(2, j(6, 16), 25, "ITURI", "Zs Bunia", "Iga Barrière", "TESTEUSE BRAVO", "F", "8 mois", vital="Décédée", temp="39,2°C", resultat="Négatif"),
            ligne(3, j(6, 16), 25, "ITURI", "Zs Bunia", "Iga Barrière", "TESTEUSE BRAVO", "F", "8 mois", vital="Décédée", temp="39,2°C", resultat="Négatif"),     # ligne strictement répétée
            ligne(4, j(6, 22, 2016), 26, "ITURI", "Zs Mungwalu", "Dgrpi", "TESTEUR CHARLIE", "M", "Adulte", temp=8, preleve="Non", valide="Non"),                   # année fausse : semaine déclarée
            ligne(5, j(6, 23), 25, "Nord Kivu", "Zs BENI", "PK5", "TESTEUSE DELTA", "F", 61, temp="RAS", provenance="OUGANDA"),                                    # semaine déclarée 25, date en semaine 26
            ligne(6, None, None, "ITURI", "Zs Inconnue", "Poste Z", "SANS DATE", "M", None),
            ligne(7, j(6, 24), 26, "Kinshasa", "Gombe", "Beach", "HORS ZONE", "M", 40)]}


def test_alertes_table_de_travail_sans_nom(tmp_path):
    _classeur(tmp_path / "l.xlsx", _alertes())
    cfg = __import__("yaml").safe_load(open(__import__("pathlib").Path(__file__).resolve().parents[1] / "config" / "surveillance.yaml", encoding="utf-8"))["control_points"]["alerts"]
    t, bilan = C.build_alerts_table(C.read_workbook(tmp_path / "l.xlsx")["LINE LISTE DES ALERTES VF"], cfg, C.ZoneIndex(ZONES, ALIAS, REGISTRE), 2026)
    assert bilan["rows_read"] == 7 and bilan["identical_rows_dropped"] == 1 and bilan["alerts"] == 6 and bilan["missing_columns"] == []
    assert bilan["dated_by_declared_week"] == 1 and bilan["without_date"] == 1 and bilan["week_differs_from_date"] == 1 and bilan["temperature_unreadable"] == 1
    assert not {"person", "name", "phone", "nom"} & set(t.columns)
    contenu = " ".join(str(v) for v in t.to_numpy().ravel())
    for interdit in ("ALPHA", "BRAVO", "0000-FICTIF", "ID-", "QUARTIER SECRET", "NOTE CONFIDENTIELLE"):
        assert interdit not in contenu
    a = t.iloc[0]
    assert (a["week_start"], a["province_name"], a["zs_id"], a["point_key"], a["vital"], a["sex"], a["age_group"], a["result"], a["fever"], a["rash"], a["fatigue"]) == (
        dt.date(2026, 6, 15), "Ituri", "Z1", "igabarriere", "vivante", "M", "25-34 ans", "positif", True, False, None)        # « RAS » n'est ni oui ni non
    assert t.iloc[1]["age_group"] == "moins de 5 ans" and t.iloc[1]["temperature"] == 39.2 and t.iloc[1]["vital"] == "décédée"
    assert t.iloc[2]["week_start"] == dt.date(2026, 6, 22) and t.iloc[2]["date_basis"] == "semaine déclarée" and t.iloc[2]["age_group"] == "adulte, âge non précisé" and np.isnan(t.iloc[2]["temperature"])
    assert t.iloc[3]["week_start"] == dt.date(2026, 6, 22) and t.iloc[3]["week_differs"] and t.iloc[3]["zs_id"] == "Z4"        # la date fait foi quand elle est exploitable
    assert t.iloc[4]["week_start"] is None and t.iloc[4]["zone_match"] == C.UNKNOWN
    r = C.alert_distributions(t[t["province_name"] == "Ituri"], cfg, 2)
    assert r["alerts"] == 4 and r["vital"] == [["vivante", 3], ["décédée", 1]] and r["sex"] == [["M", 3], ["F", 1]]
    assert r["age_groups"] == [["moins de 5 ans", 0, 1, 0], ["25-34 ans", 1, 0, 0], ["adulte, âge non précisé", 1, 0, 0], ["non renseigné", 1, 0, 0]]
    assert r["symptoms"][0] == ["fever", 4, 0, 0] and r["symptoms"][3] == ["rash", 0, 4, 0] and r["temperature"] == {"measured": 3, "fever_threshold": 38.0, "at_or_above_threshold": 3, "median": 38.5}
    assert r["result"] == [["positif", 1], ["négatif", 1], ["en attente", 1], ["non renseigné", 1]] and r["result_by_vital"][1] == ["décédée", 0, 1, 0, 0]
    assert r["origins"] == {"values": [["BENI", 4]], "others": 0, "distinct_others": 0, "missing": 0} and r["referral_places"]["values"] == [["HGR BUNIA", 4]]
    seul = C.alert_distributions(t[t["province_name"] == "Nord-Kivu"], cfg, 2)
    assert seul["origins"] == {"values": [], "others": 1, "distinct_others": 1, "missing": 0}                    # une provenance citée une fois n'est pas publiée


def _projet(tmp_path):
    racine = tmp_path / "projet"
    (racine / "data" / "processed" / "population").mkdir(parents=True)
    (racine / "config").mkdir()
    ZONES.to_csv(racine / "data" / "processed" / "population" / "population_zones.csv", index=False)
    ALIAS.to_csv(racine / "config" / "control_point_aliases.csv", index=False)
    _classeur(racine / "data" / "CARTOGRAPHIE PoE_PoC.xlsx", _registre())
    _classeur(racine / "data" / "raw" / "surveillance" / "BD MOBILITE DES COORDINATIONS.xlsx", _activite())
    _classeur(racine / "data" / "raw" / "epidemiological" / "LISTE LINEAIRE ALERTE POE.xlsx", _alertes())
    config = __import__("yaml").safe_load(open(__import__("pathlib").Path(__file__).resolve().parents[1] / "config" / "surveillance.yaml", encoding="utf-8"))
    return build_settings({}, racine), config


def test_execution_complete_ne_laisse_sortir_que_des_comptes(tmp_path):
    settings, config = _projet(tmp_path)
    rapport = C.run(settings, REGISTRE, config)
    sortie = settings.processed / "surveillance"
    assert sorted(f.name for f in sortie.iterdir()) == ["control_points_registry.csv", "control_points_report.json", "poe_alerts_by_point_week.csv", "poe_alerts_distributions.json",
                                                         "screening_by_point_week.csv", "screening_daily.csv", "screening_detail_by_province_week.csv"]
    tout = "".join(f.read_text(encoding="utf-8") for f in sortie.iterdir())
    for interdit in ("ALPHA", "BRAVO", "CHARLIE", "DELTA", "0000-FICTIF", "ID-TESTEUR", "QUARTIER SECRET", "NOTE CONFIDENTIELLE"):
        assert interdit not in tout
    assert rapport["not_found"] == [] and rapport["files"]["registry"]["folder"] == "data" and rapport["files"]["activity"]["folder"] == "surveillance"
    r = rapport["registry"]
    assert (r["points"], r["points_in_study_area"], r["points_outside_study_area"]) == (7, 6, 1) and r["by_province"]["Ituri"] == {"points": 4, "poe": 1, "poc": 3, "activated": 3, "not_activated": 1, "status_unknown": 0}
    assert r["coordinates"]["from_file"] == 2 and r["coordinates"]["swapped_columns"] == 2 and r["coordinates"]["unreadable"] == 1
    a = rapport["activity"]
    assert a["rows_in_totals"] == 7 and a["period"] == {"start": "2026-08-30", "end": "2026-09-02"} and a["totals"]["passed"] == 240 and a["totals"]["alerts_alive"] == 1 and a["totals"]["bodies"] == 0
    assert a["rows_using_declared_total"] == {"passed": 1, "screened": 1} and a["detail"]["provinces"] == ["Nord-Kivu", "Tshopo"] and a["points_found_in_registry"] == 2
    semaine = pd.read_csv(sortie / "screening_by_point_week.csv")
    iga = semaine[(semaine["point_label"].map(C.point_key) == "igabarriere")].sort_values("week_start")
    pk5 = semaine[semaine["point_label"] == "PK5"].iloc[0]
    assert (pk5["passed"], pk5["screened"], pk5["n_screened"], pk5["d_screened"]) == (50, 15, 15, 15)   # le jour sans dépistage renseigné ne pèse pas dans le taux
    assert iga["week_start"].tolist() == ["2026-08-24", "2026-08-31"] and iga["passed"].tolist() == [30, 100] and iga["completeness_n"].tolist() == [1, 0] and iga["source"].tolist() == ["feuille provinciale", "base commune"]
    detail = pd.read_csv(sortie / "screening_detail_by_province_week.csv")
    assert detail[detail["province_name"] == "Nord-Kivu"]["passed_in"].sum() == 21 + 8 and detail[detail["province_name"] == "Nord-Kivu"]["passed_under5"].sum() == 4
    al = rapport["alerts"]
    assert (al["alerts"], al["alerts_in_study_area"], al["alerts_outside_study_area"], al["points"]) == (6, 5, 1, 4)
    points = pd.read_csv(sortie / "poe_alerts_by_point_week.csv")
    assert points["alerts"].sum() == 5 and points["deceased"].sum() == 1 and points["positive"].sum() == 1 and points["sampled"].sum() == 4 and points["validated"].sum() == 4
    repartitions = json.loads((sortie / "poe_alerts_distributions.json").read_text(encoding="utf-8"))
    assert repartitions["all"]["alerts"] == 5 and set(repartitions["by_province"]) == {"Ituri", "Nord-Kivu"}
    assert rapport["aliases"]["applied"] and rapport["aliases"]["status"].startswith("proposées")


def test_sans_fichier_ou_sans_referentiel(tmp_path):
    settings, config = _projet(tmp_path)
    for f in list((settings.raw.parent).rglob("*.xlsx")):
        f.unlink()
    with pytest.raises(C.ControlPointsError, match="aucun fichier"):
        C.run(settings, REGISTRE, config)
    (settings.processed / "population" / "population_zones.csv").unlink()
    with pytest.raises(C.ControlPointsError, match="référentiel"):
        C.run(settings, REGISTRE, config)


def test_onglet_points_de_controle(tmp_path):
    settings, config = _projet(tmp_path)
    C.run(settings, REGISTRE, config)
    pd.DataFrame({"zs_id": ZONES["zs_id"], "zs_name": ZONES["zs_name"], "province_name": ZONES["province_name"], "population": [100.0, 50.0, 80.0, 60.0], "area_km2": [10.0] * 4,
                  "density_per_km2": [10.0, 5.0, 8.0, 6.0], "n_areas": [1] * 4}).to_csv(settings.processed / "population" / "population_zones.csv", index=False)
    actives = build_registry({"provinces": [{"name": "Ituri", "active": True}, {"name": "Tshopo", "active": True}, {"name": "Nord-Kivu", "active": True}, {"name": "Kinshasa", "active": False}]})
    d = E.build(settings, actives, geo=None, points=None)
    c = d["checkpoints"]
    assert c["weeks"] == ["2026-06-15", "2026-06-22", "2026-08-24", "2026-08-31"] and len(c["registry"]["points"]) == 6 and c["registry"]["outside"] == 1
    assert json.dumps(d, default=str).count("ALPHA") == 0 and "0000-FICTIF" not in json.dumps(d, default=str)
    aeroport = next(p for p in c["registry"]["points"] if p["n"] == "Aéroport Bunia")
    assert (aeroport["st"], aeroport["st2"], aeroport["cab"], aeroport["sol"], aeroport["lon"], aeroport["lat"], aeroport["cg"]) == (True, False, True, False, 30.2207, 1.5669, "aérien")
    assert next(p for p in c["registry"]["points"] if p["n"] == "Mudzipela")["cab"] is None                                # indicateur absent : manquant, pas « non »
    ligne = next(l for l in c["activity"]["rows"] if l[3] == "Iga-Barrière" and l[4] == 3)
    assert ligne[:3] == ["Ituri", "Z1", "Bunia"] and ligne[6] == 0 and ligne[7:13] == [100.0, 93.0, 7.0, 90.0, 3.0, 95.0]
    assert sum(l[6] for l in c["alerts"]["rows"]) == 5 and c["alerts"]["distributions"]["all"]["alerts"] == 5
    etat = {m[1]: m[2] for m in d["modules"]}
    assert etat["Points d'entrée et de contrôle (registre, activité, alertes)"] == "Fait : 6 points au registre, 240 voyageurs passés, 5 alertes aux points"
    if shutil.which("node") is None:
        return
    racine = Path(__file__).resolve().parents[1]
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    # calendriers de l'onglet Points de contrôle (demande du 21/12) : deux champs de date, bornés par les jours réellement rapportés quand ils tombent dans les semaines extrêmes
    cal = b["calendriers"]; wp = cal["semainesPc"]; bp = cal["bornesPc"]
    assert [c[:2] for c in cal["controle"]] == [["Du", "pcJ0"], ["Au", "pcJ1"]] and cal["listes"] is False
    assert cal["controle"][0][2:] == [bp["min"], bp["min"], bp["max"]] and cal["controle"][1][2:] == [bp["max"], bp["min"], bp["max"]]
    assert wp and wp[0] <= bp["min"] and bp["max"] >= wp[-1]
    if cal["choisirPc"]:
        assert cal["choisirPc"]["rangs"] == [1, 2]
    assert b["defauts"] == []
    k = b["controle"]
    assert k["activite"]["passed"] == 240 and k["activite"]["screened"] == 182 and k["activite"]["alerts_alive"] == 1 and k["points"] == 4 and k["registre"] == 6          # « Iga-Barrière » et « Iga Barrière » : un seul point
    assert k["alertes"]["alerts"] == 5 and k["alertes"]["deceased"] == 1 and k["alertes"]["positive"] == 1
    assert k["activite"]["n_screened"] == 182 and k["activite"]["d_screened"] == 195                  # taux sur les seules journées où passages et dépistages sont tous deux renseignés
    # tableaux détaillés : repliés en bas de l'onglet ; leur bouton (ou un bloc demandé) les ouvre, et un seul bloc est affiché à la fois
    blocs = b["blocs"]
    assert blocs["repli"] == {"ferme": "false", "listeFermee": False, "detailFerme": 0, "ouvert": "true", "listeOuverte": True, "parBloc": "true"}
    assert blocs["options"][0] == {"id": "activite/chiffres", "choisi": True, "titre": "Chiffres clés"} and len(blocs["options"]) >= 45      # les anciens blocs restent tous dans la liste
    assert not any(o["id"].startswith("phares/") for o in blocs["options"])                         # la vue générale n'est plus un bloc de la liste : elle est toujours en tête de l'onglet
    # vue générale : indicateurs phares (dont les personnes passées, screenées et les alertes remontées), carte des points et état des points
    f = b["phares"]
    # activés : Aéroport Bunia et PK 23 RN4 (feuilles provinciales), Port Kasenyi et Mudzipela (statut lu dans la liste de synthèse)
    assert dict(f["cartes"]) == {"Points recensés": "6", "Points activés": "4", "Personnes passées": "240", "Personnes screenées": "182", "Alertes remontées": "5", "Points ayant rapporté": "4"}
    assert f["titres"] == ["Carte des points de contrôle", "État des points"] and f["sansChoix"] == 0
    # liste des points : ceux de la cartographie, puis ceux que seuls la base d'activité ou la liste des alertes nomment (Dgrpi, PK5, Poste Z)
    assert f["groupes"] == ["Vue générale", "Points de la cartographie (6)", "Autres points nommés dans la base d'activité ou la liste des alertes (3)"] and (f["registre"], f["hors"]) == (6, 3)
    assert f["clesDifferentes"] == 0                                                                  # la clé d'un nom, recalculée dans la page, est celle de l'import
    # un point choisi (au clic sur la carte ou dans la liste) : sa fiche à côté de la carte, puis ses indicateurs
    assert f["point"] == "Aéroport Bunia" and f["choisiDansListe"].startswith("Aéroport Bunia — Bunia")
    assert f["fiche"][:2] == ["Carte des points de contrôle", "Fiche du point : Aéroport Bunia"] and f["fiche"][2].startswith("Indicateurs du point : Aéroport Bunia — ")
    assert f["etats"] == [["Activé", "oui", "oui"], ["Briefé", "oui", "oui"], ["Starlink", "oui", "oui"], ["Tablette", "oui", "oui"], ["Kit d'activation", "oui", "oui"], ["Cabane", "oui", "oui"],
                          ["Kit photovoltaïque", "non", "non"]]
    fiche = dict(f["lignes"])
    assert fiche["Province"] == "Ituri" and fiche["Zone de santé"] == "Bunia" and fiche["Nature"] == "PoE" and fiche["Partenaire d'appui"] == "OIM" and fiche["Coordonnées"].startswith("1,56690 ; 30,22070")
    # l'aéroport n'a aucun rapport ni aucune alerte sous son nom : c'est dit, sans zéro inventé
    assert dict(f["cartesPoint"]) == {"Personnes passées": "Aucun rapport sous ce nom", "Personnes screenées": "Aucun rapport sous ce nom", "Refus de screening": "Aucun rapport sous ce nom", "Alertes remontées": "Aucune",
                                      "Journées de rapport": "Aucun rapport sous ce nom", "Dernier rapport, semaine du": "Aucun rapport sous ce nom"}
    assert f["duPoint"]["act"] is None and f["duPoint"]["al"] is None and f["duPoint"]["memeNom"] == 1
    # Iga-Barrière : base commune du 1er septembre (100 passées, 93 screenées) et feuille provinciale du 30 août (30 et 29) ; deux alertes sous ses deux écritures
    g = f["avecActivite"]
    assert g["nom"] == "Iga-Barrière" and g["jours"] == 2 and g["sems"] == 2 and g["courbe"]
    assert dict(g["cartes"]) == {"Personnes passées": "130", "Personnes screenées": "122", "Refus de screening": "7", "Alertes remontées": "2", "Journées de rapport": "2", "Dernier rapport, semaine du": "31 août 2026"}
    assert (g["act"]["passed"], g["act"]["screened"], g["act"]["washed"], g["act"]["sensitized"], g["act"]["refused_washing"], g["act"]["alerts_alive"], g["act"]["bodies"]) == (130, 122, 119, 125, 3, 1, 0)
    assert (g["al"]["alerts"], g["al"]["alive"], g["al"]["deceased"], g["al"]["sampled"], g["al"]["positive"], g["al"]["negative"]) == (2, 1, 1, 2, 1, 1)
    ind = {(l[0], l[1]): l[2:] for l in g["indicateurs"]}
    assert ind[("Rapports quotidiens", "Personnes ayant lavé les mains")][0] == "119" and ind[("Rapports quotidiens", "Alertes vivantes détectées")][0] == "1"
    assert ind[("Liste des alertes", "Alertes remontées")][0] == "2" and ind[("Liste des alertes", "Résultats positifs")] == ["1", "50,0 % des prélevées"]
    # point absent de la cartographie : pas d'état ni d'équipement inventé, mais ses indicateurs
    h = f["horsPoint"]
    assert h["nom"] in ("Dgrpi", "PK5") and h["id"].endswith("|hors") and h["sources"][0] == "base d'activité" and h["etats"] == 0 and h["titres"][1] == "Fiche du point : " + h["nom"]
    assert dict(h["cartes"])["Personnes passées"] == "50" and dict(h["lignes"])["Province"] in ("Ituri", "Nord-Kivu")
    # conservation : la somme des points nommés, plus les lignes sans nom de point, redonne les totaux de la vue générale
    assert f["somme"]["passed"] + f["sansNom"]["passed"] == f["total"]["passed"] == 240 and f["somme"]["screened"] + f["sansNom"]["screened"] == f["total"]["screened"] == 182
    assert f["somme"]["alerts"] + f["sansNom"]["alerts"] == f["total"]["alerts"] == 5
    assert f["inconnu"] == f["titres"] and f["horsInconnu"] == f["titres"]                              # un identifiant de point inconnu retombe sur l'état des points, sans fiche
    # clic sur un point de contrôle : sa fiche s'ouvre sous la carte, avec l'équipement d'après le classeur (jamais « absent » pour un élément vide)
    fi = b["fiche"]
    assert fi["point"] == "Aéroport Bunia" and fi["qualite"]["titre"] == "Dotation partielle : 5 éléments présents sur 6"
    assert fi["qualite"]["absents"] == ["kit photovoltaïque"] and fi["qualite"]["inconnus"] == [] and len(fi["qualite"]["presents"]) == 5
    assert "Manque : kit photovoltaïque." in fi["resume"] or fi["resume"] == ""                        # le résumé est lu dans l'onglet Risque, qui n'a pas de carte dans ce projet d'essai
    cartes_pc = [l for l in fi["lieux"] if l["ou"].startswith("controle/")]
    assert len(cartes_pc) >= 4 and all(l["ficheSans"] == 0 and l["titreFiche"] and l["resume"] for l in cartes_pc)       # chaque bloc détaillé qui montre les points donne la fiche du point choisi…
    assert sum(l["ficheAvec"] for l in cartes_pc) == len(cartes_pc) - 1                                  # … sous la carte, sauf le bloc qui l'affiche déjà à côté (équipement et rapportage)
    assert fi["cadreGeneral"]                                                                         # la carte de la vue générale ne bouge pas quand un point est choisi
    assert all(l["fermer"] for l in cartes_pc if l["ficheAvec"]) and fi["inconnu"] == 0
    assert [e[0] for e in fi["exemples"]] == ["Dotation complète : 6 éléments présents sur 6", "Dotation partielle : 2 éléments présents sur 6", "Aucun élément de dotation présent",
                                              "Dotation non renseignée dans le classeur", "Dotation : 2 éléments présents, les autres non renseignés", "Aucun élément de dotation présent (un seul élément renseigné)"]
    assert [e[1:] for e in fi["exemples"]] == [[6, 0, 0], [2, 3, 1], [0, 6, 0], [0, 0, 6], [2, 0, 4], [0, 1, 5]]      # un élément vide reste « non renseigné » : il n'est compté ni présent ni absent
    assert fi["sansRegistre"] == [0, 0, 0]                                                            # sans registre, aucune fiche et aucune erreur
    # panneau posé sur la carte au clic : nom, nature, zone et statut, puis chaque élément dans les mots et l'ordre du classeur
    e = fi["eclair"]
    assert e[0] == "Aéroport Bunia" and e[2].startswith("PoE · Bunia · activé") and e[3] == "Dotation partielle : 5 éléments présents sur 6" and fi["eclairVide"] == ""
    assert e[4:10] == ["Cabane", "construite", "Briefing", "réalisé", "Kit d'activation", "doté"] and e[10] == "Gestion des données"
    assert e[11:17] == ["Starlink", "équipé", "Tablette", "équipé", "Kit photovoltaïque", "non équipé"]
    for vue, attendu in (("activite", ["Voyageurs passés", "Afficher"]), ("dispositif", ["Points recensés"]), ("alertes", ["Alertes aux points", "aucun nom"]), ("qualite", ["Fichiers lus"])):
        for texte in attendu:
            assert texte in k["pages"][vue], (vue, texte)
        assert k["pages"][vue].count('<section class="vm-card">') <= 1                               # l'ancienne adresse d'une rubrique ouvre son premier bloc, pas la page entière
    for bloc, attendu in (("activite/cartedelactiviteparzonedesante", ["Carte de l'activité par zone de santé"]), ("activite/pointslesplusfrequentes", ["Points les plus fréquentés"]),
                          ("activite/entreesetsorties", ["Entrées et sorties"]), ("activite/completudeetpromptitudedesrapports", ["Complétude et promptitude"]),
                          ("dispositif/equipementdespoints", ["Équipement des points"]), ("dispositif/tableauduregistredespoints", ["Tableau du registre des points"]), ("dispositif/statutparprovince", ["Statut par province"]),
                          ("alertes/alertesparsemaine", ["Alertes par semaine"]), ("alertes/signesreleves", ["Signes relevés"]), ("alertes/alertesparageetparsexe", ["Alertes par âge et par sexe"]),
                          ("qualite/correspondancesdecritureappliquees", ["Correspondances d'écriture appliquées", "À confirmer"]), ("qualite/rapprochementdeszonesdesanteaveclereferentiel", ["Rapprochement des zones de santé"])):
        page = blocs["pages"][bloc]
        assert page.count('<section class="vm-card">') == 1 and 'value="' + bloc + '" selected' in page, bloc
        for texte in attendu:
            assert texte in page, (bloc, texte)
    assert "emplacements/chiffres" in blocs["pages"] and "Emplacements proposés non calculés" in blocs["pages"]["emplacements/chiffres"]          # rubrique annoncée, sans chiffre inventé
    # dotation et rapportage : éléments présents sur éléments renseignés ; rapportage sur les semaines du calendrier
    dotation = dict(blocs["dotation"])
    assert dotation["Aéroport Bunia"] == {"oui": 5, "renseignes": 6, "classe": 3} and dotation["Mudzipela"] == {"oui": 0, "renseignes": 0, "classe": -1} and dotation["Iga-Barrière"]["classe"] == 0
    r = blocs["rapportage"]
    assert r["semaines"] == 12 and r["points"] == 4                                                   # du 15 juin au 31 août : 12 semaines, même si 4 seulement ont des rapports
    iga = next(x for x in r["exemples"] if x[0] == "Ituri|igabarriere")
    assert iga[1:3] == [2, 2] and iga[3] == pytest.approx(100 * 2 / 84)
    fiche = blocs["pages"]["dispositif/equipementetrapportagedespointscarteettableau"]
    for texte in ("Dotation et rapportage par point", "Point à localiser", "5 sur 6", "non renseignée", "Rapportage (%)", "Photovoltaïque", "Kit d'activation"):
        assert texte in fiche, texte
    for interdit in ("ALPHA", "BRAVO", "0000-FICTIF", "QUARTIER SECRET"):
        assert interdit not in sortie.stdout
