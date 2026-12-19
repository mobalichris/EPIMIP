"""Distance et temps par la route entre toutes les zones : poids entiers exacts, chemin le plus rapide, moyennes pondérées, zones non reliées."""
import json

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")
nx = pytest.importorskip("networkx")

from src.mobility import flow_assignment as F
from src.network import zone_distances as Z
from tests.test_flow_assignment import _projet, _reseau_aleatoire


def test_poids_entier_le_temps_et_la_longueur_se_relisent_sans_erreur():
    cout, longueur = np.array([2.0, 0.0004, 7.25]), np.array([1000.0, 3.0, 412.0])
    code = Z.coded_weights(cout, longueur, longest_minutes=500.0, n_nodes=10)
    assert code["minutes_per_unit"] == 0.001 and code["metres_per_unit"] == 1.0
    assert (code["weight"] == np.floor(code["weight"])).all() and (code["weight"] > 0).all()
    minutes, metres = Z.decode(np.array([code["weight"].sum(), code["weight"][0], np.inf]), code)
    assert minutes[0] == pytest.approx(2.0 + 0.001 + 7.25) and metres[0] == 1415.0      # 0,0004 min : une unité, aucune arête ne pèse zéro
    assert minutes[1] == pytest.approx(2.0) and metres[1] == 1000.0
    assert np.isnan(minutes[2]) and np.isnan(metres[2])                                 # aucun chemin : manquant, jamais zéro


def test_unites_plus_grossieres_quand_le_reseau_est_tres_etendu_puis_refus():
    cout, longueur = np.array([10.0, 20.0]), np.array([5000.0, 9000.0])
    fin = Z.coded_weights(cout, longueur, longest_minutes=1e3, n_nodes=10)
    large = Z.coded_weights(cout, longueur, longest_minutes=1e6, n_nodes=10)
    assert fin["minutes_per_unit"] == 0.001 and large["minutes_per_unit"] > fin["minutes_per_unit"] and large["metres_per_unit"] > fin["metres_per_unit"]
    assert (1e6 / large["minutes_per_unit"] + 10 + large["weight"].max() / 2.0 ** large["bits"]) * 2.0 ** large["bits"] < Z.EXACT      # la plus grande somme possible reste un entier exact
    with pytest.raises(Z.DistanceError):
        Z.coded_weights(cout, longueur, longest_minutes=1e15, n_nodes=10)


def _reference(r):
    """Calcul direct, couple de villages par couple de villages : chemin le plus rapide sur les morceaux, longueur de ce chemin."""
    utile = r["part"] > 0
    s = F.split_edges(r["u"], r["v"], r["cout"], r["longueur"], r["n"], r["troncon"][utile], r["decalage"][utile])
    G = nx.Graph()
    G.add_nodes_from(range(s["n_nodes"]))
    for a, b, c, l in zip(s["a"].tolist(), s["b"].tolist(), s["cost"].tolist(), s["length_m"].tolist()):
        if a != b and (not G.has_edge(a, b) or c < G[a][b]["c"]):
            G.add_edge(a, b, c=c, l=l)
    zone, part, noeud = r["zone"][utile], r["part"][utile], s["village_node"]
    k = int(zone.max()) + 1
    masse, minutes, metres = np.zeros((k, k)), np.zeros((k, k)), np.zeros((k, k))
    for x in range(len(noeud)):
        temps, chemins = nx.single_source_dijkstra(G, int(noeud[x]), weight="c")
        for y in range(len(noeud)):
            if int(noeud[y]) not in temps:
                continue
            chemin = chemins[int(noeud[y])]
            poids = part[x] * part[y]
            masse[zone[x], zone[y]] += poids
            minutes[zone[x], zone[y]] += poids * temps[int(noeud[y])]
            metres[zone[x], zone[y]] += poids * sum(G[p][q]["l"] for p, q in zip(chemin[:-1], chemin[1:]))
    return masse, minutes, metres


@pytest.mark.parametrize("processus", [1, 2])
def test_distances_identiques_au_calcul_couple_par_couple(tmp_path, processus):
    r = _reseau_aleatoire()
    d = Z.zone_distances(r["u"], r["v"], r["cout"], r["longueur"], r["n"], r["troncon"], r["decalage"], r["zone"], r["part"], 5, tmp_path / "travail",
                         processes=processus, batch=4, chunk=7)
    masse, minutes, metres = _reference(r)
    assert d["connected_share"] == pytest.approx(masse, abs=1e-12)
    assert (masse > 0).all()                                                             # toutes les paires ont au moins un couple relié dans ce réseau
    assert d["mean_minutes"] == pytest.approx(minutes / masse, abs=0.02)                 # arrondi : un millième de minute par arête
    assert d["mean_km"] == pytest.approx(metres / masse / 1000.0, abs=0.02)              # arrondi : un mètre par arête
    assert d["graph"]["asymmetry_before_averaging"] < 1e-12
    assert d["connected_share"][0, 1] < d["share_by_zone"][0] * d["share_by_zone"][1]    # deux villages sont sur un morceau de réseau séparé : couples non reliés, non comptés


