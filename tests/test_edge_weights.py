"""Poids des tronçons : temps tiré de la friction, jamais de valeur hors emprise, barrières signalées, population rattachée."""
import json
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")

from src.monitoring import dashboard_export as E, network_maps as N
from src.network import edge_weights as W, road_network as R
from src.utils.config import build_registry, build_settings
from tests.test_dashboard import _carre, _gpkg, _multi, _point, _polygone
from tests.test_network import _ligne

NODATA = -9999.0


def _tiff(chemin, grille, x0, y0, pas, lignes_par_bande=1):
    """GeoTIFF minimal : une bande de réels 32 bits, non compressé, EPSG:4326."""
    h, w = grille.shape
    donnees = grille.astype("<f4").tobytes()
    bandes = [(i * w * 4, min(lignes_par_bande, h - i) * w * 4) for i in range(0, h, lignes_par_bande)]
    blocs, position = [], 8 + len(donnees)

    def bloc(b):
        nonlocal position
        debut = position
        blocs.append(b)
        position += len(b)
        return debut

    o_pos = bloc(struct.pack(f"<{len(bandes)}I", *[8 + d for d, _ in bandes]))
    o_taille = bloc(struct.pack(f"<{len(bandes)}I", *[t for _, t in bandes]))
    o_pixel = bloc(struct.pack("<3d", pas, pas, 0.0))
    o_ancre = bloc(struct.pack("<6d", 0.0, 0.0, 0.0, x0, y0, 0.0))
    o_cles = bloc(struct.pack("<16H", 1, 1, 0, 3, 1024, 0, 1, 2, 1025, 0, 1, 1, 2048, 0, 1, 4326))
    texte = (str(NODATA) + "\0").encode()
    o_nd = bloc(texte)
    if len(bandes) == 1:                                       # une seule valeur : elle est écrite dans l'entrée elle-même
        o_pos, o_taille = 8, bandes[0][1]
    entrees = [(256, 4, 1, w), (257, 4, 1, h), (258, 3, 1, 32), (259, 3, 1, 1), (273, 4, len(bandes), o_pos), (277, 3, 1, 1), (278, 4, 1, lignes_par_bande), (279, 4, len(bandes), o_taille),
               (339, 3, 1, 3), (33550, 12, 3, o_pixel), (33922, 12, 6, o_ancre), (34735, 3, 16, o_cles), (42113, 2, len(texte), o_nd)]
    ifd = struct.pack("<H", len(entrees)) + b"".join(struct.pack("<HHII", *e) for e in entrees) + struct.pack("<I", 0)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(b"II" + struct.pack("<HI", 42, position) + donnees + b"".join(blocs) + ifd)


def _grille():
    g = np.full((100, 100), 0.003, dtype=np.float32)          # 20 km/h partout
    g[:, 40:43] = 800.0                                       # une rivière nord-sud, trois pixels de large
    g[:, 80:] = NODATA                                        # hors de la zone couverte
    return g


@pytest.mark.parametrize("lignes_par_bande", [1, 100])
def test_lecture_du_raster(tmp_path, lignes_par_bande):
    _tiff(tmp_path / "f.tif", _grille(), 0.0, 0.03, 0.0003, lignes_par_bande)
    r = W.open_raster(tmp_path / "f.tif")
    assert (r["width"], r["height"], r["dx"]) == (100, 100, 0.0003) and r["x0"] == 0.0 and r["y0"] == 0.03
    v = W.sample(r, np.array([0.001, 0.0125, 0.026, 0.5, 0.001]), np.array([0.015, 0.015, 0.015, 0.015, 0.2]))
    assert v[0] == np.float32(0.003) and v[1] == 800 and np.isnan(v[2:]).all()        # sans donnée ou hors emprise : valeur manquante, jamais zéro
    large = W.sample(r, np.array([0.0125, 0.01215, 0.02415, 0.5]), np.array([0.015, 0.015, 0.015, 0.015]), tolerance_px=1)
    assert large[0] == 800 and large[1] == np.float32(0.003) and large[2] == np.float32(0.003) and np.isnan(large[3])      # au cœur de la rivière : barrière ; à un pixel d'un pixel praticable : sa friction


