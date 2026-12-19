"""Téléchargement des sources ouvertes : sélection des ressources, reprise, manifeste.

Les tests réseau utilisent un petit serveur HTTP local qui imite HDX et
coupe volontairement un téléchargement pour vérifier la reprise.
"""
import gzip
import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from src.ingestion import download_sources as ds
from src.utils.config import build_settings, load_provinces

GPKG = b"SQLite format 3\x00" + bytes(range(256)) * 400          # ~100 Ko, faux GeoPackage


def make_zip(nom_interne: str, contenu: bytes = GPKG) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(nom_interne, contenu)
        z.writestr("README.txt", "licence ODbL")
    return tampon.getvalue()


# ------------------------------------------------------------------ fonctions pures

def res(nom, fmt="GeoPackage", base="https://data.humdata.org/dataset/x/resource/y/download/"):
    return {"name": nom, "format": fmt, "download_url": base + nom.lower()}


def test_title_version():
    assert ds.title_version("GRID3 COD - Health Zones v9.0") == (9, 0)
    assert ds.title_version("GRID3 COD - Settlement Names v10_1") == (10, 1)
    assert ds.title_version("sans version") == (0, 0)


def test_format_rank():
    assert ds.format_rank("a.gpkg", "GeoPackage") == 0
    assert ds.format_rank("a.gdb.zip", "Geodatabase") == 3
    assert ds.format_rank("notes.pdf", "PDF") is None
    assert ds.format_rank("a_shp.zip", "SHP") == 2


def test_grid3_fichier_national_unique():
    jeux = [{"id": "z9", "title": "GRID3 COD - Health Zones v9.0", "metadata_modified": "2026-09-29",
             "license_title": "CC BY", "resources": [res("GRID3_COD_health_zones_v9_0.gpkg"),
                                                      res("Release Notes.pdf", "PDF")]}]
    choix = ds.select_grid3_resources(jeux, load_provinces())
    assert [c["name"] for c in choix] == ["GRID3_COD_health_zones_v9_0.gpkg"]
    assert choix[0]["dataset_id"] == "z9" and choix[0]["licence"] == "CC BY"


def test_grid3_fichiers_par_province_et_version_la_plus_recente():
    jeux = [
        {"id": "b", "title": "GRID3 COD - Health Facilities v9.0", "metadata_modified": "2026-07-02",
         "resources": [res("GRID3_COD_Ituri_health_facilities_v9_0.gpkg")]},
        {"id": "a", "title": "GRID3 COD - Health Facilities v8.0", "metadata_modified": "2026-01-21",
         "resources": [res("GRID3_COD_health_facilities_v8_0.gdb.zip", "Geodatabase"),
                       res("GRID3_COD_Ituri_health_facilities_v8_0.gpkg"),
                       res("GRID3_COD_Nord-Kivu_health_facilities_v8_0.gpkg"),
                       res("GRID3_COD_Kinshasa_health_facilities_v8_0.gpkg")]},
    ]
    noms = sorted(c["name"] for c in ds.select_grid3_resources(jeux, load_provinces()))
    assert noms == ["GRID3_COD_Ituri_health_facilities_v9_0.gpkg",       # v9 préférée à v8
                    "GRID3_COD_Nord-Kivu_health_facilities_v8_0.gpkg",
                    "GRID3_COD_health_facilities_v8_0.gdb.zip"]          # national pour les 6 autres
    assert not any("Kinshasa" in n for n in noms)                        # province inactive écartée


S3 = "https://production-raw-data-api.s3.amazonaws.com/ISO3/COD/"

