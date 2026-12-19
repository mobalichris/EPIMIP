"""Import géographique de bout en bout sur un jeu GRID3 miniature.

Nécessite GeoPandas : ces tests tournent sur le poste de développement.
Le jeu contient volontairement des pièges : province inactive, ancienne version
à ignorer, couche en double, polygone invalide, identifiant dupliqué, village
hors de son aire, zone contradictoire, paquet par province qui remplace la
version nationale.
"""
import json

import pandas as pd
import pytest

gpd = pytest.importorskip("geopandas")
from shapely.geometry import Point, Polygon, box  # noqa: E402

from src.ingestion import geographic_import as gi  # noqa: E402
from src.ingestion import validation as val  # noqa: E402
from src.utils.config import build_registry, build_settings  # noqa: E402
from src.utils.metadata import Manifest  # noqa: E402

METRIC = "+proj=laea +lat_0=0.5 +lon_0=25 +datum=WGS84 +units=m +no_defs"
PROV = {"Ituri": "P_IT", "Tshopo": "P_TO", "Kinshasa": "P_KN"}
ZONES = {"Z1": ("Ituri", box(0, 0, 2, 1)), "Z2": ("Tshopo", box(3, 0, 4, 2)), "Z3": ("Kinshasa", box(10, 0, 11, 1))}
NOEUD_PAPILLON = Polygon([(3, 0), (4, 1), (4, 0), (3, 1), (3, 0)])     # polygone invalide (auto-intersection)
# (identifiant GRID3, zone, géométrie, nom). A5 est livrée en deux morceaux ; la dernière aire n'a pas de code.
AIRES = [("A1", "Z1", box(0, 0, 1, 1), None), ("A2", "Z1", box(1, 0, 2, 1), None),
         ("A3", "Z2", NOEUD_PAPILLON, None),
         ("A5", "Z2", box(3, 1, 3.2, 2), None), ("A5", "Z2", box(3.2, 1, 3.5, 2), None),
         (None, "Z2", box(3.5, 1, 4, 2), "Aire sans code"),
         ("A4", "Z3", box(10, 0, 11, 1), None)]


def commun(zone):
    province = ZONES[zone][0]
    return {"pays": "RDC", "iso3": "COD", "province": province, "prov_uid": PROV[province],
            "antenne": "Antenne", "zonesante": f"Zone {zone}", "zs_uid": zone,
            "date": "2026", "source_acronym": "TEST", "sourceid": "T_001"}


def couche_zones(ids):
    return gpd.GeoDataFrame([{**commun(z), "edit_par": "t", "grid3id": f"g_{z}"} for z in ids],
                            geometry=[ZONES[z][1] for z in ids], crs=4326)


def couche_aires(defs):
    lignes = [{**commun(z), "airesante": nom or f"Aire {a}", "as_uid": a, "asnom_alt": None,
               "edit_par": "t", "grid3id": f"g_{a}_{k}"} for k, (a, z, _, nom) in enumerate(defs)]
    return gpd.GeoDataFrame(lignes, geometry=[g for _, _, g, _ in defs], crs=4326)


def couche_villages(lignes, col_precision="precision", zone_declaree=None):
    """lignes : (identifiant, aire déclarée, zone réelle, lon, lat, type, enclavement).

    zone_declaree : {identifiant: zone} pour simuler une zone de santé contradictoire.
    Une aire déclarée qui ne commence pas par « A » est un nom d'aire sans code GRID3.
    """
    data = [{**commun(z), "airesante": f"Aire {a}" if a.startswith("A") and len(a) == 2 else a,
             "as_uid": a if a.startswith("A") and len(a) == 2 else None, "localite": f"Village {i}",
             "localitetype": t, "localite_alt": None, "enclav": e, "enclavdate": None,
             "lat": y, "lon": x, col_precision: 5.0, "grid3id": i}
            for i, a, z, x, y, t, e in lignes]
    for ligne in data:
        if zone_declaree and ligne["grid3id"] in zone_declaree:
            ligne["zs_uid"] = zone_declaree[ligne["grid3id"]]
    return gpd.GeoDataFrame(data, geometry=[Point(x, y) for _, _, _, x, y, _, _ in lignes], crs=4326)


def couche_structures(lignes):
    data = [{**commun(z), "airesante": f"Aire {a}", "as_uid": a, "localite": None, "essnom1": f"CS {i}",
             "essnom2": None, "esstype": "Centre de Santé", "typeorig": None, "dhis2": f"d_{i}",
             "categorie": "Publique", "vaccfixe": "Oui", "frigo": None, "frigofct": None,
             "lat": y, "lon": x, "precision": None, "origine": "t", "grid3id": i}
            for i, a, z, x, y in lignes]
    return gpd.GeoDataFrame(data, geometry=[Point(x, y) for *_, x, y in lignes], crs=4326)