def test_projection_utm():
    est, nord = W.utm_forward(np.array([9.0, 11.0]), np.array([0.0, 50.0]), 32)
    assert est == pytest.approx([500000.0, 643329.124], abs=0.002) and nord == pytest.approx([0.0, 5540547.370], abs=0.002)      # valeurs de référence du fuseau 32N
    sud = W.utm_forward(np.array([9.0]), np.array([-1.0]), 32, north=False)[1]
    assert sud[0] == pytest.approx(10000000 - 110530.5, abs=1.0)


def test_raster_compresse_en_utm(tmp_path):
    PIL = pytest.importorskip("PIL")
    from PIL import Image, TiffImagePlugin

    grille = np.full((10, 10), 0.02, dtype=np.float32)
    grille[6, 3], grille[0, 0], grille[9, 9] = 0.003, 0.0, np.nan             # une route ; une friction nulle, sans signification ; un pixel sans donnée
    ifd = TiffImagePlugin.ImageFileDirectory_v2()
    for balise, genre, valeur in ((33550, 12, (30.0, 30.0, 0.0)), (33922, 12, (0.0, 0.0, 0.0, 500000.0, 300.0, 0.0)), (34735, 3, (1, 1, 0, 2, 1024, 0, 1, 1, 3072, 0, 1, 32632)), (42113, 2, "nan")):
        ifd[balise] = valeur
        ifd.tagtype[balise] = genre
    Image.fromarray(grille).save(tmp_path / "utm.tif", compression="tiff_lzw", tiffinfo=ifd)
    r = W.open_raster(tmp_path / "utm.tif")
    assert r["crs"] == ("utm", 32, True) and r["compression"] == 5 and (r["width"], r["height"]) == (10, 10)
    v = W.sample(r, np.array([9.001, 9.0001, 9.0026, 8.9]), np.array([0.001, 0.0026, 0.0001, 0.001]))
    assert v[0] == np.float32(0.003) and np.isnan(v[1]) and np.isnan(v[2]) and np.isnan(v[3])     # route lue au bon pixel ; friction nulle, sans donnée et hors emprise : manquant
    assert r["non_positive"] == 1
    assert W.sample(r, np.array([9.0013]), np.array([0.001]), tolerance_px=1)[0] == np.float32(0.003)


def test_raster_non_pris_en_charge(tmp_path):
    (tmp_path / "faux.tif").write_bytes(b"pas un tiff, vraiment pas")
    with pytest.raises(W.WeightsError):
        W.open_raster(tmp_path / "faux.tif")


def _projet(racine, avec_raster=True):
    voies = {"A": [(0.001, 0.015), (0.020, 0.015)], "B": [(0.001, 0.005), (0.010, 0.005)], "C": [(0.020, 0.005), (0.028, 0.005)], "D": [(1.0, 1.0), (1.01, 1.0)]}
    _gpkg(racine / "data/raw/geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg/roads.gpkg", "roads", ["id", "highway", "adm1_name"],
          [((f"way/{i}", "track", "Ituri"), _ligne(v)) for i, v in enumerate(voies.values(), 1)])
    _gpkg(racine / "data/processed/geographic/villages.gpkg", "villages", ["village_id", "village_name", "as_id", "as_name", "zs_id", "zs_name", "province_name", "settlement_type"], [
        (("V1", "Sur B", "A1", "Aire 1", "Z1", "Bunia", "Ituri", "village"), _point(0.005, 0.0051)), (("V2", "Aussi sur B", "A1", "Aire 1", "Z1", "Bunia", "Ituri", "village"), _point(0.008, 0.0049)),
        (("V3", "Sur A", "A2", "Aire 2", "Z1", "Bunia", "Ituri", "village"), _point(0.004, 0.0151)), (("V4", "Trop loin", "A2", "Aire 2", "Z1", "Bunia", "Ituri", "village"), _point(0.5, 0.5))])
    _gpkg(racine / "data/processed/geographic/health_areas.gpkg", "health_areas", ["as_id", "as_name", "zs_id", "zs_name", "province_name"], [
        (("A1", "Aire 1", "Z1", "Bunia", "Ituri"), _multi(_polygone(_carre(0.0, 0.0, 0.03)[:2] + [(0.03, 0.01), (0.0, 0.01), (0.0, 0.0)]))),
        (("A2", "Aire 2", "Z1", "Bunia", "Ituri"), _multi(_polygone([(0.0, 0.01), (0.03, 0.01), (0.03, 0.03), (0.0, 0.03), (0.0, 0.01)])))])
    (racine / "data/processed/population").mkdir(parents=True)
    pd.DataFrame({"village_id": ["V1", "V2", "V3", "V4"], "population": [100.0, 50.0, 30.0, 999.0]}).to_csv(racine / "data/processed/population/population_villages.csv", index=False)
    if avec_raster:
        _tiff(racine / "data/friction_essai.tif", _grille(), 0.0, 0.03, 0.0003)
    settings = build_settings({}, racine)
    registre = build_registry({"provinces": [{"name": "Ituri", "active": True}]})
    reseau = {"road_network": {"source": "geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg/roads.gpkg", "layer": "roads", "province_column": "adm1_name", "class_column": "highway",
                               "excluded_classes": [], "sample_spacing_m": 50, "candidate_snap_distances_m": [1000]},
              "edge_weights": {"friction_raster": "friction_essai.tif", "friction_unit": "minutes_par_metre", "sample_spacing_m": 30, "barrier_threshold_min_per_m": 100, "area_tolerance_deg": 0.0001}}
    R.run(settings, registre, reseau, {"village_network_matching": {"max_snap_distance_m": {"value": 5000}}})
    return settings, reseau