# Ressources telles que l'API HDX les renvoie pour hotosm_cod_roads (relevé du 16/12/2026).
ROUTES_HOT = [
    {"name": "Roads, Data Quality Report", "format": "HTML", "download_url": S3 + "roads/hotosm_cod_roads_report.html"},
    {"name": "Roads (OSM), GeoPackage", "format": "Geopackage", "last_modified": "2026-12-02T03:47:05",
     "download_url": S3 + "roads/hotosm_cod_roads_osm_gpkg.zip"},
    {"name": "Roads (OSM), Shapefile", "format": "SHP", "download_url": S3 + "roads/hotosm_cod_roads_osm_shp.zip"},
    {"name": "Roads (OSM), GeoParquet", "format": "GeoParquet", "download_url": S3 + "_layers/osm/roads.parquet"},
    {"name": "Roads (OSM), Vector Tiles (PMTiles)", "format": "PMTiles", "download_url": S3 + "roads/hotosm_cod_roads_osm.pmtiles"},
    {"name": "Roads (OSM), STAC Collection", "format": "JSON", "download_url": S3 + "roads/hotosm_cod_roads_osm_metadata.json"},
]


def test_hot_choisit_le_geopackage_d_apres_le_format():
    assert ds.select_hot_resource(ROUTES_HOT)["name"] == "Roads (OSM), GeoPackage"
    sans_gpkg = [r for r in ROUTES_HOT if r["format"] != "Geopackage"]
    assert ds.select_hot_resource(sans_gpkg)["format"] == "SHP"            # repli sur le Shapefile
    assert ds.select_hot_resource([r for r in ROUTES_HOT if r["format"] in ("HTML", "PMTiles", "JSON")]) is None
    assert ds.select_hot_resource([]) is None and ds.select_hot_resource(None) is None
    deux = [{"name": "ancien", "format": "Geopackage", "last_modified": "2020-06-28", "download_url": "http://x/a_gpkg.zip"},
            {"name": "recent", "format": "Geopackage", "last_modified": "2026-12-02", "download_url": "http://x/b_gpkg.zip"}]
    assert ds.select_hot_resource(deux)["name"] == "recent"                # le plus récent à format égal
    assert "Roads (OSM), GeoPackage [Geopackage]" in ds.describe_resources(ROUTES_HOT)


def test_select_by_regex():
    ressources = [{"name": "kontur_population_CD_20231101.gpkg", "download_url": "http://x/1.gpkg.gz"},
                  {"name": "kontur_population_CD_20261201.gpkg", "download_url": "http://x/2.gpkg.gz"},
                  {"name": "kontur_population_CD_20220630.gpkg", "download_url": "http://x/3.gpkg.gz"},
                  {"name": "cod_general_2020_csv.zip", "download_url": "http://x/c.zip"},
                  {"name": "cod_general_2020_geotiff.zip", "download_url": "http://x/g.zip"},
                  {"name": "cod_women_2020_geotiff.zip", "download_url": "http://x/w.zip"}]
    motif_kontur, motif_hrsl = r"^kontur_population_CD_\d{8}\.gpkg$", r"^cod_general_\d{4}_geotiff\.zip$"
    assert ds.select_by_regex(ressources, motif_kontur, "last")["name"].endswith("20261201.gpkg")
    assert ds.select_by_regex(ressources, motif_hrsl)["name"] == "cod_general_2020_geotiff.zip"
    assert ds.select_by_regex(ressources, r"^absent$") is None


def test_les_motifs_de_la_configuration_reconnaissent_les_noms_reels():
    from src.utils.config import load_data_sources
    src = load_data_sources()["sources"]
    assert ds.select_by_regex([{"name": "cod_general_2020_geotiff.zip", "download_url": "u"},
                               {"name": "cod_men_2020_geotiff.zip", "download_url": "u"}],
                              src["population_meta_hrsl"]["resource_regex"])["name"] == "cod_general_2020_geotiff.zip"
    assert ds.select_by_regex([{"name": "kontur_population_CD_20261201.gpkg", "download_url": "u"}],
                              src["population_kontur"]["resource_regex"]) is not None
    assert src["worldpop"]["enabled"] is False
    assert "geometries" not in src["hotosm"]["datasets"]["roads"]


