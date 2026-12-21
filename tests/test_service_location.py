"""Emplacements proposés : captage sans double compte, bornes, position sur le tronçon, repères ; chaîne complète sur le projet d'essai."""
import json

import numpy as np
import pandas as pd
import pytest

from src.surveillance import service_location as S


def test_choix_pas_a_pas_sans_double_compte():
    # trois paires de zones (flux 100, 60, 40) ; quatre arêtes. L'arête 0 voit passer toute la paire 0 et la moitié de la paire 1 ;
    # l'arête 1 voit les mêmes voyageurs de la paire 0 (même route) ; l'arête 2 l'autre moitié de la paire 1 ; l'arête 3 la paire 2, reliée à 80 %.
    paire = np.array([0, 1, 0, 1, 2])
    arete = np.array([0, 0, 1, 2, 3])
    part = np.array([1.0, 0.5, 1.0, 0.5, 0.8])
    flux, relie = np.array([100.0, 60.0, 40.0]), np.array([1.0, 1.0, 0.8])
    r = S.greedy_capture(paire, arete, part, flux, relie, 4, 10)
    assert [x["chain"] for x in r] == [0, 3]                             # 130, puis 32 ; les arêtes 1 et 2 n'ajoutent rien au minimum certain
    assert [x["gain"] for x in r] == pytest.approx([130.0, 32.0]) and r[1]["captured_min"] == pytest.approx(162.0) and r[1]["captured_max"] == pytest.approx(162.0)
    assert len(S.greedy_capture(paire, arete, part, flux, relie, 4, 1)) == 1
    # deux arêtes qui portent chacune la moitié d'une paire : le minimum compte la meilleure, le maximum la somme plafonnée à la part reliée
    r = S.greedy_capture(np.array([0, 0]), np.array([0, 1]), np.array([0.5, 0.4]), np.array([200.0]), np.array([0.8]), 2, 5)
    assert [x["chain"] for x in r] == [0] and r[0]["captured_min"] == pytest.approx(100.0) and r[0]["captured_max"] == pytest.approx(100.0)
    assert S.greedy_capture(np.array([0]), np.array([0]), np.array([0.0]), np.array([50.0]), np.array([0.0]), 1, 3) == []      # rien à capter : aucune proposition


