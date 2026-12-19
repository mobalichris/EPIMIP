"""Tableau de bord local : aucune valeur fabriquée, lecture sans bibliothèque géospatiale, page rendue sans défaut."""
import json
import shutil
import sqlite3
import struct
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.monitoring import dashboard_data as D, dashboard_export as E
from src.utils import gpkg_light as G
from src.utils.config import build_registry, build_settings

RACINE = Path(__file__).resolve().parents[1]
EPI = pd.DataFrame({
    "province_name": ["Ituri"] * 6 + ["Nord-Kivu"] * 2, "zs_id": ["Z1"] * 3 + ["Z2"] * 3 + ["Z3"] * 2,
    "zs_name": ["Bunia"] * 3 + ["Nizi"] * 3 + ["Beni"] * 2, "zone_status": ["rattachee"] * 8,
    "week_start": ["2026-11-23", "2026-11-30", "2026-12-14", "2026-11-23", "2026-11-30", None, "2026-11-30", "2026-12-07"],
    "alerts": [10, 20, 3, 5, 7, 1, 40, 60], "confirme": [1, 2, 0, 0, 1, 1, 4, 6], "cases": [1, 2, 0, 0, 1, 1, 4, 6]})


# ---------------------------------------------------------------- lecture des résultats

def test_formats_francais():
    assert D.date_fr("2026-12-16") == "16 décembre 2026" and D.date_fr(None) == "" and D.date_fr("pas une date") == ""
    assert D.nombre(26359767.4) == "26\u202f359\u202f767" and D.nombre(3.14159, 2) == "3,14"       # espace fine insécable
    assert D.nombre(None) == "—" and D.nombre(float("nan")) == "—"          # une valeur manquante n'est jamais écrite zéro


def test_fichiers_absents_donnent_none(tmp_path):
    tables = D.load_tables(tmp_path)
    assert set(tables) == set(D.FICHIERS) and all(v is None for v in tables.values())
    assert D.flow_matrices(tmp_path) == {} and D.surveillance_points(tmp_path) is None and D.signature(tmp_path) == ()
    etat = D.module_status(tables, 0, False).set_index("Module")["État"]
    assert etat["Fondations géographiques"] == "À lancer" and etat["Indices de risque"].startswith("Non calculé")


def test_filtres_communs():
    assert len(D.filter_rows(EPI, ["Ituri"])) == 6 and len(D.filter_rows(EPI, ["Ituri"], "Nizi")) == 3
    assert D.filter_rows(EPI, None, None, ("2026-11-30", "2026-12-07"))["alerts"].sum() == 127      # les lignes sans date sortent du filtre temporel
    assert D.filter_rows(None, ["Ituri"]) is None
    assert D.epi_totals(D.filter_rows(EPI, ["Ituri"])) == {"alerts": 46, "confirme": 5, "cases": 5}


def test_series_et_comparaison_de_periodes():
    hebdo = D.epi_weekly(EPI)
    assert hebdo["week_start"].tolist() == ["2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14"] and hebdo["alerts"].tolist() == [15, 67, 60, 3]
    complet = D.complete_weeks(hebdo, "2026-12-16")
    assert complet["week_start"].tolist() == ["2026-11-23", "2026-11-30", "2026-12-07"]             # la semaine du 14 décembre est en cours
    r = D.recent_change(EPI, "2026-12-16", ["province_name"], n=1).set_index("province_name")
    assert r.loc["Nord-Kivu", ["alerts_precedent", "alerts_recent", "alerts_variation_pct"]].tolist() == [40, 60, 50.0]
    assert r.loc["Ituri", "alerts_recent"] == 0 and r.attrs["periodes"] == ("2026-11-30", "2026-12-06", "2026-12-07", "2026-12-13")
    assert D.recent_change(EPI, "2026-12-16", ["province_name"], n=4).empty                         # pas assez de semaines : rien d'inventé


