"""Axe le plus court entre deux zones : localité de départ, chemin le plus rapide, distance parcourue, ponts, rivières, tracés."""
import json
import sqlite3
import struct

import numpy as np
import pandas as pd
import pytest

from src.network import osm_crossings as O
from src.network import zone_axes as A
from src.utils.config import build_settings


# ---------------------------------------------------------------- croisements route-rivière
def _croise(route, riviere):
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = *route, *riviere
    f = lambda v: np.array([float(v)])      # noqa: E731
    return len(A.segment_crossings(f(ax), f(ay), f(bx), f(by), f(cx), f(cy), f(dx), f(dy))[0])


def test_croisement_franc_et_segments_qui_ne_se_touchent_pas():
    assert _croise(((0, -1), (0, 1)), ((-1, 0), (1, 0))) == 1
    assert _croise(((0, 1), (0, 2)), ((-1, 0), (1, 0))) == 0             # la route s'arrête avant la rivière
    assert _croise(((2, -1), (2, 1)), ((-1, 0), (1, 0))) == 0            # la route passe au-delà du bout de la rivière
    assert _croise(((0, 0), (2, 0)), ((1, 0), (3, 0))) == 0              # route et rivière alignées : pas un franchissement


def test_un_gue_au_noeud_commun_compte_une_fois_sur_tout_le_trace():
    # route A-P-B et rivière C-P-D qui partagent le nœud P (gué ou pont dessiné par un nœud commun, courant dans OpenStreetMap)
    lon = np.array([0.0, 0.0, 0.0])
    lat = np.array([-1.0, 0.0, 1.0])
    c = A.edge_river_crossings(lon, lat, np.array([0]), np.array([2]), np.array([-1.0, 0.0, 1.0]), np.array([0.0, 0.0, 0.0]), np.array([0, 3]), np.array([0]))
    assert c["edge"].tolist() == [0] and c["feature"].tolist() == [0] and c["count"].tolist() == [1]


def test_franchissements_par_troncon_et_par_riviere():
    # deux tronçons : le premier (points 0..2) coupe deux fois la rivière 0 (méandre) et une fois la rivière 1 ; le second (points 3..4) ne coupe rien
    lon = np.array([0.0, 1.0, 2.0, 5.0, 6.0])
    lat = np.array([0.0, 0.0, 0.0, 5.0, 5.0])
    riv_lon = np.array([0.25, 0.25, 0.75, 0.75, 1.5, 1.5])
    riv_lat = np.array([-1.0, 1.0, 1.0, -1.0, -1.0, 1.0])
    c = A.edge_river_crossings(lon, lat, np.array([0, 3]), np.array([2, 4]), riv_lon, riv_lat, np.array([0, 4, 6]), np.array([0, 1]))
    assert list(zip(c["edge"].tolist(), c["feature"].tolist(), c["count"].tolist())) == [(0, 0, 2), (0, 1, 1)]


def test_une_riviere_en_deux_morceaux_reste_une_riviere():
    lon, lat = np.array([0.0, 4.0]), np.array([0.0, 0.0])
    c = A.edge_river_crossings(lon, lat, np.array([0]), np.array([1]), np.array([1.0, 1.0, 3.0, 3.0]), np.array([-1.0, 1.0, -1.0, 1.0]), np.array([0, 2, 4]), np.array([0, 0]))
    assert c["feature"].tolist() == [0] and c["count"].tolist() == [2]


def test_grille_meme_resultat_quelle_que_soit_la_taille_des_cellules():
    rng = np.random.default_rng(4)
    a, b, c, d = (rng.uniform(0, 0.1, (2, 400)) for _ in range(4))
    ref = None
    for cellule in (0.01, 0.03, 0.5):
        i, j = A.segment_crossings(a[0], a[1], b[0], b[1], c[0], c[1], d[0], d[1], cell=cellule, chunk=37)
        paires = set(zip(i.tolist(), j.tolist()))
        assert len(paires) == len(i)                                        # une paire vue dans plusieurs cellules n'est comptée qu'une fois
        ref = paires if ref is None else ref
        assert paires == ref and len(ref) > 100


# ---------------------------------------------------------------- localité de départ et d'arrivée
def _villages(lignes):
    return pd.DataFrame(lignes, columns=["village_id", "village_name", "zs_id", "zs_name", "province_name", "component", "attachment_status"])


def test_localite_la_plus_peuplee_de_la_zone():
    v = _villages([["a", "Petit", "Z1", "Zone 1", "P", 0, "rattache"], ["b", "Grand", "Z1", "Zone 1", "P", 0, "rattache"], ["c", "Seul", "Z2", "Zone 2", "P", 0, "rattache"],
                   ["d", "Loin", "Z2", "Zone 2", "P", 0, "non_rattachable"]])
    p = pd.DataFrame({"village_id": ["a", "b", "c", "d"], "population": [100.0, 900.0, 50.0, 99999.0]})
    c = A.choose_anchors(v, p).set_index("zs_id")
    assert c.loc["Z1", "village_name"] == "Grand" and c.loc["Z2", "village_name"] == "Seul"      # un village non rattachable n'est jamais un lieu de départ
    assert c["most_populated"].all()


