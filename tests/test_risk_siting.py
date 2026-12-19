"""Emplacements pesés par la situation épidémiologique : cas par habitant, flux à risque, captage, comparaison avec le mouvement seul."""
import json

import numpy as np
import pandas as pd
import pytest

from src.surveillance import risk_siting as R, service_location as S


def test_cas_par_habitant_zero_sans_cas_manquant_sans_population():
    risque = pd.DataFrame({"zs_id": ["A", "B", "C", "D"], "cases_recent": [4.0, 0.0, 3.0, 0.0], "population": [2000.0, 5000.0, np.nan, np.nan], "population_flag": [None, "a_verifier", None, None]})
    z = R.zone_pressure(risque, ["A", "B", "C", "D", "absente"])
    assert z["pressure"][:2].tolist() == [0.002, 0.0] and np.isnan(z["pressure"][2])        # C : touchée, population inconnue -> manquant, jamais zéro
    assert z["pressure"][3] == 0.0 and np.isnan(z["pressure"][4])                           # D : aucun cas, la population ne sert pas ; zone absente du tableau : manquant
    assert z["flagged"].tolist() == [False, True, False, False, False]


def test_flux_a_risque_chaque_sens_pese_par_sa_zone_de_depart():
    pression = np.array([0.002, 0.0, np.nan])
    w = R.pair_weights(np.array([100.0, 40.0, 10.0]), np.array([50.0, np.nan, 30.0]), np.array([0, 0, 1]), np.array([1, 2, 2]), pression)
    # paire (0, 1) : 100 × 0,002 + 50 × 0 ; paire (0, 2) : 40 × 0,002 (retour non publié) ; paire (1, 2) : rien de pesable, 30 partent d'une zone sans pression connue
    assert w["weight"].tolist() == pytest.approx([0.2, 0.08, 0.0]) and w["from_i"].tolist() == pytest.approx([0.2, 0.08, 0.0]) and w["from_j"].tolist() == [0.0, 0.0, 0.0]
    assert w["unknown"].tolist() == [0.0, 0.0, 30.0]


def test_rejouer_un_classement_retrouve_les_cumuls_du_choix_pas_a_pas():
    rng = np.random.default_rng(3)
    n_paires, n_aretes = 12, 30
    paire, arete = np.repeat(np.arange(n_paires), 8), rng.integers(0, n_aretes, n_paires * 8)
    cle = np.unique(paire * n_aretes + arete)
    paire, arete = cle // n_aretes, cle % n_aretes
    part, poids, relie = rng.uniform(0.05, 0.6, len(paire)), rng.uniform(0, 5, n_paires), np.full(n_paires, 0.9)
    retenus = S.greedy_capture(paire, arete, part, poids, relie, n_aretes, 6)
    cumuls = R.replay(paire, arete, part, poids, relie, [r["chain"] for r in retenus])
    assert [c[0] for c in cumuls] == pytest.approx([r["captured_min"] for r in retenus]) and [c[1] for c in cumuls] == pytest.approx([r["captured_max"] for r in retenus])
    autre = rng.uniform(0, 5, n_paires)                                                    # un autre poids : le même classement capte autre chose, toujours croissant et borné
    rejoue = [c[0] for c in R.replay(paire, arete, part, autre, relie, [r["chain"] for r in retenus])]
    assert rejoue == sorted(rejoue) and rejoue[-1] <= (autre * relie).sum() + 1e-9


def _risque(dossier, lignes):
    dossier.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(lignes, columns=["zs_id", "zs_name", "cases_recent", "population", "population_flag"]).assign(province_name="Ituri").to_csv(dossier / "risk_by_zone.csv", index=False)
    (dossier / "risk_report.json").write_text(json.dumps({"generated_at": "2026-12-17T12:00:00+02:00", "recent_weeks": ["2026-11-16", "2026-12-07"], "window_weeks": 4, "data_date": "2026-12-16"}), encoding="utf-8")