def test_la_distance_est_celle_du_chemin_le_plus_rapide_pas_du_plus_court(tmp_path):
    # deux routes entre les nœuds 0 et 1 passant par 2 ou 3 : la courte est lente (1 km, 30 min), la longue est rapide (3 km, 5 min)
    u, v = np.array([0, 2, 0, 3]), np.array([2, 1, 3, 1])
    longueur, cout = np.array([500.0, 500.0, 1500.0, 1500.0]), np.array([15.0, 15.0, 2.5, 2.5])
    d = Z.zone_distances(u, v, cout, longueur, 4, np.array([0, 1]), np.array([0.0, 500.0]), np.array([0, 1]), np.array([1.0, 1.0]), 2, tmp_path / "travail")
    assert d["mean_minutes"][0, 1] == pytest.approx(5.0) and d["mean_km"][0, 1] == pytest.approx(3.0)
    assert d["connected_share"][0, 1] == pytest.approx(1.0)


def test_zones_sur_des_morceaux_non_relies_distance_manquante(tmp_path):
    u, v = np.array([0, 2]), np.array([1, 3])                                            # deux tronçons sans lien entre eux
    d = Z.zone_distances(u, v, np.array([4.0, 6.0]), np.array([800.0, 1200.0]), 4, np.array([0, 0, 1]), np.array([0.0, 800.0, 600.0]), np.array([0, 1, 2]),
                         np.array([1.0, 0.5, 1.0]), 3, tmp_path / "travail")
    assert d["connected_share"][0, 1] == pytest.approx(0.5) and d["mean_km"][0, 1] == pytest.approx(0.8) and d["mean_minutes"][0, 1] == pytest.approx(4.0)
    assert d["connected_share"][0, 2] == 0 and np.isnan(d["mean_km"][0, 2]) and np.isnan(d["mean_minutes"][1, 2])


def test_reprise_les_tranches_deja_calculees_ne_sont_pas_refaites(tmp_path, monkeypatch):
    r = _reseau_aleatoire()
    appels = []
    vrai = Z._lot
    monkeypatch.setattr(Z, "_lot", lambda c: appels.append(c) or vrai(c))
    args = (r["u"], r["v"], r["cout"], r["longueur"], r["n"], r["troncon"], r["decalage"], r["zone"], r["part"], 5, tmp_path / "travail")
    premier = Z.zone_distances(*args, chunk=9, signature="a")
    faits = sorted((tmp_path / "travail").glob("lot_*.npz"))
    assert len(faits) == len(appels) > 2
    dates = [f.stat().st_mtime_ns for f in faits]
    second = Z.zone_distances(*args, chunk=9, signature="a")                             # mêmes données : les fichiers de reprise servent
    assert [f.stat().st_mtime_ns for f in faits] == dates and second["mean_km"] == pytest.approx(premier["mean_km"])
    Z.zone_distances(*args, chunk=9, signature="b")                                      # autres données : tout est refait
    assert [f.stat().st_mtime_ns for f in sorted((tmp_path / "travail").glob("lot_*.npz"))] != dates


def test_execution_sur_un_mini_projet(tmp_path):
    settings = _projet(tmp_path)
    rapport = Z.run(settings, {"zone_distances": {"processes": 1, "min_edges_for_median": 1}})
    table = pd.read_csv(settings.processed / "networks" / "zone_distances.csv")
    assert table[["zs_id_a", "zs_id_b"]].values.tolist() == [["A", "B"], ["A", "C"], ["B", "C"]]              # toutes les paires, même sans flux publié (C n'en a aucun)
    ab, ac, bc = (table.iloc[i] for i in range(3))
    # v1 (60 % de A, nœud 0) et v2 (20 % de A, bout de l'embranchement) ; v3 (50 % de B, nœud 3) ; v5 (toute la zone C, milieu du tronçon 1-2)
    assert ab["connected_share"] == 0.4 and ab["mean_km"] == pytest.approx((0.3 * 3 + 0.1 * 2.5) / 0.4, abs=0.05) and ab["mean_travel_minutes"] == pytest.approx((0.3 * 6 + 0.1 * 5) / 0.4, abs=0.05)
    assert ac["connected_share"] == 0.8 and ac["mean_km"] == pytest.approx((0.6 * 1.5 + 0.2 * 1.0) / 0.8, abs=0.05) and ac["mean_travel_minutes"] == pytest.approx((0.6 * 3 + 0.2 * 2) / 0.8, abs=0.05)
    assert bc["connected_share"] == 0.5 and bc["mean_km"] == pytest.approx(1.5, abs=0.05) and bc["mean_travel_minutes"] == pytest.approx(3.0, abs=0.05)
    assert set(table["value_nature"]) == {"calculee"}
    assert rapport["pairs"] == {**rapport["pairs"], "pairs": 3, "connected": 3, "not_connected": 0} and rapport["travel_time"]["edges_imputed"] == 1
    assert rapport["zones"]["with_attached_population"] == 3 and rapport["by_province"]["Ituri"]["pairs"] == 3
    assert not (settings.processed / "networks" / "zone_distances_work").exists()
    relu = json.loads((settings.processed / "networks" / "zone_distances_report.json").read_text(encoding="utf-8"))
    assert relu["value_nature"] == "calculee" and any("aucun flux" in x for x in relu["limits"])
    # même distance et même temps que ceux de la paire publiée dans l'affectation des flux
    F.run(settings, {"flow_assignment": {"processes": 1, "min_edges_for_median": 1}})
    publie = pd.read_csv(settings.processed / "mobility" / "flow_assignment_by_pair.csv").iloc[0]
    assert publie["mean_km"] == pytest.approx(ab["mean_km"], abs=0.11) and publie["mean_travel_minutes"] == pytest.approx(ab["mean_travel_minutes"], abs=0.11)