def test_localite_prise_sur_le_morceau_de_reseau_qui_dessert_le_plus_d_habitants():
    # la plus peuplée (600) est seule sur un bout de route isolé ; l'autre morceau porte 1 000 habitants : la localité retenue y est la plus peuplée (550)
    v = _villages([["a", "Isolée", "Z1", "Zone 1", "P", 7, "rattache"], ["b", "Bourg", "Z1", "Zone 1", "P", 0, "rattache"], ["c", "Hameau", "Z1", "Zone 1", "P", 0, "rattache"]])
    p = pd.DataFrame({"village_id": ["a", "b", "c"], "population": [600.0, 550.0, 450.0]})
    c = A.choose_anchors(v, p).iloc[0]
    assert c["village_name"] == "Bourg" and not c["most_populated"] and c["most_populated_name"] == "Isolée"
    assert c["component_population_share"] == pytest.approx(1000 / 1600, abs=1e-4)


def test_aucune_localite_rattachee_calcul_refuse():
    v = _villages([["a", "Loin", "Z1", "Zone 1", "P", 0, "non_rattachable"]])
    with pytest.raises(A.AxisError):
        A.choose_anchors(v, pd.DataFrame({"village_id": ["a"], "population": [10.0]}))


# ---------------------------------------------------------------- arbre des chemins
def test_sommes_le_long_de_l_arbre_et_premier_noeud_marque():
    #        0 (racine)
    #       / \
    #      1   2
    #      |   |
    #      3   4 — 5 — 6
    parent = np.array([0, 0, 0, 1, 2, 4, 5, 7])                              # le nœud 7 n'est pas atteint : son propre parent
    valeurs = np.array([0.0, 1.0, 10.0, 100.0, 1000.0, 5.0, 7.0, 0.0])
    assert A.accumulate(parent, valeurs).tolist() == [0.0, 1.0, 10.0, 101.0, 1010.0, 1015.0, 1022.0, 0.0]
    assert A.accumulate(parent, np.stack([valeurs, 2 * valeurs]))[1].tolist() == [0.0, 2.0, 20.0, 202.0, 2020.0, 2030.0, 2044.0, 0.0]
    marque = np.array([False, False, True, False, False, True, False, False])
    assert A.nearest_marked(parent, marque).tolist() == [0, 0, 2, 0, 2, 5, 5, 7]
    assert A.ancestors(parent, np.array([6, 3])).tolist() == [0, 1, 2, 3, 4, 5, 6]


# ---------------------------------------------------------------- tracés
def test_trace_allege_garde_les_extremites_et_les_coudes():
    ligne = np.array([[0.0, 0.0], [1.0, 0.00001], [2.0, 0.0], [2.0, 1.0], [2.00001, 2.0], [2.0, 3.0]])
    assert A.simplify(ligne, 0.001).tolist() == [[0.0, 0.0], [2.0, 0.0], [2.0, 3.0]]
    assert A.simplify(ligne, 0.0).tolist() == ligne.tolist()
    assert A.simplify(ligne[:2], 5.0).tolist() == ligne[:2].tolist()


def test_troncon_coupe_au_point_d_accroche():
    ligne = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]])
    assert A.cut_polyline(ligne, 0.25, True).tolist() == [[5.0, 0.0], [0.0, 0.0]]                       # du point d'accroche vers le début du tronçon
    assert A.cut_polyline(ligne, 0.25, False).tolist() == [[5.0, 0.0], [10.0, 0.0], [10.0, 10.0]]       # vers la fin
    assert A.cut_polyline(ligne, 1.0, True).tolist() == [[10.0, 10.0], [10.0, 0.0], [0.0, 0.0]]


# ---------------------------------------------------------------- axes sur un petit réseau
def _reseau():
    """Six nœuds en ligne 0-1-2-3-4-5 (1 km par tronçon, 10 min), plus un raccourci lent 1-4 (1,5 km, 60 min) et un bout isolé 6-7.

    Tronçons : 0:(0,1)  1:(1,2)  2:(2,3)  3:(3,4)  4:(4,5)  5:(1,4)  6:(6,7).
    Ponts : tronçons 1 et 2 (un seul pont, en deux tronçons qui se suivent) et tronçon 4. Rivières : la rivière 0 coupe le tronçon 1 (sur le pont)
    et le tronçon 3 (sans pont) ; la rivière 1 coupe le tronçon 4 (sur le pont) ; la rivière 2, sans nom, coupe le raccourci.
    """
    u, v = np.array([0, 1, 2, 3, 4, 1, 6]), np.array([1, 2, 3, 4, 5, 4, 7])
    longueur = np.array([1000.0, 1000.0, 1000.0, 1000.0, 1000.0, 1500.0, 1000.0])
    cout = np.array([10.0, 10.0, 10.0, 10.0, 10.0, 60.0, 10.0])
    pont = np.array([False, True, True, False, True, False, False])
    crois = {"edge": np.array([1, 3, 4, 5]), "feature": np.array([0, 0, 1, 2]), "count": np.array([1, 1, 1, 2])}
    return u, v, longueur, cout, pont, crois


def _axes(troncons, decalages, **plus):
    u, v, longueur, cout, pont, crois = _reseau()
    return A.zone_axes(u, v, longueur, cout, np.zeros(len(u), dtype=bool), pont, crois, 8, np.array(troncons), np.array(decalages, dtype=float), np.array([0, 1, 2]), **plus)


