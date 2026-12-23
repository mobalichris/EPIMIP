"""Indices de risque : chaque dimension vérifiée à la main, manquants jamais remplacés par zéro, indice combiné seulement si ses poids sont fixés, sensibilité aux poids."""
import json

import numpy as np
import pandas as pd
import pytest

from src.epidemiology import risk_index as R
from src.utils.config import build_settings


def test_semaines_completes():
    semaines = ["2026-11-30", "2026-12-07", "2026-12-14"]
    assert R.complete_weeks(semaines, "2026-12-16") == ["2026-11-30", "2026-12-07"]                    # la semaine du 14 s'achève le 20 : incomplète
    assert R.complete_weeks(semaines, "2026-12-20") == semaines and R.complete_weeks(semaines, "2026-12-05") == []


def test_note_par_rang():
    note = R.rank_score(np.array([0.0, 5.0, np.nan, 1.0, 5.0, 20.0]))
    assert note[0] == 0 and np.isnan(note[2])                                                          # nul vaut 0 ; manquant reste manquant
    assert note[[1, 3, 4, 5]].tolist() == [62.5, 25.0, 62.5, 100.0]                                    # ex æquo au rang moyen (2,5 sur 4)
    assert np.isnan(R.rank_score(np.array([np.nan, np.nan]))).all() and R.rank_score(np.array([0.0, 0.0])).tolist() == [0, 0]


def test_tendance_sans_seuil():
    assert [R.trend(a, b) for a, b in ((0, 0), (3, 0), (0, 3), (4, 3), (3, 4), (3, 3))] == ["aucun cas", "nouveau foyer", "plus de cas", "hausse", "baisse", "stable"]
    assert R.trend(3, 0, 5) == "reprise" and R.trend(3, 0, 0) == "nouveau foyer"                       # des cas plus anciens : ce n'est pas un nouveau foyer
    assert R.trend(0, 0, 5) == "aucun cas" and R.trend(4, 3, 5) == "hausse"


def test_pression_d_importation():
    f = np.array([[0.0, 100.0, 10.0], [50.0, 0.0, 0.0], [0.0, 30.0, 0.0]])                            # f[j, i] : de j vers i
    r = R.importation_pressure(f, np.array([0.01, 0.0, np.nan]))
    assert r["value"].tolist() == [0.0, 1.0, 0.1] and r["flow_in"].tolist() == [50.0, 130.0, 10.0]
    assert r["flow_unknown"].tolist() == [0.0, 30.0, 0.0]                                              # flux venant d'une zone dont la pression est inconnue : compté à part, pas à zéro
    assert r["contributions"][0].tolist() == [0.0, 1.0, 0.1] and r["contributions"][2].sum() == 0


def test_nombre_effectif_de_destinations():
    assert R.diversity(np.array([0.0, 10.0, 0.0])) == pytest.approx(1.0) and R.diversity(np.array([5.0, 5.0, 5.0, 5.0])) == pytest.approx(4.0)
    assert R.diversity(np.zeros(3)) == 0 and 1 < R.diversity(np.array([90.0, 10.0])) < 2


def test_grille_de_poids_et_indice_combine():
    g = R.weight_grid(0.1)
    assert len(g) == 66 and g.sum(axis=1) == pytest.approx(np.ones(66)) and g.min() == 0 and [1.0, 0.0, 0.0] in g.tolist()
    assert len(R.weight_grid(0.5)) == 6
    with pytest.raises(R.RiskError, match="diviser 1"):
        R.weight_grid(0.3)
    notes = np.array([[100.0, 0.0, 50.0], [0.0, 100.0, 100.0], [30.0, np.nan, 0.0]])
    assert R.combined(notes, [1, 1, 1])[:2] == pytest.approx([50.0, 200 / 3]) and np.isnan(R.combined(notes, [1, 1, 1])[2])     # une note manque : pas d'indice
    assert R.combined(notes, [2, 0, 1]) == pytest.approx([250 / 3, 100 / 3, 20.0])                    # dimension à poids nul : sa note manquante ne bloque pas
    for poids in ([0, 0, 0], [1, -1, 1]):
        with pytest.raises(R.RiskError, match="poids"):
            R.combined(notes, poids)


