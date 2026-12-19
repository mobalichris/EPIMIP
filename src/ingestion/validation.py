"""Contrôles de qualité des imports (cahier des charges §5 et §9).

Ces fonctions ne corrigent rien et ne suppriment rien : elles mesurent et
qualifient. Toutes travaillent sur des tableaux pandas, sans dépendance
géospatiale, pour rester testables partout.
"""
from __future__ import annotations

import pandas as pd

from src.utils.text import normalize

# Statut d'un identifiant
ID_UNIQUE = "unique"
ID_DUPLICATE = "duplique"
ID_MISSING = "manquant"

# Concordance entre l'aire de santé déclarée d'un point et celle où il se trouve
MATCH_OK = "conforme"
MATCH_OTHER_AREA = "autre_aire_meme_zone"
MATCH_OTHER_ZONE = "autre_zone"
MATCH_OUTSIDE = "hors_de_toute_aire"
MATCH_UNDECLARED = "aire_non_declaree"
MATCH_NO_GEOMETRY = "sans_geometrie"

# Types de localité GRID3 ramenés à une écriture unique
SETTLEMENT_TYPES = {
    "village": "village", "avenue": "avenue", "bloc": "bloc", "quartier": "quartier",
    "campement": "campement", "ilot": "ilot", "ferme": "ferme", "autre": "autre",
    "cite": "cite", "ville": "ville", "localite": "localite",
}


def is_missing(x) -> bool:
    return x is None or x is pd.NA or (isinstance(x, float) and x != x)


def clean_text(series: pd.Series) -> pd.Series:
    """Texte sans espaces superflus ; vide ou manquant -> None (jamais « nan »)."""
    def nettoyer(x):
        if is_missing(x):
            return None
        t = str(x).strip()
        return t if t and t.lower() not in ("nan", "none", "null") else None

    return map_object(series, nettoyer)


def map_object(series: pd.Series, func) -> pd.Series:
    """Applique `func` valeur par valeur en gardant None pour les manquants.

    (Series.map convertirait les None en NaN et changerait le type de la colonne.)
    """
    return pd.Series([func(x) for x in series], index=series.index, dtype=object)


def settlement_type(value):
    """Type de localité normalisé ; None si manquant, « autre » si inconnu."""
    if is_missing(value):
        return None
    cle = normalize(value)
    return SETTLEMENT_TYPES.get(cle, "autre") if cle else None


def id_status(series: pd.Series) -> pd.Series:
    """unique / duplique / manquant pour chaque ligne."""
    manquant = series.isna()
    double = ~manquant & series.duplicated(keep=False)
    statut = pd.Series(ID_UNIQUE, index=series.index, dtype=object)
    statut[double] = ID_DUPLICATE
    statut[manquant] = ID_MISSING
    return statut


def identifier_report(df: pd.DataFrame, column: str, examples: int = 10) -> dict:
    s = df[column]
    statut = id_status(s)
    doubles = s[statut == ID_DUPLICATE]
    return {
        "column": column,
        "rows": int(len(df)),
        "missing": int((statut == ID_MISSING).sum()),
        "duplicated_values": int(doubles.nunique()),
        "duplicated_rows": int(len(doubles)),
        "examples": [str(x) for x in doubles.drop_duplicates().head(examples)],
    }


def foreign_key_report(child: pd.DataFrame, column: str, parent_ids, examples: int = 10) -> dict:
    """Lignes dont la clé de rattachement est absente ou inconnue du niveau supérieur."""
    s = child[column]
    connus = set(pd.Series(list(parent_ids)).dropna())
    manquant = s.isna()
    orphelin = ~manquant & ~s.isin(connus)
    return {
        "column": column,
        "rows": int(len(child)),
        "missing": int(manquant.sum()),
        "unknown": int(orphelin.sum()),
        "examples": [str(x) for x in s[orphelin].drop_duplicates().head(examples)],
    }


def hierarchy_mismatch(child: pd.DataFrame, parents: pd.DataFrame, key: str, via: str) -> pd.Series:
    """Vrai quand la valeur `via` de l'enfant contredit celle de son parent.

    Exemple : un village rattaché à l'aire A, mais dont la zone de santé
    déclarée n'est pas celle de l'aire A. Faux si l'une des valeurs manque.
    """
    ref = parents.dropna(subset=[key]).drop_duplicates(key).set_index(key)[via]
    attendu = child[key].map(ref)
    return (child[via].notna() & attendu.notna() & (child[via] != attendu)).astype(bool)


def classify_admin_match(declared_area, spatial_area, declared_zone, spatial_zone,
                         has_geometry=None) -> pd.Series:
    """Qualifie la position d'un point par rapport à l'aire de santé qu'il déclare."""
    d_a, s_a = pd.Series(declared_area), pd.Series(spatial_area)
    d_z = pd.Series(declared_zone, index=d_a.index)
    s_z = pd.Series(spatial_zone, index=d_a.index)
    s_a.index = d_a.index
    statut = pd.Series(MATCH_OTHER_ZONE, index=d_a.index, dtype=object)
    meme_zone = d_z.notna() & s_z.notna() & (d_z == s_z)
    statut[meme_zone] = MATCH_OTHER_AREA
    statut[d_a.notna() & s_a.notna() & (d_a == s_a)] = MATCH_OK
    statut[s_a.isna()] = MATCH_OUTSIDE
    statut[d_a.isna()] = MATCH_UNDECLARED
    if has_geometry is not None:
        statut[~pd.Series(has_geometry, index=d_a.index).astype(bool)] = MATCH_NO_GEOMETRY
    return statut


def counts(series: pd.Series) -> dict:
    """Effectifs par modalité, les manquants comptés à part sous « (manquant) »."""
    vc = series.value_counts(dropna=False)
    return {("(manquant)" if is_missing(k) else str(k)): int(v) for k, v in vc.items()}


def counts_by(df: pd.DataFrame, by: str, column: str) -> dict:
    """Effectifs d'une colonne pour chaque valeur de `by` (ex. statut par province)."""
    resultat = {}
    for cle, groupe in df.groupby(by, dropna=False):
        resultat["(manquant)" if is_missing(cle) else str(cle)] = counts(groupe[column])
    return resultat


def coordinate_gap(geom_x, geom_y, lon, lat) -> dict:
    """Écart entre la géométrie d'un point et ses colonnes lon/lat (en degrés)."""
    df = pd.DataFrame({"gx": geom_x, "gy": geom_y, "lon": lon, "lat": lat}).dropna()
    if df.empty:
        return {"compared": 0, "max_gap_deg": None, "over_0_001_deg": 0}
    ecart = pd.concat([(df["gx"] - df["lon"]).abs(), (df["gy"] - df["lat"]).abs()], axis=1).max(axis=1)
    return {"compared": int(len(df)), "max_gap_deg": float(round(ecart.max(), 6)),
            "over_0_001_deg": int((ecart > 0.001).sum())}