def test_axe_le_plus_rapide_distance_parcourue_ponts_et_rivieres():
    # localité A au milieu du tronçon 0, localité B au milieu du tronçon 4, localité C sur le bout isolé
    r = _axes([0, 4, 6], [500.0, 500.0, 200.0], batch=2)
    S = r["stats"]
    # A -> B par la ligne : 0,5 + 3 + 0,5 km = 4 km en 40 min ; le raccourci (3,5 km) prendrait 80 min : il n'est pas pris
    assert S["km"][0, 1] == pytest.approx(4.0) and S["minutes"][0, 1] == pytest.approx(40.0)
    assert S["bridges"][0, 1] == 1                                             # tronçons 1 et 2 : un seul pont ; le tronçon 4, où se trouve B, n'est parcouru qu'en partie
    assert S["rivers"][0, 1] == 1 and S["crossings"][0, 1] == 2 and S["crossings_on_bridge"][0, 1] == 1      # la rivière 0, franchie deux fois, dont une sur un pont
    assert r["rivers"][0][1].tolist() == [0]
    for cle in ("km", "minutes"):
        assert S[cle][1, 0] == pytest.approx(S[cle][0, 1])                     # même axe dans les deux sens
    assert S["bridges"][1, 0] == 1 and S["rivers"][1, 0] == 1


def test_zones_non_reliees_tout_reste_manquant_jamais_zero():
    S = _axes([0, 4, 6], [500.0, 500.0, 200.0])["stats"]
    assert np.isnan(S["km"][0, 2]) and np.isnan(S["minutes"][2, 1])
    assert S["bridges"][0, 2] == -1 and S["rivers"][2, 0] == -1 and S["crossings"][1, 2] == -1
    assert np.isnan(S["km"][0, 0]) and S["bridges"][1, 1] == -1                # une zone n'a pas d'axe vers elle-même


def test_le_raccourci_est_pris_quand_il_devient_le_plus_rapide():
    u, v, longueur, cout, pont, crois = _reseau()
    cout[5] = 5.0                                                              # le raccourci 1-4 devient rapide
    r = A.zone_axes(u, v, longueur, cout, np.zeros(7, dtype=bool), pont, crois, 8, np.array([0, 4]), np.array([500.0, 500.0]), np.array([0, 1, 2]))
    S = r["stats"]
    assert S["km"][0, 1] == pytest.approx(0.5 + 1.5 + 0.5) and S["minutes"][0, 1] == pytest.approx(5.0 + 5.0 + 5.0)
    assert S["bridges"][0, 1] == 0 and S["rivers"][0, 1] == 1 and S["crossings"][0, 1] == 2 and S["crossings_on_bridge"][0, 1] == 0      # la rivière 2, deux fois, sans pont relevé


def test_rivieres_distinctes_dans_l_ordre_du_trajet():
    # B au bout du tronçon 4 (nœud 5) : le tronçon 4 est parcouru en entier depuis le nœud 4... sauf qu'il porte la localité : il reste partiel, ses rivières ne comptent pas
    r = _axes([0, 4, 6], [0.0, 1000.0, 200.0])
    assert r["stats"]["rivers"][0, 1] == 1 and r["stats"]["bridges"][0, 1] == 1
    # deux lignes d'eau qui portent la même clé (même nom) : une seule rivière
    u, v, longueur, cout, pont, crois = _reseau()
    r = A.zone_axes(u, v, longueur, cout, np.zeros(7, dtype=bool), pont, crois, 8, np.array([0, 4]), np.array([500.0, 500.0]), np.array([0, 0, 2]))
    assert r["stats"]["rivers"][0, 1] == 1
    # localités aux deux bouts du réseau, sur des tronçons ajoutés : tout le trajet est compté, dans l'ordre
    u2, v2 = np.concatenate([u, [8, 5]]), np.concatenate([v, [0, 9]])
    l2, c2, p2 = np.concatenate([longueur, [100.0, 100.0]]), np.concatenate([cout, [1.0, 1.0]]), np.concatenate([pont, [False, False]])
    r = A.zone_axes(u2, v2, l2, c2, np.zeros(9, dtype=bool), p2, crois, 10, np.array([7, 8]), np.array([50.0, 50.0]), np.array([0, 1, 2]))
    assert r["rivers"][0][1].tolist() == [0, 1] and r["rivers"][1][0].tolist() == [1, 0]              # rivière 0 puis rivière 1 à l'aller ; l'inverse au retour
    assert r["stats"]["bridges"][0, 1] == 2 and r["stats"]["crossings"][0, 1] == 3 and r["stats"]["crossings_on_bridge"][0, 1] == 2
    assert r["stats"]["km"][0, 1] == pytest.approx(0.05 + 5.0 + 0.05)


def test_deux_localites_sur_le_meme_troncon():
    S = _axes([2, 2, 6], [200.0, 900.0, 0.0])["stats"]
    assert S["km"][0, 1] == pytest.approx(0.7) and S["minutes"][0, 1] == pytest.approx(7.0)
    assert S["bridges"][0, 1] == 0 and S["rivers"][0, 1] == 0                 # tronçon parcouru en partie : ni pont ni rivière comptés


def test_localite_posee_sur_un_noeud_reste_reliee():
    S = _axes([1, 3, 6], [0.0, 1000.0, 0.0])["stats"]                          # A sur le nœud 1, B sur le nœud 4
    assert S["km"][0, 1] == pytest.approx(3.0) and S["minutes"][0, 1] == pytest.approx(30.0)