def test_matrices_de_mobilite(tmp_path):
    dossier = tmp_path / "data" / "raw" / "mobility"
    dossier.mkdir(parents=True)
    pd.DataFrame({"nom": ["Beni", "Oicha", "Bili (Bas-Uele)", "Gombe"], "Beni": [0, 763, None, 20], "Oicha": [685, 0, 15, None],
                  "Bili (Bas-Uele)": [None, 30, 0, 0], "Gombe": [16, 0, 0, 0]}).to_csv(dossier / "flux.csv", index=False)
    (dossier / "notes.csv").write_text("a,b\n1,2\n")
    m = D.flow_matrices(tmp_path)
    assert list(m) == ["flux.csv"]                                                                  # un tableau qui n'est pas une matrice est ignoré
    zones = pd.DataFrame({"zs_name": ["Beni", "Oicha", "Bili", "Bili"], "province_name": ["Nord-Kivu", "Nord-Kivu", "Bas-Uele", "Nord-Ubangi"]})
    dans = D.match_zone_names(m["flux.csv"], zones)
    assert dans == {"Beni": ("Beni", "Nord-Kivu"), "Oicha": ("Oicha", "Nord-Kivu"), "Bili (Bas-Uele)": ("Bili", "Bas-Uele")}
    s = D.matrix_stats(m["flux.csv"], list(dans))
    assert s == {"zones": 3, "published_links": 4, "published_total": 1493.0, "empty_cells": 2, "zero_cells": 3, "min_published": 15.0}
    p = D.partners(m["flux.csv"], "Beni")
    assert p["zone_partenaire"].tolist() == ["Oicha", "Gombe"] and p.loc[0, ["sur_sa_ligne", "sur_sa_colonne"]].tolist() == [685.0, 763.0]
    assert "Bili (Bas-Uele)" not in p["zone_partenaire"].tolist()                                  # cellule vide : ni publiée ni mise à zéro


def test_libelles_harmonises_sans_correction():
    s = D.harmonise(pd.Series(["PoC", "poc ", "PoC", "PoE", None, "Non Activé", "Non  activé", "Non Activé"]))
    assert s.tolist()[:4] == ["PoC", "PoC", "PoC", "PoE"] and pd.isna(s[4]) and s.tolist()[5:] == ["Non Activé"] * 3


# ---------------------------------------------------------------- GeoPackage sans bibliothèque géospatiale

def _point(x, y):
    return struct.pack("<BIdd", 1, 1, x, y)


def _polygone(*anneaux, z=False):
    b = struct.pack("<BII", 1, 1003 if z else 3, len(anneaux))
    for a in anneaux:
        b += struct.pack("<I", len(a)) + b"".join(struct.pack("<ddd" if z else "<dd", *(p + (9.0,) if z else p)) for p in a)
    return b


def _multi(*polygones):
    return struct.pack("<BII", 1, 6, len(polygones)) + b"".join(polygones)


def _carre(x, y, c=1.0):
    return [(x, y), (x + c, y), (x + c, y + c), (x, y + c), (x, y)]


def _gpkg(chemin, table, colonnes, lignes, srs=4326, enveloppe=False):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(chemin)
    c.execute("create table gpkg_geometry_columns (table_name text, column_name text, geometry_type_name text, srs_id integer, z integer, m integer)")
    c.execute("insert into gpkg_geometry_columns values (?, 'geom', 'GEOMETRY', ?, 0, 0)", (table, srs))
    c.execute(f'create table "{table}" (fid integer primary key, geom blob, ' + ", ".join(f'"{x}" text' for x in colonnes) + ")")
    for attributs, wkb in lignes:
        blob = None if wkb is None else b"GP" + bytes([0, 1 | (2 if enveloppe else 0)]) + struct.pack("<i", srs) + (b"\0" * 32 if enveloppe else b"") + wkb
        c.execute(f'insert into "{table}" (geom, ' + ", ".join(f'"{x}"' for x in colonnes) + ") values (" + ", ".join("?" * (len(colonnes) + 1)) + ")", (blob, *attributs))
    c.commit()
    c.close()