def test_cache_name_et_worldpop_urls():
    assert ds.cache_name("https://h/dl/GRID3 COD.gpkg?x=1") == "GRID3_COD.gpkg"
    assert ds.cache_name("https://hub.arcgis.com/api/download/abc", "GeoPackage") == "abc.gpkg"
    cfg = {"year": 2026, "hosts": ["https://a.org/", "https://b.org"],
           "paths": {"100m": "P/{year}/{ISO3}/v1/100m/constrained/{iso3}_pop_{year}_CN_100m_R2025A_v1.tif"}}
    assert ds.worldpop_urls(cfg, "COD", "100m") == [
        "https://a.org/P/2026/COD/v1/100m/constrained/cod_pop_2026_CN_100m_R2025A_v1.tif",
        "https://b.org/P/2026/COD/v1/100m/constrained/cod_pop_2026_CN_100m_R2025A_v1.tif"]


# ------------------------------------------------------------------ serveur local

class FauxServeur(BaseHTTPRequestHandler):
    fichiers: dict = {}
    api: dict = {}
    coupures: set = set()        # chemins dont la première réponse est tronquée
    compteur: dict = {}
    hors_service: set = set()    # chemins qui répondent 503

    def log_message(self, *a):
        pass

    def _json(self, objet, code=200):
        corps = json.dumps(objet).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def do_GET(self):
        u = urlparse(self.path)
        FauxServeur.compteur[u.path] = FauxServeur.compteur.get(u.path, 0) + 1
        if u.path in FauxServeur.hors_service:
            return self._json({"error": "indisponible"}, 503)
        if u.path.startswith("/api/3/action/"):
            action, q = u.path.rsplit("/", 1)[-1], parse_qs(u.query)
            cle = (action, q.get("id", q.get("q", [""]))[0])
            if cle not in FauxServeur.api:
                return self._json({"success": False}, 404)
            return self._json({"success": True, "result": FauxServeur.api[cle]})
        if u.path not in FauxServeur.fichiers:
            return self._json({"error": "absent"}, 404)
        data = FauxServeur.fichiers[u.path]
        debut, plage = 0, self.headers.get("Range")
        if plage:
            debut = int(plage.split("=")[1].split("-")[0])
            if debut >= len(data):
                self.send_response(416)
                self.end_headers()
                return
        corps = data[debut:]
        self.send_response(206 if plage else 200)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        if u.path in FauxServeur.coupures and FauxServeur.compteur[u.path] == 1:
            self.wfile.write(corps[: len(corps) // 2])      # coupure au milieu
            self.wfile.flush()
            self.connection.close()
            return
        self.wfile.write(corps)


@pytest.fixture()
def serveur():
    FauxServeur.fichiers, FauxServeur.api = {}, {}
    FauxServeur.coupures, FauxServeur.compteur, FauxServeur.hors_service = set(), {}, set()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), FauxServeur)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def client():
    return ds.Http("test", timeout=10, attempts=3, pause=0.01, trust_env=False)


def test_telechargement_repris_apres_coupure(serveur, tmp_path):
    FauxServeur.fichiers["/gros.tif"] = GPKG * 3
    FauxServeur.coupures.add("/gros.tif")
    dest = client().download(serveur + "/gros.tif", tmp_path / "gros.tif")
    assert dest.read_bytes() == GPKG * 3                      # complet et sans doublon d'octets
    assert FauxServeur.compteur["/gros.tif"] == 2             # une coupure, une reprise
    assert not (tmp_path / "gros.tif.part").exists()
    client().download(serveur + "/gros.tif", dest)
    assert FauxServeur.compteur["/gros.tif"] == 2             # déjà présent : aucun nouvel appel


def test_404_et_serveur_hors_service(serveur, tmp_path):
    with pytest.raises(ds.NotFound):
        client().download(serveur + "/absent.tif", tmp_path / "x.tif")
    FauxServeur.hors_service.add("/panne.tif")
    with pytest.raises(ds.NetworkError):
        client().download(serveur + "/panne.tif", tmp_path / "y.tif")
    assert FauxServeur.compteur["/panne.tif"] == 3            # trois essais puis abandon