# ---------------------------------------------------------------- bout en bout
def _gpkg(chemin, table, colonnes, lignes):
    """Petit GeoPackage : une table avec une colonne geom (LineString en WKB petit-boutiste, sans enveloppe)."""
    con = sqlite3.connect(chemin)
    con.execute("create table gpkg_geometry_columns (table_name text, column_name text)")
    con.execute("insert into gpkg_geometry_columns values (?, 'geom')", (table,))
    con.execute(f'create table "{table}" ({", ".join(c + " text" for c in colonnes)}, geom blob)')
    for valeurs, points in lignes:
        wkb = struct.pack("<BII", 1, 2, len(points)) + b"".join(struct.pack("<dd", *p) for p in points)
        con.execute(f'insert into "{table}" values ({", ".join("?" * len(colonnes))}, ?)', (*valeurs, b"GP\x00\x01" + struct.pack("<i", 4326) + wkb))
    con.commit()
    con.close()


def _projet(tmp_path):
    """Réseau en ligne de quatre tronçons d'environ 1,1 km (voies OSM 10 à 13), la voie 11 étant un pont ; une rivière nommée coupe la voie 11, une sans nom la voie 12."""
    racine = tmp_path / "projet"
    res, pop, brut = racine / "data" / "processed" / "networks", racine / "data" / "processed" / "population", racine / "data" / "raw" / "geo"
    for d in (res, pop, brut, racine / "config", racine / "logs"):
        d.mkdir(parents=True)
    x = np.array([0.0, 0.01, 0.02, 0.03, 0.04])
    lon = np.rint(np.repeat(x, [1, 2, 2, 2, 1]) * 1e7).astype(np.int32)        # quatre voies de deux points
    lat = np.zeros(8, dtype=np.int32)
    np.savez(res / "roads_extract.npz", lon=lon, lat=lat, offsets=np.array([0, 2, 4, 6, 8]), osm_id=np.array([10, 11, 12, 13]))
    longueur = np.full(4, 1113.2)
    np.savez(res / "road_graph.npz", u=np.array([0, 1, 2, 3]), v=np.array([1, 2, 3, 4]), length_m=longueur, way=np.arange(4), start=np.array([0, 2, 4, 6]), end=np.array([1, 3, 5, 7]),
             class_code=np.zeros(4, dtype=np.int16), province_code=np.zeros(4, dtype=np.int16), osm_id=np.array([10, 11, 12, 13]), node_lon=x, node_lat=np.zeros(5), node_component=np.zeros(5, dtype=np.int32))
    np.savez(res / "edge_weights.npz", travel_time_min=np.array([10.0, 10.0, np.nan, 10.0]))
    _gpkg(brut / "roads.gpkg", "roads", ["id", "bridge", "name", "adm1_name"],
          [(("way/10", None, None, "P"), [(0.0, 0.0), (0.01, 0.0)]), (("way/11", "yes", "Pont du test", "P"), [(0.01, 0.0), (0.02, 0.0)]), (("way/12", "no", None, "P"), [(0.02, 0.0), (0.03, 0.0)])])
    _gpkg(brut / "waterways.gpkg", "waterways", ["id", "name", "waterway"],
          [(("way/500", "Lowa", "river"), [(0.015, -0.01), (0.015, 0.01)]), (("way/501", None, "river"), [(0.025, -0.01), (0.025, 0.01)]), (("way/502", "Ruisseau", "stream"), [(0.005, -0.01), (0.005, 0.01)])])
    villages = pd.DataFrame({
        "village_id": ["a", "b", "c"], "village_name": ["Départ", "Arrivée", "Petit"], "zs_id": ["Z1", "Z2", "Z2"], "zs_name": ["Zone 1", "Zone 2", "Zone 2"], "province_name": ["P", "P", "P"],
        "settlement_type": ["village"] * 3, "snap_distance_m": [5.0, 6.0, 7.0], "snap_lon": [0.005, 0.035, 0.038], "snap_lat": [0.0, 0.0, 0.0], "edge_offset_m": [556.6, 556.6, 890.0],
        "edge_length_m": [1113.2] * 3, "edge_id": [0, 3, 3], "node_u": [0, 3, 3], "node_v": [1, 4, 4], "component": [0, 0, 0], "in_main_component": [True] * 3, "attachment_status": ["rattache"] * 3})
    villages.to_csv(res / "village_attachment.csv", index=False)
    pd.DataFrame({"village_id": ["a", "b", "c"], "population": [1000.0, 800.0, 100.0]}).to_csv(pop / "population_villages.csv", index=False)
    reglages = {"zone_axes": {"roads_file": "geo/roads.gpkg", "waterways_file": "geo/waterways.gpkg", "simplify_tolerance_deg": 0.0}}
    return build_settings({}, racine), reglages, res