def test_entrees_absentes(tmp_path):
    settings = _projet(tmp_path)
    (settings.processed / "networks" / "edge_weights.npz").unlink()
    with pytest.raises(Z.DistanceError, match="edge_weights"):
        Z.run(settings, {})


def test_export_compact_les_paires_sans_chemin_restent_manquantes():
    from src.monitoring import dashboard_export as E

    table = pd.DataFrame({
        "zs_id_a": ["A", "A", "A", "B", "B", "C"], "zs_id_b": ["B", "C", "D", "C", "D", "D"],
        "province_a": ["Ituri", "Ituri", "Ituri", "Ituri", "Ituri", "Tshopo"], "province_b": ["Ituri", "Tshopo", "Ituri", "Tshopo", "Ituri", "Ituri"],
        "connected_share": [0.8, 0.5, 0.0, 0.4, 0.0, 0.0], "mean_travel_minutes": [30.4, 200.0, np.nan, 210.0, np.nan, np.nan], "mean_km": [12.34, 150.0, np.nan, 160.0, np.nan, np.nan]})
    d = E.distances_block(table, {"generated_at": "2026-12-17T20:00:00+02:00", "method": {"path": "chemin le plus rapide"}, "limits": ["aucun bac"]}, ["Ituri"])
    assert d["ids"] == ["A", "B", "D"]                                                   # la province non suivie n'entre pas
    assert d["km"] == [12.3, None, None] and d["minutes"] == [30, None, None] and d["share"] == [0.8, 0.0, 0.0]      # A-B, A-D, B-D : sans chemin, ni distance ni temps (jamais zéro)
    assert d["pairs"] == {"pairs": 3, "connected": 1, "not_connected": 2} and d["limits"] == ["aucun bac"]
    assert E.distances_block(None, None, ["Ituri"]) is None and E.distances_block(table.iloc[:0], {}, ["Ituri"]) is None
    assert E.distances_block(table, {}, ["Tshopo"]) is None                              # une seule zone suivie : aucune paire