def collecteur(serveur, tmp_path, sources_extra=None):
    settings = build_settings({"paths": {}}, tmp_path)
    sources = {
        "hdx": {"api": serveur + "/api/3/action/"},
        "sources": {
            "grid3": {"category": "A", "provider": "GRID3", "licence": "CC BY 4.0",
                      "hdx_organization": "grid3", "target": "geographic/grid3",
                      "province_packages": {"query": "geospatial data layers", "token": "geospatialdatalayers"},
                      "themes": {"health_zones": {"query": "health zones", "token": "healthzone",
                                                  "fallback_id": "zs-id"},
                                 "settlements": {"query": "settlement names", "token": "settlementname",
                                                 "fallback_id": "loc-id"}}},
            "hotosm": {"category": "A", "provider": "HOT", "licence": "ODbL 1.0",
                       "target": "geographic/hotosm", "dataset_prefix": "hotosm",
                       "datasets": {"roads": {"required": True}, "sea_ports": {"required": False}}},
            "population_meta_hrsl": {"kind": "population_hdx", "category": "A", "provider": "Meta",
                                     "target": "population/meta_hrsl", "hdx_dataset": "hrsl-cod",
                                     "resource_regex": r"^cod_general_\d{4}_geotiff\.zip$", "required": True},
            "population_kontur": {"kind": "population_hdx", "category": "A", "provider": "Kontur",
                                  "target": "population/kontur", "hdx_dataset": "kontur-cod", "pick": "last",
                                  "resource_regex": r"^kontur_population_CD_\d{8}\.gpkg$", "required": False},
            "worldpop": {"enabled": True, "category": "A", "provider": "WorldPop", "licence": "CC BY 4.0",
                         "target": "population/worldpop", "year": 2026, "resolutions": ["1km"],
                         "hosts": [serveur + "/hoteA", serveur + "/hoteB"],
                         "paths": {"1km": "{ISO3}/{iso3}_pop_{year}_1km.tif"}},
        },
    }
    sources["sources"].update(sources_extra or {})
    return ds.Collector(settings, load_provinces(), sources, http=client())


