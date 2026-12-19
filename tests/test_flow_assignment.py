"""Affectation des flux au réseau : coupe aux villages, graphe réduit équivalent, cumul sur l'arbre, conservation des volumes."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")

from src.mobility import flow_assignment as F
from src.monitoring import dashboard_export as E, network_maps as N
from src.network import edge_weights as W, road_network as R
from src.utils.config import build_registry, build_settings
from tests.test_dashboard import _gpkg, _multi, _point, _polygone
from tests.test_edge_weights import _grille, _tiff
from tests.test_network import _ligne


def test_temps_manquant_recoit_la_vitesse_mediane_de_sa_province_et_de_sa_classe():
    longueur = np.array([1000.0, 1000.0, 1000.0, 2000.0, 500.0, 0.0])
    temps = np.array([10.0, 20.0, 40.0, np.nan, np.nan, np.nan])            # vitesses connues : 100, 50, 25 m/min -> médiane 50
    r = F.impute_costs(temps, longueur, np.zeros(6, int), np.zeros(6, int), min_edges=3)
    assert r["cost"][:3].tolist() == [10.0, 20.0, 40.0]
    assert r["cost"][3] == pytest.approx(40.0) and r["cost"][4] == pytest.approx(10.0)
    assert r["imputed"].tolist() == [False, False, False, True, True, False]
    assert r["level"].tolist() == [0, 0, 0, 1, 1, 0]
    assert r["cost"][5] == F.MIN_COST                                        # longueur nulle : coût minimal, pas une imputation


def test_temps_manquant_descend_a_la_classe_puis_a_l_ensemble_quand_le_groupe_est_trop_petit():
    longueur = np.full(8, 1000.0)
    temps = np.array([10.0, 10.0, 10.0, 20.0, np.nan, np.nan, 50.0, np.nan])
    classe = np.array([0, 0, 0, 0, 0, 0, 1, 1])
    province = np.array([0, 0, 0, 1, 1, 0, 0, 0])
    r = F.impute_costs(temps, longueur, classe, province, min_edges=3)
    assert r["level"].tolist() == [0, 0, 0, 0, 2, 1, 0, 3]
    assert r["cost"][5] == pytest.approx(10.0)                               # province 0, classe 0 : trois tronçons à 100 m/min
    assert r["cost"][4] == pytest.approx(10.0)                               # province 1 trop peu fournie : médiane de la classe 0 (100 m/min)
    assert r["cost"][7] == pytest.approx(10.0)                               # classe 1 trop peu fournie : médiane de l'ensemble (100 m/min)


def test_aucun_temps_connu_arrete_le_calcul():
    with pytest.raises(F.AssignmentError):
        F.impute_costs(np.array([np.nan]), np.array([100.0]), np.zeros(1, int), np.zeros(1, int))


def test_un_troncon_est_coupe_aux_points_d_accroche_des_villages():
    u, v = np.array([0, 1]), np.array([1, 2])
    s = F.split_edges(u, v, cost=np.array([10.0, 4.0]), length_m=np.array([1000.0, 400.0]), n_nodes=3,
                      edge=np.array([0, 0, 0, 0, 1]), offset_m=np.array([250.0, 0.0, 1000.0, 250.0, 100.0]))
    assert s["village_node"][1] == 0 and s["village_node"][2] == 1          # accrochés aux extrémités : nœuds existants
    assert s["village_node"][0] == s["village_node"][3] >= 3                 # même point : même nœud nouveau
    assert s["n_nodes"] == 5
    for parent, longueur, cout in ((0, 1000.0, 10.0), (1, 400.0, 4.0)):
        morceaux = s["parent"] == parent
        assert morceaux.sum() == 2
        assert s["length_m"][morceaux].sum() == pytest.approx(longueur) and s["cost"][morceaux].sum() == pytest.approx(cout)
    premier = (s["a"] == 0) & (s["b"] == s["village_node"][0])
    assert s["length_m"][premier][0] == pytest.approx(250.0) and s["cost"][premier][0] == pytest.approx(2.5)


def test_sans_village_a_l_interieur_les_troncons_restent_entiers():
    s = F.split_edges(np.array([0]), np.array([1]), np.array([3.0]), np.array([30.0]), 2, np.array([0]), np.array([0.0]))
    assert s["a"].tolist() == [0] and s["b"].tolist() == [1] and s["n_nodes"] == 2 and s["village_node"].tolist() == [0]


def test_graphe_reduit_impasses_doublons_boucles_et_chaines():
    #  0 - 1 - 2 - 3   chaîne entre les ancrages 0 et 3 ; 2 - 4 - 5 impasse ; doublon 0-1 plus coûteux ; boucle sur 3 ; anneau isolé 6-7-8
    a = np.array([0, 1, 2, 2, 4, 0, 3, 6, 7, 8])
    b = np.array([1, 2, 3, 4, 5, 1, 3, 7, 8, 6])
    cout = np.array([1.0, 2.0, 3.0, 9.0, 9.0, 5.0, 1.0, 1.0, 1.0, 1.0])
    ancre = np.zeros(9, bool)
    ancre[[0, 3]] = True
    g = F.reduce_graph(9, a, b, cout, ancre)
    assert g["n_nodes"] == 2 and len(g["ca"]) == 1 and g["ccost"][0] == pytest.approx(6.0)
    assert g["chain"].tolist() == [0, 0, 0, -1, -1, -1, -1, -1, -1, -1]
    assert sorted(g["node_index"][[0, 3]].tolist()) == [0, 1] and (g["node_index"][[1, 2, 4, 5, 6, 7, 8]] == -1).all()


def test_deux_chaines_entre_les_memes_noeuds_seule_la_plus_rapide_est_gardee():
    a, b = np.array([0, 1, 0, 2]), np.array([1, 3, 2, 3])                   # 0-1-3 (coût 5) et 0-2-3 (coût 4)
    g = F.reduce_graph(4, a, b, np.array([2.0, 3.0, 1.0, 3.0]), np.array([True, False, False, True]))
    assert len(g["ca"]) == 1 and g["ccost"][0] == pytest.approx(4.0)
    assert g["chain"].tolist() == [-1, -1, 0, 0]


def test_cumul_par_colonne_sur_l_arbre_egal_au_parcours_direct():
    rng = np.random.default_rng(3)
    n, k = 400, 4
    parent = np.array([-9999] + [int(rng.integers(0, i)) for i in range(1, n)])     # arbre enraciné en 0, profondeur variable
    distance = np.zeros(n)
    for i in range(1, n):
        distance[i] = distance[parent[i]] + rng.uniform(0.1, 2)
    noeuds, colonnes, poids = rng.integers(0, n, 60), rng.integers(0, k, 60), rng.random(60)
    noeuds[:3] = [0, 0, 399]                                                 # des poids sur la racine même, et tout au bout
    attendu = np.zeros((n, k))
    for a, c, w in zip(noeuds, colonnes, poids):
        j = a
        while parent[j] >= 0:                                               # chaque arête du chemin vers la racine porte le poids
            attendu[j, c] += w
            j = parent[j]
    utiles = F.ancestors(parent, noeuds)
    assert set(utiles) == {0} | set(np.nonzero(attendu.sum(axis=1))[0]) and (np.diff(utiles) > 0).all()
    aval, colonne, somme = F.subtree_sums_by_column(parent, distance, noeuds, colonnes, poids, k)
    obtenu = np.zeros((n, k))
    obtenu[aval, colonne] = somme
    assert np.allclose(obtenu, attendu) and len(somme) == (attendu > 0).sum() and (parent[aval] >= 0).all()
    chaine = np.arange(-1, 99)                                               # chaîne de 100 nœuds : profondeur qui n'est pas une puissance de 2
    chaine[0] = -9999
    assert F.ancestors(chaine, np.array([77])).tolist() == list(range(78))
    aval, colonne, somme = F.subtree_sums_by_column(chaine, np.arange(100.0), np.array([99, 50]), np.array([0, 0]), np.array([1.0, 2.0]), 1)
    assert aval.tolist() == list(range(1, 100)) and somme[:50].tolist() == [3.0] * 50 and somme[50:].tolist() == [1.0] * 49
    assert F.subtree_sums_by_column(chaine, np.arange(100.0), np.array([0]), np.array([0]), np.array([1.0]), 1)[0].size == 0      # poids sur la racine : aucune arête


def _reseau_aleatoire(graine=5, cote=7):
    """Grille à coûts aléatoires, quelques impasses, doublons, une seconde composante ; villages et zones tirés au hasard."""
    rng = np.random.default_rng(graine)
    u, v = [], []
    for i in range(cote):
        for j in range(cote):
            n = i * cote + j
            if j + 1 < cote:
                u.append(n), v.append(n + 1)
            if i + 1 < cote:
                u.append(n), v.append(n + cote)
    n_noeuds = cote * cote
    for _ in range(6):                                                       # impasses de deux tronçons
        depart = int(rng.integers(0, cote * cote))
        u += [depart, n_noeuds]
        v += [n_noeuds, n_noeuds + 1]
        n_noeuds += 2
    u += [0, 5]                                                              # doublons
    v += [1, 6]
    u += [n_noeuds, n_noeuds + 1]                                            # seconde composante : trois nœuds en ligne
    v += [n_noeuds + 1, n_noeuds + 2]
    n_noeuds += 3
    u, v = np.array(u), np.array(v)
    longueur = rng.uniform(100, 900, len(u))
    cout = longueur / rng.uniform(40, 400, len(u))
    n_villages, n_zones = 40, 5
    troncon = rng.integers(0, len(u), n_villages)
    troncon[:2] = len(u) - 1                                                 # deux villages sur la seconde composante
    decalage = rng.uniform(0, 1, n_villages) * longueur[troncon]
    decalage[3], decalage[4] = 0.0, longueur[troncon[4]]                     # villages accrochés à un nœud
    zone = rng.integers(0, n_zones, n_villages)
    zone[:2] = [0, 1]
    population = rng.uniform(50, 500, n_villages)
    part = population / (np.bincount(zone, weights=population, minlength=n_zones)[zone] * 1.25)   # 20 % de chaque zone hors des villages rattachés
    volume = np.triu(rng.uniform(20, 300, (n_zones, n_zones)), 1)
    volume[0, 4] = 0.0                                                       # paire non publiée
    volume = volume + volume.T
    zone_troncon = rng.integers(-1, n_zones, len(u))
    return {"u": u, "v": v, "cout": cout, "longueur": longueur, "n": n_noeuds, "troncon": troncon, "decalage": decalage, "zone": zone, "part": part, "volume": volume,
            "zone_troncon": zone_troncon}


def _reference(r):
    """Affectation calculée paire de villages par paire de villages avec networkx, sur le réseau coupé à la main."""
    nx = pytest.importorskip("networkx")
    graphe, morceaux, noeud_village = nx.MultiGraph(), [], {}
    suivant = r["n"]
    for e in range(len(r["u"])):
        ici = sorted({round(float(r["decalage"][k]), 1) for k in np.nonzero(r["troncon"] == e)[0] if 0.05 < r["decalage"][k] < r["longueur"][e] - 0.05})
        chaine, positions = [int(r["u"][e])], [0.0]
        for o in ici:
            chaine.append(suivant)
            positions.append(o)
            suivant += 1
        chaine.append(int(r["v"][e]))
        positions.append(float(r["longueur"][e]))
        for k in np.nonzero(r["troncon"] == e)[0]:
            o = float(r["decalage"][k])
            noeud_village[k] = int(r["u"][e]) if o <= 0.05 else int(r["v"][e]) if o >= r["longueur"][e] - 0.05 else chaine[1 + ici.index(round(o, 1))]
        for i in range(len(chaine) - 1):
            metres = positions[i + 1] - positions[i]
            graphe.add_edge(chaine[i], chaine[i + 1], key=len(morceaux), weight=r["cout"][e] * metres / r["longueur"][e])
            morceaux.append((e, metres))
    charge, propre = np.zeros(len(morceaux)), np.zeros((len(r["volume"]), len(morceaux)))
    affecte = np.zeros(len(r["volume"]))
    paires = {}                                                              # (i, j) -> part des couples de villages par morceau, masse reliée, minutes cumulées
    for a in range(len(r["zone"])):
        temps, chemins = nx.single_source_dijkstra(graphe, noeud_village[a], weight="weight")
        for b in range(a + 1, len(r["zone"])):
            i, j = r["zone"][a], r["zone"][b]
            f = r["volume"][i, j] * r["part"][a] * r["part"][b]
            if i == j or f == 0 or noeud_village[b] not in chemins:
                continue
            affecte[i] += f
            affecte[j] += f
            chemin = chemins[noeud_village[b]]
            p = paires.setdefault((min(i, j), max(i, j)), {"part": np.zeros(len(morceaux)), "masse": 0.0, "minutes": 0.0})
            p["masse"] += r["part"][a] * r["part"][b]
            p["minutes"] += r["part"][a] * r["part"][b] * temps[noeud_village[b]]
            for x, y in zip(chemin[:-1], chemin[1:]):
                cle = min(graphe[x][y], key=lambda c: graphe[x][y][c]["weight"])
                charge[cle] += f
                propre[i, cle] += f
                propre[j, cle] += f
                p["part"][cle] += r["part"][a] * r["part"][b]
    parents, metres = np.array([m[0] for m in morceaux]), np.array([m[1] for m in morceaux])
    flow, flow_zone = np.zeros(len(r["u"])), np.full(len(r["u"]), np.nan)
    np.maximum.at(flow, parents, charge)
    for e in range(len(r["u"])):
        z = r["zone_troncon"][e]
        if z >= 0 and r["volume"][z].sum() > 0:
            flow_zone[e] = propre[z][parents == e].max()
    for p in paires.values():
        p["km"] = float((p["part"] * metres).sum() / 1000 / p["masse"])
        part_troncon = np.zeros(len(r["u"]))
        np.maximum.at(part_troncon, parents, p["part"])
        p["troncon"] = part_troncon
    return {"flow": flow, "flow_km": np.bincount(parents, weights=charge * metres / 1000, minlength=len(r["u"])), "flow_zone": flow_zone, "affecte": affecte, "paires": paires}


@pytest.mark.parametrize("processus", [1, 2])
def test_affectation_identique_au_calcul_paire_par_paire(tmp_path, processus):
    r = _reseau_aleatoire()
    attendu = _reference(r)
    s = F.assign_flows(r["u"], r["v"], r["cout"], r["longueur"], r["n"], r["troncon"], r["decalage"], r["zone"], r["part"], r["volume"], r["zone_troncon"],
                       tmp_path / "travail", processes=processus, batch=3)
    assert attendu["flow"].max() > 0
    assert np.allclose(s["flow"], attendu["flow"], rtol=1e-9, atol=1e-9)
    assert np.allclose(s["flow_km"], attendu["flow_km"], rtol=1e-9, atol=1e-9)
    assert np.allclose(s["flow_zone"], attendu["flow_zone"], rtol=1e-9, atol=1e-9, equal_nan=True)
    assert np.allclose(s["routed_by_zone"], attendu["affecte"], rtol=1e-9)
    assert np.allclose(s["routed_by_zone"], s["expected_by_zone"], rtol=1e-9)           # volume porté par les chemins = volume attendu d'après les composantes
    assert (s["flow_zone"][np.isfinite(s["flow_zone"])] <= s["flow"][np.isfinite(s["flow_zone"])] + 1e-9).all()
    # paires de zones : part du flux de la paire sur chaque tronçon, temps et distance moyens
    q = s["pairs"]
    reliees = {k: v for k, v in attendu["paires"].items() if v["masse"] > 0}
    obtenues = {(int(i), int(j)): n for n, (i, j) in enumerate(zip(q["zone_i"], q["zone_j"]))}
    assert set(reliees) <= set(obtenues) and len(obtenues) == int((np.triu(r["volume"], 1) > 0).sum())      # toute paire qui échange un flux est décrite, reliée ou non
    total = np.zeros(len(q["chain_km"]))
    for (i, j), n in obtenues.items():
        aretes, parts = q["chain"][q["start"][n]:q["start"][n + 1]], q["share"][q["start"][n]:q["start"][n + 1]].astype(float)
        total[aretes] += parts * r["volume"][i, j]
        if (i, j) not in reliees:
            assert len(aretes) == 0 and q["connected_share"][n] == 0 and np.isnan(q["mean_km"][n])
            continue
        ref = reliees[(i, j)]
        par_arete = np.zeros(len(q["chain_km"]))
        par_arete[aretes] = parts
        troncon = np.zeros(len(r["u"]))
        np.maximum.at(troncon, q["chain_edge_edge"], par_arete[q["chain_edge_chain"]])
        assert np.allclose(troncon, ref["troncon"], atol=1e-6)
        assert q["connected_share"][n] == pytest.approx(ref["masse"]) and q["mean_minutes"][n] == pytest.approx(ref["minutes"] / ref["masse"]) and q["mean_km"][n] == pytest.approx(ref["km"], rel=1e-5)
    assert np.allclose(total, q["chain_flow"], rtol=1e-5)                                                   # la somme des paires redonne le flux total de chaque arête


def test_volume_conserve_et_part_non_reliee_non_affectee(tmp_path):
    r = _reseau_aleatoire()
    s = F.assign_flows(r["u"], r["v"], r["cout"], r["longueur"], r["n"], r["troncon"], r["decalage"], r["zone"], r["part"], r["volume"], r["zone_troncon"], tmp_path / "t")
    parts = s["share_by_zone"]
    assert np.allclose(parts, 0.8)                                           # 80 % de la population de chaque zone est dans un village rattaché
    relie = s["connected_share"]
    assert (relie <= np.outer(parts, parts) + 1e-12).all() and relie[0, 1] < parts[0] * parts[1]     # les zones 0 et 1 ont chacune un village sur le morceau isolé
    publie = np.triu(r["volume"], 1).sum()
    affecte = s["routed_by_zone"].sum() / 2
    non_relie = np.triu(r["volume"] * (np.outer(parts, parts) - relie), 1).sum()
    sans_accroche = np.triu(r["volume"] * (1 - np.outer(parts, parts)), 1).sum()
    assert affecte + non_relie + sans_accroche == pytest.approx(publie)
    assert 0 < affecte < publie and non_relie > 0


def test_reprise_les_zones_deja_calculees_ne_sont_pas_refaites(tmp_path, monkeypatch):
    r = _reseau_aleatoire()
    arguments = (r["u"], r["v"], r["cout"], r["longueur"], r["n"], r["troncon"], r["decalage"], r["zone"], r["part"], r["volume"], r["zone_troncon"], tmp_path / "t")
    premier = F.assign_flows(*arguments)
    assert sorted(p.name for p in (tmp_path / "t").glob("zone_*.npz")) == [f"zone_{i}.npz" for i in range(5)]
    from scipy.sparse import csgraph
    monkeypatch.setattr(csgraph, "dijkstra", lambda *a, **k: (_ for _ in ()).throw(AssertionError("recalcul inutile")))
    second = F.assign_flows(*arguments)
    assert np.array_equal(premier["flow"], second["flow"])
    r["volume"][1, 2] = r["volume"][2, 1] = 999.0                            # autres données : les fichiers de travail sont écartés, le calcul repart
    with pytest.raises(AssertionError):
        F.assign_flows(r["u"], r["v"], r["cout"], r["longueur"], r["n"], r["troncon"], r["decalage"], r["zone"], r["part"], r["volume"], r["zone_troncon"], tmp_path / "t")


def _projet(tmp_path):
    """Mini-projet : une route 0-1-2-3 de 3 km, un embranchement 1-4, trois zones (A et B échangent 100 et 60, C n'a aucun flux publié)."""
    racine = tmp_path / "projet"
    for d in ("networks", "mobility", "population"):
        (racine / "data" / "processed" / d).mkdir(parents=True)
    p = racine / "data" / "processed"
    u, v = np.array([0, 1, 2, 1], dtype=np.int32), np.array([1, 2, 3, 4], dtype=np.int32)
    np.savez(p / "networks" / "road_graph.npz", u=u, v=v, length_m=np.array([1000, 1000, 1000, 500], dtype=np.float32), class_code=np.zeros(4, dtype=np.int16), classes=np.array(["primary"]),
             province_code=np.zeros(4, dtype=np.int16), provinces=np.array(["Ituri"]), node_lon=np.zeros(5), node_lat=np.zeros(5))
    np.savez(p / "networks" / "edge_weights.npz", travel_time_min=np.array([2.0, 2.0, np.nan, 1.0], dtype=np.float32), area_index=np.array([0, 0, 1, -1], dtype=np.int32))
    aires = [{"as_id": "a1", "as_name": "Aire 1", "zs_id": "A", "zs_name": "Zone A", "province_name": "Ituri"}, {"as_id": "b1", "as_name": "Aire 2", "zs_id": "B", "zs_name": "Zone B", "province_name": "Ituri"},
             {"as_id": "c1", "as_name": "Aire 3", "zs_id": "C", "zs_name": "Zone C", "province_name": "Ituri"}]
    (p / "networks" / "areas_simplified.json").write_text(json.dumps(aires), encoding="utf-8")
    pd.DataFrame({"village_id": ["v1", "v2", "v3", "v4", "v5"], "zs_id": ["A", "A", "B", "B", "C"], "edge_id": [0, 3, 2, np.nan, 1], "edge_offset_m": [0.0, 500.0, 1000.0, np.nan, 500.0],
                  "attachment_status": ["rattache", "rattache", "rattache", "non_rattachable", "rattache"]}).to_csv(p / "networks" / "village_attachment.csv", index=False)
    pd.DataFrame({"village_id": ["v1", "v2", "v3", "v4", "v5"], "population": [600.0, 200.0, 500.0, 500.0, 100.0]}).to_csv(p / "population" / "population_villages.csv", index=False)
    pd.DataFrame({"zs_id": ["A", "B", "C"], "zs_name": ["Zone A", "Zone B", "Zone C"], "province_name": ["Ituri"] * 3, "population": [1000.0, 1000.0, 100.0]}).to_csv(p / "population" / "population_zones.csv", index=False)
    lignes = [("ref.csv", "A", "A", "B", "B", 100.0, "observee"), ("ref.csv", "B", "B", "A", "A", 60.0, "observee"), ("ref.csv", "A", "A", "C", "C", np.nan, "non_publie"),
              ("ref.csv", "A", "A", "Kinshasa", None, 40.0, "observee"), ("autre.csv", "A", "A", "B", "B", 5000.0, "observee")]
    pd.DataFrame(lignes, columns=["source_file", "origin_label", "origin_zs_id", "destination_label", "destination_zs_id", "flow", "value_nature"]).to_csv(p / "mobility" / "observed_flows.csv", index=False)
    (p / "mobility" / "observed_flows_report.json").write_text(json.dumps({"reference": {"file": "ref.csv", "period_label": "essai"}, "provider": "Flowminder", "redaction_threshold": 15,
                                                                           "orientation": {"status": "declaree"}}), encoding="utf-8")
    return build_settings({}, racine)


def test_execution_sur_un_mini_projet(tmp_path):
    settings = _projet(tmp_path)
    rapport = F.run(settings, {"flow_assignment": {"processes": 1, "min_edges_for_median": 1}})
    v = rapport["volumes"]
    # zone A : 600 + 200 sur 1 000 habitants rattachés (80 %) ; zone B : 500 sur 1 000 (50 %) ; 160 publiés entre A et B
    assert v["published"] == 160.0 and v["routed"] == pytest.approx(160 * 0.8 * 0.5) and v["not_routed_no_anchor"] == pytest.approx(160 * 0.6) and v["not_routed_disconnected"] == 0
    assert v["outside_perimeter"] == 40.0 and v["outside_perimeter_pairs"] == 1 and v["zones_with_published_flows"] == 2
    with np.load(settings.processed / "networks" / "edge_flows.npz") as z:
        flow, flow_km, flow_zone, impute, temps = z["flow"], z["flow_km"], z["flow_zone"], z["time_imputed"], z["routing_time_min"]
    # v1 (nœud 0, 60 % de A) et v2 (bout de l'embranchement, 20 % de A) vont vers v3 (nœud 3, 50 % de B)
    assert flow.tolist() == pytest.approx([160 * 0.6 * 0.5, 160 * 0.8 * 0.5, 160 * 0.8 * 0.5, 160 * 0.2 * 0.5])
    assert flow_km.tolist() == pytest.approx([48.0, 64.0, 64.0, 8.0])
    assert flow_zone[:3].tolist() == pytest.approx(flow[:3].tolist()) and np.isnan(flow_zone[3])     # tout le flux vient des zones A et B ; l'embranchement est hors de toute aire
    assert impute.tolist() == [False, False, True, False] and temps[2] == pytest.approx(2.0)          # 1 000 m à la vitesse médiane (500 m/min)
    assert rapport["travel_time"]["edges_imputed"] == 1 and rapport["edges"]["with_flow"] == 4
    assert rapport["edges"]["mean_trip_km"] == pytest.approx((48 + 64 + 64 + 8) / 64, abs=0.05)
    zones = pd.read_csv(settings.processed / "mobility" / "flow_assignment_by_zone.csv").set_index("zs_id")
    assert zones.loc["A", "published_out"] == 100 and zones.loc["A", "published_in"] == 60 and zones.loc["A", "routed_out"] == pytest.approx(40.0)
    assert zones.loc["A", "population_share_attached"] == 0.8 and zones.loc["B", "population_share_not_attachable"] == 0.5
    assert not zones.loc["C", "has_published_flows"] and np.isnan(zones.loc["C", "routed_share"])
    assert zones.loc["A", "transit_share"] == 0 and zones.loc["A", "flow_max"] == pytest.approx(64.0)
    aires = pd.read_csv(settings.processed / "mobility" / "flow_assignment_by_area.csv").set_index("as_id")
    assert aires.loc["a1", "edges"] == 2 and aires.loc["a1", "flow_km"] == pytest.approx(112.0) and aires.loc["c1", "edges"] == 0
    assert not (settings.processed / "mobility" / "flow_assignment_work").exists()
    paires = pd.read_csv(settings.processed / "mobility" / "flow_assignment_by_pair.csv")
    assert len(paires) == 1 and paires.loc[0, ["zs_id_a", "zs_id_b", "flow_a_to_b", "flow_b_to_a", "connected_share", "routed_a_to_b", "routed_b_to_a"]].tolist() == ["A", "B", 100.0, 60.0, 0.4, 40.0, 24.0]
    # v1 (60 % de A) parcourt 3 km, v2 (20 % de A) 2,5 km, vers v3 : distance moyenne (0,3 × 3 + 0,1 × 2,5) / 0,4
    assert paires.loc[0, "mean_km"] == pytest.approx((0.3 * 3 + 0.1 * 2.5) / 0.4, abs=0.05) and paires.loc[0, "mean_travel_minutes"] == pytest.approx((0.3 * 6 + 0.1 * 5) / 0.4, abs=0.05)
    with np.load(settings.processed / "mobility" / "pair_flows.npz") as z:
        assert z["zone_ids"].tolist() == ["A", "B", "C"] and z["flow_ij"].tolist() == [100.0] and z["flow_ji"].tolist() == [60.0]
        part = np.zeros(4)
        np.maximum.at(part, z["chain_edge_edge"], np.bincount(z["chain"], weights=z["share"], minlength=len(z["chain_km"]))[z["chain_edge_chain"]])
        assert part.tolist() == pytest.approx([0.3, 0.4, 0.4, 0.1])                    # part du flux A-B sur chaque tronçon ; × 160 = flux total du tronçon
    assert rapport["pairs"]["pairs"] == 1 and rapport["pairs"]["with_route"] == 1


def test_entrees_absentes_ou_sans_reference(tmp_path):
    settings = _projet(tmp_path)
    (settings.processed / "mobility" / "observed_flows_report.json").write_text(json.dumps({"reference": {"file": None}}), encoding="utf-8")
    with pytest.raises(F.AssignmentError, match="référence"):
        F.run(settings, {})
    (settings.processed / "networks" / "edge_weights.npz").unlink()
    with pytest.raises(F.AssignmentError, match="edge_weights"):
        F.run(settings, {})


def _chaine_complete(racine):
    """Deux zones de part et d'autre d'une route : Z1 (villages V1 sur la route, V2 sur un embranchement) et Z2 (V3 sur la route, V4 trop loin)."""
    voies = {"R1": [(0.001, 0.005), (0.010, 0.005)], "R2": [(0.010, 0.005), (0.020, 0.005), (0.028, 0.005)], "R3": [(0.010, 0.005), (0.010, 0.015)]}
    _gpkg(racine / "data/raw/geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg/roads.gpkg", "roads", ["id", "highway", "adm1_name"],
          [((f"way/{i}", "track", "Ituri"), _ligne(v)) for i, v in enumerate(voies.values(), 1)])
    _gpkg(racine / "data/processed/geographic/villages.gpkg", "villages", ["village_id", "village_name", "as_id", "as_name", "zs_id", "zs_name", "province_name", "settlement_type"], [
        (("V1", "Sur la route", "A1", "Aire 1", "Z1", "Bunia", "Ituri", "village"), _point(0.004, 0.0051)), (("V2", "Embranchement", "A1", "Aire 1", "Z1", "Bunia", "Ituri", "village"), _point(0.0101, 0.012)),
        (("V3", "En face", "A2", "Aire 2", "Z2", "Rwampara", "Ituri", "village"), _point(0.025, 0.0049)), (("V4", "Trop loin", "A2", "Aire 2", "Z2", "Rwampara", "Ituri", "village"), _point(0.5, 0.5))])
    _gpkg(racine / "data/processed/geographic/health_areas.gpkg", "health_areas", ["as_id", "as_name", "zs_id", "zs_name", "province_name"], [
        (("A1", "Aire 1", "Z1", "Bunia", "Ituri"), _multi(_polygone([(0.0, 0.0), (0.015, 0.0), (0.015, 0.03), (0.0, 0.03), (0.0, 0.0)]))),
        (("A2", "Aire 2", "Z2", "Rwampara", "Ituri"), _multi(_polygone([(0.015, 0.0), (0.03, 0.0), (0.03, 0.03), (0.015, 0.03), (0.015, 0.0)])))])
    p = racine / "data/processed"
    (p / "population").mkdir(parents=True)
    (p / "mobility").mkdir(parents=True)
    pd.DataFrame({"village_id": ["V1", "V2", "V3", "V4"], "population": [100.0, 50.0, 30.0, 20.0]}).to_csv(p / "population/population_villages.csv", index=False)
    (p / "population/population_zones.csv").write_text("zs_id,zs_name,province_name,population,area_km2,density_per_km2,n_areas\nZ1,Bunia,Ituri,150,5,30,1\nZ2,Rwampara,Ituri,50,5,10,1\n", encoding="utf-8")
    lignes = [("ref.csv", "Bunia", "Z1", "Rwampara", "Z2", 100.0, "observee"), ("ref.csv", "Rwampara", "Z2", "Bunia", "Z1", 50.0, "observee")]
    pd.DataFrame(lignes, columns=["source_file", "origin_label", "origin_zs_id", "destination_label", "destination_zs_id", "flow", "value_nature"]).to_csv(p / "mobility/observed_flows.csv", index=False)
    (p / "mobility/observed_flows_report.json").write_text(json.dumps({"generated_at": "2026-12-17T08:00:00+02:00", "reference": {"file": "ref.csv", "period_label": "essai"}, "provider": "Flowminder",
                                                                      "measure": "changements de zone de résidence", "redaction_threshold": 15, "orientation": {"status": "declaree"}, "files": {}}), encoding="utf-8")
    _tiff(racine / "data/friction_essai.tif", _grille(), 0.0, 0.03, 0.0003)
    settings = build_settings({}, racine)
    registre = build_registry({"provinces": [{"name": "Ituri", "active": True}]})
    reseau = {"road_network": {"source": "geographic/hotosm/roads/hotosm_cod_roads_osm_gpkg/roads.gpkg", "layer": "roads", "province_column": "adm1_name", "class_column": "highway",
                               "excluded_classes": [], "sample_spacing_m": 50, "candidate_snap_distances_m": [1000]},
              "edge_weights": {"friction_raster": "friction_essai.tif", "friction_unit": "minutes_par_metre", "sample_spacing_m": 30, "barrier_threshold_min_per_m": 100, "area_tolerance_deg": 0.0001}}
    R.run(settings, registre, reseau, {"village_network_matching": {"max_snap_distance_m": {"value": 5000}}})
    W.run(settings, reseau)
    return settings, registre


def test_du_reseau_aux_cartes_le_flux_suit_toute_la_chaine(tmp_path):
    settings, registre = _chaine_complete(tmp_path)
    rapport = F.run(settings, {"flow_assignment": {"processes": 1, "min_edges_for_median": 1}})
    v = rapport["volumes"]
    assert v["published"] == 150 and v["routed"] == pytest.approx(90.0) and v["not_routed_no_anchor"] == pytest.approx(60.0)      # V4 (40 % de Z2) n'est pas rattachable
    assert rapport["travel_time"]["edges_imputed"] == 1                                                                            # R2 sort du raster : vitesse médiane pour chercher les chemins
    with np.load(tmp_path / "data/processed/networks/edge_flows.npz") as z:
        assert z["flow"].tolist() == pytest.approx([60.0, 90.0, 30.0]) and z["time_imputed"].tolist() == [False, True, False]
    with np.load(tmp_path / "data/processed/networks/edge_weights.npz") as z:
        assert np.isnan(z["travel_time_min"][1])                                                                                   # le temps imputé ne remplace pas le temps manquant
    index = N.write_maps(tmp_path, {"Ituri"}, step_m=60, overview_min_flow=50, overview_step_m=400)
    assert sorted(index) == ["Z1", "Z2"]
    lire = lambda nom, debut: json.loads((tmp_path / "app/data/reseau" / nom).read_text(encoding="utf-8").split(debut, 1)[1].rstrip().rstrip(";"))
    z1, z2 = lire("Z1.js", "] = "), lire("Z2.js", "] = ")
    assert z1["flux"] is True and [e[6:8] for e in z1["e"]] == [[600, 600], [300, 300]] and [e[6:8] for e in z2["e"]] == [[900, 900]]    # dixièmes ; tout le flux part d'une des deux zones ou y arrive
    km_flux, flux_km, flux_km_zone, flux_max = z1["aires"][0][3]
    assert km_flux == pytest.approx(2.11, abs=0.02) and flux_max == 60.0 and flux_km == pytest.approx(flux_km_zone) and 55 < flux_km < 75
    ensemble = N.overview_info(tmp_path)
    assert ensemble["edges"] == 2 and ensemble["min_flow"] == 50 and ensemble["all_edges"] == 3                                    # l'embranchement (30) est sous le seuil d'affichage de la carte d'ensemble
    x = lire("flux.js", "window.EMIP_FLUX = ")
    assert [e[2] for e in x["e"]] == [300, 600, 900] and x["provinces"] == ["Ituri"] and len(x["e"][0]) == 8 and x["seuil"] == 50  # tous les tronçons empruntés, du moins chargé au plus chargé ; tracé réduit à ses extrémités
    # itinéraires de la paire Z1-Z2 : trois arêtes de routage, chacune sur un tronçon ; parts 0,4 (V1-V3 sur R1), 0,6 (R2) et 0,2 (V2-V3 sur R3)
    assert x["cd"] == [0, 1, 2, 3] and sorted(x["ce"]) == [0, 1, 2] and sorted(x["ck"]) == pytest.approx([668, 774, 1670], abs=3)      # V1-carrefour, carrefour-V2, carrefour-V3, en mètres
    od = N.pairs_info(tmp_path)
    assert od == {"Z1": {"file": "Z1.js", "partners": 1}, "Z2": {"file": "Z2.js", "partners": 1}}
    lire_od = lambda nom: json.loads((tmp_path / "app/data/od" / nom).read_text(encoding="utf-8").split("] = ", 1)[1].rstrip().rstrip(";"))
    (b1,), (b2,) = lire_od("Z1.js")["p"], lire_od("Z2.js")["p"]
    assert b1[:4] == ["Z2", 100, 50, 0.6] and b2[:4] == ["Z1", 50, 100, 0.6] and b1[4:] == b2[4:]                                # mêmes itinéraires vus des deux zones, flux inversés
    chemin = b1[6]
    aretes, parts = np.cumsum(chemin[0::2]).tolist(), chemin[1::2]
    assert aretes == [0, 1, 2] and sorted(parts) == [2000, 4000, 6000]
    par_troncon = {x["ce"][x["cd"][a]]: part for a, part in zip(aretes, parts)}                                                  # position du tronçon dans la carte d'ensemble -> part
    assert [par_troncon[k] for k in range(3)] == [2000, 4000, 6000]                                                             # même ordre que les flux 30, 60, 90
    assert b1[5] == pytest.approx((0.4 * x["ck"][aretes[parts.index(4000)]] + 0.2 * x["ck"][aretes[parts.index(2000)]] + 0.6 * x["ck"][aretes[parts.index(6000)]]) / 0.6 / 1000, abs=0.06)   # kilomètres moyens des couples reliés
    d = E.build(settings, registre)
    f = d["network"]["flows"]
    assert f["volumes"]["routed"] == pytest.approx(90.0) and f["overview"]["file"] == "flux.js" and len(f["zones"]) == 2
    assert f["od"] == od and f["pairs"]["pairs"] == 1 and f["pairs"]["with_route"] == 1
    # temps et distance moyens des trajets portés : une seule paire, donc les mêmes valeurs pour l'ensemble, la province et chacune des deux zones
    trajets = f["trips"]
    assert trajets["all"] == [round(b1[4], 1), round(b1[5], 1), 90.0] and trajets["provinces"] == {"Ituri": trajets["all"]} and trajets["zones"] == {"Z1": trajets["all"], "Z2": trajets["all"]}
    ligne = {l[0]: l for l in f["zones"]}["Z2"]
    assert ligne[1] is True and ligne[2] == 50 and ligne[3] == 100 and ligne[4] == 0.6 and ligne[5] == 0.4 and ligne[9] == 0.6 and ligne[14] == 90
    etat = {m[1]: m[2] for m in d["modules"]}
    assert etat["Affectation des flux observés au réseau (flux par tronçon)"].startswith("Fait : 60,0 % du volume publié")
    if shutil.which("node") is None:
        return
    racine = Path(__file__).resolve().parents[1]
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    assert b["defauts"] == []
    page = b["cartes"]["Z1"]["page"]
    assert "Flux de mobilité" in page and "Flux maximal sur un tronçon" in page and "n'est pas encore calculé" not in page and 'aria-pressed="true">Flux de mobilité' in page
    assert [t[6] for t in b["cartes"]["Z1"]["troncons"]] == [60, 30] and b["cartes"]["Z1"]["aires"][0]["fluxMax"] == 60
    assert b["flux"]["selection"]["departs"] == 150 and b["flux"]["selection"]["part"] == pytest.approx(60.0) and b["flux"]["selection"]["max"] == 90 and b["flux"]["selection"]["transit"] == 0
    assert [t[1] for t in b["flux"]["troncons"]] == [30, 60, 90]                    # l'export relit le seuil d'affichage du projet (15) : les trois tronçons sont sur la carte d'ensemble
    assert "carte-flux" in b["textes"]["reseau"] and "Flux par zone de santé" in b["textes"]["reseau"] and "Flux par province" in b["textes"]["reseau"]
    # les cinq tableaux sont en bas de l'onglet, repliés : cinq boutons et aucun tableau tant qu'on ne clique pas ; un clic ouvre le tableau, un second le referme
    titres = ["Flux par zone de santé", "Flux par province", "Réseau et villages par province", "Villages par zone de santé", "Longueur par classe de voie"]
    r = b["replis"]
    assert [x[2] for x in r["ferme"]["boutons"]] == titres and not any(x[1] for x in r["ferme"]["boutons"]) and r["ferme"]["tableaux"] == 0 and r["ferme"]["apres"] is True
    assert [x[0] for x in r["un"]["boutons"] if x[1]] == ["zones"] and r["un"]["tableaux"] == 1 and all(x[1] for x in r["tous"]["boutons"]) and r["tous"]["tableaux"] == 5
    assert [x[0] for x in r["province"]["boutons"]] == ["flux_zones", "provinces", "zones", "classes"] and r["province"]["tableaux"] == 4      # « Flux par province » n'a de sens que pour l'ensemble
    assert r["ferme"]["textes"] == 0 and r["tous"]["textes"] == 0                                                                 # plus de paragraphe explicatif dans l'onglet
    for retire in ("Villages plus éloignés du réseau", "Graphe des provinces suivies", "Graphe routier construit", "changements de zone de résidence", "Cette carte d'ensemble",
                   "Flux publiés, départs", "Part du transit", "Flux × kilomètres"):                                             # la ligne de six chiffres sous la carte des flux est retirée aussi
        assert retire not in b["textes"]["reseau"], retire
    assert b["ligne"]["lignes"] == 1                                                                                              # une seule ligne d'indicateurs dans l'onglet, pour l'ensemble
    # deux vues de carte seulement : les boutons « Villages non rattachables » et « Longueur du réseau » sont retirés ; une ancienne valeur d'état retombe sur la vue par défaut
    assert b["vues"] == {"defaut": ["flux*", "vitesse"], "vitesse": ["flux", "vitesse*"], "ancienne": ["flux*", "vitesse"]}
    assert 'data-valeur="eloignes"' not in b["textes"]["reseau"] and 'data-valeur="longueur"' not in b["textes"]["reseau"]
    assert b["flux"]["n"] == 3 and b["flux"]["ensemble"] == 3 and "Départ et arrivée" in b["textes"]["reseau"]
    # départ et arrivée : le flux de la paire sur chaque tronçon est sa part multipliée par le flux publié, dans le sens choisi
    o = b["od"]["Z1"]
    assert o["partenaires"][0][:4] == ["Z2", 100, 50, 0.6]
    assert o["paire"]["flux"] == pytest.approx([30, 60, 90]) and o["toutes"]["flux"] == pytest.approx([30, 60, 90]) and o["paire"]["max"] == pytest.approx(90)
    assert o["depart"]["flux"] == pytest.approx([20, 40, 60]) and o["arrivee"]["flux"] == pytest.approx([10, 20, 30])
    assert o["paire"]["km"] == pytest.approx(sum(x["ck"]) / 1000) and o["paire"]["troncons"] == 3
    assert o["paire"]["fluxKm"] == pytest.approx(v["routed"] * b1[5], rel=0.02)                                                    # flux × km de la paire = flux porté × distance moyenne
    for texte in ("carte-od", "Routes empruntées — départ : Bunia, arrivée : Rwampara", "Tronçons les plus chargés de la sélection", "Trajet par type de voie", "Part du flux de la paire (%)"):
        assert texte in o["page"], texte
    assert '<p class="vm-kpi-d"' not in o["page"] and '<p class="vm-note"' not in o["page"] and "chaque couple" not in o["page"]          # textes explicatifs retirés ; la légende de la carte reste
    assert "Chaque classe vaut trois fois la précédente".lower() in o["page"].lower() and o["page"].count("<table") == 1 and o["pageToutes"].count("<table") == 2
    # une seule ligne de quatre indicateurs en tête de l'onglet ; les anciennes cartes (nœuds, composantes, flux de la paire) n'y sont plus
    noms_cartes = ["Temps de trajet moyen", "Distance moyenne", "Villages situés sur le réseau", "Longueur du réseau"]
    assert [c[0] for c in o["ligne"]] == noms_cartes and [c[0] for c in b["ligne"]["ensemble"]] == noms_cartes and b["ligne"]["cartes"] == 4
    assert o["page"].count('class="vm-kpis"') == 1 and "Flux du départ vers l'arrivée" not in o["page"] and '<div class="vm-kpi-l">Nœuds</div>' not in o["page"] and "composantes connexes" not in o["page"]
    minutes, km = b1[4], b1[5]
    attendu = (f"{minutes:.0f} min" if minutes < 90 else f"{minutes / 60:.1f} h".replace(".", ",")), (f"{km:.1f}" if km < 20 else f"{km:.0f}").replace(".", ",") + " km"
    assert (o["ligne"][0][1], o["ligne"][1][1]) == attendu and o["ligne"][0][2] == "entre Bunia et Rwampara, par la route la plus rapide"
    assert (o["ligneToutes"][0][1], o["ligneSens"][0][1]) == (attendu[0], attendu[0]) and o["ligneToutes"][0][2].startswith("entre Bunia et ses 1 zones d'arrivée")
    # hors « Départ et arrivée », temps et distance sont ceux de l'entité des filtres ; villages et longueur aussi
    e, pr, zo = b["ligne"]["ensemble"], b["ligne"]["province"], b["ligne"]["zone"]
    assert (e[0][1], e[1][1]) == attendu and e[0][2].startswith("tous les flux portés sur le réseau") and (pr[0][1], zo[0][1]) == (attendu[0], attendu[0]) and zo[0][2].startswith("échanges de ")
    assert e[2][2].startswith("1 provinces") and pr[2][2].startswith("province : Ituri") and zo[2][2].startswith("zone de santé de ") and e[3][1].endswith(" km") and zo[3][1].endswith(" km")
    assert "Zones d'arrivée" in o["pageToutes"] and "Routes empruntées — départ : Bunia, arrivée : toutes les zones" in o["pageToutes"]
    # choix par province puis par zone, pour le départ et pour l'arrivée ; les trois sens du flux restent proposés
    q = b["odChoix"]
    for cas in ("sans", "provinceDepart", "provinceArrivee", "depart", "departEtProvince", "paire", "arrivee", "filtreZone", "filtreZonePuisProvince"):
        assert [x[:2] for x in q[cas]["listes"]] == [["odPA", "Province de départ"], ["odA", "Zone de départ"], ["odPB", "Province d'arrivée"], ["odB", "Zone d'arrivée"]], cas
        assert [x.rstrip("*") for x in q[cas]["sens"]] == ["deux", "depart", "arrivee"], cas
    # aucun choix : la carte de toutes les zones avec tous les flux ; toutes les provinces et toutes les zones sont proposées des deux côtés
    assert q["sans"]["ensemble"] and not q["sans"]["routes"] and q["sans"]["titre"] == "Départ et arrivée — toutes les zones de santé, tous les flux" and q["sans"]["sens"][0] == "deux*"
    assert [x[2:4] for x in q["sans"]["listes"]] == [[2, "Toutes les provinces"], [3, "Toutes les zones (2)"], [2, "Toutes les provinces"], [3, "Toutes les zones (2)"]]
    # une province choisie, sans zone : les flux de toutes ses zones (le flux « de partout »), et non plus la carte d'ensemble ; le tableau liste les paires de zones
    pd_, pa = q["provinceDepart"], q["provinceArrivee"]
    assert pd_["routes"] and not pd_["ensemble"] and pd_["titre"] == "Routes empruntées — départ : zones de la province Ituri, arrivée : toutes les zones" and pd_["listes"][0][3] == "Ituri"
    assert pa["routes"] and pa["titre"] == "Routes empruntées — départ : toutes les zones, arrivée : zones de la province Ituri" and pa["listes"][2][3] == "Ituri"
    assert pd_["tableau"] == "Flux publiés entre zones de départ et zones d'arrivée" and pd_["lignes"] == 2 and pd_["entetes"][:6] == ["Zone de départ", "Province", "Zone d'arrivée", "Province", "Flux départ → arrivée", "Flux arrivée → départ"]
    assert pd_["premiere"][:6] in (["Bunia", "Ituri", "Rwampara", "Ituri", "100", "50"], ["Rwampara", "Ituri", "Bunia", "Ituri", "50", "100"])
    assert q["filtreZonePuisProvince"]["routes"] and q["filtreZonePuisProvince"]["titre"] == pd_["titre"]       # une province de départ choisie dans la carte prend le pas sur la zone du filtre du haut
    assert q["provinceFiltre"]["titre"] == pd_["titre"] and q["provinces"]["titre"] == "Routes empruntées — départ : zones de la province Ituri, arrivée : zones de la province Ituri"
    assert q["provinceVersZone"]["titre"] == "Routes empruntées — départ : zones de la province Ituri, arrivée : Bunia" and q["provinceVersZone"]["tableau"] == "Zones de départ" and q["provinceVersZone"]["lignes"] == 1
    assert q["ligneProvinces"][0][2].startswith("entre zones de départ et zones d'arrivée (2 paires)") and q["ligneProvinces"][0][1] == attendu[0]
    # totaux par sens : chaque flux publié compte une fois, même quand les deux zones d'une paire sont des deux côtés du choix (Bunia → Rwampara 100, Rwampara → Bunia 50)
    g = b["odProvince"]
    assert g["province"] == "Ituri" and g["zones"] == 2 and g["lecture"] == {"tout": False, "inverse": False, "lues": 2, "autres": 2}
    assert g["lectureInverse"]["inverse"] is True and g["lectureTout"]["tout"] is True                # toutes les zones au départ : on lit les zones d'arrivée ; aucun choix : la carte d'ensemble suffit
    for cas in ("versTout", "depuisTout", "interne"):
        assert (g[cas]["deux"], g[cas]["depart"], g[cas]["arrivee"]) == (150, 150, 150), cas
    assert sorted(g["paires"]) == [["Z1", "Z2", 100, 50, 150], ["Z2", "Z1", 50, 100, 0]]             # la paire est lue depuis chacune de ses deux zones : ses deux sens réunis ne pèsent qu'une fois
    assert g["versTout"]["calcul"]["flux"] == pytest.approx([30, 60, 90]) and g["interne"]["calcul"]["flux"] == pytest.approx([30, 60, 90]) and g["versTout"]["lignes"] == 2
    # sans calcul des distances (python -m src.network.zone_distances), le bouton « Distance » n'est pas proposé et un état « distance » retombe sur les flux
    assert b["distance"] is None and q["sans"]["affichage"] == [] and q["distance"]["depart"]["routes"] and q["distance"]["depart"]["titre"] == q["depart"]["titre"]
    # zone de départ choisie (dans la carte, ou par le filtre du haut) : routes vers toutes ses zones d'arrivée ; la zone de départ n'est pas proposée à l'arrivée
    for cas in ("depart", "filtreZone", "departEtProvince"):
        assert q[cas]["routes"] and not q[cas]["ensemble"] and q[cas]["listes"][0][3] == "Ituri" and q[cas]["listes"][1][3] == "Bunia" and q[cas]["tableau"] == "Zones d'arrivée", cas
    assert q["depart"]["titre"] == "Routes empruntées — départ : Bunia, arrivée : toutes les zones" and q["depart"]["listes"][3][2:] == [2, "Toutes les zones (1)", ["Flux publié avec Bunia"]]
    assert q["departEtProvince"]["titre"] == "Routes empruntées — départ : Bunia, arrivée : zones de la province Ituri"
    assert q["paire"]["titre"] == "Routes empruntées — départ : Bunia, arrivée : Rwampara" and q["paire"]["listes"][3][3] == "Rwampara — 100 vers elle, 50 depuis elle" and q["paire"]["sens"][2] == "arrivee*" and q["paire"]["tableau"] is None
    # zone d'arrivée seule : ses itinéraires sont lus, les rôles sont inversés (« départ → arrivée » est alors le flux qui arrive chez elle)
    assert q["arrivee"]["routes"] and q["arrivee"]["titre"] == "Routes empruntées — départ : toutes les zones, arrivée : Bunia" and q["arrivee"]["tableau"] == "Zones de départ"
    assert q["arrivee"]["listes"][3][3] == "Bunia" and q["arrivee"]["listes"][1][2:] == [2, "Toutes les zones (1)", ["Flux publié avec Bunia"]] and q["ligneArrivee"][0][2].startswith("entre Bunia et ses 1 zones de départ")
    assert o["inverseDepart"]["flux"] == pytest.approx([10, 20, 30]) and o["inverseArrivee"]["flux"] == pytest.approx([20, 40, 60]) and o["inverseDeux"]["flux"] == pytest.approx([30, 60, 90])
    assert q["sansFichier"] is None and q["sansPaire"] is None                                       # projet d'essai : les deux zones ont un flux publié entre elles


def test_temps_et_distance_moyens_par_entite():
    """Moyennes pondérées par le flux porté, vérifiées à la main : une paire sans route ou hors des provinces suivies n'entre dans aucune moyenne."""
    from src.monitoring.dashboard_export import trips_summary
    colonnes = ["zs_id_a", "province_a", "zs_id_b", "province_b", "routed_a_to_b", "routed_b_to_a", "mean_travel_minutes", "mean_km"]
    paires = pd.DataFrame([("Z1", "Ituri", "Z2", "Ituri", 60.0, 30.0, 30.0, 10.0),              # flux porté 90
                           ("Z1", "Ituri", "Z3", "Nord-Kivu", 10.0, 0.0, 300.0, 200.0),         # flux porté 10
                           ("Z2", "Ituri", "Z3", "Nord-Kivu", 0.0, 0.0, None, None),            # aucune route reliée
                           ("Z2", "Ituri", "Z4", "Nord-Kivu", 5.0, None, None, None),           # temps manquant : écartée, pas comptée à zéro
                           ("Z3", "Nord-Kivu", "K1", "Kinshasa", 50.0, 50.0, 600.0, 900.0)],    # zone hors des provinces suivies
                          columns=colonnes)
    r = trips_summary(paires, ["Ituri", "Nord-Kivu", "Tshopo"])
    assert r["all"] == [57.0, 29.0, 100.0]                                                      # (90 × 30 + 10 × 300) / 100 minutes ; (90 × 10 + 10 × 200) / 100 km
    assert r["zones"] == {"Z1": [57.0, 29.0, 100.0], "Z2": [30.0, 10.0, 90.0], "Z3": [300.0, 200.0, 10.0]}      # Z4 et K1 n'ont aucun trajet retenu
    assert r["provinces"] == {"Ituri": [57.0, 29.0, 100.0], "Nord-Kivu": [300.0, 200.0, 10.0]}                  # la paire Z1-Z3 compte pour ses deux provinces ; Tshopo sans trajet : absente
    assert trips_summary(None, ["Ituri"]) is None and trips_summary(paires.drop(columns="mean_km"), ["Ituri"]) is None
    assert trips_summary(paires.iloc[[2]], ["Ituri", "Nord-Kivu"]) == {"all": None, "provinces": {}, "zones": {}}
