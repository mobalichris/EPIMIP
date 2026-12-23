"""Tableau de bord local : aucune valeur fabriquée, lecture sans bibliothèque géospatiale, page rendue sans défaut."""
import json
import re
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


def test_attributs_de_geopackage_sans_bibliotheque_geographique(tmp_path):
    """La table d'attributs d'une couche se lit avec la bibliothèque standard : c'est ce que fait l'import des alertes sans pyogrio."""
    f = tmp_path / "data" / "processed" / "geographic" / "health_areas.gpkg"
    _gpkg(f, "health_areas", ["as_id", "as_name", "zs_id"], [(("a1", "Aire Une", "z1"), _polygone(_carre(0, 0))), (("a2", "Aire Deux", "z1"), None), (("a3", "Aire Trois", "z2"), _polygone(_carre(2, 0)))])
    lignes = G.read_attributes(f)
    assert lignes == [{"as_id": "a1", "as_name": "Aire Une", "zs_id": "z1"}, {"as_id": "a2", "as_name": "Aire Deux", "zs_id": "z1"}, {"as_id": "a3", "as_name": "Aire Trois", "zs_id": "z2"}]   # ni la géométrie, ni la clé interne ; ordre du fichier
    assert G.read_attributes(f, "health_areas") == lignes
    with pytest.raises(G.GpkgError):
        G.read_attributes(f, "autre_couche")
    # l'import des alertes s'en sert quand pyogrio manque
    from src.epidemiology import alerts_import as AI
    from src.utils.config import build_settings
    (f.parent / "health_zones_national.csv").write_text("zs_id,zs_name,province_name,in_study_area\nz1,Zone Une,Ituri,True\nz2,Zone Deux,Ituri,False\n", encoding="utf-8")
    try:
        import pyogrio  # noqa: F401
        pytest.skip("pyogrio est installé : la lecture de secours n'est pas employée ici")
    except ImportError:
        pass
    zones, aires, alias = AI.load_reference_tables(build_settings({}, tmp_path), None)
    assert list(aires.columns) == ["as_id", "as_name", "zs_id"] and aires["as_name"].tolist() == ["Aire Une", "Aire Deux", "Aire Trois"] and zones["in_study_area"].tolist() == [True, False]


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
def test_bas_de_page_des_reglages():
    """Bas de page (demande du 21/12) : tout vient de `interface.footer` ; les choix de l'utilisateur y sont, les noms de l'autre outil n'y sont pas."""
    import yaml
    interface = yaml.safe_load((RACINE / "config" / "settings.yaml").read_text(encoding="utf-8"))["interface"]
    bas = E.bas_de_page(interface)
    assert bas["name"] == "Epidemic Mobility Intelligence Platform" and bas["system"] == "Système de gestion de l'incident MVE 17" and bas["motto"] == "Coordonner. Suivre. Évaluer. Agir."
    assert bas["developers"] == "Christian Ibolobolo, Adelard Lufungula et al." and bas["team"] == "équipe UMIE - INRB & Cellule d'analyse Opérationnelle"
    assert bas["unit"] == "Unité de Modélisation et Intelligence Épidémique" and bas["institutions"].startswith("Task Force Présidentielle Ebola 17 · Ministère de la Santé Publique")
    assert len(bas["contacts"]) == 1 and bas["contacts"][0].endswith("@gmail.com") and bas["licence"] == "Logiciel libre sous licence GNU AGPL v3" and bas["version"] == "v1.8"
    assert bas["licence_url"] == "https://www.gnu.org/licenses/agpl-3.0.html"
    assert not any(mot in json.dumps(bas, ensure_ascii=False) for mot in ("E-Mapping", "Onesime", "Mbulayi", "Kombe", "ebengo"))
    # rien n'est supposé : sans bloc, sans nom, ou avec une adresse ou un lien mal formés
    assert E.bas_de_page(None) is None and E.bas_de_page({}) is None and E.bas_de_page({"footer": {"motto": "x"}}) is None and E.bas_de_page({"footer": "texte"}) is None
    assert E.bas_de_page({"footer": {"name": " N ", "contacts": ["a@b.cd", "pas une adresse", 'x"y@z.fr', "<a@b.cd>", 5], "licence_url": "javascript:alert(1)", "version": 2}}) == {"name": "N", "version": "2", "contacts": ["a@b.cd"]}
    assert E.bas_de_page({"footer": {"name": "N", "contacts": "seul@ex.org", "licence_url": "https://ex.org/l"}}) == {"name": "N", "licence_url": "https://ex.org/l", "contacts": ["seul@ex.org"]}


