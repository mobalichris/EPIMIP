"""Réseau routier : nœuds aux sommets partagés seulement, longueurs géodésiques, villages situés sans jamais être supprimés."""
import json
import struct

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")

from src.network import road_network as R
from src.utils.config import build_registry, build_settings
from tests.test_dashboard import _gpkg, _point

E = R.ECHELLE
VOIES = {                                   # A et B se touchent en (0,01 ; 0) ; D croise A sans sommet commun (pont) ; C est à part
    "A": [(0.0, 0.0), (0.01, 0.0), (0.02, 0.0)],
    "B": [(0.01, 0.0), (0.01, 0.01)],
    "C": [(1.0, 1.0), (1.01, 1.0)],
    "D": [(0.005, -0.01), (0.005, 0.01)],
}


def _tableaux(voies):
    lon = np.concatenate([[p[0] for p in v] for v in voies.values()])
    lat = np.concatenate([[p[1] for p in v] for v in voies.values()])
    offsets = np.concatenate([[0], np.cumsum([len(v) for v in voies.values()])])
    return np.rint(lon * E).astype(np.int32), np.rint(lat * E).astype(np.int32), offsets


def _ligne(points):
    return struct.pack("<BII", 1, 2, len(points)) + b"".join(struct.pack("<dd", *p) for p in points)


def test_longueurs_sur_l_ellipsoide():
    est = R.segment_lengths(np.array([0.0, 1.0]), np.array([0.0, 0.0]))[0]
    nord = R.segment_lengths(np.array([30.0, 30.0]), np.array([0.0, 1.0]))[0]
    assert est == pytest.approx(111319.49, abs=0.5) and nord == pytest.approx(110574.4, abs=1.0)        # un degré à l'équateur
    a, b = R.ecef(np.array([30.0, 30.01]), np.array([1.0, 1.0]))
    assert np.linalg.norm(a - b) == pytest.approx(R.segment_lengths(np.array([30.0, 30.01]), np.array([1.0, 1.0]))[0], rel=1e-6)


def test_graphe_noeuds_et_composantes():
    lon_i, lat_i, offsets = _tableaux(VOIES)
    g = R.build_graph(lon_i, lat_i, offsets)
    assert len(g["node_lon"]) == 8 and len(g["u"]) == 5                    # A est coupée en deux au sommet partagé avec B ; D ne coupe rien
    assert g["length_m"][:2].sum() == pytest.approx(2226.39, abs=0.1) and g["way"].tolist() == [0, 0, 1, 2, 3]
    c = R.components(8, g["u"], g["v"], g["length_m"])
    assert len(c["component_length_m"]) == 3 and c["component_nodes"].tolist() == [4, 2, 2]
    assert c["component_length_m"][0] == pytest.approx(2226.39 + 1105.74, abs=0.2)                      # A et B forment la composante principale
    assert set(c["node_component"][g["u"][g["way"] == 3]]) == {1}                                       # D, plus longue que C, vient ensuite
    double = R.build_graph(*_tableaux({"A": [(0.0, 0.0), (0.0, 0.0), (0.01, 0.0)]}))
    assert len(double["u"]) == 1 and double["length_m"][0] > 1000                                       # sommet doublé : pas de tronçon nul


def test_point_le_plus_proche_sur_le_trace():
    lon_i, lat_i, offsets = _tableaux(VOIES)
    lon, lat = lon_i / E, lat_i / E
    s = R.snap_points(np.array([0.015, 0.0025, 1.02, 0.5]), np.array([0.001, 0.0, 1.0, 0.5]), lon, lat, offsets, 50.0)
    assert s["segment"].tolist()[:3] == [1, 0, 5] and s["t"][0] == pytest.approx(0.5, abs=1e-6)         # milieu du 2e segment de A, à 110,6 m
    assert s["distance_m"][0] == pytest.approx(110.57, abs=0.05) and s["distance_m"][1] == pytest.approx(0.0, abs=1e-6)
    assert s["t"][2] == 1.0 and s["distance_m"][2] == pytest.approx(1113.0, abs=1.0)                    # au-delà du bout de C : son extrémité
    assert s["distance_m"][3] > 50000 and np.isfinite(s["distance_m"]).all()                            # très loin : situé quand même
    assert set(s["segment"]) <= {0, 1, 3, 5, 7}                                                         # jamais le faux segment entre deux voies