def test_des_itineraires_aux_emplacements_peses(tmp_path):
    """Deux zones : Bunia (150 habitants, 3 cas récents) envoie 100 vers Rwampara (aucun cas), qui en renvoie 50 ; 60 % des couples de villages sont reliés."""
    pytest.importorskip("scipy")
    from src.mobility import flow_assignment as F
    from src.monitoring import dashboard_export as E
    from tests.test_flow_assignment import _chaine_complete
    settings, registre = _chaine_complete(tmp_path)
    F.run(settings, {"flow_assignment": {"processes": 1, "min_edges_for_median": 1}})
    with pytest.raises(S.SitingError, match="risk_index"):
        R.run(settings, {})
    epi = settings.processed / "epidemiology"
    _risque(epi, [("Z1", "Bunia", 3.0, 150.0, None), ("Z2", "Rwampara", 0.0, 50.0, None)])
    rapport = R.run(settings, {"siting": {"max_points": 5}})
    t = pd.read_csv(settings.processed / "surveillance" / "proposed_sites_epi.csv")
    # flux à risque : 100 × 3 / 150 = 2 ; porté sur le réseau : 2 × 0,6 ; le tronçon commun aux deux routes capte tout
    assert rapport["volumes"]["risk_total"] == pytest.approx(2.0) and rapport["volumes"]["risk_routed"] == pytest.approx(1.2) and rapport["points"] == 1 and len(t) == 1
    p = t.iloc[0]
    assert p.risk_through == pytest.approx(1.2) and p.risk_gain == pytest.approx(1.2) and p.share_of_risk_min == 1.0 and p.flow_through == 90 and p.share_of_flow_min == 1.0
    assert p.movement_rank == 1 and p.nearest_movement_rank == 1 and p.nearest_movement_km == 0 and p.main_sources == "Bunia (100 %)" and p.share_from_flagged_population == 0
    assert (p.zs_name, p.as_name, p.value_nature) == ("Rwampara", "Aire 2", "estimee")
    assert rapport["zones"]["with_recent_cases"] == 1 and rapport["zones"]["with_recent_cases_without_population"] == [] and rapport["zones"]["share_of_risk_from_flagged_population"] == 0
    assert rapport["zones"]["main_sources"] == [{"zs_id": "Z1", "zs_name": "Bunia", "share_of_risk": 1.0, "population_flagged": False}]
    assert rapport["milestones"] == [] and rapport["window"]["window_weeks"] == 4 and list(rapport["geometry"]) == ["1"]      # moins de 5 points : aucun palier
    # population « à vérifier » : la part du flux à risque qui en dépend est écrite ; zone touchée sans population : écartée, listée, son flux compté à part
    _risque(epi, [("Z1", "Bunia", 3.0, 150.0, "a_verifier"), ("Z2", "Rwampara", 2.0, np.nan, None)])
    rapport = R.run(settings, {"siting": {"max_points": 5}})
    z = rapport["zones"]
    assert z["share_of_risk_from_flagged_population"] == 1.0 and z["flagged_population_zones_with_cases"] == ["Bunia"] and z["with_recent_cases_without_population"] == ["Rwampara"]
    assert z["published_flow_from_zones_without_pressure"] == 50.0 and rapport["volumes"]["risk_total"] == pytest.approx(2.0)
    assert pd.read_csv(settings.processed / "surveillance" / "proposed_sites_epi.csv").iloc[0].share_from_flagged_population == 1.0
    # aucune zone touchée : rien à peser, le module le dit au lieu d'écrire un classement vide
    _risque(epi, [("Z1", "Bunia", 0.0, 150.0, None), ("Z2", "Rwampara", 0.0, 50.0, None)])
    with pytest.raises(S.SitingError, match="rien à peser"):
        R.run(settings, {})
    # export vers la page
    _risque(epi, [("Z1", "Bunia", 3.0, 150.0, None), ("Z2", "Rwampara", 0.0, 50.0, None)])
    R.run(settings, {"siting": {"max_points": 5}})
    d = E.build(settings, registre)
    s = d["siting_epi"]
    ligne = dict(zip(s["columns"], s["sites"][0]))
    assert ligne["rank"] == 1 and ligne["zs_id"] == "Z2" and ligne["risk_through"] == pytest.approx(1.2) and ligne["movement_rank"] == 1 and ligne["main_sources"] == "Bunia (100 %)"
    assert s["volumes"]["risk_routed"] == pytest.approx(1.2) and s["zones"]["with_recent_cases"] == 1 and "Emplacements pesés par l'épidémiologie" in [r[0] for r in d["runs"]]
    # page : sous-bouton de l'onglet Risque, couches cochables, tableau
    import shutil
    import subprocess
    from pathlib import Path
    if shutil.which("node") is None:
        return
    racine = Path(__file__).resolve().parents[1]
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    q = b["placer"]
    assert b["defauts"] == [] and q["calcule"] is True and q["nb"] == 1 and q["risque"] == pytest.approx(100.0) and q["flux"] == pytest.approx(100.0)
    assert q["canevas"] is False and q["note"].startswith("Limites des zones de santé non disponibles")       # projet d'essai sans limites de zones : la carte est remplacée par sa note ; elle est vérifiée sur les données réelles
    assert q["sousBoutons"] == ["Indices de risque*", "Où placer les points de contrôle"]
    assert q["titres"][1] == "Emplacements proposés d'après le mouvement et la situation épidémiologique" and q["lignes"] == 1
    assert dict(q["cartes"])["Flux à risque capté par 1 points, au moins"] == "100,0 %" and dict(q["cartes"])["Zones avec cas confirmés récents"] == "1"
    assert dict(q["cartes"])["Flux à risque capté par les points du mouvement seul"] == "Non calculé pour ce nombre de points"          # moins de 5 points : aucun palier de comparaison, rien n'est inventé
    # quatre couches cochées par défaut, la cinquième au choix ; l'état « aucune » décoche tout
    assert q["couches"] == ["cas*", "reseau*", "existants*", "epi*", "mouvement"] and q["choisies"] == ["cas", "reseau*", "existants", "epi", "mouvement*"] and q["aucune"] == ["cas", "reseau", "existants", "epi", "mouvement"]
    assert q["entetes"][:6] == ["Rang", "Zone de santé", "Aire de santé", "Village le plus proche", "Flux à risque capté, cumul (%)", "Flux total capté, cumul (%)"]
    assert q["premiere"][:6] == ["1", "Rwampara", "Aire 2", "En face", "100,0", "100,0"] and "Bunia (100 %)" in q["premiere"] and "rang 1" in q["premiere"]