def test_page_rendue_sans_defaut(tmp_path):
    b = _rendu(tmp_path)
    assert b["onglets"] == 650 and b["defauts"] == [] and b["hubs"] is None  # 12 onglets × 50 sélections ; centralités non calculées dans ce projet d'essai
    assert b["risque"] is None                                               # indices de risque non calculés : l'onglet l'annonce
    assert b["blocs"] is None                                                # ni points de contrôle ni emplacements proposés : l'onglet annonce « non importé »
    assert b["phares"] is None and b["fiche"] is None and b["pointsProposes"]["calcule"] is False and b["pointsProposes"]["boutonsDefaut"] == []      # sans emplacements calculés, l'onglet Points de contrôle n'a pas de sous-bouton
    assert b["pointsProposes"]["carrefours"] == {"sousBoutons": False, "emplacements": False, "inchangee": True} and b["pointsProposes"]["inconnue"] is True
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
    assert (k["fondSansCle"], k["fondOsm"], k["fondInconnu"]) == ("", "osm", "")
    # la page rend l'en-tête, les onglets, les filtres, le contenu et le bas de page institutionnel (21/12) ; l'ancien pied de page (date de préparation, lieu, sources) reste retiré
    assert k["pied"] == ["entete", "filtres", "onglets", "page", "pied"]
    bas = b["bas"]
    assert bas["meta"] is None and bas["reel"] == "" and bas["memePartout"] and bas["sansBloc"] == "" and bas["sansNom"] == ""      # projet d'essai sans bloc `footer` : aucun bas de page, rien de supposé
    assert bas["texte"] == ("Outil d'essai Système d'essai Un. Deux. Développé par Fictif Alpha, Fictif Bêta et al. │ équipe <d'essai> & Cie Unité d'essai "
                            "Institution A · Institution B essai@exemple.org · autre@exemple.org · Licence d'essai · Outil d'essai v9.9")
    assert bas["sceau"] and bas["sansSceau"] and bas["echappe"] and bas["licenceSansLien"]
    assert bas["liens"] == ["mailto:essai@exemple.org", "mailto:autre@exemple.org", "https://exemple.org/licence"]
    assert bas["sansOptions"] == "Outil d'essai Système d'essai Développé par Fictif Alpha, Fictif Bêta et al. Outil d'essai"
    # le lieu d'où la page est servie reste reconnu (bouton Google, ajout de données) : cet ordinateur, le réseau local (partage), Internet (version statique publiée)
    assert k["lieux"] == ["local", "local", "local", "local", "reseau", "reseau", "reseau", "ligne", "reseau", "ligne"]
    # ajout de données : deux emplacements (Épidémiologie, Mobilité), trois fichiers, dans l'outil ouvert sur cet ordinateur seulement
    a = b["ajouts"]
    assert a["ligne"] == "" and a["reseau"] == "" and a["dansDonnees"] is True                                      # ni dans la version en ligne, ni sur un autre appareil
    assert [m for m in re.findall(r'<h3 class="vm-h3">([^<]*)</h3>', a["local"])] == ["Épidémiologie", "Mobilité"]
    assert re.findall(r'<form class="vm-ajout-lot" data-ajout="([a-z_]+)">', a["local"]) == ["linelist", "alertes_points", "flowminder"]
    assert re.findall(r'<input type="file" accept="([^"]+)"', a["local"]) == [".csv", ".xlsx", ".csv"] and a["local"].count('type="date"') == 1 and a["local"].count('type="checkbox"') == 1
    assert a["local"].count("<button") == 3 and a["local"].count('<button type="submit" class="vm-btn" disabled>') == 3 and "reste sur cet ordinateur" in a["local"]   # rien ne part sans fichier choisi
    place = a["enPlace"]
    assert place[0] == "En place : LINELIST_16122026.csv, export du 16 déc. 2026 (69,0 Mo, dossier data/raw/epidemiological)." and place[1] == "Aucun fichier en place."
    assert "LISTE &lt;b&gt; POE.xlsx" in place[2] and "<b> POE" not in place[2]                                    # un nom de fichier n'est jamais lu comme du code
    assert "(entrées, mois non annoncé)" in place[3] and "(sorties, 2026-04, <b>matrice de référence</b>)" in place[3] and place[4] == "Aucune matrice en place."
    s = a["suivi"]
    assert s[0] == "" and "Ajout en cours" in s[1] and "vm-ajout-cours" in s[1] and "fait</b> en 42 s" in s[1] and "en cours…" in s[1] and "lecture &lt;des&gt; flux" in s[1]
    assert "non lancée</b>" in s[1] and "geopandas" in s[1] and "en attente" in s[1] and "Laisser ouvertes cette page et la fenêtre du lanceur" in s[1]
    assert 'class="vm-note"' in s[2] and "terminé" in s[2] and "(matrice de référence)" in s[2] and "mise de côté" in s[2] and "Laisser ouvertes" not in s[2]
    assert 'class="vm-alerte"' in s[3] and "fichier refusé" in s[3] and "ÉCHEC</b>" in s[3] and "colonne illisible" in s[3] and 'class="vm-alerte"' in s[4] and "calculs en échec" in s[4]
    coquille = (RACINE / "app" / "index.html").read_text(encoding="utf-8")                 # le fichier des clés n'est demandé que sur l'ordinateur de l'outil, avant emip.js
    assert '<script src="carte_cles.js"></script>' not in coquille and 'location.hostname' in coquille and coquille.index("carte_cles.js") < coquille.index('src="emip.js"')
    assert b["placer"]["calcule"] is False and b["placer"]["canevas"] is False and (b["placer"]["sousBoutons"] == [] or b["placer"]["note"].startswith("Analyse non calculée"))
    # Population : plus d'onglet à part ; c'est un sous-bouton de l'onglet Réseau, et l'ancienne adresse de l'onglet y conduit
    sp = b["sousPopulation"]
    assert "Population" not in [o.rstrip("*") for o in sp["onglets"]] and "Routes et trajets*" in sp["onglets"] and len(sp["onglets"]) == 11 and sp["onglets"][-1] == "Méthodes" and sp["identique"] is True
    # noms choisis par l'utilisateur le 21/12 pour les anciens onglets « Réseau » et « Hubs » ; les textes qui citent ces onglets suivent
    assert sp["onglets"][:4] == ["Vue d'ensemble", "Routes et trajets*", "Mobilité", "Zones carrefours"] and not any(x.startswith(("Réseau", "Hubs")) for x in sp["onglets"])     # * : onglet ouvert
    assert "Onglet « Routes et trajets », sous-bouton « Population »" in b["methodes"]["textes"][1] and "Ouvrir Routes et trajets<" in b["methodes"]["textes"][1]
    assert "Onglet « Zones carrefours » ; dégradé" in b["methodes"]["textes"][7] and "Ouvrir Zones carrefours<" in b["methodes"]["textes"][7]
    # « Points de contrôle proposés » se trouve dans l'onglet Points de contrôle (déplacé de l'onglet Zones carrefours le 21/12)
    assert "Onglet Points de contrôle, sous-bouton « Points de contrôle proposés »" in b["methodes"]["textes"][11] and b["methodes"]["ouvrir"][11] == ["controle", "risque"]
    assert not any("Onglet Réseau" in x or "Onglet Hubs" in x or "Ouvrir Réseau" in x or "Ouvrir Hubs" in x for x in b["methodes"]["textes"])
    assert sp["boutons"][0] == "Réseau et flux par tronçon" and sp["boutons"][-1] == "Population*" and sp["boutonsReseau"][0] == "Réseau et flux par tronçon*" and sp["boutonsReseau"][-1] == "Population"
    assert sp["chiffres"] and sp["carte"] and sp["reseauIntact"]
    pop = b["population"]["province"]                                        # les chiffres de l'entité à côté de sa carte, un seul tableau à la fois, aucune répartition par sexe supposée
    assert "Chiffres — Province : Ituri" in pop and "Carte — Province : Ituri" in pop and pop.count("<table") == 1 and "Population par sexe non calculée" in pop and "Hommes" in pop
    # en-tête : surtitre, puis le titre sur deux lignes (nom du système, nom de l'outil), puis le sous-titre ; l'emblème à gauche quand il est déposé
    e = b["entete"]
    assert e.index("Task Force Présidentielle Ebola 17") < e.index('<span class="vm-title-l">Système de Gestion') < e.index('<span class="vm-title-l vm-title-nom">Epidemic Mobility Intelligence Platform</span>') < e.index("Mobilité humaine")
    # le nom de l'outil (dernière ligne du titre) est en bleu (demande du 21/12) ; la ligne du système garde sa couleur
    assert e.count('class="vm-title-l') == 2 and e.count("vm-title-nom") == 1 and " : Epidemic" not in e
    assert ".vm-title-nom{color:#2f66d0}" in (RACINE / "app" / "emip.css").read_text(encoding="utf-8")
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
    # carte de synthèse : les flux de mobilité en gris ont été retirés (demande du 21/12) ; restent les cas confirmés et les points de contrôle
    assert "Carte de synthèse : cas confirmés et points de contrôle" in apercu and "flux de mobilité les plus forts" not in apercu and "En gris" not in apercu
    assert "Alertes notifiées par semaine" in apercu and "Cas confirmés par semaine" in apercu and "Carte de synthèse" in apercu and "Seules des valeurs calculées" not in apercu and b["noteApercu"] is False
    assert all("État des modules concernés" in b["textes"][onglet] for onglet in ("reseau", "hubs", "risque"))
    assert "Contrôle non lancé" in b["textes"]["population"] and "non disponible" in b["textes"]["population"]        # zone sans population : grisée, pas à zéro
    # calendriers (demande du 21/12) : plus de liste de semaines ; deux champs de date par période ; un jour choisi désigne la semaine (lundi-dimanche) qui le contient
    import datetime as dt
    cal = b["calendriers"]; w = cal["semaines"]; n = len(w)
    dim = lambda iso: (dt.date.fromisoformat(iso) + dt.timedelta(days=6)).isoformat()
    mois = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
    court = lambda iso: (lambda d: f"{d.day} {mois[d.month - 1]} {d.year}")(dt.date.fromisoformat(iso))      # écriture des dates dans la page
    assert n > 4 and cal["listes"] is False and cal["autres"] == [] and cal["dimanche"] == dim(w[0])
    mini, maxi = cal["bornes"]["min"], cal["bornes"]["max"]
    assert mini == w[0] and w[-1] <= maxi <= dim(w[-1]) and maxi == min(dim(w[-1]), "2026-12-16" if "2026-12-16" >= w[-1] else dim(w[-1]))      # la dernière semaine s'arrête à la date du fichier
    assert cal["defaut"] == [["Du", "j0", mini, mini, maxi], ["Au", "j1", maxi, mini, maxi]] and "semaine entière" in cal["noteDefaut"]
    assert cal["milieu"] == [["Du", "j0", w[1], mini, maxi], ["Au", "j1", dim(w[2]), mini, maxi]] and cal["noteMilieu"].endswith("du " + court(w[1]) + " au " + court(dim(w[2])) + ".")
    assert cal["jourGarde"] == [["Du", "j0", dim(w[1]), mini, maxi], ["Au", "j1", w[2], mini, maxi]]              # le jour choisi reste affiché tant qu'il désigne la semaine en vigueur
    assert cal["jourPerime"] == cal["milieu"]                                                                      # sinon le calendrier montre les bornes de la semaine
    assert cal["rangs"] == [0, 0, n - 1, 0, n - 1, None, None, None, None, None]
    ch = cal["choisir"]
    assert ch["milieu"] == {"vus": [dim(w[1]), w[3]], "rangs": [1, 3], "jours": [dim(w[1]), w[3]]}
    assert ch["echange"]["rangs"] == [1, 3] and ch["echange"]["jours"] == [w[1], w[3]]                               # « du » après « au » : échangés
    assert ch["horsPeriode"] == {"vus": [mini, maxi], "rangs": [0, n - 1], "jours": [mini, maxi]}                    # hors de la période : ramené au premier ou au dernier jour
    assert ch["vide"]["rangs"] == [None, None] and ch["vide"]["jours"] == ["", ""]                                   # calendrier vidé ou illisible : toute la période
    assert ch["memeSemaine"]["rangs"] == [2, 2] and ch["memeSemaine"]["jours"] == [w[2], dim(w[2])]
    # onglet Épidémiologie retiré (demande du 21/12) : ni onglet, ni mention dans les autres onglets ; l'ancienne adresse conduit à la Vue d'ensemble ; la vue gardée se rend sans défaut
    ep = b["epidemio"]
    assert ep["onglet"] is False and ep["adresseVersApercu"] is True and ep["ouvert"] == "Vue d'ensemble" and ep["cite"] == 0 and ep["defaut"] is False
    assert sp["onglets"] == ["Vue d'ensemble", "Routes et trajets*", "Mobilité", "Zones carrefours", "Points de contrôle", "Risque", "Surveillance", "Suivi", "Analyses", "Données", "Méthodes"]
    assert b["textes"]["epidemio"] == b["textes"]["apercu"] and "Cas confirmés par semaine" in ep["texte"] and "Classification non reconnue" not in ep["texte"]
    assert b["methodes"]["ouvrir"][8] == ["apercu", "suivi", "donnees"]
    assert b["points"] == [["Poste A", "Bunia", "Ituri"], ["Poste B", None, None], ["Poste C", "Beni", "Nord-Kivu"], ["Poste D", None, None]]
    # onglet Méthodes (demande du 20/12) : dernier onglet, une méthode à la fois, aucun filtre, aucun réglage supposé
    m = b["methodes"]
    assert m["ids"] == ["principes", "population", "reseau", "mobilite", "flux", "distances", "axes", "carrefours", "epidemio", "risque", "points", "emplacements"]
    assert m["menu"][0] == "Principes communs*" and len(m["menu"]) == 12 and m["inconnue"] == "Principes communs*" and m["filtres"] == ""
    assert m["unSeul"] and m["sansFiltre"] and m["export"] and m["statutsInconnus"] == [] and all(m["titres"])
    for blocs in m["blocs"][1:]:                                                       # chaque méthode : données, calcul, réglages, limites, commande
        assert blocs[0] == "Données utilisées" and "Réglages et conventions" in blocs and "Limites" in blocs and blocs[-1] == "Pour refaire le calcul"
    assert "Pour refaire le calcul" not in m["blocs"][0] and "Confidentialité" in m["blocs"][0] and "Ce que l'outil ne calcule pas encore" in m["blocs"][0]
    assert all(o in m["onglets"] for ouvrir in m["ouvrir"] for o in ouvrir) and m["ouvrir"][0] == [] and all(m["ouvrir"][1:])
    import importlib
    for commandes in m["commandes"]:                                                   # chaque commande citée est un module du projet
        for c in commandes:
            assert c.startswith("python -m src.") and importlib.util.find_spec(c.split()[-1]) is not None
    regl = {r[0]: r for reglages in m["reglages"] for r in reglages}
    # projet d'essai : ni réseau, ni risque, ni zones carrefours calculés → le réglage est dit non disponible, jamais remplacé par une valeur supposée
    for nom in ("Distance maximale de rattachement d'un village", "Poids de l'indice combiné", "Fenêtre", "Amortissement du calcul de la fréquentation", "Part du flux publié portée sur le réseau",
                "Paires de zones reliées par un axe", "Voies de pont relevées dans le réseau", "Rivières lues"):
        assert regl[nom][1] is None
    # axe le plus court (21/12) : le lieu de départ et d'arrivée est une décision de l'utilisateur ; sans calcul, aucun axe n'est affiché et l'affichage « Distance » garde l'ancienne moyenne
    assert regl["Lieu de départ et d'arrivée"][1:] == ["localité la plus peuplée de la zone", "decision"] and b["axes"] is None
    textes = dict(zip(m["ids"], m["textes"]))
    assert "pas une distance à vol d" in textes["axes"] and "jamais zéro" in textes["axes"]
    assert "non disponible : module non lancé" in textes["risque"] and "non disponible : module non lancé" in textes["reseau"]
    assert "5 000" not in textes["reseau"] and "0,85" not in textes["carrefours"]
    assert regl["Définition du cas"][2] == "aconfirmer" and "jamais remplacée par zéro" in textes["mobilite"] and "Aucun centroïde" in textes["principes"]
    c = b["comparaison"]                                                                            # 10 semaines complètes : 4 dernières contre 4 précédentes
    assert c["periodes"] == ["2026-10-19", "2026-11-15", "2026-11-16", "2026-12-13"]
    ituri = next(l for l in c["lignes"] if l[0] == "Ituri")
    assert ituri[1:3] == [sum(10 + i + 4 for i in range(2, 6)), sum(10 + i + 4 for i in range(6, 10))] and b["csv"] == 14


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent : la page se vérifie dans le navigateur")
def test_page_sans_cas_quand_la_classification_est_illisible(tmp_path):
    b = _rendu(tmp_path, classification_lue=False, controle=True)
    assert b["defauts"] == [] and b["total"]["cases"] == 0
    assert "Classification non reconnue" in b["epidemio"]["texte"] and "Cas confirmés non disponibles" in b["textes"]["apercu"]
    assert "1 zone(s) à vérifier" in b["textes"]["population"] and "règle d'essai" in b["textes"]["population"]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent : la page se vérifie dans le navigateur")
