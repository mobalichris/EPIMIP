"""Ponts et rivières d'OpenStreetMap : lecture des géométries GeoPackage sans bibliothèque géospatiale, attribut bridge, type river."""
import struct

import numpy as np
import pytest

from src.network import osm_crossings as O
from tests.test_zone_axes import _gpkg


def _entete(enveloppe: int = 0, vide: bool = False) -> bytes:
    return b"GP\x00" + bytes([1 | (enveloppe << 1) | (0x10 if vide else 0)]) + struct.pack("<i", 4326) + b"\x00" * O.ENVELOPE_BYTES[enveloppe]


def _ligne(points, code: int = 2, ordre: str = "<") -> bytes:
    dims = len(points[0])
    return struct.pack(ordre + "BII", 1 if ordre == "<" else 0, code, len(points)) + b"".join(struct.pack(ordre + "d" * dims, *p) for p in points)


def test_ligne_simple_avec_ou_sans_enveloppe_et_dans_les_deux_ordres_d_octets():
    points = [(29.5, -1.25), (29.6, -1.3), (29.7, -1.2)]
    for blob in (_entete() + _ligne(points), _entete(1) + _ligne(points), _entete(3) + _ligne(points), _entete() + _ligne(points, ordre=">")):
        lignes = O.gpkg_lines(blob)
        assert len(lignes) == 1 and lignes[0].tolist() == [list(p) for p in points]


def test_altitude_et_mesure_ignorees_seules_longitude_et_latitude_sont_lues():
    assert O.gpkg_lines(_entete() + _ligne([(1.0, 2.0, 900.0), (3.0, 4.0, 950.0)], code=1002))[0].tolist() == [[1.0, 2.0], [3.0, 4.0]]              # ISO : Z
    assert O.gpkg_lines(_entete() + _ligne([(1.0, 2.0, 900.0), (3.0, 4.0, 950.0)], code=0x80000002))[0].tolist() == [[1.0, 2.0], [3.0, 4.0]]        # EWKB : Z
    assert O.gpkg_lines(_entete() + _ligne([(1.0, 2.0, 9.0, 7.0), (3.0, 4.0, 9.0, 7.0)], code=3002))[0].tolist() == [[1.0, 2.0], [3.0, 4.0]]        # Z et M


def test_ligne_en_plusieurs_morceaux():
    multi = struct.pack("<BII", 1, 5, 2) + _ligne([(0.0, 0.0), (1.0, 1.0)]) + _ligne([(5.0, 5.0), (6.0, 6.0), (7.0, 7.0)])
    lignes = O.gpkg_lines(_entete() + multi)
    assert [len(l) for l in lignes] == [2, 3] and lignes[1][-1].tolist() == [7.0, 7.0]


def test_ce_qui_n_est_pas_une_ligne_ne_donne_rien():
    point = struct.pack("<BIdd", 1, 1, 29.0, -1.0)
    for blob in (None, b"", b"XX\x00\x01" + b"\x00" * 30, _entete() + point, _entete(vide=True) + _ligne([(0.0, 0.0), (1.0, 1.0)]), _entete() + _ligne([(0.0, 0.0), (1.0, 1.0)])[:20],
                 _entete() + _ligne([(0.0, 0.0)])):
        assert O.gpkg_lines(blob) == []


def test_identifiant_de_voie():
    assert O._way_id("way/123") == 123 and O._way_id("456") == 456
    assert O._way_id("node/123") is None and O._way_id("relation/9") is None and O._way_id(None) is None


def test_ponts_seules_les_voies_qui_portent_l_attribut(tmp_path):
    f = tmp_path / "roads.gpkg"
    trait = [(0.0, 0.0), (1.0, 0.0)]
    _gpkg(f, "roads", ["id", "bridge", "name", "adm1_name"], [(("way/7", "yes", "Pont Lowa", "Tshopo"), trait), (("way/3", "low_water_crossing", None, "Ituri"), trait),
                                                             (("way/5", "no", None, "Ituri"), trait), (("way/6", None, None, "Ituri"), trait), (("node/8", "yes", None, "Ituri"), trait)])
    p = O.bridges(f)
    assert p["way"].tolist() == [3, 7] and p["kind"].tolist() == ["low_water_crossing", "yes"] and p["name"].tolist() == ["", "Pont Lowa"] and p["province"].tolist() == ["Ituri", "Tshopo"]


def test_rivieres_type_river_seulement_et_dans_l_emprise(tmp_path):
    f = tmp_path / "waterways.gpkg"
    _gpkg(f, "waterways", ["id", "name", "waterway"], [(("way/1", "Ituri", "river"), [(29.0, 1.0), (29.5, 1.2), (30.0, 1.1)]), (("way/2", None, "river"), [(10.0, 1.0), (10.5, 1.0)]),
                                                       (("way/3", "Ruisseau", "stream"), [(29.0, 1.0), (29.1, 1.0)])])
    r = O.rivers(f, bbox=(28.0, 0.0, 31.0, 2.0))
    assert r["osm_id"].tolist() == [1] and r["name"].tolist() == ["Ituri"] and r["offsets"].tolist() == [0, 3] and r["part_feature"].tolist() == [0]
    assert r["lon"].tolist() == [290000000, 295000000, 300000000] and r["lat"].dtype == np.int32
    assert O.rivers(f)["osm_id"].tolist() == [1, 2]                                              # sans emprise : toutes les rivières ; le ruisseau n'en est jamais une
    assert O.rivers(f, kinds=("river", "stream"))["kind"].tolist() == ["river", "river", "stream"]


def test_fichier_absent_ou_sans_la_colonne_attendue(tmp_path):
    with pytest.raises(O.CrossingError, match="absent"):
        O.bridges(tmp_path / "rien.gpkg")
    f = tmp_path / "routes.gpkg"
    _gpkg(f, "roads", ["id", "name"], [(("way/1", None), [(0.0, 0.0), (1.0, 0.0)])])
    with pytest.raises(O.CrossingError, match="bridge"):
        O.bridges(f)
