"""Population : allocation des cellules aux villages et calcul sur raster."""
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.spatial import population_analysis as pa


def test_allocation_au_village_le_plus_proche_de_la_meme_aire():
    # aire 1 : villages 0 et 1 ; aire 2 : village 2 ; aire 3 : aucun village
    alloc = pa.VillageAllocator([0.25, 0.75, 1.5], [0.5, 0.5, 0.5], [1, 1, 2], n_areas=3)
    alloc.add_cells(lon=[0.20, 0.80, 0.40, 0.99, 1.5, 2.5, 5.0],
                    lat=[0.50, 0.50, 0.90, 0.50, 0.5, 0.5, 0.5],
                    population=[10, 20, 5, 7, 3, 9, 100],
                    area=[1, 1, 1, 1, 2, 3, 0])
    # la cellule en (0,99 ; 0,5) est plus proche du village de l'aire 2, mais reste dans son aire
    assert alloc.population.tolist() == [15.0, 27.0, 3.0]
    assert alloc.cells.tolist() == [2, 2, 1]
    assert alloc.area_total.tolist() == [100.0, 42.0, 3.0, 9.0]        # indice 0 : hors de toute aire
    assert alloc.area_unallocated.tolist() == [0.0, 0.0, 0.0, 9.0]     # aire 3 sans village
    assert alloc.max_distance[2] == 0 and 26000 < alloc.max_distance[1] < 27500   # 0,24 degré
    total_alloue = alloc.population.sum() + alloc.area_unallocated[1:].sum()
    assert total_alloue == alloc.area_total[1:].sum()                  # rien n'est perdu ni créé


def test_allocation_par_blocs_successifs_egale_a_un_seul_passage():
    rng = np.random.default_rng(1)
    n = 5000
    lon, lat = rng.uniform(0, 2, n), rng.uniform(0, 1, n)
    pop = rng.uniform(0.1, 30, n)
    aire = np.where(lon < 1, 1, 2)
    v_lon, v_lat = rng.uniform(0, 2, 40), rng.uniform(0, 1, 40)
    v_aire = np.where(v_lon < 1, 1, 2)
    un = pa.VillageAllocator(v_lon, v_lat, v_aire, 2)
    un.add_cells(lon, lat, pop, aire)
    plusieurs = pa.VillageAllocator(v_lon, v_lat, v_aire, 2)
    for morceau in np.array_split(np.arange(n), 7):
        plusieurs.add_cells(lon[morceau], lat[morceau], pop[morceau], aire[morceau])
    plusieurs.add_cells([], [], [], [])
    assert np.allclose(un.population, plusieurs.population) and (un.cells == plusieurs.cells).all()
    assert np.isclose(un.population.sum(), pop.sum())
    # contrôle indépendant sur un village : aucune cellule qui lui est attribuée n'a de village plus proche
    echelle = np.cos(np.radians(v_lat[v_aire == 1].mean()))
    d = np.hypot((lon[aire == 1, None] - v_lon[None, v_aire == 1]) * echelle,
                 lat[aire == 1, None] - v_lat[None, v_aire == 1])
    attendu = np.bincount(d.argmin(axis=1), weights=pop[aire == 1], minlength=(v_aire == 1).sum())
    assert np.allclose(un.population[v_aire == 1], attendu)


def test_village_dont_l_aire_est_inconnue_ne_recoit_rien():
    alloc = pa.VillageAllocator([0.5, 0.6], [0.5, 0.5], [1, 0], n_areas=1)
    alloc.add_cells([0.6], [0.5], [50], [1])
    assert alloc.population.tolist() == [50.0, 0.0]


def test_blocs_et_fenetre():
    blocs = list(pa.block_windows(10, 20, 250, 120, 100))
    assert blocs == [(10, 20, 100, 100), (110, 20, 100, 100), (210, 20, 50, 100),
                     (10, 120, 100, 20), (110, 120, 100, 20), (210, 120, 50, 20)]
    assert sum(w * h for _, _, w, h in blocs) == 250 * 120
    tr = SimpleNamespace(a=0.01, b=0.0, c=12.0, d=0.0, e=-0.01, f=6.0)   # origine 12°E, 6°N, pas 0,01°
    assert pa.pixel_window(tr, 2000, 2000, (18.0, -5.0, 31.3, 5.4)) == (600, 60, 1330, 1040)
    assert pa.pixel_window(tr, 2000, 2000, (11.0, 5.0, 12.5, 7.0)) == (0, 0, 50, 100)     # borné au raster
    with pytest.raises(pa.PopulationError):
        pa.pixel_window(tr, 2000, 2000, (40.0, 0.0, 41.0, 1.0))
    with pytest.raises(pa.PopulationError):
        pa.pixel_window(SimpleNamespace(a=0.01, b=0.0, c=12.0, d=0.0, e=0.01, f=6.0), 10, 10, (12, 5, 13, 6))


