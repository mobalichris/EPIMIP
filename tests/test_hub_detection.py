"""Centralité des zones de santé : chaque mesure comparée à NetworkX, valeurs manquantes jamais remplacées, indice composite seulement si ses poids sont fixés."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.network import hub_detection as H
from src.utils.config import build_settings

nx = pytest.importorskip("networkx")


def _graphe(n, densite, graine, fortement_connexe=True):
    """Matrice de flux aléatoire (entiers de 15 à 5 000) ; un cycle passant par toutes les zones la rend fortement connexe."""
    rng = np.random.default_rng(graine)
    w = np.where(rng.random((n, n)) < densite, rng.integers(15, 5000, (n, n)), 0).astype(float)
    np.fill_diagonal(w, 0)
    if fortement_connexe:
        for i in range(n):
            w[i, (i + 1) % n] = rng.integers(15, 5000)
    return w


def _nx(w):
    g = nx.DiGraph()
    g.add_nodes_from(range(len(w)))
    for i, j in zip(*np.nonzero(w)):
        g.add_edge(int(i), int(j), weight=float(w[i, j]), d=1.0 / float(w[i, j]))
    return g


def _vecteur(d, n):
    return np.array([d[i] for i in range(n)])


@pytest.mark.parametrize("n,densite,graine", [(12, 0.3, 1), (25, 0.15, 2), (40, 0.08, 3)])
def test_chaque_mesure_est_celle_de_networkx(n, densite, graine):
    w = _graphe(n, densite, graine)
    g = _nx(w)
    r = H.centralities(w, 0.85)
    m = r["nodes"]
    assert m["degree_in"].tolist() == [g.in_degree(i) for i in range(n)] and m["degree_out"].tolist() == [g.out_degree(i) for i in range(n)]
    assert m["degree_centrality"] == pytest.approx(_vecteur(nx.degree_centrality(g), n))
    assert m["strength_in"].tolist() == [g.in_degree(i, weight="weight") for i in range(n)] and m["weighted_degree"].tolist() == [g.degree(i, weight="weight") for i in range(n)]
    assert m["betweenness"] == pytest.approx(_vecteur(nx.betweenness_centrality(g, weight="d", normalized=True), n), abs=1e-12)
    assert m["closeness"] == pytest.approx(_vecteur(nx.closeness_centrality(g, distance="d", wf_improved=True), n), abs=1e-12)
    assert m["closeness_out"] == pytest.approx(_vecteur(nx.closeness_centrality(g.reverse(), distance="d", wf_improved=True), n), abs=1e-12)
    assert m["eigenvector"] == pytest.approx(_vecteur(nx.eigenvector_centrality_numpy(g, weight="weight"), n), abs=1e-8) and r["info"]["eigenvector"] == "calcule"
    assert m["pagerank"] == pytest.approx(_vecteur(nx.pagerank(g, alpha=0.85, weight="weight", tol=1e-13, max_iter=2000), n), abs=1e-9) and m["pagerank"].sum() == pytest.approx(1.0)
    hubs, autorites = nx.hits(g, max_iter=5000, tol=1e-13)
    assert m["hub_score"] == pytest.approx(_vecteur(hubs, n), abs=1e-7) and m["authority_score"] == pytest.approx(_vecteur(autorites, n), abs=1e-7)
    liens = nx.edge_betweenness_centrality(g, weight="d", normalized=True)
    assert all(r["edge_betweenness"][i, j] == pytest.approx(v, abs=1e-12) for (i, j), v in liens.items()) and r["edge_betweenness"][w == 0].sum() == 0
    assert r["info"]["strongly_connected"] == 1 and r["info"]["weakly_connected"] == 1 and r["info"]["largest_strongly_connected"] == n
    assert np.isnan(m["hci"]).all() and r["info"]["composite"].startswith("non_calcule")              # aucun poids fixé : aucun indice


def test_graphe_non_fortement_connexe_et_chemins_egaux():
    # 0 -> 1 -> 3 et 0 -> 2 -> 3 de même longueur (deux chemins les plus courts), 3 -> 4 -> 3 forme la seule boucle, 5 n'envoie que vers 0
    # flux en puissances de deux : leurs inverses s'additionnent sans arrondi, les deux chemins sont exactement égaux
    w = np.zeros((6, 6))
    for i, j, f in [(0, 1, 64), (1, 3, 32), (0, 2, 32), (2, 3, 64), (3, 4, 128), (4, 3, 16), (5, 0, 16)]:
        w[i, j] = f
    g = _nx(w)
    r = H.centralities(w, 0.85)
    m = r["nodes"]
    assert m["betweenness"] == pytest.approx(_vecteur(nx.betweenness_centrality(g, weight="d", normalized=True), 6), abs=1e-12)
    assert m["betweenness"][1] == pytest.approx(m["betweenness"][2]) and m["betweenness"][1] > 0                      # les deux chemins égaux se partagent le passage
    assert m["closeness"] == pytest.approx(_vecteur(nx.closeness_centrality(g, distance="d", wf_improved=True), 6), abs=1e-12)
    assert m["pagerank"] == pytest.approx(_vecteur(nx.pagerank(g, alpha=0.85, weight="weight", tol=1e-13, max_iter=2000), 6), abs=1e-9)      # la zone 5 n'a pas de lien entrant, aucune zone sans sortie
    liens = nx.edge_betweenness_centrality(g, weight="d", normalized=True)
    assert all(r["edge_betweenness"][i, j] == pytest.approx(v, abs=1e-12) for (i, j), v in liens.items())
    assert r["info"]["strongly_connected"] == 5 and r["info"]["largest_strongly_connected"] == 2 and r["info"]["weakly_connected"] == 1
    assert r["info"]["eigenvector"] == "calcule" and m["eigenvector"][[0, 1, 2, 5]].tolist() == [0, 0, 0, 0] and m["eigenvector"][3] > 0     # hors de la boucle 3-4 : zéro, c'est la mesure
    assert m["degree_in"][5] == 0 and m["closeness"][5] == 0 and m["closeness_out"][5] > 0                           # personne n'atteint la zone 5, elle atteint les autres


def test_zone_sans_lien_sortant_et_pagerank_non_calcule():
    w = np.array([[0, 30.0, 0], [0, 0, 60.0], [0, 0, 0]])                # la zone 2 ne renvoie nulle part
    g = _nx(w)
    assert H.pagerank(w, 0.85)[0] == pytest.approx(_vecteur(nx.pagerank(g, alpha=0.85, weight="weight", tol=1e-13, max_iter=2000), 3), abs=1e-9)
    r = H.centralities(w, None)                                          # amortissement non fixé : PageRank manquant, les autres mesures restent
    assert np.isnan(r["nodes"]["pagerank"]).all() and r["info"]["pagerank_iterations"] is None and r["nodes"]["betweenness"].tolist() == [0, 0.5, 0]
    with pytest.raises(H.HubError, match="au moins un poids positif"):
        H.composite(r["nodes"], {"betweenness": 0})


def test_valeurs_propres_confondues_donnent_des_valeurs_manquantes():
    w = np.zeros((4, 4))
    w[0, 1] = w[1, 0] = w[2, 3] = w[3, 2] = 50.0                         # deux paires identiques sans lien entre elles : aucun vecteur dominant unique
    r = H.centralities(w, 0.85)
    assert r["info"]["eigenvector"] == "ambigu" and np.isnan(r["nodes"]["eigenvector"]).all() and r["info"]["hits"] == "ambigu" and np.isnan(r["nodes"]["hub_score"]).all()
    assert r["info"]["weakly_connected"] == 2 and r["info"]["strongly_connected"] == 2 and r["nodes"]["pagerank"] == pytest.approx([0.25] * 4)


def test_indice_composite_seulement_avec_des_poids():
    w = _graphe(10, 0.3, 7)
    m = H.centralities(w, 0.85)["nodes"]
    assert H.composite(m, None)[0] is None and H.composite(m, {})[0] is None
    indice, etat = H.composite(m, {"betweenness": 2, "weighted_degree": 1, "pagerank": None})
    norme = lambda x: (x - x.min()) / (x.max() - x.min())
    assert etat == "calcule" and indice == pytest.approx((2 * norme(m["betweenness"]) + norme(m["weighted_degree"])) / 3) and 0 <= indice.min() and indice.max() <= 1
    with pytest.raises(H.HubError, match="inconnues"):
        H.composite(m, {"centralite_inventee": 1})
    r = H.centralities(w, 0.85, {"closeness": 1})
    assert r["info"]["composite"] == "calcule" and r["nodes"]["hci"] == pytest.approx(norme(m["closeness"]))


def _projet(racine, poids=None):
    p = racine / "data/processed"
    (p / "mobility").mkdir(parents=True)
    (p / "population").mkdir(parents=True)
    pd.DataFrame({"zs_id": ["Z1", "Z2", "Z3", "Z4", "Z5"], "zs_name": ["Bunia", "Nizi", "Beni", "Oicha", "Mambasa"], "province_name": ["Ituri", "Ituri", "Nord-Kivu", "Nord-Kivu", "Ituri"],
                  "population": [100.0, 50.0, 80.0, 40.0, 30.0]}).to_csv(p / "population/population_zones.csv", index=False)
    def ligne(fichier, o, d, flux, nature):
        noms = {"Z1": "Bunia", "Z2": "Nizi", "Z3": "Beni", "Z4": "Oicha", "ZX": "Gombe"}
        return {"source_file": fichier, "period": "2026-04" if "202604" in fichier else None, "orientation": "row_origin", "origin_label": noms[o], "origin_zs_id": o, "origin_zs_name": noms[o],
                "origin_province_name": "Kinshasa" if o == "ZX" else "Ituri", "origin_in_study_area": o != "ZX", "destination_label": noms[d], "destination_zs_id": d, "destination_zs_name": noms[d],
                "destination_province_name": "Kinshasa" if d == "ZX" else "Ituri", "destination_in_study_area": d != "ZX", "flow": flux, "value_nature": nature, "orientation_status": "declaree"}
    ref, autre = "outflow_202604.csv", "inflow.csv"
    lignes = [ligne(ref, "Z1", "Z2", 120.0, "observee"), ligne(ref, "Z2", "Z1", 150.0, "observee"), ligne(ref, "Z2", "Z3", 40.0, "observee"), ligne(ref, "Z3", "Z1", None, "non_publie"),
              ligne(ref, "Z1", "ZX", 30.0, "observee"), ligne(ref, "Z1", "Z1", 900.0, "observee"), ligne(ref, "Z4", "Z1", None, "non_publie"), ligne(ref, "Z1", "Z4", 0.0, "nul"),
              ligne(autre, "Z1", "Z2", 60.0, "observee"), ligne(autre, "Z3", "Z2", None, "non_publie_ou_nul")]
    pd.DataFrame(lignes).to_csv(p / "mobility/observed_flows.csv", index=False)
    (p / "mobility/observed_flows_report.json").write_text(json.dumps({"reference": {"file": ref, "period_label": "essai"}}), encoding="utf-8")
    return build_settings({}, racine), {"hub_centrality": {"pagerank_damping": {"value": 0.85, "status": "convention"}}, "hub_centrality_index": {"weights": poids}}


def test_du_fichier_des_flux_aux_tableaux(tmp_path):
    settings, parametres = _projet(tmp_path)
    rapport = H.run(settings, parametres)
    f = rapport["files"]["outflow_202604.csv"]
    # Z1, Z2, Z3 ont un flux publié entre zones suivies ; Z4 est dans la matrice sans flux publié ; Z5 n'y est pas ; le flux vers Gombe (hors périmètre) et la diagonale ne comptent pas
    assert (f["nodes"], f["links"], f["published_total"]) == (3, 3, 310.0) and f["zones_without_published_link"] == 1 and f["zones_absent_from_matrix"] == 1 and f["reference"] is True
    assert f["links_with_zone_outside_perimeter"] == 1 and f["volume_with_zone_outside_perimeter"] == 30.0 and f["period"] == "2026-04"
    assert rapport["composite"]["status"].startswith("non_calcule") and rapport["pagerank_damping"] == 0.85 and rapport["pagerank_damping_status"] == "convention"
    t = pd.read_csv(tmp_path / "data/processed/mobility/zone_centrality.csv")
    r = t[t.source_file == "outflow_202604.csv"].set_index("zs_name")
    assert len(t) == 10 and r.in_graph.tolist() == [True, False, True, True, False]                    # tri par province puis par nom : Bunia, Mambasa, Nizi, Beni, Oicha
    assert r.loc["Oicha", "reason"] == "aucun flux publié avec une autre zone suivie" and r.loc["Mambasa", "reason"] == "zone absente de la matrice"
    assert r.loc[["Oicha", "Mambasa"], list(H.NODE_MEASURES)].isna().all().all() and r.loc["Oicha", "value_nature"] == "manquante"      # manquant, jamais zéro
    assert r.loc["Nizi", ["degree_in", "degree_out", "strength_in", "strength_out", "weighted_degree"]].tolist() == [1, 2, 120, 190, 310]
    assert r.loc["Nizi", "betweenness"] == pytest.approx(0.5) and r.loc["Bunia", "betweenness"] == 0 and r.loc["Beni", "closeness_out"] == 0      # Bunia -> Nizi -> Beni : Nizi est le seul passage
    assert r.hci.isna().all() and r.hci_rank.isna().all() and r.loc["Bunia", "pagerank"] + r.loc["Nizi", "pagerank"] + r.loc["Beni", "pagerank"] == pytest.approx(1.0)
    liens = pd.read_csv(tmp_path / "data/processed/mobility/link_centrality.csv")
    l = liens[liens.source_file == "outflow_202604.csv"].set_index(["origin_zs_id", "destination_zs_id"])
    assert len(l) == 3 and l.loc[("Z2", "Z3"), "edge_betweenness"] == pytest.approx(2 / 6) and l.loc[("Z1", "Z2"), "flow"] == 120
    assert rapport["files"]["inflow.csv"]["nodes"] == 2 and rapport["files"]["inflow.csv"]["reference"] is False
    # poids fixés : l'indice est calculé et classé
    settings, parametres = _projet(tmp_path / "avec_poids", {"weighted_degree": 1, "betweenness": 1})
    rapport = H.run(settings, parametres)
    t = pd.read_csv(tmp_path / "avec_poids/data/processed/mobility/zone_centrality.csv")
    r = t[t.source_file == "outflow_202604.csv"].set_index("zs_name")
    assert rapport["composite"]["status"] == "calcule" and r.loc["Nizi", "hci"] == pytest.approx(1.0) and r.loc["Nizi", "hci_rank"] == 1 and np.isnan(r.loc["Oicha", "hci"])


def test_entrees_absentes_et_reglage_invalide(tmp_path):
    settings, parametres = _projet(tmp_path)
    with pytest.raises(H.HubError, match="strictement entre 0 et 1"):
        H.run(settings, {"hub_centrality": {"pagerank_damping": 1.5}})
    (settings.processed / "mobility" / "observed_flows.csv").unlink()
    with pytest.raises(H.HubError, match="observed_flows.csv"):
        H.run(settings, parametres)


def test_des_flux_au_tableau_de_bord(tmp_path):
    """Chaîne complète sur le projet d'essai à deux zones (Bunia -> Rwampara 100, Rwampara -> Bunia 50) : module, export, onglets Mobilité et Hubs."""
    pytest.importorskip("scipy")
    from src.monitoring import dashboard_export as E
    from tests.test_flow_assignment import _chaine_complete
    settings, registre = _chaine_complete(tmp_path)
    # la matrice déposée (ligne = zone de départ) et son sens de lecture, comme après l'import de la mobilité observée
    (tmp_path / "data/raw/mobility").mkdir(parents=True)
    pd.DataFrame({"zone": ["Bunia", "Rwampara"], "Bunia": [0, 50], "Rwampara": [100, 0]}).to_csv(tmp_path / "data/raw/mobility/ref.csv", index=False)
    rapport_flux = tmp_path / "data/processed/mobility/observed_flows_report.json"
    contenu = json.loads(rapport_flux.read_text(encoding="utf-8"))
    contenu["files"] = {"ref.csv": {"orientation": "row_origin", "orientation_status": "declaree", "reference": True}}
    contenu["orientation"] = {"status": "declaree"}
    rapport_flux.write_text(json.dumps(contenu), encoding="utf-8")
    carre = lambda x0, x1: [[[[x0, 0.0], [x1, 0.0], [x1, 0.03], [x0, 0.03], [x0, 0.0]]]]
    geo = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"zs_id": "Z1", "zs_name": "Bunia", "province_name": "Ituri"}, "geometry": {"type": "MultiPolygon", "coordinates": carre(0.0, 0.015)}},
        {"type": "Feature", "properties": {"zs_id": "Z2", "zs_name": "Rwampara", "province_name": "Ituri"}, "geometry": {"type": "MultiPolygon", "coordinates": carre(0.015, 0.03)}}]}
    d = E.build(settings, registre, geo=geo)
    assert d["hubs"] is None and len(d["mobility"]) == 1 and {m[1]: m[2] for m in d["modules"]}["Hubs et zones carrefours"] == "À lancer : python -m src.network.hub_detection"
    rapport = H.run(settings, {"hub_centrality": {"pagerank_damping": {"value": 0.85, "status": "convention"}}, "hub_centrality_index": {"weights": None}})
    assert rapport["files"]["ref.csv"]["nodes"] == 2 and rapport["files"]["ref.csv"]["links"] == 2 and rapport["files"]["ref.csv"]["reference"] is True
    d = E.build(settings, registre, geo=geo)
    h = d["hubs"]
    c = h["matrices"]["ref.csv"]
    z = {l[0]: dict(zip(h["measures"], l[1:])) for l in c["zones"]}
    assert c["nodes"] == 2 and c["missing"] == [] and c["composite"].startswith("non_calcule") and h["pagerank_damping"] == 0.85
    assert z["Z1"]["pagerank"] == pytest.approx(0.5) and z["Z1"]["strength_out"] == 100 and z["Z1"]["strength_in"] == 50 and z["Z1"]["hci"] is None       # indice sans poids : manquant
    assert z["Z1"]["closeness"] == pytest.approx(50) and z["Z2"]["closeness"] == pytest.approx(100)                                                   # inverse de la longueur du seul lien entrant (1 / flux)
    assert z["Z1"]["hub_score"] == pytest.approx(1) and z["Z2"]["authority_score"] == pytest.approx(1) and z["Z2"]["eigenvector"] == pytest.approx(0.8165, abs=1e-4)
    assert sorted(c["edges"]) == [["Z1", "Z2", 100.0, 0.5], ["Z2", "Z1", 50.0, 0.5]]
    etat = {m[1]: m[2] for m in d["modules"]}["Hubs et zones carrefours"]
    assert etat.startswith("Zones carrefours calculées par zone de santé : 2 zones, 2 liens publiés ; indice composite en attente de ses poids")
    if shutil.which("node") is None:
        return
    racine = Path(__file__).resolve().parents[1]
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    assert b["defauts"] == [] and b["hubs"]["zones"] == 2 and "hci" not in b["hubs"]["mesures"] and b["hubs"]["mesures"][0] == "pagerank"
    assert b["hubs"]["rang"]["sur"] == 2 and b["hubs"]["valeurs"]["Z1"]["degree"] == 2
    p = b["hubs"]["pages"]
    # Mobilité : dégradé de centralité par défaut, arcs fléchés (courbes de Bézier), un nœud par zone
    assert 'value="c:pagerank" selected' in p["mobilite"] and "Liens de mobilité entre zones de santé" in p["mobilite"] and p["mobilite"].count('Q') > 0
    assert p["mobilite"].count("<circle") >= 2 and "Les 2 liens publiés" in p["mobilite"] and "Bunia → Rwampara : 100" in p["mobilite"]
    # zone choisie : ses deux liens, arrivées en rouge sombre, départs en bleu, contour doré ; « Arrivées » n'en garde qu'un
    assert "Liens de mobilité de Bunia" in p["zone"] and p["zone"].count('stroke="#7a1410"') == 1 and p["zone"].count('stroke="#143a7b"') == 1 and "#f6c544" in p["zone"]
    assert "1er rang sur 2 zones" in p["zone"] or "rang sur 2 zones" in p["zone"]
    assert p["arrivees"].count('stroke="#7a1410"') == 1 and p["arrivees"].count('stroke="#143a7b"') == 0 and "1 liens publiés de la zone choisie" in p["arrivees"]
    # clic sur une zone de la carte de l'onglet Mobilité (demande du 21/12) : ses départs et ses arrivées s'affichent ; la liste « Zone à examiner » a été retirée le même jour
    mc = b["mobiliteClic"]
    assert mc["cliquables"] == 2 and mc["zones"] >= 2 and 1 <= mc["noeuds"] <= 2 and mc["aide"] and mc["retour"] and mc["encoreCliquable"] and mc["ailleurs"] == []
    assert mc["titres"] == ["Liens de mobilité de " + mc["premiere"][1], "Départs de " + mc["premiere"][1], "Arrivées à " + mc["premiere"][1], "Zones liées à " + mc["premiere"][1]]
    assert mc["liste"] is False and "Zone à examiner" not in p["mobilite"] and "Zone à examiner" not in p["zone"]
    # la zone du filtre du haut s'affiche d'elle-même ; un second clic sur elle (« ensemble ») revient à l'ensemble des flux ; une zone cliquée l'emporte sur le filtre
    assert mc["filtre"] == {"rang": mc["premiere"][0], "ensemble": "", "titre": True, "titreEnsemble": True, "clicGagne": "7"}
    # onglet Hubs : les mots des équipes (« zones carrefours », « fréquentation », « zone de passage »), le nom technique entre parenthèses
    for texte in ("Zones carrefours : mesures par zone de santé", "Carte des zones carrefours : fréquentation", "Première zone carrefour", "Zone de passage",
                  "Non calculé : poids à fixer", "Liens les plus empruntés par les chemins les plus courts"):
        assert texte in p["hubs"], texte
    assert "Zones carrefours non calculées" not in p["hubs"] and "entralité" not in p["hubs"]              # le mot « centralité » n'est plus écrit dans l'onglet
    # un seul nom par mesure (demande du 21/12) : ni nom technique entre parenthèses, ni préfixe, dans les onglets Mobilité et Zones carrefours ; le terme du calcul reste dans l'onglet Méthodes
    assert 'value="c:pagerank" selected>Fréquentation</option>' in p["mobilite"] and "Centralité —" not in p["mobilite"]
    for mot in ("PageRank", "intermédiarité", "vecteur propre", "score de hub", "score d'autorité", "(proximité)", "degré pondéré", "Zone carrefour —", "Flux publiés —"):
        assert mot not in p["mobilite"] and mot not in p["hubs"] and mot not in p["zone"], mot
    assert "Fréquentation : part du temps" in b["methodes"]["textes"][6] and "Calcul : PageRank." in b["methodes"]["textes"][6]