def test_collecte_de_bout_en_bout(serveur, tmp_path):
    # GRID3 : zones de santé (fichier national v9) et localités (zip)
    FauxServeur.api[("package_search", "GRID3 COD health zones")] = {"results": [
        {"id": "zs8", "title": "GRID3 COD - Health Zones v8.0", "metadata_modified": "2026-01-21",
         "resources": [{"name": "GRID3_COD_health_zones_v8_0.gpkg", "format": "GeoPackage",
                        "download_url": serveur + "/dl/grid3_cod_health_zones_v8_0.gpkg"}]},
        {"id": "zs9", "title": "GRID3 COD - Health Zones v9.0", "metadata_modified": "2026-09-29",
         "resources": [{"name": "GRID3_COD_health_zones_v9_0.gpkg", "format": "GeoPackage",
                        "download_url": serveur + "/dl/grid3_cod_health_zones_v9_0.gpkg"}]},
        {"id": "nga", "title": "GRID3 NGA - Health Zones v2.0", "resources": []}]}
    FauxServeur.fichiers["/dl/grid3_cod_health_zones_v9_0.gpkg"] = GPKG
    FauxServeur.api[("package_show", "loc-id")] = {            # recherche vide -> identifiant de secours
        "id": "loc-id", "title": "GRID3 COD - Settlement Names v9.0", "metadata_modified": "2026-09-29",
        "resources": [{"name": "settlement_names_provinces.zip", "format": "ZIP",
                       "download_url": serveur + "/dl/settlement_names_provinces.zip"}]}
    FauxServeur.api[("package_search", "GRID3 COD settlement names")] = {"results": []}
    FauxServeur.fichiers["/dl/settlement_names_provinces.zip"] = make_zip("settlement_names/GRID3_COD_Ituri.gpkg")
    # HOT : routes présentes, ports absents (facultatif)
    FauxServeur.api[("package_show", "hotosm_cod_roads")] = {
        "id": "r", "title": "Roads of Democratic Republic of the Congo", "metadata_modified": "2026-12-03",
        "resources": [{"name": "Roads, Data Quality Report", "format": "HTML",
                       "download_url": serveur + "/dl/hotosm_cod_roads_report.html"},
                      {"name": "Roads (OSM), GeoPackage", "format": "Geopackage", "last_modified": "2026-12-02",
                       "download_url": serveur + "/dl/hotosm_cod_roads_osm_gpkg.zip"},
                      {"name": "Roads (OSM), GeoParquet", "format": "GeoParquet",
                       "download_url": serveur + "/dl/roads.parquet"}]}
    FauxServeur.fichiers["/dl/hotosm_cod_roads_osm_gpkg.zip"] = make_zip("hotosm_cod_roads_osm.gpkg")
    # Population : raster Meta (zip) et hexagones Kontur (gz), version la plus récente
    FauxServeur.api[("package_show", "hrsl-cod")] = {
        "id": "h", "title": "DRC: High Resolution Population Density Maps", "dataset_date": "[2019 TO 2021]",
        "resources": [{"name": "cod_general_2020_csv.zip", "format": "zip", "download_url": serveur + "/dl/csv.zip"},
                      {"name": "cod_general_2020_geotiff.zip", "format": "zip",
                       "download_url": serveur + "/dl/cod_general_2020_geotiff.zip"}]}
    FauxServeur.fichiers["/dl/cod_general_2020_geotiff.zip"] = make_zip("cod_general_2020.tif")
    FauxServeur.api[("package_show", "kontur-cod")] = {
        "id": "k", "title": "DRC: Population Density for 400m H3 Hexagons",
        "resources": [{"name": "kontur_population_CD_20231101.gpkg", "format": "Geopackage",
                       "download_url": serveur + "/dl/kontur_population_CD_20231101.gpkg.gz"},
                      {"name": "kontur_population_CD_20261201.gpkg", "format": "Geopackage",
                       "download_url": serveur + "/dl/kontur_population_CD_20261201.gpkg.gz"}]}
    FauxServeur.fichiers["/dl/kontur_population_CD_20261201.gpkg.gz"] = gzip.compress(GPKG)
    # Paquet GRID3 par province : Ituri (actif) retenu, Kinshasa (inactif) ignoré
    FauxServeur.api[("package_search", "GRID3 COD geospatial data layers")] = {"results": [
        {"id": "it2", "title": "GRID3 COD - Ituri - Geospatial Data Layers", "metadata_modified": "2026-09-29",
         "resources": [{"name": "GRID3_COD_IT_geospatial_data_layers.gpkg", "format": "Geopackage",
                        "download_url": serveur + "/dl/grid3_cod_it_geospatial_data_layers.gpkg"},
                       {"name": "ReadMe.pdf", "format": "PDF", "download_url": serveur + "/dl/readme.pdf"},
                       {"name": "GRID3_COD_Ituri.xml", "format": "XML", "download_url": serveur + "/dl/it.xml"}]},
        {"id": "it1", "title": "GRID3 COD - Ituri - Geospatial Data Layers", "metadata_modified": "2026-07-30",
         "resources": [{"name": "ancien.gpkg", "format": "Geopackage", "download_url": serveur + "/dl/ancien_ituri.gpkg"}]},
        {"id": "kn", "title": "GRID3 COD - Kinshasa - Geospatial Data Layers", "metadata_modified": "2026-10-10",
         "resources": [{"name": "kn.gpkg", "format": "Geopackage", "download_url": serveur + "/dl/kn.gpkg"}]}]}
    FauxServeur.fichiers["/dl/grid3_cod_it_geospatial_data_layers.gpkg"] = GPKG
    # WorldPop : l'hôte A est en panne, l'hôte B répond
    FauxServeur.hors_service.add("/hoteA/COD/cod_pop_2026_1km.tif")
    FauxServeur.fichiers["/hoteB/COD/cod_pop_2026_1km.tif"] = GPKG

    c = collecteur(serveur, tmp_path)
    code = c.run(["grid3", "hotosm", "population"])
    raw = tmp_path / "data/raw"

    assert code == 0 and c.issues == [], c.issues
    assert (raw / "geographic/grid3/health_zones/grid3_cod_health_zones_v9_0.gpkg").read_bytes() == GPKG
    assert not (raw / "geographic/grid3/health_zones/grid3_cod_health_zones_v8_0.gpkg").exists()
    extrait = raw / "geographic/grid3/settlements/settlement_names_provinces"
    assert (extrait / "settlement_names/GRID3_COD_Ituri.gpkg").read_bytes() == GPKG
    assert not (raw / "geographic/grid3/settlements/settlement_names_provinces.zip").exists()
    routes = raw / "geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg"
    assert (routes / "hotosm_cod_roads_osm.gpkg").exists()
    assert "/dl/roads.parquet" not in FauxServeur.compteur     # seul le GeoPackage est demandé
    assert (raw / "population/worldpop/cod_pop_2026_1km.tif").read_bytes() == GPKG
    assert (raw / "population/meta_hrsl/cod_general_2020_geotiff/cod_general_2020.tif").exists()
    kontur = raw / "population/kontur/kontur_population_CD_20261201.gpkg"
    assert kontur.read_bytes() == GPKG and not kontur.with_name(kontur.name + ".gz").exists()
    assert "/dl/kontur_population_CD_20231101.gpkg.gz" not in FauxServeur.compteur
    paquet = raw / "geographic/grid3/province_packages/grid3_cod_it_geospatial_data_layers.gpkg"
    assert paquet.read_bytes() == GPKG
    assert "/dl/ancien_ituri.gpkg" not in FauxServeur.compteur and "/dl/kn.gpkg" not in FauxServeur.compteur

    m = json.loads((raw / "manifest.json").read_text())["entries"]
    zs = m["geographic/grid3/health_zones/grid3_cod_health_zones_v9_0.gpkg"]
    assert zs["dataset_title"].endswith("v9.0") and zs["category"] == "A" and len(zs["sha256"]) == 64
    assert m["geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg"]["files"] == [
        "README.txt", "hotosm_cod_roads_osm.gpkg"]
    assert m["population/kontur/kontur_population_CD_20261201.gpkg"]["archive"].endswith(".gpkg.gz")
    assert m["population/meta_hrsl/cod_general_2020_geotiff"]["reference_period"] == "[2019 TO 2021]"
    it = m["geographic/grid3/province_packages/grid3_cod_it_geospatial_data_layers.gpkg"]
    assert it["province"] == "Ituri" and it["dataset_id"] == "it2" and "supersedes" in it
    assert m["population/worldpop/cod_pop_2026_1km.tif"]["url"].startswith(serveur + "/hoteB")

    # relance : rien n'est retéléchargé
    avant = {k: v for k, v in FauxServeur.compteur.items() if k.startswith(("/dl/", "/hote"))}
    c2 = collecteur(serveur, tmp_path)
    assert c2.run(["grid3", "hotosm", "population"]) == 0
    apres = {k: v for k, v in FauxServeur.compteur.items() if k.startswith(("/dl/", "/hote"))}
    assert avant == apres