def test_sensibilite_aux_poids():
    notes = np.array([[100.0, 0.0, 50.0], [0.0, 100.0, 100.0], [100 / 3, 0.0, 0.0], [10.0, np.nan, 5.0]])
    s = R.sensitivity(notes, 0.5, 1)
    # jeux de poids (local, importation, diffusion) : 001, 0½½, 010, ½0½, ½½0, 100
    assert s["weight_sets"] == 6 and s["rank_best"][:3].tolist() == [1, 1, 2] and s["rank_worst"][:3].tolist() == [2, 3, 3]
    assert s["high_share"][:3] == pytest.approx([3 / 6, 4 / 6, 0.0])
    assert np.isnan([s["rank_best"][3], s["rank_worst"][3], s["high_share"][3]]).all()                 # zone sans les trois notes : non classée


def test_groupe_eleve():
    drapeaux, n = R.high_flags(np.array([5.0, np.nan, 0.0, 9.0, 1.0, 0.0]), 0.2)
    assert n == 1 and drapeaux.tolist() == [False, False, False, True, False, False]
    drapeaux, n = R.high_flags(np.array([0.0, 0.0, 0.0, 0.0, 2.0]), 0.6)
    assert n == 3 and drapeaux.tolist() == [False, False, False, False, True]                          # une valeur nulle n'est jamais « élevée »
    assert R.high_flags(np.array([np.nan, np.nan]), 0.2)[0].tolist() == [False, False]


def _projet(racine, poids="egaux", fenetre=2):
    """Cinq zones : Bunia, Nizi, Beni (population à vérifier), Oicha (dans la matrice, sans flux publié), Mambasa (absente de la matrice)."""
    p = racine / "data/processed"
    for d in ("mobility", "population", "epidemiology"):
        (p / d).mkdir(parents=True)
    pd.DataFrame({"zs_id": ["Z1", "Z2", "Z3", "Z4", "Z5"], "zs_name": ["Bunia", "Nizi", "Beni", "Oicha", "Mambasa"], "province_name": ["Ituri", "Ituri", "Nord-Kivu", "Nord-Kivu", "Ituri"],
                  "population": [100000.0, 50000.0, 80000.0, 40000.0, 60000.0], "plausibility": ["aucun_signalement", "aucun_signalement", "a_verifier", "aucun_signalement", "aucun_signalement"]}
                 ).to_csv(p / "population/population_zones.csv", index=False)
    pd.DataFrame({"as_id": ["A1", "A2", "A3"], "population": [20000.0, 30000.0, None]}).to_csv(p / "population/population_areas.csv", index=False)

    def ligne(o, d, flux, nature, fichier="outflow_202604.csv"):
        return {"source_file": fichier, "origin_zs_id": o, "destination_zs_id": d, "flow": flux, "value_nature": nature}
    pd.DataFrame([ligne("Z1", "Z2", 120.0, "observee"), ligne("Z2", "Z1", 150.0, "observee"), ligne("Z2", "Z3", 40.0, "observee"), ligne("Z3", "Z1", None, "non_publie"),
                  ligne("Z1", "ZX", 30.0, "observee"), ligne("Z1", "Z1", 900.0, "observee"), ligne("Z4", "Z1", None, "non_publie"), ligne("Z1", "Z4", 0.0, "nul"),
                  ligne("Z5", "Z1", 999.0, "observee", "inflow.csv")]).to_csv(p / "mobility/observed_flows.csv", index=False)
    (p / "mobility/observed_flows_report.json").write_text(json.dumps({"reference": {"file": "outflow_202604.csv", "period_label": "essai"}, "provider": "essai", "orientation": {"status": "declaree"}}),
                                                           encoding="utf-8")
    # semaines : S1 = 5 janv., S2 = 12, S3 = 19, S4 = 26 (complètes), S5 = 2 févr. (incomplète : fichier daté du mercredi 4 février) ; aucune ligne en S2 pour Bunia ni Nizi
    s = ["2026-01-05", "2026-01-12", "2026-01-19", "2026-01-26", "2026-02-02"]
    cas = [("Z1", s[2], 5, 3), ("Z1", s[3], 9, 7), ("Z1", s[4], 60, 50), ("Z2", s[0], 6, 4), ("Z2", s[3], 2, 0), ("Z3", s[1], 2, 2), ("Z3", s[2], 4, 2), ("Z5", s[3], 3, 3), ("ZX", s[3], 8, 8)]
    pd.DataFrame(cas, columns=["zs_id", "week_start", "alerts", "cases"]).to_csv(p / "epidemiology/cases_by_zone_week.csv", index=False)
    aires = [("Z1", "A1", "Aire 1", s[2], 5, 3), ("Z1", "A1", "Aire 1", s[3], 9, 7), ("Z1", "A2", "Aire 2", s[4], 60, 50), ("Z2", "A3", "Aire 3", s[0], 6, 4), ("Z2", None, None, s[3], 2, 0)]
    pd.DataFrame(aires, columns=["zs_id", "as_id", "as_name", "week_start", "alerts", "cases"]).to_csv(p / "epidemiology/cases_by_area_week.csv", index=False)
    (p / "epidemiology/epidemiology_report.json").write_text(json.dumps({"file": {"date_in_name": "2026-02-04"}}), encoding="utf-8")
    bloc = {"window_weeks": {"value": fenetre, "status": "convention"}, "high_class_share": {"value": 0.2}, "sensitivity_step": 0.5,
            "weights": {"local": 1, "importation": 1, "diffusion": 1} if poids == "egaux" else poids, "status": "par_defaut_a_confirmer"}
    return build_settings({}, racine), {"risk_index": bloc}