def test_onglet_analyses_le_diagnostic_des_treize_analyses_sans_aucun_resultat(tmp_path):
    """Onglet « Analyses » (demande du 23/12) : le protocole interdit de lancer une analyse avant la validation des données ; l'onglet montre le diagnostic, aucun résultat."""
    bloc = E.analyses_block()
    assert [a["code"] for a in bloc["items"]] == [f"MOB_{k:02d}" for k in range(1, 14)] and bloc["diagnostic_date"] == "2026-12-23"
    assert all(a["status"] in E.ANALYSES_ETATS and a["available"] and a["missing"] and a["next"] and a["keyword"].isupper() for a in bloc["items"])
    etats = {a["code"]: a["status"] for a in bloc["items"]}
    # sans flux de mobilité datés sur plusieurs périodes : ni réseau dynamique, ni prévision des flux, ni graphes temporels, ni réseau bayésien dynamique
    assert [c for c, e in etats.items() if e == "non_realisable"] == ["MOB_05", "MOB_09", "MOB_10", "MOB_13"] and [c for c, e in etats.items() if e == "realisable"] == ["MOB_02", "MOB_03", "MOB_04"]
    assert not any(cle in a for a in bloc["items"] for cle in ("results", "resultats", "values"))      # le fichier ne porte aucun résultat
    b = _rendu(tmp_path)
    a = b["analyses"]
    assert a["n"] == 13 and a["codes"] == list(etats) and a["etats"] == list(etats.values()) and a["menu"] == 14 and a["lignes"] == 13 and a["details"] == 13 and a["inconnue"] is True
    assert a["libelles"] == ["Analyses prévues", "Réalisables", "Réalisables en partie", "Non réalisables", "Analyses lancées"] and a["valeurs"] == ["13", "3", "6", "4", "0"]
    assert sorted(a["etiquettes"]) == ["Non réalisable avec les données actuelles", "Réalisable avec les données actuelles", "Réalisable en partie"] and a["filtres"] == ""
    assert a["detail"]["blocs"][:4] == ["MOB_01 — Three-Step Floating Catchment Area (3SFCA)", "Données disponibles dans l'outil", "Ce qui manque", "Prochaine étape"]
    assert a["detail"]["blocs"][-1] == "Résultats" and a["detail"]["nonLancee"] is True and a["detail"]["etat"] == "Réalisable en partie"