# ---------------------------------------------------------------- avec raster (poste de développement)

@pytest.fixture()
def projet_population(tmp_path):
    gpd = pytest.importorskip("geopandas")
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    from shapely.geometry import Point, box

    from src.utils.config import build_settings

    settings = build_settings({"crs": {"storage": "EPSG:4326"}}, tmp_path)
    geo = settings.processed / "geographic"
    geo.mkdir(parents=True)
    aires = gpd.GeoDataFrame(
        {"as_id": ["A1", "A2"], "as_name": ["Aire 1", "Aire 2"], "zs_id": ["Z1", "Z1"], "zs_name": ["Zone 1"] * 2,
         "province_id": ["P1"] * 2, "province_name": ["Ituri"] * 2, "area_km2": [12300.0, 12300.0], "n_villages": [2, 0]},
        geometry=[box(0, 0, 1, 1), box(1, 0, 2, 0.8)], crs=4326)     # bande 0,8-1°N sans aire à l'est
    aires.to_file(geo / "health_areas.gpkg", layer="health_areas", driver="GPKG")
    gpd.GeoDataFrame({"province_name": ["Ituri"], "province_id": ["P1"]}, geometry=[box(0, 0, 3, 1)],
                     crs=4326).to_file(geo / "provinces.gpkg", layer="provinces", driver="GPKG")
    gpd.GeoDataFrame(
        {"village_id": ["V1", "V2", "V3"], "village_name": ["a", "b", "c"], "as_id": ["A1", "A1", "A9"],
         "zs_id": ["Z1"] * 3, "province_name": ["Ituri"] * 3},
        geometry=[Point(0.25, 0.5), Point(0.75, 0.5), Point(0.5, 0.2)], crs=4326,
    ).to_file(geo / "villages.gpkg", layer="villages", driver="GPKG")

    # raster 0,01° couvrant 0-4°E, 0-2°N ; population posée sur quelques cellules
    data = np.full((200, 400), np.nan)
    def poser(lon, lat, valeur):
        data[int((2 - lat) / 0.01), int(lon / 0.01)] = valeur
    poser(0.205, 0.505, 10)      # aire 1, près de V1
    poser(0.805, 0.505, 20)      # aire 1, près de V2
    poser(0.405, 0.905, 5)       # aire 1, plus près de V1
    poser(1.505, 0.505, 7)       # aire 2 : aucun village
    poser(1.505, 0.905, 4)       # dans la province mais dans aucune aire
    poser(2.505, 0.505, 50)      # hors de l'emprise des aires : jamais lu
    poser(3.505, 1.505, 99)      # hors de la zone d'étude
    brut = settings.raw / "population" / "meta_hrsl" / "archive"
    brut.mkdir(parents=True)
    with rasterio.open(brut / "cod_general_2020.tif", "w", driver="GTiff", height=200, width=400, count=1,
                       dtype="float64", crs="EPSG:4326", transform=from_origin(0, 2, 0.01, 0.01),
                       nodata=float("nan")) as dst:
        dst.write(data, 1)
    sources = {"sources": {"population_meta_hrsl": {"provider": "Meta", "reference_period": "2020"}}}
    return settings, sources