def test_temps_population_et_aires(tmp_path):
    settings, config = _projet(tmp_path)
    r = W.run(settings, config)
    with np.load(tmp_path / "data/processed/networks/edge_weights.npz") as z:
        t, couverture, eau, pop, nb, aire, ids = (z[k] for k in ("travel_time_min", "friction_coverage", "barrier_m", "population_attached", "villages_attached", "area_index", "area_ids"))
    longueur_a, longueur_b = 0.019 * 111319.49, 0.009 * 111319.49
    assert t[1] == pytest.approx(longueur_b * 0.003, rel=1e-4) and eau[1] == 0                            # B : 1 002 m à 20 km/h, soit 3 minutes
    assert t[0] == pytest.approx(longueur_a * 0.003, rel=1e-4) and eau[0] == pytest.approx(100.2, abs=31)   # A franchit la rivière : même friction que le reste, mètres comptés
    assert np.isnan(t[2]) and 0.4 < couverture[2] < 0.6 and np.isnan(eau[2])                              # C sort de l'emprise : pas de temps, pas de zéro
    assert np.isnan(t[3]) and couverture[3] == 0                                                          # D est hors du raster
    assert pop.tolist() == [30.0, 150.0, 0.0, 0.0] and nb.tolist() == [1, 2, 0, 0]                        # V4, non rattachable, ne charge aucun tronçon
    assert ids[aire[:3]].tolist() == ["A2", "A1", "A1"] and aire[3] == -1
    tt = r["travel_time"]
    assert tt["edges_with_time"] == 2 and tt["edges_crossing_barrier"] == 1 and tt["speed_kmh_quantiles"]["p50"] == pytest.approx(20.0, abs=0.01)
    assert tt["by_class"]["track"]["km_with_time"] == pytest.approx((longueur_a + longueur_b) / 1000, abs=0.06) and tt["by_class"]["track"]["speed_kmh"] == pytest.approx(20.0, abs=0.01)
    assert r["population"]["population_attached"] == 180 and r["areas"] == {"areas": 2, "edges_located": 3, "edges_outside_areas": 1}
    aires = json.loads((tmp_path / "data/processed/networks/areas_simplified.json").read_text(encoding="utf-8"))
    assert [a["as_id"] for a in aires] == ["A1", "A2"] and "flow_volume" in r["definitions"]


def test_sans_raster_le_temps_reste_manquant(tmp_path):
    settings, config = _projet(tmp_path, avec_raster=False)
    r = W.run(settings, config)
    with np.load(tmp_path / "data/processed/networks/edge_weights.npz") as z:
        assert np.isnan(z["travel_time_min"]).all() and z["population_attached"].sum() == 180
    assert r["travel_time"]["status"] == "raster de friction absent"
    (tmp_path / "data/processed/networks/road_graph.npz").unlink()
    with pytest.raises(W.WeightsError):
        W.run(settings, config)