def test_extraction_puis_axes_de_bout_en_bout(tmp_path):
    pytest.importorskip("scipy")
    settings, reglages, res = _projet(tmp_path)
    extrait = O.run(settings, reglages)
    assert extrait["bridges"]["ways_in_graph"] == 1 and extrait["rivers"]["features"] == 2          # « bridge = no » n'est pas un pont ; un ruisseau n'est pas une rivière
    rapport = A.run(settings, reglages)
    paires = pd.read_csv(res / "zone_axes.csv")
    assert len(paires) == 1
    l = paires.iloc[0]
    assert (l["locality_a"], l["locality_b"]) == ("Départ", "Arrivée") and bool(l["connected"]) and l["value_nature"] == "calculee"
    assert l["km"] == pytest.approx(3.3, abs=0.06)                                               # demi-tronçon, deux tronçons, demi-tronçon
    assert l["travel_minutes"] == pytest.approx(30.0, abs=0.2)                                   # le tronçon sans temps prend la vitesse des autres
    assert l["imputed_time_km"] == pytest.approx(1.1, abs=0.05)
    assert (l["bridges"], l["rivers"], l["river_crossings"], l["crossings_on_bridge"]) == (1, 2, 2, 1) and l["river_names"] == "Lowa"
    assert rapport["pairs"] == {**rapport["pairs"], "total": 1, "connected": 1, "not_connected": 0, "with_bridge": 1, "with_river": 1, "with_crossing_off_bridge": 1}
    assert rapport["anchors"]["not_the_most_populated"] == [] and rapport["limits"] == A.LIMITS
    ancres = pd.read_csv(res / "zone_axes_anchors.csv")
    assert ancres["village_name"].tolist() == ["Départ", "Arrivée"] and ancres["most_populated"].all()
    # tracé : de la localité de départ à la localité d'arrivée, par l'arbre du départ
    z = np.load(res / "zone_axes.npz")
    enfant, parent, ligne = (z[k][z["tree_offsets"][0]:z["tree_offsets"][1]] for k in ("tree_child", "tree_parent", "tree_line"))
    noeud, points = int(z["anchor_node"][1]), []
    while noeud != int(z["anchor_node"][0]):
        k = int(np.nonzero(enfant == noeud)[0][0])
        p = z["line_points"][z["line_offsets"][ligne[k]]:z["line_offsets"][ligne[k] + 1]] / 1e5
        points.append(p if int(z["line_b"][ligne[k]]) != noeud else p[::-1])                     # parcourue de l'enfant vers le parent
        noeud = int(parent[k])
    trace = np.vstack(points)
    assert trace[0].tolist() == pytest.approx([0.035, 0.0]) and trace[-1].tolist() == pytest.approx([0.005, 0.0])
    assert np.abs(np.diff(trace[:, 0])).sum() == pytest.approx(0.03) and (trace[:, 1] == 0).all()
    assert json.loads((res / "zone_axes_report.json").read_text(encoding="utf-8"))["drawing"]["lines"] >= 1


def test_entree_absente_message_clair(tmp_path):
    settings, reglages, res = _projet(tmp_path)
    with pytest.raises(A.AxisError, match="osm_crossings"):
        A.run(settings, reglages)                                                                # l'extraction des ponts et rivières n'a pas été lancée


# ---------------------------------------------------------------- vers la page
def _lire_js(fichier, debut):
    return json.loads(fichier.read_text(encoding="utf-8").split(debut, 1)[1].rstrip().rstrip(";"))


def test_export_des_axes_pour_la_page(tmp_path):
    pytest.importorskip("scipy")
    from src.monitoring import axes_maps as M

    settings, reglages, res = _projet(tmp_path)
    extraction = O.run(settings, reglages)
    rapport = A.run(settings, reglages)
    ancres = pd.read_csv(res / "zone_axes_anchors.csv")
    assert M.export(settings.root, None, rapport, extraction, ["P"]) is None and M.export(settings.root, ancres, None, extraction, ["P"]) is None      # axes non calculés : rien n'est affiché
    assert M.export(settings.root, ancres, rapport, extraction, ["Autre province"]) is None                                                    # aucune zone suivie
    bloc = M.export(settings.root, ancres, rapport, extraction, ["P"])
    assert bloc["ids"] == ["Z1", "Z2"] and bloc["km"] == [3.3] and bloc["minutes"] == [30] and bloc["bridges"] == [1] and bloc["rivers"] == [2] and bloc["crossings"] == [2] and bloc["on_bridge"] == [1]
    assert bloc["places"][0] == ["Départ", 0.005, 0.0, 1000, True, None, 1.0, True] and bloc["places"][1][0] == "Arrivée"
    assert bloc["pairs"]["total"] == 1 and bloc["pairs"]["connected"] == 1 and bloc["anchors"] == {"rule": rapport["anchors"]["rule"], "changed": [], "cut_off": []}
    assert bloc["osm"]["bridge_ways"] == 1 and bloc["osm"]["rivers"] == 2 and bloc["osm"]["rivers_named"] == 1 and bloc["limits"] == A.LIMITS
    dossier = settings.root / "app" / "data" / "axes"
    assert bloc["index"] == "axes.js" and bloc["files"] == {"Z1": "Z1.js", "Z2": "Z2.js"} and sorted(f.name for f in dossier.iterdir()) == ["Z1.js", "Z2.js", "axes.js"]
    ensemble, z1 = _lire_js(dossier / "axes.js", "window.EMIP_AXES = "), _lire_js(dossier / "Z1.js", '] = ')
    assert ensemble["r"] == ["Lowa"] and sorted(ensemble["z"]) == ["Z1", "Z2"] and z1["r"] == {"Z2": [0]} and len(z1["t"]) % 3 == 0
    # le tracé se relit depuis les fichiers : de la localité d'arrivée, nœud après nœud, jusqu'à la localité de départ
    parent = {z1["t"][k]: (z1["t"][k + 1], z1["t"][k + 2]) for k in range(0, len(z1["t"]), 3)}
    noeud, longueur = ensemble["z"]["Z2"], 0.0
    while noeud != ensemble["z"]["Z1"]:
        suivant, ligne = parent[noeud]
        ecarts = np.array(ensemble["l"][ligne][2]).reshape(-1, 2)
        points = np.cumsum(ecarts, axis=0) / 1e5                                                  # premier point, puis écarts successifs
        longueur += np.abs(np.diff(points[:, 0])).sum()
        noeud = suivant
    assert longueur == pytest.approx(0.03)


