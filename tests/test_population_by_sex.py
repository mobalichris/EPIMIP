"""Population par sexe : somme des mailles par aire, mailles introuvables signalées, aucune répartition supposée."""
import json

import numpy as np
import pandas as pd
import pytest

from src.spatial import population_by_sex as S
from src.utils.config import build_settings


def test_somme_des_mailles_par_aire():
    labels = np.array([[1, 1, 2, 0], [2, 2, 0, 3]], dtype="int32")
    valeurs = np.array([[1.5, np.nan, 4.0, 9.0], [0.0, -2.0, 7.0, -9999.0]])
    s = S.sum_by_area(labels, valeurs, 3, nodata=-9999.0)
    assert s.tolist() == [0.0, 1.5, 4.0, 0.0]                         # sans valeur, nulle, négative, « sans donnée » ou hors aire : non comptée ; l'aire 3 reste à zéro
    assert S.sum_by_area(labels, valeurs.astype("float32"), 5).shape == (6,) and S.sum_by_area(np.zeros((2, 2), "int32"), np.ones((2, 2)), 2).tolist() == [0, 0, 0]
    assert S.sum_by_area(labels, np.where(valeurs == -9999.0, np.nan, valeurs), 3, nodata=float("nan")).tolist() == [0.0, 1.5, 4.0, 0.0]


def test_mailles_introuvables_puis_trouvees(tmp_path):
    settings = build_settings({}, tmp_path)
    sources = {"sources": {"population_meta_hrsl_men": {"target": "population/meta_hrsl_sex", "raster_glob": "*_men_*.tif", "provider": "Meta", "reference_period": "2020"},
                           "population_meta_hrsl_women": {"target": "population/meta_hrsl_sex", "raster_glob": "*_women_*.tif"}}}
    with pytest.raises(S.SexError, match="download_sources --only population"):
        S.find_sex_rasters(settings, sources)
    dossier = settings.raw / "population" / "meta_hrsl_sex"
    (dossier / "cod_men_2020_geotiff").mkdir(parents=True)
    (dossier / "cod_women_2020_geotiff").mkdir(parents=True)
    (dossier / "cod_men_2020_geotiff" / "cod_men_2020.tif").write_bytes(b"x" * 10)
    with pytest.raises(S.SexError, match="women"):                    # une seule des deux mailles : rien n'est calculé
        S.find_sex_rasters(settings, sources)
    (dossier / "cod_women_2020_geotiff" / "cod_women_2020.tif").write_bytes(b"x" * 20)
    r = S.find_sex_rasters(settings, sources)
    assert r["men"][0].name == "cod_men_2020.tif" and r["women"][0].name == "cod_women_2020.tif"       # « _men_ » ne prend pas le fichier des femmes
    assert r["men"][1]["file"] == "population/meta_hrsl_sex/cod_men_2020_geotiff/cod_men_2020.tif" and r["men"][1]["reference_period"] == "2020"


def test_population_par_sexe_sur_raster(tmp_path):
    """Sur le poste de développement (geopandas, rasterio) : deux aires, mailles hommes et femmes, comparaison avec la population totale."""
    gpd = pytest.importorskip("geopandas")
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    from shapely.geometry import box

    settings = build_settings({"crs": {"storage": "EPSG:4326"}}, tmp_path)
    geo = settings.processed / "geographic"
    geo.mkdir(parents=True)
    gpd.GeoDataFrame({"as_id": ["A1", "A2", "A2"], "as_name": ["Aire 1", "Aire 2", "Aire 2"], "zs_id": ["Z1", "Z2", "Z2"], "zs_name": ["Zone 1", "Zone 2", "Zone 2"], "province_name": ["Ituri"] * 3},
                     geometry=[box(0, 0, 1, 1), box(1, 0, 2, 0.5), box(1, 0.5, 2, 0.8)], crs=4326).to_file(geo / "health_areas.gpkg", layer="health_areas", driver="GPKG")   # l'aire 2 est livrée en deux morceaux
    def maille(nom, cellules):
        data = np.full((200, 400), np.nan)
        for lon, lat, valeur in cellules:
            data[int((2 - lat) / 0.01), int(lon / 0.01)] = valeur
        dossier = settings.raw / "population" / "meta_hrsl_sex" / f"cod_{nom}_2020_geotiff"
        dossier.mkdir(parents=True)
        with rasterio.open(dossier / f"cod_{nom}_2020.tif", "w", driver="GTiff", height=200, width=400, count=1, dtype="float64", crs="EPSG:4326", transform=from_origin(0, 2, 0.01, 0.01), nodata=float("nan")) as dst:
            dst.write(data, 1)
    maille("men", [(0.205, 0.505, 10), (0.805, 0.505, 6), (1.505, 0.205, 3), (1.505, 0.655, 1), (1.505, 0.905, 50), (3.505, 1.505, 99)])       # 0,905°N : dans aucune aire ; 3,5°E : hors de l'emprise
    maille("women", [(0.205, 0.505, 12), (0.805, 0.505, 8), (1.505, 0.205, 4), (1.505, 0.655, 2)])
    (settings.processed / "population").mkdir(parents=True)
    pd.DataFrame({"zs_id": ["Z1", "Z2"], "population": [36.0, 20.0]}).to_csv(settings.processed / "population" / "population_zones.csv", index=False)
    sources = {"sources": {"population_meta_hrsl_men": {"target": "population/meta_hrsl_sex", "raster_glob": "*_men_*.tif", "provider": "Meta", "reference_period": "2020"},
                           "population_meta_hrsl_women": {"target": "population/meta_hrsl_sex", "raster_glob": "*_women_*.tif"}}}
    rapport = S.run(settings, sources, {"population_allocation": {"block_size_px": 64}})
    sortie = settings.processed / "population"
    aires = pd.read_csv(sortie / "population_sex_areas.csv").set_index("as_id")
    assert len(aires) == 2 and aires.loc["A1", ["population_men", "population_women"]].tolist() == [16, 20] and aires.loc["A2", ["population_men", "population_women"]].tolist() == [4, 6]
    assert aires.loc["A1", "women_share"] == pytest.approx(20 / 36) and set(aires["value_nature"]) == {"estimee"}
    zones = pd.read_csv(sortie / "population_sex_zones.csv").set_index("zs_id")
    assert zones.loc["Z2", "population_sex_total"] == 10 and rapport["totals"] == {"men": 20.0, "women": 26.0, "women_share": pytest.approx(26 / 46, abs=1e-5), "areas": 2, "zones": 2}
    c = rapport["comparison"]                                         # Z1 : 36 sur 36 ; Z2 : 10 sur 20 -> une zone s'écarte de plus de 1 %
    assert c["zones_compared"] == 2 and c["zones_differing_more_than_1_percent"] == 1 and c["sex_sum_over_population"] == pytest.approx(46 / 56, abs=1e-5)
    assert json.loads((sortie / "population_sex_report.json").read_text(encoding="utf-8"))["source"]["files"]["men"].endswith("cod_men_2020.tif")