def test_du_calcul_a_la_page_le_bouton_distance(tmp_path):
    import shutil
    import subprocess
    from pathlib import Path

    from src.monitoring import dashboard_export as E
    from tests.test_flow_assignment import _chaine_complete

    settings, registre = _chaine_complete(tmp_path)
    F.run(settings, {"flow_assignment": {"processes": 1, "min_edges_for_median": 1}})
    rapport = Z.run(settings, {"zone_distances": {"processes": 1, "min_edges_for_median": 1}})
    assert rapport["pairs"]["pairs"] == 1 and rapport["pairs"]["connected"] == 1
    publie = pd.read_csv(tmp_path / "data/processed/mobility/flow_assignment_by_pair.csv").iloc[0]
    d = E.build(settings, registre)
    T = d["network"]["distances"]
    assert T["ids"] == ["Z1", "Z2"] and T["share"] == [0.6] and T["pairs"] == {"pairs": 1, "connected": 1, "not_connected": 0}      # V4 (40 % de Z2) n'est pas rattachable
    assert T["km"][0] == pytest.approx(publie["mean_km"], abs=0.11) and T["minutes"][0] == pytest.approx(publie["mean_travel_minutes"], abs=0.6)   # même trajet que celui de la paire publiée
    assert ["Distances entre zones", rapport["generated_at"][:16].replace("T", " ")] in d["runs"]
    if shutil.which("node") is None:
        return
    racine = Path(__file__).resolve().parents[1]
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    assert b["defauts"] == []
    q, g = b["odChoix"], b["distance"]
    # le bouton « Distance » s'ajoute à côté des trois sens, qui restent ; l'affichage par défaut reste celui des flux
    for cas in ("sans", "depart", "paire", "arrivee", "provinceDepart"):
        assert q[cas]["affichage"] == ["flux*", "distance"] and [x.rstrip("*") for x in q[cas]["sens"]] == ["deux", "depart", "arrivee"], cas
    assert q["sans"]["ensemble"] and q["depart"]["routes"] and q["paire"]["titre"] == "Routes empruntées — départ : Bunia, arrivée : Rwampara"
    k = q["distance"]
    for cas in ("sans", "provinces", "depart", "departSens", "arrivee", "paire", "departEtProvince"):
        assert k[cas]["affichage"] == ["flux", "distance*"] and [x.rstrip("*") for x in k[cas]["sens"]] == ["deux", "depart", "arrivee"] and not k[cas]["routes"] and not k[cas]["ensemble"], cas
        assert [x[:2] for x in k[cas]["listes"]] == [["odPA", "Province de départ"], ["odA", "Zone de départ"], ["odPB", "Province d'arrivée"], ["odB", "Zone d'arrivée"]], cas
    km = (f"{T['km'][0]:.1f}" if T["km"][0] < 20 else f"{T['km'][0]:.0f}").replace(".", ",")
    heures = f"{T['minutes'][0] / 60:.1f}".replace(".", ",")
    mesures = [km, heures, "60,0"]
    # aucune zone choisie : pour chaque zone de départ, par ordre alphabétique, ses zones d'arrivée de la plus proche à la plus éloignée
    assert k["sans"]["titre"] == "Distance par la route — départ : toutes les zones, arrivée : toutes les zones" and k["sans"]["tableau"] == "Distance par la route entre zones de santé" and k["sans"]["lignes"] == 2
    assert k["sans"]["entetes"] == ["Zone de départ", "Province", "Zone d'arrivée", "Province", "Distance (km)", "Temps de trajet (h)", "Villages reliés (%)"]
    assert k["sans"]["premiere"] == ["Bunia", "Ituri", "Rwampara", "Ituri"] + mesures
    assert k["sans"]["note"].startswith("Choisir une zone de départ ou d'arrivée") and k["sans"]["carte"] is None and k["provinces"]["lignes"] == 2
    # une zone choisie : la carte de toutes les zones colorée par la distance depuis elle, et le tableau de toutes les autres zones, avec le flux publié quand il existe
    # (le projet d'essai n'a pas les limites des zones : la carte y est remplacée par sa note ; elle est vérifiée sur les données réelles)
    assert k["depart"]["titre"] == "Distance par la route — départ : Bunia, arrivée : toutes les zones" and k["depart"]["note"].startswith("Limites des zones de santé non disponibles")
    assert k["depart"]["tableau"] == "Zones d'arrivée" and k["depart"]["entetes"] == ["Zone d'arrivée", "Province", "Distance (km)", "Temps de trajet (h)", "Villages reliés (%)", "Flux publié vers elle", "Flux publié depuis elle"]
    assert k["depart"]["premiere"] == ["Rwampara", "Ituri"] + mesures + ["100", "50"]
    assert k["departSens"]["entetes"][5:] == ["Flux publié départ → arrivée"] and k["departSens"]["premiere"][5:] == ["100"]
    assert k["arrivee"]["tableau"] == "Zones de départ" and k["arrivee"]["entetes"][5:] == ["Flux publié arrivée → départ"]
    assert k["arrivee"]["premiere"] == ["Rwampara", "Ituri"] + mesures + ["100"]                      # arrivée (Bunia) → départ (Rwampara) : 100
    assert k["paire"]["tableau"] == "Zone d'arrivée" and k["paire"]["lignes"] == 1 and k["paire"]["titre"] == "Distance par la route — départ : Bunia, arrivée : Rwampara"
    # valeurs lues par la page : les mêmes dans les deux sens, rien pour une zone avec elle-même ni pour une zone inconnue
    assert g["zones"] == 2 and g["paires"] == 1 and g["reliees"] == 1 and g["paire"] == {"km": T["km"][0], "minutes": T["minutes"][0], "part": 0.6} and g["retour"] == g["paire"] and g["soi"] is None and g["inconnue"] is None
    # paire choisie : la ligne d'indicateurs lit la distance et le temps par la route, qu'un flux soit publié ou non
    minutes = T["minutes"][0]
    assert g["ligne"][0][1] == (f"{minutes:.0f} min" if minutes < 90 else heures + " h") and g["ligne"][1][1] == km + " km"
    assert g["ligne"][0][2] == "entre Bunia et Rwampara, par la route la plus rapide" and g["ligne"][1][2] == "par la route, entre les villages des deux zones"
