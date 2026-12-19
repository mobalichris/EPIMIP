"""Contrôles de qualité : identifiants, rattachements, concordance spatiale."""
import pandas as pd

from src.ingestion import validation as val


def test_clean_text_ne_fabrique_pas_de_nan():
    s = val.clean_text(pd.Series(["  Bunia ", None, float("nan"), "", "nan", "None", 12]))
    assert s.tolist() == ["Bunia", None, None, None, None, None, "12"]


def test_types_de_localite():
    assert val.settlement_type("Village") == "village"
    assert val.settlement_type("Quaŕtier") == "quartier"      # écriture fautive présente dans GRID3
    assert val.settlement_type("Îlot") == "ilot"
    assert val.settlement_type("Hameau inconnu") == "autre"
    assert val.settlement_type(None) is None and val.settlement_type(float("nan")) is None


def test_identifiants():
    df = pd.DataFrame({"id": ["a", "b", "b", None, "c", "c", "c"]})
    assert val.id_status(df["id"]).tolist() == ["unique", "duplique", "duplique", "manquant",
                                                "duplique", "duplique", "duplique"]
    r = val.identifier_report(df, "id")
    assert (r["rows"], r["missing"], r["duplicated_values"], r["duplicated_rows"]) == (7, 1, 2, 5)
    assert sorted(r["examples"]) == ["b", "c"]


def test_cles_de_rattachement():
    enfants = pd.DataFrame({"as_id": ["A1", "A2", "A9", None, "A9"]})
    r = val.foreign_key_report(enfants, "as_id", ["A1", "A2", None])
    assert (r["missing"], r["unknown"], r["examples"]) == (1, 2, ["A9"])


def test_zone_declaree_contredit_celle_de_l_aire():
    aires = pd.DataFrame({"as_id": ["A1", "A2", "A2"], "zs_id": ["Z1", "Z2", "Z2"]})
    villages = pd.DataFrame({"as_id": ["A1", "A1", "A2", "A9", "A2"],
                             "zs_id": ["Z1", "Z2", "Z2", "Z1", None]})
    assert val.hierarchy_mismatch(villages, aires, "as_id", "zs_id").tolist() == [False, True, False, False, False]


def test_concordance_spatiale():
    statut = val.classify_admin_match(
        declared_area=["A1", "A1", "A1", "A1", None, "A1"],
        spatial_area=["A1", "A2", "A3", None, "A1", "A1"],
        declared_zone=["Z1", "Z1", "Z1", "Z1", "Z1", "Z1"],
        spatial_zone=["Z1", "Z1", "Z2", None, "Z1", "Z1"],
        has_geometry=[True, True, True, True, True, False])
    assert statut.tolist() == [val.MATCH_OK, val.MATCH_OTHER_AREA, val.MATCH_OTHER_ZONE,
                               val.MATCH_OUTSIDE, val.MATCH_UNDECLARED, val.MATCH_NO_GEOMETRY]


def test_concordance_conserve_l_index():
    d = pd.Series(["A1", "A2"], index=[10, 20])
    s = pd.Series(["A1", None], index=[10, 20])
    z = pd.Series(["Z1", "Z1"], index=[10, 20])
    statut = val.classify_admin_match(d, s, z, pd.Series(["Z1", None], index=[10, 20]))
    assert statut.index.tolist() == [10, 20] and statut.tolist() == [val.MATCH_OK, val.MATCH_OUTSIDE]


def test_effectifs_gardent_les_manquants_a_part():
    df = pd.DataFrame({"p": ["Ituri", "Ituri", "Tshopo", None], "t": ["village", None, "village", "bloc"]})
    assert val.counts(df["t"]) == {"village": 2, "(manquant)": 1, "bloc": 1}
    par = val.counts_by(df, "p", "t")
    assert par["Ituri"] == {"village": 1, "(manquant)": 1} and par["(manquant)"] == {"bloc": 1}


def test_ecart_geometrie_lon_lat():
    r = val.coordinate_gap([29.0, 30.0, 28.0], [1.0, 2.0, 0.5], [29.0, 30.01, None], [1.0, 2.0, 0.5])
    assert r == {"compared": 2, "max_gap_deg": 0.01, "over_0_001_deg": 1}
    assert val.coordinate_gap([], [], [], [])["compared"] == 0