@pytest.fixture()
def projet(tmp_path):
    settings = build_settings({"crs": {"storage": "EPSG:4326", "metric": METRIC}}, tmp_path)
    registry = build_registry({"country": {"iso3": "COD"}, "provinces": [
        {"name": "Ituri", "iso": "CD-IT", "active": True},
        {"name": "Tshopo", "iso": "CD-TO", "active": True},
        {"name": "Kinshasa", "iso": "CD-KN", "active": False}]})
    g3 = settings.raw / "geographic" / "grid3"
    m = Manifest(settings.raw / "manifest.json")

    def ecrire(gdf, rel, couche, **infos):
        chemin = g3 / rel
        chemin.parent.mkdir(parents=True, exist_ok=True)
        gdf.to_file(chemin, layer=couche, driver="GPKG")
        return chemin

    # zones de santé : version 9 (à lire) et version 8 (à ignorer)
    ecrire(couche_zones(["Z1", "Z2", "Z3"]), "health_zones/hz_v9.gpkg", "GRID3_COD_health_zones_v9_0")
    m.record("geographic/grid3/health_zones/hz_v9.gpkg", source="grid3", theme="health_zones",
             dataset_id="zs9", dataset_title="GRID3 COD - Health Zones v9.0", dataset_modified="2026-09-29")
    vieux = couche_zones(["Z1"])
    vieux["zs_uid"] = "ZVIEUX"
    ecrire(vieux, "health_zones/hz_v8.gpkg", "GRID3_COD_health_zones_v8_0")
    m.record("geographic/grid3/health_zones/hz_v8.gpkg", source="grid3", theme="health_zones",
             dataset_id="zs8", dataset_title="GRID3 COD - Health Zones v8.0", dataset_modified="2026-01-21")

    # aires de santé : couche nationale + copie par province dans le même fichier
    ecrire(couche_aires(AIRES), "health_areas/ha.gpkg", "GRID3_COD_health_areas_v9_0")
    ecrire(couche_aires(AIRES[:2]), "health_areas/ha.gpkg", "GRID3_COD_Ituri_health_areas_v9_0.gpkg")
    m.record("geographic/grid3/health_areas/ha.gpkg", source="grid3", theme="health_areas",
             dataset_id="as9", dataset_title="GRID3 COD - Health Areas v9.0", dataset_modified="2026-09-29")

    # localités : un fichier par province dans une archive extraite
    base = "settlements/archive/settlement_names/"
    ecrire(couche_villages([("V1", "A1", "Z1", 0.5, 0.5, "Village", None),
                            ("V2", "A1", "Z1", 1.5, 0.5, "Village", None),      # se trouve dans A2
                            ("V3", "A1", "Z1", 0.5, 1.5, "Campement", None)]),  # hors de toute aire (v9)
           base + "GRID3_COD_Ituri_settlement_names_v9_0.gpkg", "ituri")
    ecrire(couche_villages([("V4", "A3", "Z2", 3.2, 0.5, "Village", "Oui"),
                            ("V4", "A3", "Z2", 3.3, 0.5, "Quaŕtier", "Non"),    # identifiant en double
                            ("V6", "A3", "Z2", 3.25, 0.5, None, None),
                            ("V10", "Aire sans code", "Z2", 3.75, 1.5, "Village", None)],   # aire sans code GRID3
                           zone_declaree={"V6": "Z1"}),                          # zone contradictoire
           base + "GRID3_COD_Tshopo_settlement_names_v9_0.gpkg", "tshopo")
    ecrire(couche_villages([("V9", "A4", "Z3", 10.5, 0.5, "Village", None)]),
           base + "GRID3_COD_Kinshasa_settlement_names_v9_0.gpkg", "kinshasa")
    m.record("geographic/grid3/settlements/archive", source="grid3", theme="settlements",
             dataset_id="loc9", dataset_title="GRID3 COD - Settlement Names v9.0", dataset_modified="2026-09-29")

    ecrire(couche_structures([("F1", "A1", "Z1", 0.4, 0.4), ("F2", "A3", "Z2", 3.2, 0.6),
                              ("F3", "A4", "Z3", 10.5, 0.5)]),
           "health_facilities/hf.gpkg", "GRID3_COD_health_facilities_v9_0")
    m.record("geographic/grid3/health_facilities/hf.gpkg", source="grid3", theme="health_facilities",
             dataset_id="hf9", dataset_title="GRID3 COD - Health Facilities v9.0", dataset_modified="2026-09-29")

    # paquet Ituri plus récent : une aire et un village de plus, colonnes légèrement différentes
    paquet = "province_packages/grid3_cod_it_geospatial_data_layers.gpkg"
    ecrire(couche_zones(["Z1"]).assign(OBJECTID=1), paquet, "grid3_cod_it_health_zones")
    ecrire(couche_aires(AIRES[:2] + [("A6", "Z1", box(0, 1, 1, 2), None)]), paquet, "grid3_cod_it_health_areas")
    ecrire(couche_villages([("V1", "A1", "Z1", 0.5, 0.5, "Village", None),
                            ("V2", "A1", "Z1", 1.5, 0.5, "Village", None),
                            ("V3", "A1", "Z1", 0.5, 1.5, "Campement", None),
                            ("V7", "A6", "Z1", 0.6, 1.6, "Village", None)], col_precision="precision_"),
           paquet, "grid3_cod_it_settlement_names")
    ecrire(couche_structures([("F1", "A1", "Z1", 0.4, 0.4), ("F8", "A6", "Z1", 0.5, 1.4)]),
           paquet, "grid3_cod_it_health_facilities")
    m.record("geographic/grid3/" + paquet, source="grid3", theme="province_package", province="Ituri",
             dataset_id="it", dataset_title="GRID3 COD - Ituri - Geospatial Data Layers",
             dataset_modified="2026-09-29")
    return settings, registry