def test_paire_sans_axe_reste_manquante_dans_les_donnees_de_la_page(tmp_path):
    pytest.importorskip("scipy")
    from src.monitoring import axes_maps as M

    settings, reglages, res = _projet(tmp_path)
    with np.load(res / "road_graph.npz") as g:
        graphe = {k: g[k] for k in g.files}
    graphe["u"], graphe["v"] = np.array([0, 1, 5, 3]), np.array([1, 2, 6, 4])                       # la troisième voie n'est plus raccordée : les deux localités ne sont plus reliées
    graphe["node_lon"], graphe["node_lat"], graphe["node_component"] = np.append(graphe["node_lon"], [0.02, 0.03]), np.zeros(7), np.array([0, 0, 0, 1, 1, 2, 2], dtype=np.int32)
    np.savez(res / "road_graph.npz", **graphe)
    O.run(settings, reglages)
    rapport = A.run(settings, reglages)
    assert rapport["pairs"]["connected"] == 0 and rapport["pairs"]["not_connected"] == 1 and rapport["pairs"]["km_median"] is None
    l = pd.read_csv(res / "zone_axes.csv").iloc[0]
    assert not l["connected"] and l["value_nature"] == "manquante" and all(pd.isna(l[c]) for c in ("km", "travel_minutes", "bridges", "rivers", "river_crossings", "crossings_on_bridge"))
    bloc = M.export(settings.root, pd.read_csv(res / "zone_axes_anchors.csv"), rapport, None, ["P"])
    assert bloc["km"] == [None] and bloc["minutes"] == [None] and bloc["bridges"] == [None] and bloc["rivers"] == [None] and bloc["pairs"]["connected"] == 0