def test_des_fichiers_aux_indices(tmp_path):
    settings, parametres = _projet(tmp_path)
    rapport = R.run(settings, parametres)
    t = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_by_zone.csv").set_index("zs_name")
    assert rapport["recent_weeks"] == ["2026-01-19", "2026-01-26"] and rapport["previous_weeks"] == ["2026-01-05", "2026-01-12"] and rapport["data_date"] == "2026-02-04"
    # 1. risque local : la semaine incomplète (50 cas à Bunia) n'est pas comptée
    assert t.cases_recent.to_dict() == {"Bunia": 10, "Mambasa": 3, "Nizi": 0, "Beni": 2, "Oicha": 0} and t.loc["Nizi", "cases_previous"] == 4
    assert t.trend.to_dict() == {"Bunia": "nouveau foyer", "Mambasa": "nouveau foyer", "Nizi": "plus de cas", "Beni": "stable", "Oicha": "aucun cas"}
    assert t.incidence_per_100k.to_dict() == pytest.approx({"Bunia": 10.0, "Mambasa": 5.0, "Nizi": 0.0, "Beni": 2.5, "Oicha": 0.0})
    assert t.score_local.to_dict() == pytest.approx({"Bunia": 100.0, "Mambasa": 200 / 3, "Nizi": 0.0, "Beni": 100 / 3, "Oicha": 0.0})
    assert t.alerts_recent.to_dict() == {"Bunia": 14, "Mambasa": 3, "Nizi": 2, "Beni": 4, "Oicha": 0}
    # 2. pression d'importation : Nizi reçoit 120 de Bunia (10 cas pour 100 000 habitants) ; Bunia reçoit 150 de Nizi, sans cas récent
    assert t.loc["Nizi", "importation_pressure"] == pytest.approx(120 * 10 / 100000) and t.loc["Bunia", "importation_pressure"] == 0 and t.loc["Beni", "importation_pressure"] == 0
    assert t.loc["Nizi", "inflow_from_affected_zones"] == 120 and t.loc["Bunia", "inflow_from_affected_zones"] == 0 and t.loc["Nizi", "importation_share_from_flagged_origins"] == 0
    # 3. potentiel de diffusion : flux sortants publiés vers les zones suivies (ni la diagonale, ni la zone hors périmètre, ni l'autre matrice)
    assert t.outflow[["Bunia", "Nizi", "Beni"]].tolist() == [120, 190, 0] and t.destinations[["Bunia", "Nizi", "Beni"]].tolist() == [1, 2, 0]
    assert t.loc["Nizi", "outflow_to_affected_zones"] == 190 and t.loc["Bunia", "outflow_to_affected_zones"] == 0 and t.loc["Bunia", "exportation_pressure"] == pytest.approx(0.012)
    assert t.loc["Nizi", "effective_destinations"] == pytest.approx(np.exp(-(150 / 190 * np.log(150 / 190) + 40 / 190 * np.log(40 / 190))))
    assert t.score_importation[["Bunia", "Nizi", "Beni"]].tolist() == [0, 100, 0] and t.score_diffusion[["Bunia", "Nizi", "Beni"]].tolist() == [50, 100, 0]
    # zones sans mobilité connue : manquant, jamais zéro, et pas d'indice combiné
    manquantes = ["importation_pressure", "outflow", "destinations", "effective_destinations", "exportation_pressure", "score_importation", "score_diffusion", "risk_index", "risk_rank", "rank_best"]
    assert t.loc[["Oicha", "Mambasa"], manquantes].isna().all().all() and t.loc["Mambasa", "score_local"] == pytest.approx(200 / 3)
    assert t.loc["Oicha", "missing_reason"] == "aucun flux publié avec une autre zone suivie" and t.loc["Mambasa", "missing_reason"] == "zone absente de la matrice de mobilité"
    assert t.pagerank.isna().all() and t.activated_control_points.isna().all()                         # centralités et registre non fournis : manquants
    # indice combiné (poids égaux), classement, groupes
    assert t.risk_index[["Bunia", "Nizi", "Beni"]].tolist() == pytest.approx([50.0, 200 / 3, 100 / 9]) and t.risk_rank[["Bunia", "Nizi", "Beni"]].tolist() == [2, 1, 3]
    assert t.index[t.high_local].tolist() == ["Bunia"] and t.index[t.high_importation].tolist() == ["Nizi"] and t.index[t.high_diffusion].tolist() == ["Nizi"] and t.index[t.high_combined].tolist() == ["Nizi"]
    assert t.index[t.strengthen_surveillance].tolist() == ["Nizi"]                                     # exposée à Bunia, aucun cas confirmé sur la fenêtre
    assert t.rank_best[["Bunia", "Nizi", "Beni"]].tolist() == [1, 1, 2] and t.rank_worst[["Bunia", "Nizi", "Beni"]].tolist() == [2, 3, 3]
    assert t.high_share_across_weights[["Bunia", "Nizi", "Beni"]].tolist() == pytest.approx([3 / 6, 4 / 6, 0])
    assert t.loc["Beni", "population_flag"] == "a_verifier" and t.population_flag.notna().sum() == 1 and (t.value_nature == "calculee").all()
    tot = rapport["totals"]
    assert (tot["zones"], tot["cases_recent"], tot["cases_previous"], tot["zones_with_recent_cases"], tot["zones_with_new_outbreak"], tot["zones_ranked"]) == (5, 15, 6, 3, 2, 3)
    assert (tot["zones_absent_from_matrix"], tot["zones_without_published_link"], tot["zones_population_flagged"], tot["zones_silent"], tot["strengthen_surveillance"]) == (1, 1, 1, 1, 1)
    assert rapport["weights"] == {"local": 1.0, "importation": 1.0, "diffusion": 1.0} and rapport["weights_status"] == "par_defaut_a_confirmer" and rapport["sensitivity"] == {"step": 0.5, "weight_sets": 6, "high_group_size": 1}
    assert rapport["mobility_matrix"]["published_links"] == 3 and rapport["mobility_matrix"]["published_total"] == 310 and rapport["window_weeks_status"] == "convention"
    # d'où vient la pression
    o = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_importation_origins.csv")
    assert o[["destination_zs_id", "origin_zs_id", "flow", "origin_cases_recent"]].values.tolist() == [["Z2", "Z1", 120.0, 10.0]] and o.contribution[0] == pytest.approx(0.012)
    # évolution : une valeur par semaine complète à partir de la deuxième
    s = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_series_by_zone_week.csv")
    assert len(s) == 15 and sorted(s.window_end_week.unique()) == ["2026-01-12", "2026-01-19", "2026-01-26"]
    assert s[s.zs_id == "Z1"].cases_window.tolist() == [0, 3, 10] and s[s.zs_id == "Z2"].importation_pressure.tolist() == pytest.approx([0, 0.0036, 0.012])
    assert s[s.zs_id == "Z5"].importation_pressure.isna().all() and s[s.zs_id == "Z5"].cases_window.tolist() == [0, 0, 3]
    # aires : risque local seulement ; l'aire sans population garde une incidence manquante ; l'aire vue seulement en semaine incomplète et la ligne sans aire sont écartées
    a = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_by_area.csv").set_index("as_id")
    assert a.index.tolist() == ["A1", "A3"] and a.loc["A1", ["cases_recent", "cases_previous", "alerts_recent"]].tolist() == [10, 0, 14] and a.loc["A1", "incidence_per_100k"] == pytest.approx(50.0)
    assert a.loc["A3", "cases_previous"] == 4 and np.isnan(a.loc["A3", "incidence_per_100k"]) and a.trend.tolist() == ["nouveau foyer", "plus de cas"]