def test_lecture_de_geopackage(tmp_path):
    f = tmp_path / "zones.gpkg"
    _gpkg(f, "zones", ["nom"], [(("A",), _multi(_polygone(_carre(0, 0), _carre(0.4, 0.4, 0.2)), _polygone(_carre(5, 5), z=True))), (("B",), _polygone(_carre(2, 0))), (("vide",), None)], enveloppe=True)
    lignes = G.read_layer(f)
    assert [a["nom"] for a, _ in lignes] == ["A", "B", "vide"] and lignes[2][1] is None
    nature, polygones = lignes[0][1]
    assert nature == "polygons" and len(polygones) == 2 and len(polygones[0]) == 2 and polygones[1][0].shape == (5, 2)      # la 3e dimension est écartée
    assert G.contains(polygones, 0.2, 0.2) and not G.contains(polygones, 0.5, 0.5) and G.contains(polygones, 5.5, 5.5)      # le trou n'appartient pas à la zone
    assert not G.contains(polygones, 3, 3) and G.bounds(polygones) == (0.0, 0.0, 6.0, 6.0)
    _gpkg(tmp_path / "utm.gpkg", "zones", ["nom"], [(("A",), _polygone(_carre(0, 0)))], srs=32735)
    with pytest.raises(G.GpkgError):
        G.read_layer(tmp_path / "utm.gpkg")                                                         # autre système de coordonnées : refusé, pas deviné
    with pytest.raises(G.GpkgError):
        G.read_layer(f, table="absente")


def test_simplification_pour_l_affichage():
    t = np.linspace(0, 2 * np.pi, 400)
    cercle = np.column_stack([np.cos(t), np.sin(t)])
    cercle[-1] = cercle[0]
    simple = G.simplify_ring(cercle, 0.01)
    assert 8 < len(simple) < 60 and (simple[0] == simple[-1]).all()
    assert abs(np.hypot(simple[:, 0], simple[:, 1]) - 1).max() < 1e-9                               # les sommets gardés sont des sommets d'origine
    minuscule = np.array(_carre(0, 0, 0.0001))
    assert G.simplify_ring(minuscule, 0.004) is None
    assert len(G.simplify_polygons([[minuscule]], 0.004)) == 1                                      # une zone ne disparaît jamais de la carte
    assert G.simplify_polygons([[cercle, minuscule]], 0.01)[0].__len__() == 1                       # un trou réduit à rien est retiré


# ---------------------------------------------------------------- export vers la page

SEMAINES = [str(d.date()) for d in pd.date_range("2026-10-05", periods=11, freq="7D")]             # la dernière (14 décembre) est en cours