def test_du_calcul_a_la_page_l_axe_le_plus_court(tmp_path):
    pytest.importorskip("scipy")
    import shutil
    import subprocess
    from pathlib import Path

    from src.mobility import flow_assignment as F
    from src.monitoring import dashboard_export as E
    from tests.test_flow_assignment import _chaine_complete

    settings, registre = _chaine_complete(tmp_path)
    F.run(settings, {"flow_assignment": {"processes": 1, "min_edges_for_median": 1}})
    res = tmp_path / "data/processed/networks"
    with np.load(res / "road_graph.npz") as g:
        voie_r2 = int(g["osm_id"][np.argmax(g["length_m"])])                                     # R2, la voie la plus longue, où se trouve la localité de Rwampara
    # extrait écrit à la main (le fichier de routes d'essai n'a pas d'attribut bridge) : R2 est un pont, et une rivière la coupe
    np.savez(res / "osm_crossings_extract.npz", bridge_way=np.array([voie_r2]), bridge_kind=np.array(["yes"]), bridge_name=np.array([""]),
             river_lon=np.rint(np.array([0.015, 0.015]) * 1e7).astype(np.int32), river_lat=np.rint(np.array([0.0, 0.01]) * 1e7).astype(np.int32), river_offsets=np.array([0, 2]),
             river_part_feature=np.array([0]), river_osm_id=np.array([900]), river_name=np.array(["Shari"]), river_kind=np.array(["river"]), signature=np.array("essai"))
    rapport = A.run(settings, {"zone_axes": {"min_edges_for_median": 1, "simplify_tolerance_deg": 0.0}})
    assert rapport["pairs"]["connected"] == 1 and rapport["anchors"]["zones"] == 2
    assert rapport["network"]["anchor_edges_with_bridge_or_river"] == 1                           # la limite est comptée : R2 porte un pont et une rivière, mais n'est parcourue qu'en partie
    d = E.build(settings, registre)
    X = d["network"]["axes"]
    km = (0.010 - 0.004 + 0.025 - 0.010) * 111.32                                                 # de V1 (sur R1) au carrefour, puis du carrefour à V3 (sur R2)
    assert X["ids"] == ["Z1", "Z2"] and [p[0] for p in X["places"]] == ["Sur la route", "En face"] and X["km"][0] == pytest.approx(km, abs=0.06)
    assert X["bridges"] == [0] and X["rivers"] == [0]                                             # tronçons parcourus en partie : ni pont ni rivière comptés
    assert ["Axes entre zones : ponts et rivières", rapport["generated_at"][:16].replace("T", " ")] in d["runs"]
    if shutil.which("node") is None:
        return
    racine = Path(__file__).resolve().parents[1]
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    assert b["defauts"] == []
    a = b["axes"]
    assert a["zones"] == 2 and a["paires"] == 1 and a["reliees"] == 1 and a["noms"][:2] == ["Bunia", "Rwampara"] and a["soi"] is None and a["inconnue"] is None and a["lieuInconnu"] is None
    assert a["paire"]["relie"] and a["paire"]["km"] == X["km"][0] and a["paire"]["de"]["nom"] == "Sur la route" and a["paire"]["vers"]["nom"] == "En face"
    assert {k: a["retour"][k] for k in ("km", "minutes", "ponts", "rivieres")} == {k: a["paire"][k] for k in ("km", "minutes", "ponts", "rivieres")} and a["retour"]["de"]["nom"] == "En face"
    # tracé relu par la page : de la localité de départ à la localité d'arrivée, de la longueur de la distance parcourue
    assert a["trace"]["km"] == pytest.approx(km, abs=0.06) and a["trace"]["debut"] == pytest.approx([0.004, 0.005], abs=2e-5) and a["trace"]["fin"] == pytest.approx([0.025, 0.005], abs=2e-5)
    assert a["tous"]["manquants"] == 0 and a["tous"]["traces"] == 2 and a["tous"]["nomsFaux"] == 0 and a["tous"]["boutsMax"] < 0.01
    # paire choisie, affichage « Distance » : la distance parcourue, le temps, les ponts et les rivières sont écrits en grand au-dessus de la carte (demande du 21/12, 16 h 10),
    # plus dans la ligne d'indicateurs du haut, qui ne garde que les deux indicateurs du réseau
    kmTexte = f"{X['km'][0]:.1f}".replace(".", ",") + " km"
    assert [c[0] for c in a["ligne"]] == ["Villages situés sur le réseau", "Longueur du réseau"]
    grand = a["vue"]["paire"]["grand"]
    assert [q[0] for q in grand] == ["Distance parcourue", "Temps de trajet", "Ponts sur le trajet", "Rivières à traverser"]
    assert grand[0][1:] == [kmTexte, "de Sur la route (Bunia) à En face (Rwampara), par la route"] and grand[2][1] == "0" and grand[3][1:] == ["0", "aucune rivière relevée sur l'axe"]
    assert a["vue"]["depart"]["grand"] == [] and a["vue"]["sans"]["grand"] == [] and a["vue"]["flux"]["grand"] == []      # rien en grand sans paire choisie, ni dans l'affichage « Flux »
    # affichage « Flux » et zone seule : la ligne d'indicateurs reste celle d'avant
    assert [c[0] for c in a["ligneFlux"]][:2] == ["Temps de trajet moyen", "Distance moyenne"] and [c[0] for c in a["ligneDepart"]][:2] == ["Temps de trajet moyen", "Distance moyenne"]
    v = a["vue"]
    assert v["sans"]["titre"] == "Axe le plus court par la route — départ : toutes les zones, arrivée : toutes les zones" and v["sans"]["tableau"] == "Axe le plus court entre zones de santé"
    assert v["sans"]["entetes"] == ["Zone de départ", "Province", "Zone d'arrivée", "Province", "Distance parcourue (km)", "Temps de trajet (h)", "Ponts", "Rivières à traverser"] and v["sans"]["lignes"] == 2
    assert v["depart"]["entetes"][:7] == ["Zone d'arrivée", "Province", "Localité d'arrivée", "Distance parcourue (km)", "Temps de trajet (h)", "Ponts", "Rivières à traverser"]
    assert v["depart"]["premiere"][:4] == ["Rwampara", "Ituri", "En face", kmTexte[:-3]] and v["arrivee"]["tableau"] == "Zones de départ" and v["arrivee"]["entetes"][2] == "Localité de départ"
    assert a["repli"] is None and X["alt"] == [] and X["fallback_pairs"] == {} and v["paire"]["repli"] is None      # aucun repli dans ce petit réseau : rien n'est signalé
    assert v["paire"]["titre"] == "Axe le plus court par la route — départ : Bunia, arrivée : Rwampara" and v["paire"]["lignes"] == 1
    assert v["paire"]["fiche"][0].startswith("Départ : Sur la route (zone de santé de Bunia), localité la plus peuplée de la zone, 100 habitants")
    assert len(v["paire"]["fiche"]) == 2 and v["paire"]["fiche"][1].startswith("Arrivée : En face (zone de santé de Rwampara)")      # sous la carte : les deux localités seulement (aucune rivière sur cet axe)
    for cas in ("sans", "depart", "arrivee", "paire"):
        assert v[cas]["ancien"] is False, cas                                                     # plus de « Villages reliés (%) » ni de distance moyenne dans cet affichage
    assert v["flux"]["titre"] is None                                                             # l'affichage « Flux » n'est pas touché
    m = a["methode"]
    assert m["bouton"] == "Axe le plus court" and m["commandes"] == ["python -m src.network.osm_crossings", "python -m src.network.zone_axes"]
    regl = {r[0]: r[1:] for r in m["reglages"]}
    assert regl["Paires de zones reliées par un axe"] == ["1 sur 1", "constat"] and regl["Lieu de départ et d'arrivée"] == ["localité la plus peuplée de la zone", "decision"]
    assert regl["Tronçons de départ ou d'arrivée portant un pont ou une rivière (parcourus en partie, non comptés)"] == ["1", "constat"]


# ---------------------------------------------------------------- repli sur une localité reliée (demande du 21/12 : Basali–Aungba)
def test_plan_des_paires_localites_principales_puis_repli():
    v = _villages([["a", "Rive", "Z1", "Zone 1", "P", 7, "rattache"], ["b", "Bourg", "Z1", "Zone 1", "P", 0, "rattache"], ["c", "Ville", "Z2", "Zone 2", "P", 0, "rattache"],
                   ["d", "Port", "Z3", "Zone 3", "P", 7, "rattache"], ["e", "Seul", "Z4", "Zone 4", "P", 9, "rattache"], ["f", "Écart", "Z2", "Zone 2", "P", 5, "rattache"]])
    p = pd.DataFrame({"village_id": list("abcdef"), "population": [600.0, 300.0, 500.0, 200.0, 100.0, 5.0]})
    toutes = A.piece_anchors(v, p)
    assert len(toutes) == 6 and toutes[toutes["principal"]]["village_name"].tolist() == ["Rive", "Ville", "Port", "Seul"]      # une localité par zone et par morceau ; la principale est sur le morceau le plus peuplé
    plan = A.pair_plan(toutes)
    assert plan["zones"] == ["Z1", "Z2", "Z3", "Z4"] and toutes.loc[plan["used"], "village_name"].tolist() == ["Rive", "Ville", "Port", "Seul", "Bourg"]      # « Écart » ne sert à aucune paire
    P = plan["pair"]
    assert (P[0, 1], P[1, 0]) == (4, 1)                    # Zone 1 – Zone 2 : la localité principale de Zone 1 est sur un autre morceau ; repli sur « Bourg » (un tiers de la zone)
    assert (P[0, 2], P[2, 0]) == (0, 2)                    # Zone 1 – Zone 3 : mêmes morceaux, localités principales
    assert (P[1, 2], P[2, 1]) == (-1, -1) and (P[0, 3], P[3, 0]) == (-1, -1) and (P.diagonal() == -1).all()      # aucun morceau commun : aucun axe