def test_reprise_n_est_pas_un_nouveau_foyer(tmp_path):
    """Fenêtre d'une semaine : S4 récente, S3 précédente, S1 et S2 antérieures. Nizi a eu 4 cas en S1, aucun en S3, 1 en S4 : reprise. Mambasa n'en avait jamais eu : nouveau foyer."""
    settings, parametres = _projet(tmp_path, fenetre=1)
    fichier = tmp_path / "data/processed/epidemiology/cases_by_zone_week.csv"
    cas = pd.read_csv(fichier)
    cas.loc[(cas.zs_id == "Z2") & (cas.week_start == "2026-01-26"), "cases"] = 1
    cas.to_csv(fichier, index=False)
    aires = tmp_path / "data/processed/epidemiology/cases_by_area_week.csv"
    a = pd.read_csv(aires)
    a = pd.concat([a, pd.DataFrame([{"zs_id": "Z2", "as_id": "A3", "as_name": "Aire 3", "week_start": "2026-01-26", "alerts": 2, "cases": 1}])], ignore_index=True)
    a.to_csv(aires, index=False)
    rapport = R.run(settings, parametres)
    t = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_by_zone.csv").set_index("zs_name")
    assert t.trend.to_dict() == {"Bunia": "hausse", "Mambasa": "nouveau foyer", "Nizi": "reprise", "Beni": "plus de cas", "Oicha": "aucun cas"}
    assert t.cases_earlier.to_dict() == {"Bunia": 0, "Mambasa": 0, "Nizi": 4, "Beni": 2, "Oicha": 0} and t.loc["Bunia", ["cases_recent", "cases_previous"]].tolist() == [7, 3]
    assert rapport["totals"]["zones_with_new_outbreak"] == 1 and rapport["totals"]["zones_with_resurgence"] == 1 and rapport["recent_weeks"] == ["2026-01-26"]
    z = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_by_area.csv").set_index("as_id")
    assert z.loc["A3", ["cases_recent", "cases_previous", "cases_earlier", "trend"]].tolist() == [1, 0, 4, "reprise"] and z.loc["A1", "trend"] == "hausse"


