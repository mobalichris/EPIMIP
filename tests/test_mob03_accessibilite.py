"""MOB_03 (accessibilité spatiale) : fonctions de calcul du script de l'analyse, sur un réseau de cinq tronçons."""
import importlib.util
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
SCRIPT = Path(__file__).resolve().parents[1] / "analyses/02_MOBILITE_STRUCTURELLE/MOB_03_ACCESSIBILITE/scripts/mob03_accessibilite.py"
if not SCRIPT.is_file():      # le dossier analyses/ ne fait pas partie de la version publique
    pytest.skip("script de MOB_03 absent", allow_module_level=True)
spec = importlib.util.spec_from_file_location("mob03_accessibilite", SCRIPT)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

U, V = np.array([0, 0, 1, 2, 4]), np.array([1, 1, 2, 3, 5])           # 0-1 en double (le plus lent est écarté), 1-2, 2-3 ; 4-5 isolé
COUT, LONG = np.array([1.0, 5.0, 2.0, 3.0, 1.0]), np.array([100.0, 100.0, 200.0, 300.0, 50.0])


def test_temps_distance_et_arbre_vers_la_destination_la_plus_proche():
    A, E = M.graphe(U, V, COUT, 6)
    r = M.vers_plus_proche(A, E, LONG, np.array([0, 0]))
    assert r["min"][:4].tolist() == [0.0, 1.0, 3.0, 6.0] and np.isinf(r["min"][4:]).all()        # morceau isolé : aucun chemin
    assert np.allclose(r["km"][:4], [0.0, 0.1, 0.3, 0.6]) and np.isnan(r["km"][4:]).all()
    assert r["arete"].tolist() == [-1, 0, 2, 3, -1, -1] and r["parent"].tolist() == [0, 0, 1, 2, 4, 5]
    village = {"u": np.array([2, 4]), "v": np.array([3, 5]), "tu": np.array([1.0, 0.5]), "tv": np.array([2.0, 0.5]), "lu": np.array([0.1, 0.0]), "lv": np.array([0.2, 0.05])}
    t, km, entree = M.temps_villages(r, village)
    assert t[0] == 4.0 and np.isclose(km[0], 0.4) and entree[0] == 2 and np.isnan(t[1]) and np.isnan(km[1])   # sans chemin : valeur manquante, jamais zéro


def test_corridors_habitants_additionnes_le_long_des_chemins():
    A, E = M.graphe(U, V, COUT, 6)
    r = M.vers_plus_proche(A, E, LONG, np.array([0]))
    c = M.charges(r, np.array([3, 2, 4]), np.array([10.0, 5.0, 7.0]), 5)
    assert c.tolist() == [15.0, 0.0, 15.0, 10.0, 0.0]                                             # le village du morceau isolé n'est porté par aucun tronçon


def test_troncon_au_cout_non_fini_ecarte_et_mediane_ponderee():
    A, _ = M.graphe(U, V, np.array([np.inf, 5.0, 2.0, 3.0, 1.0]), 6)
    assert A[0, 1] == 5.0
    assert M.mediane_ponderee(np.array([1.0, 2.0, 3.0, np.nan]), np.array([1.0, 1.0, 5.0, 9.0])) == 3.0
    assert np.isnan(M.mediane_ponderee(np.array([np.nan]), np.array([1.0])))
    assert M.point_gpkg(b"GP\x00\x01" + b"\x00" * 4 + b"\x01\x01\x00\x00\x00" + np.array([29.5, 1.25]).tobytes()) == (29.5, 1.25)
