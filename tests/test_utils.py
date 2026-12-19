"""Configuration, normalisation des noms et manifeste de provenance."""
import json

from src.utils.config import build_registry, build_settings, load_data_sources, load_provinces
from src.utils.metadata import Manifest, VALUE_NATURES, sha256_file
from src.utils.text import normalize, safe_filename


def test_normalize():
    assert normalize("Bas-Uélé") == "basuele"
    assert normalize("  Nord Kivu ") == "nordkivu"
    assert normalize(None) == ""
    assert safe_filename("a b/c?.gpkg") == "a_b_c_.gpkg"


def test_registre_des_provinces_du_projet():
    reg = load_provinces()
    assert len(reg.provinces) == 26 and len(reg.active) == 8
    assert reg.country_iso3 == "COD"
    assert reg.match("Haut-Uélé").name == "Haut-Uele"
    assert reg.match("CD-TO").name == "Tshopo"
    assert reg.match("Sud Ubangi").active
    assert reg.match("Kinshasa").active is False
    assert reg.match("Province inconnue") is None and reg.match("") is None


def test_find_in_prend_l_ecriture_la_plus_longue():
    reg = load_provinces()
    assert [p.name for p in reg.find_in("GRID3_COD_Haut-Lomami_health_areas.gpkg")] == ["Haut-Lomami"]
    assert [p.name for p in reg.find_in("grid3_cod_kasaï-central_x.gpkg")] == ["Kasai-Central"]
    assert [p.name for p in reg.find_in("grid3_cod_nord-kivu_health_facilities_v8_0.gpkg")] == ["Nord-Kivu"]
    assert reg.find_in("grid3_cod_health_zones_v9_0.gpkg") == []
    assert reg.find_in("settlement_names_provinces.zip") == []


def test_la_zone_d_etude_se_change_par_configuration():
    reg = build_registry({"country": {"iso3": "COD"}, "provinces": [
        {"name": "Ituri", "iso": "CD-IT", "active": False},
        {"name": "Kinshasa", "iso": "CD-KN", "active": True}]})
    assert [p.name for p in reg.active] == ["Kinshasa"]


def test_noms_en_double_refuses():
    import pytest
    with pytest.raises(ValueError):
        build_registry({"provinces": [{"name": "Ituri"}, {"name": "Ituri"}]})


def test_settings(tmp_path, monkeypatch):
    s = build_settings({"paths": {"raw": "d/raw"}, "database": {"url_env": "X_URL"}}, tmp_path)
    assert s.raw == tmp_path / "d/raw" and s.processed == tmp_path / "data/processed"
    assert s.database_url is None
    monkeypatch.setenv("X_URL", "postgresql+psycopg://u:p@localhost/emip")
    assert s.database_url.startswith("postgresql")


def test_sources_declarees():
    src = load_data_sources()["sources"]
    assert set(src["grid3"]["themes"]) == {"health_zones", "health_areas", "settlements", "health_facilities"}
    assert src["hotosm"]["datasets"]["roads"]["required"] is True
    assert {src[k]["category"] for k in ("flowminder", "epidemiological")} == {"B", "C"}


def test_manifeste(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"abc")
    assert sha256_file(f) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    m = Manifest(tmp_path / "manifest.json")
    m.record("geographic/a.bin", url="http://x/a.bin", bytes=3)
    relu = Manifest(tmp_path / "manifest.json")
    assert relu.get("geographic/a.bin")["url"] == "http://x/a.bin"
    assert "recorded_at" in relu.get("geographic/a.bin")
    assert json.loads((tmp_path / "manifest.json").read_text())["entries"]
    assert len(VALUE_NATURES) == 5