def test_cartes_par_zone(tmp_path):
    settings, config = _projet(tmp_path)
    assert N.write_maps(tmp_path, {"Ituri"}) is None                                               # sans poids des tronçons, pas de carte
    W.run(settings, config)
    index = N.write_maps(tmp_path, {"Ituri"}, step_m=60)
    assert index == {"Z1": {"file": "Z1.js", "edges": 3, "km": 4.0, "km_time": 3.1, "hours": 0.2, "population": 180}}       # le tronçon hors de toute aire n'est sur aucune carte
    texte = (tmp_path / "app/data/reseau/Z1.js").read_text(encoding="utf-8")
    z = json.loads(texte[texte.index("] = ") + 4:].rstrip().rstrip(";"))
    assert z["nom"] == "Bunia" and [a[0] for a in z["aires"]] == ["A1", "A2"] and z["classes"] == ["track"]
    assert z["flux"] is False and [a[3] for a in z["aires"]] == [None, None]                       # flux non calculés : aucune valeur, pas de zéro
    a, b, c = z["e"]
    assert a[:6] == [1, 0, 2115, 635, 30, 1] and b[:6] == [0, 0, 1002, 301, 150, 2] and c[:6] == [0, 0, 891, None, 0, 0]     # aire, classe, mètres, centièmes de minute (absent hors raster), population, villages
    assert a[6:8] == [None, None]                                                                  # flux et flux propre à la zone : manquants tant que l'affectation n'a pas tourné
    assert a[8:10] == [100, 1500] and a[8] + sum(a[10::2]) == 2000 and len(a) == 12                # tracé : premier point puis écarts, jusqu'à l'extrémité (aucun sommet inventé)
    assert N.overview_info(tmp_path) is None and not (tmp_path / "app/data/reseau/flux.js").exists()
    assert sorted(v[2] for v in z["v"]) == ["Aussi sur B", "Sur A", "Sur B", "Trop loin"] and {v[2]: v[4] for v in z["v"]}["Trop loin"] == 0
    avant = (tmp_path / "app/data/reseau/Z1.js").stat().st_mtime_ns
    assert N.write_maps(tmp_path, {"Ituri"}, step_m=60) == index and (tmp_path / "app/data/reseau/Z1.js").stat().st_mtime_ns == avant      # relu depuis le cache
    assert N.write_maps(tmp_path, {"Tshopo"}, step_m=30) == {}


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent : la page se vérifie dans le navigateur")
def test_onglet_reseau_avec_carte(tmp_path):
    settings, config = _projet(tmp_path)
    W.run(settings, config)
    (tmp_path / "data/processed/population/population_zones.csv").write_text("zs_id,zs_name,province_name,population,area_km2,density_per_km2,n_areas\nZ1,Bunia,Ituri,180,10,18,2\n")
    d = E.build(settings, build_registry({"provinces": [{"name": "Ituri", "active": True}]}))
    assert d["network"]["maps"]["Z1"]["edges"] == 3 and d["network"]["weights"]["status"] == "calcule" and d["network"]["flows"] is None
    racine = Path(__file__).resolve().parents[1]
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    assert b["defauts"] == [] and "Charge de chaque aire de santé" in b["cartes"]["Z1"]["page"] and "carte-reseau" in b["cartes"]["Z1"]["page"]
    assert "n'est pas encore calculé" in b["cartes"]["Z1"]["page"] and "Flux de mobilité" not in b["cartes"]["Z1"]["page"] and b["flux"] is None
    a1, a2 = b["cartes"]["Z1"]["aires"]
    assert (a1["nom"], a1["n"], a1["pop"], a1["rattaches"], a1["loin"]) == ("Aire 1", 2, 150, 2, 0) and (a2["n"], a2["pop"], a2["rattaches"], a2["loin"]) == (1, 30, 1, 1)
    assert a1["min"] == pytest.approx(3.01, abs=0.01) and a1["mTemps"] == 1002 and a1["m"] == 1002 + 891          # le tronçon hors raster compte en longueur, pas en temps
    assert b["cartes"]["Z1"]["troncons"][2][2] is None