def _projet(racine):
    routes = racine / "data/raw/geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg/roads.gpkg"
    _gpkg(routes, "roads", ["id", "highway", "adm1_name"], [(("way/1", "primary", "Ituri"), _ligne(VOIES["A"])), (("2", "track", "Ituri"), _ligne(VOIES["B"])),
          (("3", None, "Nord-Kivu"), _ligne(VOIES["C"])), (("4", "path", "Ituri"), _ligne(VOIES["D"])), (("5", "proposed", "Ituri"), _ligne([(0.02, 0.0), (0.03, 0.0)])),
          (("6", "primary", "Kinshasa"), _ligne([(0.02, 0.0), (0.05, 0.0)])), (("7", "primary", "Ituri"), None)])
    _gpkg(racine / "data/processed/geographic/villages.gpkg", "villages", ["village_id", "village_name", "as_id", "as_name", "zs_id", "zs_name", "province_name", "settlement_type"], [
        (("V1", "Près", "A1", "Aire 1", "Z1", "Bunia", "Ituri", "village"), _point(0.015, 0.001)), (("V2", "Loin", "A1", "Aire 1", "Z1", "Bunia", "Ituri", "village"), _point(0.02, 0.05)),
        (("V3", "Isolé", "A2", "Aire 2", "Z3", "Beni", "Nord-Kivu", "village"), _point(1.005, 1.0)), (("V4", "Sans position", "A2", "Aire 2", "Z3", "Beni", "Nord-Kivu", "village"), None)])
    registre = build_registry({"provinces": [{"name": "Ituri", "active": True}, {"name": "Nord-Kivu", "active": True}, {"name": "Kinshasa", "active": False}]})
    config = {"road_network": {"source": "geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg/roads.gpkg", "layer": "roads", "province_column": "adm1_name", "class_column": "highway",
                               "excluded_classes": ["proposed"], "sample_spacing_m": 50, "candidate_snap_distances_m": [100, 1000]}}
    return build_settings({}, racine), registre, config


def test_execution_complete_sans_seuil_puis_avec(tmp_path):
    settings, registre, config = _projet(tmp_path)
    r = R.run(settings, registre, config, {"village_network_matching": {"max_snap_distance_m": {"value": None}}})
    assert r["ways"] == {"read": 4, "excluded_by_class": {"proposed": 1}, "without_geometry": 1, "vertices": 9}        # Kinshasa est hors périmètre
    assert r["graph"]["nodes"] == 8 and r["graph"]["edges"] == 5 and r["graph"]["by_class"]["non_renseignee"]["edges"] == 1
    assert r["components"]["count"] == 3 and r["components"]["main_share_of_length"] == pytest.approx(0.501, abs=0.002)
    t = pd.read_csv(tmp_path / "data/processed/networks/village_attachment.csv").set_index("village_id")
    assert len(t) == 4 and t["attachment_status"].tolist() == ["a_determiner"] * 3 + ["sans_coordonnees"]             # aucun village supprimé ni classé
    assert t.loc["V1", "snap_distance_m"] == pytest.approx(110.6, abs=0.1) and t.loc["V1", "edge_class"] == "primary" and t.loc["V1", "component"] == 0
    assert t.loc["V1", "edge_offset_m"] == pytest.approx(556.6, abs=0.2) and t.loc["V1", "edge_length_m"] == pytest.approx(1113.2, abs=0.2)
    assert t.loc["V2", "snap_distance_m"] > 4000 and t.loc["V3", "component"] == 2 and bool(t.loc["V3", "in_main_component"]) is False
    assert pd.isna(t.loc["V4", "snap_distance_m"]) and pd.isna(t.loc["V4", "component"])
    d = r["villages"]["distance_to_network"]
    assert d["villages"] == 3 and d["beyond_m"] == {"100": 2, "1000": 1} and r["villages"]["without_coordinates"] == 1 and r["villages"]["in_main_component"] == 2
    z = pd.read_csv(tmp_path / "data/processed/networks/village_attachment_by_zone.csv").set_index("zs_name")
    assert z.loc["Bunia", ["villages", "located", "in_main_component", "beyond_100_m", "beyond_1000_m"]].tolist() == [2, 2, 2, 2, 1]
    assert z.loc["Beni", ["villages", "located", "in_main_component"]].tolist() == [2, 1, 0]
    with np.load(tmp_path / "data/processed/networks/road_graph.npz") as g:
        assert len(g["u"]) == 5 and g["classes"][g["class_code"]].tolist() == ["primary", "primary", "track", "non_renseignee", "path"] and g["osm_id"].tolist() == [1, 1, 2, 3, 4]
    assert (tmp_path / "data/processed/networks/roads_extract.npz").exists()
    r2 = R.run(settings, registre, config, {"village_network_matching": {"max_snap_distance_m": {"value": 200}}})                 # seuil fixé : relu depuis le cache
    t2 = pd.read_csv(tmp_path / "data/processed/networks/village_attachment.csv").set_index("village_id")
    assert t2["attachment_status"].tolist() == ["rattache", "non_rattachable", "rattache", "sans_coordonnees"] and len(t2) == 4
    assert r2["villages"]["status_counts"] == {"rattache": 2, "non_rattachable": 1, "sans_coordonnees": 1} and r2["graph"] == r["graph"]


def test_numero_osm():
    assert R.osm_number("way/679888683") == 679888683 and R.osm_number(42) == 42 and R.osm_number(None) == -1 and R.osm_number("sans numéro") == -1


def test_erreurs_franches(tmp_path):
    settings, registre, config = _projet(tmp_path)
    ailleurs = build_registry({"provinces": [{"name": "Tshopo", "active": True}]})
    with pytest.raises(R.NetworkError):
        R.run(settings, ailleurs, config, {})                                                           # aucune voie dans les provinces actives
    (tmp_path / "data/processed/geographic/villages.gpkg").unlink()
    with pytest.raises(R.NetworkError):
        R.run(settings, registre, config, {})