def test_population_sur_raster(projet_population):
    import rasterio

    settings, sources = projet_population
    # blocs de 64 pixels : le calcul traverse de nombreux blocs, dont des blocs vides
    rapport = pa.run_population(settings, sources, {"population_allocation": {"block_size_px": 64}})
    sortie = settings.processed / "population"

    villages = pd.read_csv(sortie / "population_villages.csv").set_index("village_id")
    assert villages.loc["V1", "population"] == 15 and villages.loc["V2", "population"] == 20
    assert villages.loc["V1", "n_cells"] == 2 and villages.loc["V1", "allocation_status"] == pa.STATUS_ALLOCATED
    assert villages.loc["V3", "allocation_status"] == pa.STATUS_NO_AREA and villages.loc["V3", "population"] == 0
    assert set(villages["value_nature"]) == {"estimee"} and set(villages["reference_period"].astype(str)) == {"2020"}

    aires = pd.read_csv(sortie / "population_areas.csv").set_index("as_id")
    assert aires.loc["A1", "population"] == 35 and aires.loc["A1", "population_in_villages"] == 35
    assert aires.loc["A2", "population"] == 7 and aires.loc["A2", "population_unallocated"] == 7
    assert aires.loc["A1", "n_villages_with_population"] == 2
    assert pd.read_csv(sortie / "population_zones.csv")["population"].tolist() == [42.0]
    assert pd.read_csv(sortie / "population_provinces.csv")["population"].tolist() == [42.0]

    assert rapport["totals"] == {"population_in_areas": 42.0, "population_in_villages": 35.0,
                                 "population_unallocated": 7.0, "population_in_provinces_outside_areas": 4.0}
    assert rapport["checks"]["allocation_conserves_population"] is True
    assert rapport["plausibility"]["zones_flagged"] == [] and rapport["plausibility"]["ratio_threshold"] == 3.0
    assert aires.loc["A1", "n_populated_cells"] == 3 and aires.loc["A2", "n_populated_cells"] == 1
    assert rapport["source"]["source_key"] == "population_meta_hrsl" and rapport["source"]["reference_period"] == "2020"
    assert json.loads((sortie / "population_report.json").read_text())["totals"] == rapport["totals"]

    with rasterio.open(sortie / "population.tif") as r:
        reduit = r.read(1)
        assert (r.width, r.height) == (200, 100) and r.dtypes[0] == "float32"       # emprise des aires seulement
        assert r.bounds.left == 0 and r.bounds.top == 1
        assert np.nansum(reduit) == 42 and np.isfinite(reduit).sum() == 4           # même total, rien d'autre
    assert not (sortie / "population.ecriture.tif").exists()

    # --- population.gpkg : mêmes chiffres, portés par les géométries de chaque niveau
    import geopandas as gpd
    assert rapport["layers"]["layers"] == {"provinces": 1, "health_zones": 1, "health_areas": 2, "villages": 3}
    assert rapport["layers"]["zone_boundaries"] == "réunion des aires de santé"      # pas de health_zones.gpkg ici
    c_aires = gpd.read_file(sortie / "population.gpkg", layer="health_areas").set_index("as_id")
    assert c_aires.loc["A1", "population"] == 35 and c_aires.loc["A2", "population"] == 7
    assert c_aires.crs.to_epsg() == 4326 and c_aires.loc["A1", "geometry"].bounds == (0, 0, 1, 1)
    c_zones = gpd.read_file(sortie / "population.gpkg", layer="health_zones")
    assert c_zones["population"].tolist() == [42.0] and c_zones["plausibility"].tolist() == ["aucun_signalement"]
    assert c_zones.geometry.iloc[0].bounds == (0, 0, 2, 1)                           # réunion des deux aires
    assert gpd.read_file(sortie / "population.gpkg", layer="provinces")["population"].tolist() == [42.0]
    c_villages = gpd.read_file(sortie / "population.gpkg", layer="villages").set_index("village_id")
    assert c_villages.loc["V2", "population"] == 20 and c_villages.loc["V2", "geometry"].x == 0.75
    assert not (sortie / "population.ecriture.gpkg").exists()


def test_preference_pour_le_raster_grid3_depose_a_la_main(projet_population):
    settings, sources = projet_population
    depot = settings.raw / "population" / "grid3"
    depot.mkdir(parents=True)
    (depot / "COD_population_v4_4_gridded.tif").write_bytes(b"x")
    chemin, source = pa.find_population_raster(settings, sources)
    assert chemin.name == "COD_population_v4_4_gridded.tif" and source["source_key"] == "population_grid3"


def test_couches_absentes(tmp_path):
    pytest.importorskip("geopandas")
    pytest.importorskip("rasterio")
    from src.utils.config import build_settings
    with pytest.raises(pa.PopulationError):
        pa.run_population(build_settings({}, tmp_path), {"sources": {}}, {})


# ---------------------------------------------------------------- vraisemblance et comparaison de sources