def test_import_de_bout_en_bout(projet):
    settings, registry = projet
    rapport = gi.run_import(settings, registry)
    sortie = settings.processed / "geographic"

    # --- provinces actives seulement, limites = réunion des zones de santé
    provinces = gpd.read_file(sortie / "provinces.gpkg")
    assert sorted(provinces["province_name"]) == ["Ituri", "Tshopo"]
    ituri = provinces.set_index("province_name").loc["Ituri"]
    assert ituri["iso_code"] == "CD-IT" and ituri["n_zones"] == 1 and ituri["n_areas"] == 3 and ituri["n_villages"] == 4

    # --- zones : version la plus récente seule, province inactive écartée
    zones = gpd.read_file(sortie / "health_zones.gpkg")
    assert sorted(zones["zs_id"]) == ["Z1", "Z2"]
    assert zones.crs.to_epsg() == 4326
    # --- référentiel national des noms : la zone de la province inactive y figure, signalée hors zone d'étude
    national = pd.read_csv(sortie / "health_zones_national.csv").set_index("zs_id")
    assert sorted(national.index) == ["Z1", "Z2", "Z3"]
    assert national["in_study_area"].to_dict() == {"Z1": True, "Z2": True, "Z3": False}
    assert national.loc["Z3", "province_name"] == "Kinshasa" and national.loc["Z3", "zs_name"] == "Zone Z3"

    # --- aires : le paquet Ituri remplace la version nationale, pas de double lecture
    aires = gpd.read_file(sortie / "health_areas.gpkg").set_index("as_id")
    sans_code = "emip_Z2_airesanscode"
    assert sorted(aires.index) == ["A1", "A2", "A3", "A5", "A6", sans_code]     # A5 : une seule ligne
    assert aires.loc["A5", "merged_parts"] == 2 and aires.loc["A1", "merged_parts"] == 1
    assert 6000 < aires.loc["A5", "area_km2"] < 6400                           # les deux morceaux réunis
    assert aires.loc[sans_code, "as_id_origin"] == "derive_zone_nom" and aires.loc["A1", "as_id_origin"] == "grid3"
    assert aires.loc[sans_code, "n_villages"] == 1                              # lien conservé avec V10
    assert aires.loc["A6", "source_dataset"].startswith("GRID3 COD - Ituri")
    assert aires.loc["A3", "geometry_status"] == "reparee" and aires.loc["A1", "geometry_status"] == "valide"
    assert aires.loc["A3"].geometry.is_valid
    assert 12000 < aires.loc["A1", "area_km2"] < 12700          # un degré carré à l'équateur
    assert aires.loc["A5", "n_villages"] == 0 and aires.loc["A6", "n_villages"] == 1

    # --- villages : rien n'est supprimé, chaque écart est qualifié
    villages = gpd.read_file(sortie / "villages.gpkg")
    assert len(villages) == 8 and "V9" not in set(villages["village_id"])
    v = villages.drop_duplicates("village_id").set_index("village_id")
    assert v.loc["V1", "admin_match"] == val.MATCH_OK
    assert v.loc["V2", "admin_match"] == val.MATCH_OTHER_AREA and v.loc["V2", "as_id_spatial"] == "A2"
    assert v.loc["V2", "as_id"] == "A1"                          # l'aire déclarée n'est pas modifiée
    assert 50000 < v.loc["V2", "dist_declared_area_m"] < 60000   # un demi-degré
    assert v.loc["V3", "as_id_spatial"] == "A6"                  # aire ajoutée par le paquet
    assert v.loc["V7", "admin_match"] == val.MATCH_OK
    assert v.loc["V10", "as_id"] == sans_code and v.loc["V10", "admin_match"] == val.MATCH_OK
    assert v.loc["V10", "as_id_origin"] == "derive_zone_nom"
    assert v.loc["V6", "admin_match"] == val.MATCH_OK and bool(v.loc["V6", "zone_mismatch"]) is True
    assert (villages["village_id"] == "V4").sum() == 2
    assert set(villages.loc[villages["village_id"] == "V4", "id_status"]) == {val.ID_DUPLICATE}
    assert set(villages["settlement_type"].dropna()) == {"village", "campement", "quartier"}
    assert v.loc["V6", "settlement_type"] is None or pd.isna(v.loc["V6", "settlement_type"])
    assert v.loc["V1", "coord_precision"] == 5.0                 # colonne « precision_ » du paquet reconnue
    assert v.loc["V1", "province_name"] == "Ituri" and v.loc["V1", "province_id"] == "P_IT"

    # --- structures
    structures = gpd.read_file(sortie / "health_facilities.gpkg")
    assert sorted(structures["facility_id"]) == ["F1", "F2", "F8"]

    # --- rapport
    r = json.loads((sortie / "import_report.json").read_text())
    assert r == json.loads(json.dumps(rapport, default=str))
    assert r["layers"]["villages"]["rows"] == 8 and r["layers"]["villages"]["by_province"] == {"Ituri": 4, "Tshopo": 4}
    remplacement = r["sources"]["villages"]["province_packages"]["Ituri"]
    assert (remplacement["national_rows"], remplacement["package_rows"]) == (3, 4)
    assert r["checks"]["identifiers"]["villages"]["duplicated_rows"] == 2
    assert r["checks"]["geometry"]["health_areas"] == {"null_or_empty": 0, "invalid": 1, "repaired": 1}
    assert r["checks"]["spatial_match"]["villages"]["status"] == {val.MATCH_OK: 6, val.MATCH_OTHER_AREA: 2}
    assert r["checks"]["area_ids"]["derived_rows"] == {"health_areas": 1, "villages": 1, "health_facilities": 0}
    assert r["checks"]["area_ids"]["merged_split_areas"] == [
        {"as_id": "A5", "as_name": "Aire A5", "zs_name": "Zone Z2", "parts": 2}]
    ids_aires = r["checks"]["identifiers"]["health_areas"]
    assert ids_aires["missing"] == 0 and ids_aires["duplicated_rows"] == 0
    assert r["checks"]["declared_links"]["villages_zone_differs_from_area_zone"] == 1
    assert r["checks"]["declared_links"]["areas_to_zones"]["unknown"] == 0
    assert r["checks"]["coverage"]["areas_without_village"] == 2            # A2 et A5
    assert r["checks"]["settlement_types"]["by_province"]["Tshopo"]["quartier"] == 1

    # --- fichiers d'anomalies
    rattachement = pd.read_csv(sortie / "anomalies" / "villages_rattachement.csv")
    assert sorted(rattachement["village_id"]) == ["V2", "V3"]
    assert len(pd.read_csv(sortie / "anomalies" / "villages_identifiants.csv")) == 2
    assert sorted(pd.read_csv(sortie / "anomalies" / "aires_sans_village.csv")["as_id"]) == ["A2", "A5"]


def test_changer_les_provinces_actives_change_le_resultat(projet):
    settings, _ = projet
    registry = build_registry({"country": {"iso3": "COD"}, "provinces": [
        {"name": "Ituri", "iso": "CD-IT", "active": False},
        {"name": "Tshopo", "iso": "CD-TO", "active": False},
        {"name": "Kinshasa", "iso": "CD-KN", "active": True}]})
    gi.run_import(settings, registry)
    sortie = settings.processed / "geographic"
    assert list(gpd.read_file(sortie / "provinces.gpkg")["province_name"]) == ["Kinshasa"]
    assert list(gpd.read_file(sortie / "villages.gpkg")["village_id"]) == ["V9"]     # paquet Ituri ignoré


def test_donnees_brutes_absentes(tmp_path):
    settings = build_settings({"crs": {"storage": "EPSG:4326", "metric": METRIC}}, tmp_path)
    registry = build_registry({"provinces": [{"name": "Ituri", "active": True}]})
    with pytest.raises(gi.GeographicImportError):
        gi.run_import(settings, registry)