def test_axe_de_repli_de_bout_en_bout_jusqu_aux_donnees_de_la_page(tmp_path):
    pytest.importorskip("scipy")
    from src.monitoring import axes_maps as M

    settings, reglages, res = _projet(tmp_path)
    # un bout de route isolé (voie 14, nœuds 5-6) porte la localité la plus peuplée de Zone 1 : sa localité principale n'est plus reliée à Zone 2
    with np.load(res / "road_graph.npz") as g:
        graphe = {k: g[k] for k in g.files}
    with np.load(res / "roads_extract.npz") as r:
        routes = {k: r[k] for k in r.files}
    routes["lon"], routes["lat"] = np.append(routes["lon"], np.rint(np.array([0.0, 0.01]) * 1e7).astype(np.int32)), np.append(routes["lat"], np.rint(np.array([0.05, 0.05]) * 1e7).astype(np.int32))
    routes["offsets"], routes["osm_id"] = np.append(routes["offsets"], 10), np.append(routes["osm_id"], 14)
    for cle, valeur in (("u", 5), ("v", 6), ("length_m", 1113.2), ("way", 4), ("start", 8), ("end", 9), ("class_code", 0), ("province_code", 0), ("osm_id", 14)):
        graphe[cle] = np.append(graphe[cle], valeur).astype(graphe[cle].dtype)
    graphe["node_lon"], graphe["node_lat"], graphe["node_component"] = np.append(graphe["node_lon"], [0.0, 0.01]), np.append(graphe["node_lat"], [0.05, 0.05]), np.array([0, 0, 0, 0, 0, 1, 1], dtype=np.int32)
    np.savez(res / "road_graph.npz", **graphe)
    np.savez(res / "roads_extract.npz", **routes)
    np.savez(res / "edge_weights.npz", travel_time_min=np.array([10.0, 10.0, np.nan, 10.0, 10.0]))
    v = pd.read_csv(res / "village_attachment.csv")
    isole = v.iloc[0].copy()
    isole[["village_id", "village_name", "snap_lon", "snap_lat", "edge_offset_m", "edge_id", "node_u", "node_v", "component", "in_main_component"]] = ["e", "Isolée", 0.005, 0.05, 556.6, 4, 5, 6, 1, False]
    pd.concat([v, isole.to_frame().T]).to_csv(res / "village_attachment.csv", index=False)
    pd.DataFrame({"village_id": ["a", "b", "c", "e"], "population": [1000.0, 800.0, 100.0, 3000.0]}).to_csv(res.parent / "population" / "population_villages.csv", index=False)
    O.run(settings, reglages)
    rapport = A.run(settings, reglages)
    assert rapport["pairs"]["connected"] == 1 and rapport["pairs"]["connected_by_fallback"] == 1 and rapport["pairs"]["connected_between_main_localities"] == 0
    assert rapport["fallback"]["localities"] == 1 and rapport["anchors"]["outside_main_component"] == 1
    l = pd.read_csv(res / "zone_axes.csv").iloc[0]
    assert (l["locality_a"], bool(l["fallback_a"]), l["locality_b"], bool(l["fallback_b"])) == ("Départ", True, "Arrivée", False) and l["population_share_a"] == pytest.approx(0.25)
    assert l["km"] == pytest.approx(3.3, abs=0.06) and (l["bridges"], l["rivers"]) == (1, 2)                # le même axe que sans le bout isolé, mais signalé comme repli
    ancres = pd.read_csv(res / "zone_axes_anchors.csv")
    assert ancres["village_name"].tolist() == ["Isolée", "Arrivée", "Départ"] and ancres["principal"].tolist() == [True, True, False]
    bloc = M.export(settings.root, ancres, rapport, None, ["P"])
    assert bloc["places"][0][0] == "Isolée" and bloc["alt"] == [[0, "Départ", 0.005, 0.0, 1000, 0.25]] and bloc["fallback_pairs"] == {"0": [0, -1]}
    assert bloc["km"] == [3.3] and bloc["pairs"]["by_fallback"] == 1 and sorted(bloc["files"]) == ["Z1", "Z1~0", "Z2"] and bloc["files"]["Z1~0"] == "Z1_0.js"
    dossier = settings.root / "app" / "data" / "axes"
    ensemble, repli, principale = _lire_js(dossier / "axes.js", "window.EMIP_AXES = "), _lire_js(dossier / "Z1_0.js", "] = "), _lire_js(dossier / "Z1.js", "] = ")
    assert "Z1~0" in ensemble["z"] and "Z1" not in ensemble["z"]                                              # la localité isolée n'est sur aucun axe
    assert repli["r"] == {"Z2": [0]} and len(repli["t"]) >= 3 and principale["t"] == [] and principale["r"] == {}
    assert M.export(settings.root, ancres.iloc[:2], rapport, None, ["P"]) is None                             # tableau des localités d'un calcul précédent : rien n'est affiché