def _projet(racine: Path, classification_lue: bool = True, controle: bool = False):
    g, p, e = racine / "data/processed/geographic", racine / "data/processed/population", racine / "data/processed/epidemiology"
    for d in (g, p, e, racine / "data/raw/mobility", racine / "data/raw/geographic/surveillance"):
        d.mkdir(parents=True, exist_ok=True)
    _gpkg(g / "health_zones.gpkg", "health_zones", ["zs_id", "zs_name", "province_name"], [
        (("Z1", "Bunia", "Ituri"), _multi(_polygone(_carre(30, 1), _carre(30.4, 1.4, 0.2)))), (("Z2", "Nizi", "Ituri"), _multi(_polygone(_carre(30, 2)))),
        (("Z3", "Beni", "Nord-Kivu"), _multi(_polygone(_carre(29, 0)))), (("K1", "Gombe", "Kinshasa"), _multi(_polygone(_carre(15, -5))))])
    _gpkg(racine / "data/raw/geographic/surveillance/POC.gpkg", "points", ["PoE_PoC", "CATEGORIE", "NATURE", "STATUT", "ZS"], [
        (("Poste A", "Terrestre", "PoC", "Activé", "BUNIA"), _point(30.2, 1.2)), (("Poste B", "terrestre", "PoC", "Non Activé", "Bunia"), _point(30.5, 1.5)),
        (("Poste C", "Fluvial", "PoE", "Activé", "Oicha"), _point(29.5, 0.5)), (("Poste D", "Terrestre", "PoC", "activé", "Aru"), _point(10.0, 10.0)),
        (("Sans position", "Terrestre", "PoC", "Activé", "Aru"), None)])
    zones = pd.DataFrame({"zs_id": ["Z1", "Z2", "Z3", "K1"], "zs_name": ["Bunia", "Nizi", "Beni", "Gombe"], "province_name": ["Ituri", "Ituri", "Nord-Kivu", "Kinshasa"],
                          "population": [1000.0, None, 3000.0, 9e6], "area_km2": [10.0, 20.0, 30.0, 5.0], "density_per_km2": [100.0, None, 100.0, 1.8e6], "n_areas": [2, 1, 1, 9]})
    if controle:
        zones["plausibility"] = ["a_verifier", "aucun_signalement", "aucun_signalement", "aucun_signalement"]
    zones.to_csv(p / "population_zones.csv", index=False)
    pd.DataFrame({"zs_id": ["Z1", "Z1", "Z2", "Z3"], "as_name": ["Aero", "Bigo", "Nizi", "Paida"], "province_name": ["Ituri"] * 3 + ["Nord-Kivu"],
                  "population": [600.0, 400.0, None, 3000.0], "area_km2": [4.0, 6.0, 20.0, 30.0]}).to_csv(p / "population_areas.csv", index=False)
    (p / "population_report.json").write_text(json.dumps({"generated_at": "2026-12-16T16:28:00+02:00", "source": {"provider": "Source d'essai (grille)", "reference_period": "2020"},
                                                           "plausibility": {"rule": "règle d'essai", "median": 7.5, "zones_flagged": [{"zs_name": "Bunia"}] if controle else []}}), encoding="utf-8")
    lignes = []
    for i, s in enumerate(SEMAINES):
        for prov, zid, zs, aire, n in (("Ituri", "Z1", "Bunia", "Aero", 10 + i), ("Ituri", "Z2", "Nizi", "Nizi", 4), ("Nord-Kivu", "Z3", "Beni", "Paida", 20)):
            cas = n // 4 if classification_lue else 0
            lignes.append({"province_name": prov, "zs_id": zid, "zs_name": zs, "zone_status": "rattachee", "as_name": aire, "area_status": "rattachee", "week_start": s, "alerts": n,
                           "confirme": cas, "probable": 1 if classification_lue else 0, "suspect": 0, "non_cas": 1 if classification_lue else 0,
                           "autre": 0 if classification_lue else n // 4 + 2, "non_classe": n - n // 4 - 2, "cases": cas})
    lignes.append({**lignes[0], "week_start": None, "alerts": 2, "confirme": 0, "probable": 0, "non_cas": 0, "autre": 0, "non_classe": 2, "cases": 0})        # alerte sans date
    lignes.append({**lignes[0], "province_name": "Kinshasa", "zs_id": "K1", "zs_name": "Gombe", "alerts": 99})                                         # hors des provinces actives
    lignes.append({**lignes[0], "zs_id": None, "zs_name": "Inconnue", "zone_status": "inconnue", "alerts": 7})                                         # zone non retrouvée
    t = pd.DataFrame(lignes)
    t.drop(columns=["as_name", "area_status"]).to_csv(e / "cases_by_zone_week.csv", index=False)
    t.to_csv(e / "cases_by_area_week.csv", index=False)
    pd.DataFrame({"province_name": ["Ituri", "Ituri"], "zs_id": ["Z1", "Z1"], "zs_name": ["Bunia", "Bunia"], "zone_status": ["rattachee"] * 2,
                  "week_start": [SEMAINES[3], "2025-07-14"], "admissions": [5, 1], "admissions_cases": [2, 0], "discharges": [3, 1]}).to_csv(e / "care_by_zone_week.csv", index=False)
    (e / "epidemiology_report.json").write_text(json.dumps({
        "generated_at": "2026-12-16T18:13:00+02:00", "file": {"name": "LINELIST_16122026.csv", "date_in_name": "2026-12-16"},
        "rows": {"read": 500, "exact_duplicates_removed": 1, "kept": 499, "repeated_alert_ids": 0}, "classification": {"labels": {"CC": "confirme" if classification_lue else "autre"}},
        "location": {"alerts_by_zone_status": {"rattachee": 480, "inconnue": 7}, "alerts_by_area_status": {"rattachee": 480}, "unmatched_units": 1},
        "dates": {"min": "2026-10-05", "max": "2026-12-16", "missing_or_unreadable": 2, "after_file_date": 0}, "totals": {"areas_with_cases": 3, "zones_with_cases": 3}}), encoding="utf-8")
    pd.DataFrame({"level": ["health_zone"], "province_name": ["Ituri"], "zone_name": ["Inconnue"], "source_name": ["Inconnue"], "status": ["inconnue"], "alerts": [7], "cases": [0],
                  "closest_reference_name": [None]}).to_csv(e / "unmatched_units.csv", index=False)
    pd.DataFrame({"zone": ["Bunia", "Nizi", "Beni", "Gombe"], "Bunia": [0, 120, None, 30], "Nizi": [150, 0, 15, None], "Beni": [None, 40, 0, 0], "Gombe": [16, 0, 0, 0]}).to_csv(
        racine / "data/raw/mobility/flowminder__outflow_202604__static.matrix.csv", index=False)
    registre = build_registry({"provinces": [{"name": "Ituri", "active": True}, {"name": "Nord-Kivu", "active": True}, {"name": "Kinshasa", "active": False}]})
    return build_settings({}, racine), registre


def test_export_embleme_depose(tmp_path):
    settings, registre = _projet(tmp_path)
    (tmp_path / "app" / "assets").mkdir(parents=True, exist_ok=True)
    (tmp_path / "app" / "assets" / "embleme.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    assert E.build(settings, registre)["meta"]["logo"] == "assets/embleme.png"                      # chemin lu par la page, depuis app/


def test_export_sans_valeur_fabriquee(tmp_path):
    settings, registre = _projet(tmp_path)
    d = E.build(settings, registre)
    assert d["meta"]["data_date"] == "2026-12-16" and d["meta"]["logo"] is None and d["meta"]["provinces"] == ["Ituri", "Nord-Kivu"]
    zones = {z[0]: z for z in d["population"]["zones"]}
    assert set(zones) == {"Z1", "Z2", "Z3"} and zones["Z2"][3] is None and zones["Z2"][5] is None       # population manquante : absente, pas zéro
    assert d["population"]["plausibility"]["checked"] is False and zones["Z1"][7] is None                # contrôle non lancé : ni « 0 zone signalée » ni « vraisemblable »
    assert d["population"]["areas"][0] == ["Z1", "Aero", 600.0, 4.0, None, None, None]                   # colonne absente du fichier : absente, à sa place ; population par sexe non calculée : absente aussi
    assert d["population"]["sex"] is None and zones["Z1"][8] is None and zones["Z1"][9] is None           # aucune répartition par sexe supposée
    epi = d["epi"]
    assert epi["unreadable"] is False and epi["weeks"] == SEMAINES and set(epi["zone_names"]) == {"Z1", "Z2", "Z3"}      # zones rattachées des provinces actives
    assert sum(r[2] for r in epi["zone_week"]) == sum(10 + i + 4 + 20 for i in range(11)) + 2 and any(r[1] is None for r in epi["zone_week"])
    assert epi["care_outside_weeks"] == {"admissions": 1, "discharges": 1} and len(epi["care"]) == 2
    assert [f["properties"]["zs_name"] for f in d["geo"]["features"]] == ["Bunia", "Nizi", "Beni", "Gombe"]
    points = {p["nom"]: p for p in d["points"]}
    assert len(points) == 4 and points["Poste A"]["zs_position"] == "Bunia" and points["Poste C"]["province_position"] == "Nord-Kivu"
    assert points["Poste B"]["zs_position"] is None and points["Poste D"]["zs_position"] is None and points["Poste D"]["localise"] is True     # trou, puis hors de toute zone
    assert points["Poste B"]["categorie"] == "Terrestre" and points["Poste D"]["actif"] is True and points["Poste B"]["actif"] is False
    m = d["mobility"][0]
    assert m["direction"] == "outflow" and m["period"] == "2026-04" and m["stats"]["published_links"] == 4 and m["stats"]["empty_cells"] == 2
    assert {tuple(x) for x in m["links"]} == {(0, 1, 150.0), (1, 0, 120.0), (1, 2, 40.0), (2, 1, 15.0), (0, 3, 16.0), (3, 0, 30.0)}       # ni cellule vide ni zéro
    cible = E.write(tmp_path, d)
    texte = cible.read_text(encoding="utf-8")
    assert texte.startswith("window.EMIP_DATA = {") and texte.rstrip().endswith("};") and "NaN" not in texte
    assert (tmp_path / "data/outputs/app_cache/zones_simplifiees.geojson").exists()


def test_classification_illisible_et_controle_lance(tmp_path):
    settings, registre = _projet(tmp_path, classification_lue=False, controle=True)
    d = E.build(settings, registre)
    assert d["epi"]["unreadable"] is True and sum(r[3] for r in d["epi"]["zone_week"]) == 0
    assert d["population"]["plausibility"] == {"checked": True, "indicator": None, "rule": "règle d'essai", "median": 7.5}
    assert [z[7] for z in d["population"]["zones"]] == ["a_verifier", "aucun_signalement", "aucun_signalement"]
    etats = {m[1]: m[2] for m in d["modules"]}
    assert etats["Population (cellules → aires → zones → provinces)"] == "Fait, 1 zone(s) à vérifier" and etats["Indices de risque"].startswith("Non calculé")


def test_projet_vide(tmp_path):
    d = E.build(*[build_settings({}, tmp_path), build_registry({"provinces": [{"name": "Ituri", "active": True}]})])
    assert d["population"] is None and d["epi"] is None and d["geo"] is None and d["mobility"] == [] and d["points"] == [] and d["inventory"] == []


# ---------------------------------------------------------------- page (rendue par Node, sans navigateur)

def _rendu(tmp_path, **options):
    settings, registre = _projet(tmp_path, **options)
    cible = E.write(tmp_path, E.build(settings, registre))
    sortie = subprocess.run(["node", str(RACINE / "tests" / "render_page.cjs"), str(RACINE / "app"), str(cible)], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    return json.loads(sortie.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent : la page se vérifie dans le navigateur")
def test_page_rendue_sans_defaut(tmp_path):
    b = _rendu(tmp_path)
    assert b["onglets"] == 550 and b["defauts"] == [] and b["hubs"] is None  # 11 onglets × 50 sélections ; centralités non calculées dans ce projet d'essai
    assert b["risque"] is None                                               # indices de risque non calculés : l'onglet l'annonce
    assert b["blocs"] is None                                                # ni points de contrôle ni emplacements proposés : l'onglet annonce « non importé »
    assert b["phares"] is None and b["fiche"] is None and b["hubsProposes"]["calcule"] is False and b["hubsProposes"]["boutonsDefaut"] == []      # sans emplacements calculés, l'onglet Hubs ne propose pas le sous-bouton
    # cartes dynamiques : toute carte de zones ou d'aires porte sa projection de Mercator et un groupe zoomable ; les tuiles de fond tombent où le veulent les formules habituelles
    k = b["dynamique"]
    assert k["sansProjection"] == 0 and k["groupes"] == k["cartes"] == k["fermes"] and k["ecart"] < 1e-6 and k["couvre"] is True and (k["niveau"], k["niveauProche"]) == (6, 9)
    assert k["mercator"][0] == pytest.approx(0, abs=1e-9) and k["mercator"][1] == pytest.approx(5.0063583, abs=1e-6) and k["mercator"][2] == pytest.approx(-k["mercator"][1])
    assert k["plan"][0] == pytest.approx([0.0051, 0.0], abs=1e-3) and k["plan"][1] == pytest.approx([199.9949, 200.0], abs=1e-3) and k["plan"][2] == pytest.approx([100.0, 100.0], abs=1e-6)
    # fonds : « Sans fond » par défaut ; sans clé, le bouton Google ne charge rien mais explique ce qui manque ; un fond inconnu ou sans clé n'est jamais chargé
    assert k["fonds"] == [["", True, False, "Sans fond"], ["osm", False, False, "OpenStreetMap"], ["google", False, True, "Google (clé à fournir)"]]
    assert k["aideSans"] == [False, None, False] and k["aideGoogle"] == [True, "Fond Google : il manque votre clé.", True] and k["aideDonnees"] is False
    assert k["aideFichier"] == [True, "Le fond de carte ne peut pas s'afficher de cette façon.", True]              # page ouverte par double-clic : le message dit pourquoi et quoi faire
    # empreinte du dossier, pour que la page ouverte par double-clic retrouve le lanceur : la même que dans scripts/serveur_local.py
    from scripts import serveur_local as lanceur
    assert k["empreintes"] == ["811c9dc5", "e40c292c", "bf9cf968"] == [lanceur.empreinte(x) for x in ("", "a", "foobar")] and k["sondes"] == list(lanceur.SONDES)
    assert k["dossiers"][0] == k["dossiers"][1] == k["dossiers"][4] and k["dossiers"][2] == k["dossiers"][3] and k["dossiers"][0] != k["dossiers"][2]      # barre finale, casse et écriture Windows indifférentes
    assert k["dossiers"][0] == lanceur.empreinte("/users/x/emip app") and k["dossiers"][2] == lanceur.empreinte("c:/users/élodie/emip app")
    assert (k["fondSansCle"], k["fondOsm"], k["fondInconnu"]) == ("", "osm", "") and "chargé depuis Internet" in k["pied"]
    # le pied de page dit vrai selon l'endroit d'où la page est servie : cet ordinateur, le réseau local (partage), Internet (version statique publiée)
    assert k["lieux"] == ["local", "local", "local", "local", "reseau", "reseau", "reseau", "ligne", "reseau", "ligne"]
    coquille = (RACINE / "app" / "index.html").read_text(encoding="utf-8")                 # le fichier des clés n'est demandé que sur l'ordinateur de l'outil, avant emip.js
    assert '<script src="carte_cles.js"></script>' not in coquille and 'location.hostname' in coquille and coquille.index("carte_cles.js") < coquille.index('src="emip.js"')
    assert k["pied"] == k["pieds"][0] and "aucune donnée de l'outil ne quitte cet ordinateur" in k["pieds"][0]
    assert "partagé sur le réseau local" in k["pieds"][1] and "ne quitte cet ordinateur" not in k["pieds"][1]
    assert "version en ligne, statique" in k["pieds"][2] and "ne quitte cet ordinateur" not in k["pieds"][2] and all("chargé depuis Internet" in p and "page préparée le" in p for p in k["pieds"])
    assert b["placer"]["calcule"] is False and b["placer"]["canevas"] is False and (b["placer"]["sousBoutons"] == [] or b["placer"]["note"].startswith("Analyse non calculée"))
    # Population : plus d'onglet à part ; c'est un sous-bouton de l'onglet Réseau, et l'ancienne adresse de l'onglet y conduit
    sp = b["sousPopulation"]
    assert "Population" not in [o.rstrip("*") for o in sp["onglets"]] and "Réseau*" in sp["onglets"] and len(sp["onglets"]) == 10 and sp["identique"] is True
    assert sp["boutons"][0] == "Réseau et flux par tronçon" and sp["boutons"][-1] == "Population*" and sp["boutonsReseau"][0] == "Réseau et flux par tronçon*" and sp["boutonsReseau"][-1] == "Population"
    assert sp["chiffres"] and sp["carte"] and sp["reseauIntact"]
    pop = b["population"]["province"]                                        # les chiffres de l'entité à côté de sa carte, un seul tableau à la fois, aucune répartition par sexe supposée
    assert "Chiffres — Province : Ituri" in pop and "Carte — Province : Ituri" in pop and pop.count("<table") == 1 and "Population par sexe non calculée" in pop and "Hommes" in pop
    # en-tête : surtitre, puis le titre sur deux lignes (nom du système, nom de l'outil), puis le sous-titre ; l'emblème à gauche quand il est déposé
    e = b["entete"]
    assert e.index("Task Force Présidentielle Ebola 17") < e.index('<span class="vm-title-l">Système de Gestion') < e.index('<span class="vm-title-l">Epidemic Mobility Intelligence Platform</span>') < e.index("Mobilité humaine")
    assert e.count('class="vm-title-l"') == 2 and " : Epidemic" not in e
    assert b["enteteLogo"].startswith('<img class="vm-logo" src="assets/embleme.png"') and b["enteteLogo"].endswith(e)
    assert "Task Force Présidentielle Ebola 17" in b["entete"] and "Epidemic Mobility Intelligence Platform" in b["entete"] and "16 décembre 2026" in b["entete"] and "<img" not in b["entete"]
    attendu = sum(10 + i + 4 + 20 for i in range(11)) + 2
    assert b["total"]["alerts"] == attendu and b["total"]["cases"] == sum((10 + i) // 4 + 1 + 5 for i in range(11)) and b["soins"] == {"adm": 6, "sorties": 4}
    for onglet in ("reseau", "hubs", "risque"):
        assert "Non calculé" in b["textes"][onglet] and "vm-vide" in b["textes"][onglet]
    # Vue d'ensemble : le tableau « État des modules » n'y est plus (demande du 19/12) ; le reste de l'onglet est en place,
    # et les onglets non calculés gardent leur tableau « État des modules concernés »
    apercu = b["textes"]["apercu"]
    assert b["modulesApercu"] is False and "État des modules" not in apercu and "<table" not in apercu
    assert "Alertes notifiées par semaine" in apercu and "Cas confirmés par semaine" in apercu and "Carte de synthèse" in apercu and "Seules des valeurs calculées" in apercu
    assert all("État des modules concernés" in b["textes"][onglet] for onglet in ("reseau", "hubs", "risque"))
    assert "Contrôle non lancé" in b["textes"]["population"] and "non disponible" in b["textes"]["population"]        # zone sans population : grisée, pas à zéro
    assert "Classification non reconnue" not in b["textes"]["epidemio"]
    assert b["points"] == [["Poste A", "Bunia", "Ituri"], ["Poste B", None, None], ["Poste C", "Beni", "Nord-Kivu"], ["Poste D", None, None]]
    c = b["comparaison"]                                                                            # 10 semaines complètes : 4 dernières contre 4 précédentes
    assert c["periodes"] == ["2026-10-19", "2026-11-15", "2026-11-16", "2026-12-13"]
    ituri = next(l for l in c["lignes"] if l[0] == "Ituri")
    assert ituri[1:3] == [sum(10 + i + 4 for i in range(2, 6)), sum(10 + i + 4 for i in range(6, 10))] and b["csv"] == 14


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent : la page se vérifie dans le navigateur")
def test_page_sans_cas_quand_la_classification_est_illisible(tmp_path):
    b = _rendu(tmp_path, classification_lue=False, controle=True)
    assert b["defauts"] == [] and b["total"]["cases"] == 0
    assert "Classification non reconnue" in b["textes"]["epidemio"] and "Cas confirmés non disponibles" in b["textes"]["apercu"]
    assert "1 zone(s) à vérifier" in b["textes"]["population"] and "règle d'essai" in b["textes"]["population"]