def test_zones_peu_vraisemblables_signalees():
    # cas réel relevé le 16/12/2026 : Beni à 30 habitants par cellule, ses voisines à 1
    zones = pd.DataFrame({
        "zs_name": ["Beni", "Oicha", "Katwa", "Lubero", "Masisi", "Kirotshe", "Vide"],
        "province_name": ["Nord-Kivu"] * 7,
        "population": [1_726_006, 50_788, 196_353, 296_190, 308_427, 397_990, 0],
        "n_populated_cells": [57_598, 46_293, 49_971, 47_645, 36_453, 47_546, 0]})
    hors = pa.flag_implausible_units(zones)
    assert hors["zs_name"].tolist() == ["Beni", "Oicha"]                 # trop, puis trop peu
    assert hors.iloc[0]["ratio_to_median"] > 3 and hors.iloc[1]["ratio_to_median"] < 1 / 3
    assert pa.flag_implausible_units(zones.iloc[2:6]).empty              # zones homogènes : rien à signaler
    assert len(pa.flag_implausible_units(zones, factor=100)) == 0        # seuil réglable


def test_comparaison_de_deux_sources():
    from src.spatial import population_comparison as pc
    travail = pd.DataFrame({"zs_id": ["Z1", "Z2", "Z3", "Z4"], "zs_name": ["Beni", "Oicha", "Katwa", "Sans"],
                            "province_name": ["Nord-Kivu"] * 4, "population": [1_700_000, 50_000, 200_000, 10_000]})
    controle = pd.Series({"Z1": 450_000, "Z2": 300_000, "Z3": 180_000})
    t = pc.compare_tables(travail, controle).set_index("zs_id")
    assert t.loc["Z1", "assessment"] == "source_de_travail_tres_superieure" and round(t.loc["Z1", "ratio"], 2) == 3.78
    assert t.loc["Z2", "assessment"] == "source_de_travail_tres_inferieure"
    assert t.loc["Z3", "assessment"] == "concordant"
    assert t.loc["Z4", "assessment"] == "non_comparable" and np.isnan(t.loc["Z4", "ratio"])
    assert t.index.tolist() == ["Z1", "Z3", "Z2", "Z4"]                  # trié du plus fort rapport au plus faible


def test_comparaison_kontur_sur_fichiers(projet_population):
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import box

    from src.spatial import population_comparison as pc

    settings, sources = projet_population
    pa.run_population(settings, sources, {"population_allocation": {"block_size_px": 64}})
    gpd.GeoDataFrame({"zs_id": ["Z1"], "zs_name": ["Zone 1"], "province_name": ["Ituri"]},
                     geometry=[box(0, 0, 2, 1)], crs=4326).to_file(
        settings.processed / "geographic" / "health_zones.gpkg", layer="health_zones", driver="GPKG")
    kontur = settings.raw / "population" / "kontur"
    kontur.mkdir(parents=True)
    hexagones = gpd.GeoDataFrame({"h3": ["a", "b", "c"], "population": [20.0, 22.0, 500.0]},
                                 geometry=[box(0.2, 0.2, 0.3, 0.3), box(1.2, 0.2, 1.3, 0.3), box(5, 0, 5.1, 0.1)],
                                 crs=4326).to_crs(3857)
    hexagones.to_file(kontur / "kontur_population_CD_20261201.gpkg", layer="population", driver="GPKG")
    # avec les limites officielles des zones, population.gpkg les reprend telles quelles
    rapport = pa.run_population(settings, sources, {"population_allocation": {"block_size_px": 64}})
    assert rapport["layers"]["zone_boundaries"] == "limites des zones de santé"
    zones = gpd.read_file(settings.processed / "population" / "population.gpkg", layer="health_zones")
    assert zones["population"].tolist() == [42.0] and zones.geometry.iloc[0].bounds == (0, 0, 2, 1)
    r = pc.run_comparison(settings, {"population_quality_checks": {"source_ratio_low": 0.5, "source_ratio_high": 2.0}})
    assert len(r["largest_gaps"]) == 1                                   # une zone n'apparaît qu'une fois
    assert r["totals"] == {"working": 42.0, "control": 42.0}             # l'hexagone hors zone est ignoré
    assert r["assessment"] == {"concordant": 1}
    table = pd.read_csv(settings.processed / "population" / "population_sources_comparison.csv")
    assert table.loc[0, "ratio"] == 1.0