def test_source_obligatoire_absente_est_signalee(serveur, tmp_path):
    c = collecteur(serveur, tmp_path)
    code = c.run(["hotosm", "population"])
    assert code == 1
    assert any("hotosm_cod_roads" in i for i in c.issues)             # obligatoire -> signalé
    assert not any("sea_ports" in i for i in c.issues)                # facultatif -> simple information
    assert any("WorldPop 1km non récupéré" in i for i in c.issues)    # aucun hôte ne répond
    assert any("population_meta_hrsl" in i for i in c.issues)         # source obligatoire absente
    assert not any("kontur" in i for i in c.issues)                   # source facultative absente


def test_export_hot_sans_fichier_vectoriel_liste_ce_qui_existe(serveur, tmp_path):
    FauxServeur.api[("package_show", "hotosm_cod_roads")] = {
        "id": "r", "title": "Roads", "resources": [
            {"name": "Roads (OSM), Vector Tiles (PMTiles)", "format": "PMTiles", "download_url": serveur + "/dl/r.pmtiles"}]}
    c = collecteur(serveur, tmp_path)
    c.run(["hotosm"])
    assert any("aucun fichier vectoriel reconnu" in i and "PMTiles" in i for i in c.issues), c.issues


def test_worldpop_desactive_n_est_pas_interroge(serveur, tmp_path):
    c = collecteur(serveur, tmp_path, {"worldpop": {"enabled": False, "target": "population/worldpop"},
                                       "population_meta_hrsl": {"kind": "population_hdx", "enabled": False}})
    assert c.run(["population"]) == 0
    assert not any(k.startswith("/hote") for k in FauxServeur.compteur)