def test_onglet_analyses_resultats_d_une_analyse_faite_lus_dans_son_fichier(tmp_path):
    """Analyse faite (23/12 : MOB_03) : l'export lit le fichier écrit par le script de l'analyse, sans rien recalculer ; sans fichier, aucun résultat."""
    import json
    assert all("results" not in a for a in E.analyses_block(tmp_path)["items"])                 # dossier sans résultats : rien n'est affiché
    brut = next(a for a in E.load_yaml("analyses.yaml")["items"] if a["code"] == "MOB_03")
    f = tmp_path / brut["results_file"]
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"date": "2026-12-23", "value_nature": "calcule", "indicators": [{"key": "part", "label": "Part", "unit": "%"}, {"key": "t", "label": "Temps", "unit": "min"}, {"label": "sans clé"}],
                             "zones": {"z1": {"part": 81.96, "t": 29.4}, "z2": {"part": None, "t": float("nan")}, "z3": "?"}, "ensemble": {"part": 82.04, "t": 141.9}}), encoding="utf-8")
    items = {a["code"]: a for a in E.analyses_block(tmp_path)["items"]}
    assert [c for c, a in items.items() if "results" in a] == ["MOB_03"]
    r = items["MOB_03"]["results"]
    assert r["date"] == "2026-12-23" and r["nature"] == "calcule" and [i["key"] for i in r["indicators"]] == ["part", "t"]
    assert r["zones"] == {"z1": {"part": 81.96, "t": 29.4}, "z2": {"part": None, "t": None}}        # valeur absente : absente, jamais zéro
    assert [k["value"] for k in r["kpis"]] == ["82,0 %", "2,4 h"] and r["limits"] and r["files"] and r["summary"]
    assert E._texte_valeur(29.4, "min") == "29 min" and E._texte_valeur(None, "%") is None and E._texte_valeur(True, "%") is None
    f.write_text("{", encoding="utf-8")                                                          # fichier illisible : pas de résultat
    assert all("results" not in a for a in E.analyses_block(tmp_path)["items"])
    assert E.analyse_resultats(tmp_path, {"results_file": "../ailleurs.json"}) is None and E.analyse_resultats(None, brut) is None