def test_milieu_de_trace_et_distances():
    x, y = S.midpoint(np.array([0.0, 0.01, 0.03]), np.array([0.0, 0.0, 0.0]))
    assert x == pytest.approx(0.015, abs=1e-6) and y == 0                 # mi-longueur, sur le second segment
    assert S.midpoint(np.array([1.0]), np.array([2.0])) == (1.0, 2.0) and S.midpoint(np.array([1.0, 1.0]), np.array([2.0, 2.0])) == (1.0, 2.0)
    d = S.distances_km(0.0, 0.0, np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    assert d[0] == 0 and d[1] == pytest.approx(111.195, abs=0.01) and d[2] == pytest.approx(111.195, abs=0.01)


def test_des_itineraires_aux_emplacements(tmp_path):
    """Projet d'essai à deux zones : une seule paire (150), dont 60 % des couples de villages sont reliés ; le tronçon commun aux deux routes capte tout le flux porté."""
    pytest.importorskip("scipy")
    from src.mobility import flow_assignment as F
    from src.monitoring import dashboard_export as E
    from tests.test_flow_assignment import _chaine_complete
    settings, registre = _chaine_complete(tmp_path)
    with pytest.raises(S.SitingError, match="pair_flows.npz"):
        S.run(settings, {})
    F.run(settings, {"flow_assignment": {"processes": 1, "min_edges_for_median": 1}})
    d = E.build(settings, registre)
    assert d["siting"] is None and {m[1]: m[2] for m in d["modules"]}["Planification de la surveillance"].startswith("À lancer : python -m src.surveillance.service_location")
    # un point existant avec coordonnées, un autre sans, un troisième hors des zones suivies
    surveillance = settings.processed / "surveillance"
    surveillance.mkdir(parents=True)
    pd.DataFrame({"province_name": ["Ituri"] * 3, "name": ["Barrière Nord", "Sans position", "Ailleurs"], "nature": ["PoC", "PoC", "PoE"], "status": [True, False, True],
                  "lon": [0.019, None, 5.0], "lat": [0.014, None, 5.0], "in_study_area": [True, True, True], "position_check": ["dans la zone déclarée", None, "hors des zones suivies"]}).to_csv(
        surveillance / "control_points_registry.csv", index=False)
    rapport = S.run(settings, {"siting": {"max_points": 5}})
    t = pd.read_csv(surveillance / "proposed_sites.csv")
    assert len(t) == 1 and rapport["points"] == 1 and rapport["volumes"] == {"published": 150.0, "routed": 90.0, "routed_share": 0.6}      # un seul point suffit : les suivants n'ajoutent rien
    p = t.iloc[0]
    assert p.flow_through == 90 and p.captured_gain == 90 and p.share_of_routed_min == 1.0 and p.share_of_routed_max == 1.0 and p.share_of_published_min == 0.6
    assert (p.zs_name, p.as_name, p.road_class, p.province_name) == ("Rwampara", "Aire 2", "track", "Ituri")
    assert p.lon == pytest.approx(0.019, abs=1e-4) and p.lat == pytest.approx(0.005, abs=1e-5)                # milieu du tronçon R2 (0,010 à 0,028)
    assert p.nearest_village == "En face" and p.nearest_village_km == pytest.approx(0.67, abs=0.02)
    assert p.nearest_existing_point == "Barrière Nord" and p.nearest_existing_km == pytest.approx(1.0, abs=0.05) and rapport["existing_points_located"] == 1
    assert p.main_exchanges == "Bunia – Rwampara (90)" and p.value_nature == "estimee"
    assert list(rapport["geometry"]) == ["1"] and len(rapport["geometry"]["1"]) == 1 and rapport["milestones"] == []          # moins de 5 points : aucun palier
    d = E.build(settings, registre)
    s = d["siting"]
    ligne = dict(zip(s["columns"], s["sites"][0]))
    assert ligne["rank"] == 1 and ligne["zs_id"] == "Z2" and ligne["nearest_existing_activated"] is True and ligne["captured_cumulative_min"] == 90.0 and s["volumes"]["routed"] == 90.0
    assert {m[1]: m[2] for m in d["modules"]}["Planification de la surveillance"].startswith("Emplacements proposés d'après les flux : 1 points classés")
    assert json.loads((surveillance / "proposed_sites_report.json").read_text(encoding="utf-8"))["input"]["pairs_with_route"] == 1
    # « Points de contrôle proposés » : sous-bouton de l'onglet Points de contrôle depuis le 21/12 (déplacé de l'onglet Zones carrefours) ; mêmes indicateurs, même carte, même tableau
    import shutil
    import subprocess
    from pathlib import Path
    if shutil.which("node") is None:
        return
    racine = Path(__file__).resolve().parents[1]
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    h = b["pointsProposes"]
    assert b["defauts"] == [] and h["calcule"] is True and h["nb"] == 1 and h["bas"] == pytest.approx(100.0) and h["haut"] == pytest.approx(100.0)
    assert h["boutonsDefaut"] == ["Points existants*", "Points de contrôle proposés"] and h["boutons"] == ["Points existants", "Points de contrôle proposés*"]      # la vue des zones carrefours reste celle par défaut
    assert h["titres"] == ["Carte des emplacements proposés", "Tableau des emplacements proposés"]
    assert dict(h["cartes"])["Capté par 1 points, au moins"] == "100,0 %" and dict(h["cartes"])["Flux porté sur le réseau"] == "90"
    assert "emplacements/emplacementsproposescarteettableau" in b["blocs"]["pages"]                   # le bloc reste aussi dans l'onglet Points de contrôle