def test_sans_poids_pas_d_indice_combine(tmp_path):
    settings, parametres = _projet(tmp_path, poids=None)
    rapport = R.run(settings, parametres)
    t = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_by_zone.csv").set_index("zs_name")
    assert rapport["weights"] is None and rapport["weights_status"] == "non_fixes" and rapport["totals"]["zones_ranked"] == 0 and rapport["totals"]["high_combined"] == 0
    assert t.risk_index.isna().all() and t.risk_rank.isna().all() and not t.high_combined.any()
    assert t.score_local.notna().all() and t.loc["Nizi", "score_importation"] == 100 and t.loc["Nizi", "rank_best"] == 1      # les dimensions et la sensibilité restent calculées
    # poids inégaux : l'ordre change
    settings, parametres = _projet(tmp_path / "local", poids={"local": 3, "importation": 0, "diffusion": 1})
    R.run(settings, parametres)
    t = pd.read_csv(tmp_path / "local/data/processed/epidemiology/risk_by_zone.csv").set_index("zs_name")
    assert t.risk_index[["Bunia", "Nizi", "Beni"]].tolist() == pytest.approx([87.5, 25.0, 25.0]) and t.risk_rank[["Bunia", "Nizi", "Beni"]].tolist() == [1, 2, 2]


def test_entrees_absentes_et_reglages_invalides(tmp_path):
    settings, parametres = _projet(tmp_path, fenetre=3)
    with pytest.raises(R.RiskError, match="au moins 6 semaines complètes"):
        R.run(settings, parametres)
    with pytest.raises(R.RiskError, match="dimensions inconnues"):
        R.run(settings, {"risk_index": {"window_weeks": 2, "weights": {"local": 1, "meteo": 1}}})
    with pytest.raises(R.RiskError, match="high_class_share"):
        R.run(settings, {"risk_index": {"window_weeks": 2, "high_class_share": 1.5}})
    (settings.processed / "mobility" / "observed_flows.csv").unlink()
    with pytest.raises(R.RiskError, match="observed_flows.csv"):
        R.run(settings, parametres)


