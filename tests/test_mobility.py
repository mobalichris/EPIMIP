"""Mobilité observée : lecture des matrices, sens déclaré, cellules non publiées jamais mises à zéro."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.mobility import observed_flows as M
from src.monitoring import dashboard_export as E
from src.utils.config import build_registry, build_settings

RACINE = Path(__file__).resolve().parents[1]
NATIONAL = pd.DataFrame({"zs_id": ["Z1", "Z2", "Z3", "Z4", "Z5", "K1"], "zs_name": ["Bunia", "Nizi", "Beni", "Bili", "Bili", "Gombe"],
                         "province_name": ["Ituri", "Ituri", "Nord-Kivu", "Bas-Uele", "Nord-Ubangi", "Kinshasa"], "in_study_area": ["True"] * 5 + ["False"]})
ZONES = ["Bunia", "Nizi", "Beni", "Gombe"]
SORTIES = pd.DataFrame([[0, 150, None, 16], [120, 0, 40, 0], [None, 15, 0, 0], [30, None, 0, 0]], index=ZONES, columns=ZONES, dtype=float)      # ligne = départ
CONFIG = {"observed_flows": {"provider": "Flowminder", "measure": "essai", "use": "décision d'essai", "redaction_threshold": 15,
                             "orientation": {"outflow": "row_origin", "inflow": "row_destination", "status": "declaree"},
                             "reference": {"file_contains": "outflow_202604", "period_label": "début de l'épidémie"}}}


def _ecrire(chemin: Path, matrice: pd.DataFrame):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    matrice.rename_axis("zone").reset_index().to_csv(chemin, index=False)


def _projet(racine: Path, entrees: pd.DataFrame | None = None):
    (racine / "data/processed/geographic").mkdir(parents=True)
    NATIONAL.to_csv(racine / "data/processed/geographic/health_zones_national.csv", index=False)
    _ecrire(racine / "data/raw/mobility/flowminder__outflow_202604__static.matrix.csv", SORTIES)
    if entrees is not None:
        _ecrire(racine / "data/raw/mobility/flowminder__inflow__static.matrix.csv", entrees)
    (racine / "data/raw/mobility/notes.csv").write_text("a,b\n1,2\n")
    registre = build_registry({"provinces": [{"name": "Ituri", "active": True}, {"name": "Nord-Kivu", "active": True}, {"name": "Kinshasa", "active": False}]})
    return build_settings({}, racine), registre


def test_lecture_et_rattachement(tmp_path):
    _ecrire(tmp_path / "m.csv", SORTIES[["Gombe", "Beni", "Nizi", "Bunia"]])
    m = M.read_matrix(tmp_path / "m.csv")
    assert list(m.columns) == ZONES and m.loc["Bunia", "Nizi"] == 150 and np.isnan(m.loc["Bunia", "Beni"])      # colonnes remises dans l'ordre des lignes
    _ecrire(tmp_path / "pas_carree.csv", SORTIES.rename(columns={"Gombe": "Ailleurs"}))
    with pytest.raises(ValueError):
        M.read_matrix(tmp_path / "pas_carree.csv")
    z = M.match_labels(["Bunia", "Bili", "Bili (Bas-Uele)", "Bili (Ituri)", "Wamba Lwadi", "beni"], NATIONAL).set_index("label")
    assert z.loc["Bunia", "zs_id"] == "Z1" and z.loc["Bili (Bas-Uele)", "zs_id"] == "Z4" and z.loc["beni", "zs_id"] == "Z3"
    assert z.loc["Bili", "match_status"] == "ambigue" and z.loc["Bili (Ituri)", "match_status"] == "inconnue" and z.loc["Wamba Lwadi", "match_status"] == "inconnue"


def test_sens_de_lecture_et_cellules_non_publiees():
    zones = M.match_labels(ZONES, NATIONAL)
    dans = np.array([True, True, True, False])
    f = M.to_flows(SORTIES, "row_origin", zones, dans).set_index(["origin_zs_name", "destination_zs_name"])
    assert f.loc[("Bunia", "Nizi"), "flow"] == 150 and f.loc[("Nizi", "Bunia"), "flow"] == 120
    assert np.isnan(f.loc[("Bunia", "Beni"), "flow"]) and f.loc[("Bunia", "Beni"), "value_nature"] == "non_publie"          # vide : ni zéro ni valeur
    assert f.loc[("Beni", "Bunia"), "value_nature"] == "non_publie" and len(f) == 6 + 2                                     # 6 paires du périmètre + 2 flux publiés avec Gombe
    assert f.loc[("Bunia", "Gombe"), "flow"] == 16 and not f.loc[("Bunia", "Gombe"), "destination_in_study_area"]
    g = M.to_flows(SORTIES, "row_destination", zones, dans).set_index(["origin_zs_name", "destination_zs_name"])
    assert g.loc[("Nizi", "Bunia"), "flow"] == 150 and g.loc[("Bunia", "Nizi"), "flow"] == 120                              # même fichier, lu dans l'autre sens
    sans_vide = SORTIES.fillna(0.0)
    assert set(M.cell_natures(sans_vide.to_numpy())[sans_vide.to_numpy() == 0]) == {"non_publie_ou_nul"}                    # zéro ambigu sans cellule vide
    assert set(M.cell_natures(SORTIES.to_numpy())[SORTIES.to_numpy() == 0]) == {"nul"}
    t = M.zone_totals(SORTIES, "row_origin", zones, dans).set_index("zs_name")
    assert t.loc["Bunia", ["outflow_published", "outflow_links", "outflow_unpublished_cells"]].tolist() == [166.0, 2, 1.0]
    assert t.loc["Bunia", ["inflow_published", "inflow_links", "inflow_unpublished_cells", "net_published"]].tolist() == [150.0, 2, 1.0, -16.0]
    assert "Gombe" not in t.index and np.isnan(M.zone_totals(sans_vide, "row_origin", zones, dans)["outflow_unpublished_cells"]).all()


def test_verification_du_sens_entre_fichiers():
    assert M.compare_files(SORTIES.T, "row_destination", SORTIES, "row_origin")["verdict"] == "confirmee"       # entrées du même mois = sorties retournées
    assert M.compare_files(SORTIES, "row_destination", SORTIES, "row_origin")["verdict"] == "contredite"        # les deux fichiers ont en fait la même disposition
    autre_mois = SORTIES.T * 1.3
    c = M.compare_files(autre_mois, "row_destination", SORTIES, "row_origin")
    assert c["verdict"] == "non_verifiable" and c["declared_reading"]["identical"] == 0 and c["declared_reading"]["median_relative_gap"] == 0.3


def test_import_complet(tmp_path):
    settings, registre = _projet(tmp_path, entrees=SORTIES.T * 1.3)
    r = M.run(settings, registre, CONFIG)
    ref = "flowminder__outflow_202604__static.matrix.csv"
    assert r["reference"]["file"] == ref and r["orientation"]["status"] == "declaree" and r["files"]["notes.csv"]["status"] == "illisible"
    f = r["files"][ref]
    assert f["study_zones_present"] == 3 and f["study_zones_missing"] == [] and f["cells"] == {"published": 6, "empty": 3, "zero": 3, "below_threshold": 0}
    assert f["reference"] is True and r["files"]["flowminder__inflow__static.matrix.csv"]["orientation"] == "row_destination"
    flux = pd.read_csv(tmp_path / "data/processed/mobility/observed_flows.csv")
    un = flux[(flux["source_file"] == ref) & (flux["origin_zs_name"] == "Bunia") & (flux["destination_zs_name"] == "Nizi")].iloc[0]
    assert un["flow"] == 150 and un["value_nature"] == "observee" and un["orientation_status"] == "declaree" and un["period"] == "2026-04"
    entrees = flux[(flux["source_file"] != ref) & (flux["origin_zs_name"] == "Bunia") & (flux["destination_zs_name"] == "Nizi")].iloc[0]
    assert entrees["flow"] == pytest.approx(195.0) and pd.isna(entrees["period"])                    # le mois du fichier d'entrées n'est pas inventé
    assert flux["flow"].isna().sum() == (flux["value_nature"] != "observee").sum() and (flux["flow"].dropna() > 0).all()
    totaux = pd.read_csv(tmp_path / "data/processed/mobility/observed_zone_totals.csv")
    assert totaux[(totaux["source_file"] == ref) & (totaux["zs_name"] == "Bunia")]["outflow_published"].item() == 166.0


def test_erreurs_franches(tmp_path):
    settings, registre = _projet(tmp_path)
    sans_sens = {"observed_flows": {**CONFIG["observed_flows"], "orientation": {"status": "declaree"}}}
    with pytest.raises(M.ObservedFlowsError):
        M.run(settings, registre, sans_sens)                                                         # sans sens déclaré, aucune ligne départ-arrivée
    (tmp_path / "data/processed/geographic/health_zones_national.csv").unlink()
    with pytest.raises(M.ObservedFlowsError):
        M.run(settings, registre, CONFIG)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent : la page se vérifie dans le navigateur")
def test_onglet_mobilite_avec_et_sans_sens(tmp_path):
    settings, registre = _projet(tmp_path)
    (tmp_path / "data/processed/population").mkdir(parents=True)
    pd.DataFrame({"zs_id": ["Z1", "Z2", "Z3"], "zs_name": ["Bunia", "Nizi", "Beni"], "province_name": ["Ituri", "Ituri", "Nord-Kivu"], "population": [1000.0, 500.0, 3000.0],
                  "area_km2": [10.0, 20.0, 30.0], "density_per_km2": [100.0, 25.0, 100.0], "n_areas": [2, 1, 1]}).to_csv(tmp_path / "data/processed/population/population_zones.csv", index=False)

    def rendu():
        d = E.build(settings, registre)
        sortie = subprocess.run(["node", str(RACINE / "tests" / "render_page.cjs"), str(RACINE / "app"), str(E.write(tmp_path, d))], capture_output=True, text=True, timeout=120)
        assert sortie.returncode == 0, sortie.stderr[-2000:]
        return d, json.loads(sortie.stdout)

    d, b = rendu()
    assert d["mobility"][0]["orientation"] is None and d["mobility_info"] is None and b["defauts"] == []
    assert "Zone en ligne" in b["textes"]["mobilite"] and "Zone de départ" not in b["textes"]["mobilite"]       # pas d'import : aucune lecture présumée
    assert "Le sens de lecture n'est pas encore importé" in b["textes"]["mobilite"]                             # l'avertissement utile au fonctionnement reste, lui
    M.run(settings, registre, CONFIG)
    d, b = rendu()
    assert d["mobility"][0]["orientation"] == "row_origin" and d["mobility"][0]["reference"] is True and b["defauts"] == []
    assert "Zone de départ" in b["textes"]["mobilite"]
    # la note « Fichier : … » et les boutons de choix du fichier ont été retirés de l'onglet Mobilité (demande du 21/12) : le sens déclaré et la matrice de référence se lisent dans l'onglet Méthodes
    assert "Fichier : " not in b["textes"]["mobilite"] and 'data-etat="matrix"' not in b["textes"]["mobilite"] and "n'est pas encore importé" not in b["textes"]["mobilite"]
    assert b["mobiliteClic"] is None                                                               # ce projet d'essai n'a pas de carte : rien à cliquer (le clic est vérifié dans test_hub_detection)
    methode = b["methodes"]["textes"][3]
    assert "déclaré par le nom du fichier, non vérifié" in methode and "début de l'épidémie" in methode
    etats = {m[1]: m[2] for m in d["modules"]}
    assert etats["Mobilité observée (Flowminder)"] == "Fait : 1 matrice(s) ; sens de lecture déclaré, à confirmer"