def test_reprise_des_fichiers_de_la_premiere_collecte(serveur, tmp_path):
    ancien = tmp_path / "data/cache/grid3/zones_sante/grid3_cod_health_zones_v9_0.gpkg"
    ancien.parent.mkdir(parents=True)
    ancien.write_bytes(GPKG)
    FauxServeur.api[("package_search", "GRID3 COD health zones")] = {"results": [
        {"id": "zs9", "title": "GRID3 COD - Health Zones v9.0", "metadata_modified": "2026-09-29",
         "resources": [{"name": "GRID3_COD_health_zones_v9_0.gpkg", "format": "GeoPackage",
                        "download_url": serveur + "/dl/grid3_cod_health_zones_v9_0.gpkg"}]}]}
    FauxServeur.api[("package_search", "GRID3 COD settlement names")] = {"results": []}
    c = collecteur(serveur, tmp_path)
    c.run(["grid3"])
    dest = tmp_path / "data/raw/geographic/grid3/health_zones/grid3_cod_health_zones_v9_0.gpkg"
    assert dest.read_bytes() == GPKG and not ancien.exists()          # déplacé, pas retéléchargé
    assert "/dl/grid3_cod_health_zones_v9_0.gpkg" not in FauxServeur.compteur
    assert c.manifest.get("geographic/grid3/health_zones/grid3_cod_health_zones_v9_0.gpkg")["bytes"] == len(GPKG)
    assert any("settlements" in i for i in c.issues)                  # thème introuvable -> signalé


def test_zip_livre_sans_extension(serveur, tmp_path):
    FauxServeur.api[("package_search", "GRID3 COD health zones")] = {"results": [
        {"id": "zs9", "title": "GRID3 COD - Health Zones v9.0", "metadata_modified": "2026-09-29",
         "resources": [{"name": "Zones", "format": "GeoPackage",
                        "download_url": serveur + "/dl/zones.gpkg"}]}]}
    FauxServeur.api[("package_search", "GRID3 COD settlement names")] = {"results": []}
    FauxServeur.fichiers["/dl/zones.gpkg"] = make_zip("zones_reelles.gpkg")
    c = collecteur(serveur, tmp_path)
    c.run(["grid3"])
    d = tmp_path / "data/raw/geographic/grid3/health_zones/zones.gpkg"
    assert d.is_dir() and (d / "zones_reelles.gpkg").read_bytes() == GPKG
    n = FauxServeur.compteur["/dl/zones.gpkg"]
    collecteur(serveur, tmp_path).run(["grid3"])
    assert FauxServeur.compteur["/dl/zones.gpkg"] == n                # reconnu au second passage


def test_panne_hdx_distinguee_d_une_absence(serveur, tmp_path):
    FauxServeur.hors_service.update({"/api/3/action/package_search", "/api/3/action/package_show"})
    c = collecteur(serveur, tmp_path)
    c.run(["grid3"])
    assert all("HDX injoignable" in i for i in c.issues) and len(c.issues) == 2, c.issues