def _projet_tableau_de_bord(racine, population_nizi=None):
    """Projet d'essai du tableau de bord (Bunia, Nizi, Beni dans les provinces suivies ; Gombe hors de celles-ci), complété par les flux importés. Nizi n'a pas de population, sauf si elle est donnée."""
    from tests.test_dashboard import _projet as projet
    settings, registre = projet(racine)
    if population_nizi is not None:
        fichier = racine / "data/processed/population/population_zones.csv"
        zones = pd.read_csv(fichier)
        zones.loc[zones.zs_id == "Z2", "population"] = population_nizi
        zones.to_csv(fichier, index=False)
    m = racine / "data/processed/mobility"
    m.mkdir(parents=True, exist_ok=True)
    ref = "flowminder__outflow_202604__static.matrix.csv"
    pd.DataFrame([{"source_file": ref, "origin_zs_id": o, "destination_zs_id": d, "flow": f, "value_nature": "observee"}
                  for o, d, f in (("Z1", "Z2", 150.0), ("Z2", "Z1", 120.0), ("Z2", "Z3", 40.0), ("Z3", "Z2", 15.0), ("Z1", "K1", 16.0), ("K1", "Z1", 30.0))]).to_csv(m / "observed_flows.csv", index=False)
    (m / "observed_flows_report.json").write_text(json.dumps({"generated_at": "2026-12-16T20:00:00+02:00", "provider": "essai", "reference": {"file": ref, "period_label": "essai (avril 2026)"},
                                                             "orientation": {"status": "declaree"}, "files": {ref: {"orientation": "row_origin", "orientation_status": "declaree", "reference": True}}}), encoding="utf-8")
    return settings, registre


PARAMETRES = {"risk_index": {"window_weeks": {"value": 4, "status": "convention"}, "high_class_share": {"value": 0.2}, "sensitivity_step": 0.5,
                             "weights": {"local": 1, "importation": 1, "diffusion": 1}, "status": "par_defaut_a_confirmer"}}


def test_origine_touchee_sans_population_laisse_la_pression_manquante(tmp_path):
    """Nizi a des cas récents mais pas de population : sa pression est inconnue, donc la pression d'importation de ses destinations (Bunia, Beni) reste manquante, jamais ramenée à zéro."""
    from src.monitoring import dashboard_data as D, dashboard_export as E
    settings, registre = _projet_tableau_de_bord(tmp_path)
    d = E.build(settings, registre)
    assert d["risk"] is None and {m[1]: m[2] for m in d["modules"]}["Indices de risque"] == "À lancer : python -m src.epidemiology.risk_index"      # cas et flux importés : il ne reste qu'à lancer le calcul
    rapport = R.run(settings, PARAMETRES)
    t = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_by_zone.csv").set_index("zs_name")
    assert rapport["recent_weeks"] == ["2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07"] and t.cases_recent.to_dict() == {"Bunia": 16, "Nizi": 4, "Beni": 20, "Gombe": 0}
    assert np.isnan(t.loc["Nizi", "incidence_per_100k"]) and np.isnan(t.loc[["Bunia", "Beni"], "importation_pressure"]).all()
    assert t.loc["Nizi", "importation_pressure"] == pytest.approx(150 * 16 / 1000 + 15 * 20 / 3000) and t.loc["Gombe", "importation_pressure"] == pytest.approx(16 * 16 / 1000)
    assert t.loc["Bunia", "missing_reason"] == "une zone d'origine touchée n'a pas de population connue" and t.loc["Nizi", "missing_reason"] == "population manquante"
    assert t.loc[["Bunia", "Nizi", "Beni"], "risk_index"].isna().all() and rapport["totals"]["zones_importation_incomplete"] == 2 and rapport["totals"]["zones_ranked"] == 1
    assert rapport["totals"]["areas"] == 0 and not (tmp_path / "data/processed/epidemiology/risk_by_area.csv").exists()      # fichier des aires sans identifiant d'aire : pas de tableau par aire
    s = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_series_by_zone_week.csv")
    assert s[s.zs_id == "Z1"].importation_pressure.isna().all() and s[s.zs_id == "Z2"].importation_pressure.notna().all()
    bloc = E.risk_block(D.load_tables(tmp_path), ["Ituri", "Nord-Kivu"])
    z = {l[0]: dict(zip(bloc["columns"], l)) for l in bloc["zones"]}
    assert set(z) == {"Z1", "Z2", "Z3"} and z["Z1"]["importation_pressure"] is None and z["Z1"]["risk_index"] is None and z["Z2"]["incidence_per_100k"] is None      # null dans la page, pas zéro
    assert bloc["origins"] == {"Z2": [["Z1", 150.0, 16.0, 2.4, False], ["Z3", 15.0, 20.0, 0.1, False]]} and bloc["areas"] == []


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="Node.js absent : la page se vérifie dans le navigateur")
def test_des_indices_au_tableau_de_bord(tmp_path):
    """Chaîne complète : cas, population et flux -> indices -> données de la page -> onglet Risque rendu par Node, dans toutes ses vues."""
    import subprocess
    from pathlib import Path
    from src.monitoring import dashboard_export as E
    racine = Path(__file__).resolve().parents[1]
    settings, registre = _projet_tableau_de_bord(tmp_path, population_nizi=2000.0)
    rapport = R.run(settings, PARAMETRES)
    t = pd.read_csv(tmp_path / "data/processed/epidemiology/risk_by_zone.csv").set_index("zs_name")
    assert t.incidence_per_100k.to_dict() == pytest.approx({"Bunia": 1600.0, "Nizi": 200.0, "Beni": 2000 / 3, "Gombe": 0.0})
    assert t.importation_pressure.to_dict() == pytest.approx({"Bunia": 120 * 4 / 2000, "Nizi": 2.5, "Beni": 40 * 4 / 2000, "Gombe": 0.256})
    assert t.outflow.to_dict() == {"Bunia": 166, "Nizi": 160, "Beni": 15, "Gombe": 30}
    assert t.risk_index.to_dict() == pytest.approx({"Bunia": 250 / 3, "Nizi": (100 / 3 + 100 + 75) / 3, "Beni": (200 / 3 + 25 + 25) / 3, "Gombe": 125 / 3})
    assert t.risk_rank.to_dict() == {"Bunia": 1, "Nizi": 2, "Beni": 4, "Gombe": 3} and t.trend.to_dict() == {"Bunia": "hausse", "Nizi": "stable", "Beni": "stable", "Gombe": "aucun cas"}
    assert t.index[t.high_combined].tolist() == ["Bunia"] and t.index[t.high_importation].tolist() == ["Nizi"] and not t.strengthen_surveillance.any() and t.loc["Gombe", "cases_earlier"] == 2
    d = E.build(settings, registre)
    r = d["risk"]
    etat = {m[1]: m[2] for m in d["modules"]}["Indices de risque"]
    assert etat.startswith("Calculés par zone de santé sur les 4 dernières semaines complètes") and "4 zones classées sur 4" in etat and "poids par défaut, à confirmer" in etat
    assert ["Indices de risque", rapport["generated_at"][:16].replace("T", " ")] in d["runs"]
    z = {l[0]: dict(zip(r["columns"], l)) for l in r["zones"]}
    assert set(z) == {"Z1", "Z2", "Z3"} and z["Z1"]["risk_rank"] == 1 and z["Z1"]["high_combined"] is True and z["Z1"]["population_flag"] is False and z["Z3"]["risk_rank"] == 4      # Gombe (hors provinces suivies) garde son rang, sans être affichée
    assert z["Z1"]["activated_control_points"] is None and z["Z1"]["pagerank"] is None and z["Z1"]["missing_reason"] is None                       # registre et centralités absents : null
    assert r["origins"]["Z1"] == [["Z2", 120.0, 4.0, 0.24, False]] and r["weights_status"] == "par_defaut_a_confirmer" and r["sensitivity"]["weight_sets"] == 6 and len(r["series_weeks"]) == 7
    assert r["series"]["Z1"][0] == [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0] and r["series"]["Z1"][1][-1] == 0.24 and r["areas"] == []
    cible = E.write(tmp_path, d)
    sortie = subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(cible)], capture_output=True, text=True, timeout=180)
    assert sortie.returncode == 0, sortie.stderr[-2000:]
    b = json.loads(sortie.stdout)
    q = b["risque"]
    assert b["defauts"] == [] and b["onglets"] == 650 + 4 * 8 * 4 and q["zones"] == 3 and q["classees"] == 3 and q["renforcer"] == [] and q["semaines"] == 7      # 4 dimensions × 8 blocs × 4 sélections
    assert [x[1] for x in q["tete"]] == ["Bunia", "Nizi", "Beni"] and q["tete"][0][8] == ["combiné élevé", "local élevé", "diffusion élevée"] and q["rangs"]["importation"] == {"Z2": 1, "Z1": 2, "Z3": 3}
    page = q["pages"]["defaut"]
    assert "Chiffres — Les 2 provinces suivies" in page and "Carte — indice combiné" in page
    # textes de tête retirés à la demande de l'utilisateur ; le statut des poids reste écrit dans la carte d'indicateur et dans le détail « Méthode »
    assert "Poids de l'indice combiné à confirmer" not in page and "ni des probabilités d'infection ni des prévisions" not in page and "population à vérifier</b>" not in page
    assert "poids par défaut, à confirmer" in page and "valeurs par défaut, à confirmer" in q["pages"]["methode"]
    assert "Non calculé" not in b["textes"]["risque"] and "du 16 nov. au 13 déc. 2026" in page and page.count("<table") == 0
    zone = q["pages"]["zone"]                                                                         # Bunia : sa pression d'importation vient de Nizi
    assert "Chiffres — Zone de santé de Bunia" in zone and "D'où vient la pression d'importation de Bunia" in zone and "30 zone(s) d'origine" not in zone and "1 zone(s) d'origine touchée(s)" in zone and zone.count("<table") == 1
    assert "population est « à vérifier »" not in zone                                               # aucune origine signalée : la phrase n'est pas écrite
    assert "Indices de risque par zone de santé" in q["pages"]["tableau"] and "6 jeux de poids" in q["pages"]["sensibilite"] and "Aucune aire de santé" in q["pages"]["aires"]
    assert "Le taux de reproduction (Rt) n'est pas estimé" in q["pages"]["methode"] and "Aucune zone de la sélection n'est dans ce groupe" in q["pages"]["investiguer"]
    assert "sans point de contrôle activé" not in q["pages"]["investiguer"]                        # registre des points non importé : le croisement n'est pas affiché
    # sans poids : l'indice combiné n'est ni calculé ni affiché, les trois dimensions restent
    R.run(settings, {"risk_index": {**PARAMETRES["risk_index"], "weights": None}})
    cible = E.write(tmp_path, E.build(settings, registre))
    b = json.loads(subprocess.run(["node", str(racine / "tests" / "render_page.cjs"), str(racine / "app"), str(cible)], capture_output=True, text=True, timeout=180).stdout)
    assert b["defauts"] == [] and b["risque"]["classees"] == 0 and b["risque"]["poids"] is None and "Non calculé : poids à fixer" in b["risque"]["pages"]["defaut"]
    assert "Carte — risque local" in b["risque"]["pages"]["defaut"] and "Poids de l'indice combiné à confirmer" not in b["risque"]["pages"]["defaut"]
