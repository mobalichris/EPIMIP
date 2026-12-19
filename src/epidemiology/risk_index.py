"""Indices de risque : situation locale, pression d'importation, potentiel de diffusion et indice combiné, par zone de santé.

Les trois dimensions du cahier des charges (module 6) restent séparées ; l'indice combiné ne fait que les réunir.

1. Risque local — intensité récente dans la zone : cas confirmés des dernières semaines complètes (fenêtre réglable),
   rapportés à la population (incidence pour 100 000 habitants). La tendance compare cette fenêtre à la précédente.
2. Pression d'importation — pour une zone d'arrivée i : somme, sur les zones de départ j, du flux publié de j vers i
   multiplié par la pression épidémiologique de j (cas récents de j rapportés à sa population). Ce n'est pas un nombre de
   cas attendus : c'est un indice qui classe les zones selon leur exposition aux zones touchées.
3. Potentiel de diffusion — capacité de la zone à envoyer des personnes vers d'autres zones : flux sortants publiés.
   Sont donnés à côté : nombre et diversité des destinations, centralité, flux vers les zones touchées, et la pression
   d'exportation (flux sortants × pression de la zone).

Mise à une même échelle : pour chaque dimension, une zone à valeur nulle vaut 0 ; les autres reçoivent leur rang parmi les
zones à valeur positive, ramené entre 0 et 100 (la plus haute vaut 100). Aucune transformation n'a de paramètre.

Indice combiné : moyenne des trois notes, pondérée par les poids de config/model_parameters.yaml (risk_index.weights).
Sans poids, il n'est pas calculé. L'analyse de sensibilité recalcule le classement pour tous les jeux de poids d'une
grille et donne, par zone, son meilleur et son plus mauvais rang, et la part des jeux de poids où elle reste dans le
groupe « élevé ».

Règles : une valeur manquante reste manquante (zone sans population, zone absente de la matrice de mobilité ou sans flux
publié) et l'indice combiné d'une telle zone n'est pas calculé ; une zone dont la population est « à vérifier » garde ce
signalement dans tous les indices ; ces indices ne sont ni des probabilités d'infection ni des prévisions.

Nature des valeurs : « calculee ».

Utilisation, depuis la racine du projet :  python -m src.epidemiology.risk_index
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

import numpy as np
import pandas as pd

from src.utils.config import Settings, load_model_parameters, load_settings
from src.utils.logging import get_logger
from src.utils.metadata import now_iso

OBSERVED = "observee"
DIMENSIONS = ("local", "importation", "diffusion")
FLAGGED = "a_verifier"


class RiskError(Exception):
    """Entrées absentes ou réglages inutilisables."""


def _valeur(bloc: dict, cle: str, defaut=None):
    v = (bloc or {}).get(cle, defaut)
    return v.get("value", defaut) if isinstance(v, dict) else v


def complete_weeks(weeks: list, data_date: str) -> list:
    """Semaines (lundis, ISO) entièrement écoulées à la date des données : une semaine qui s'achève après cette date est incomplète."""
    limite = dt.date.fromisoformat(str(data_date)[:10])
    return sorted(w for w in set(weeks) if dt.date.fromisoformat(str(w)[:10]) + dt.timedelta(days=6) <= limite)


def rank_score(values: np.ndarray) -> np.ndarray:
    """Note de 0 à 100 : 0 pour une valeur nulle, sinon le rang parmi les valeurs positives (ex æquo au rang moyen) ramené à 100 ; manquant reste manquant."""
    x = np.asarray(values, dtype=float)
    note = np.full(len(x), np.nan)
    connu = np.isfinite(x)
    note[connu & (x <= 0)] = 0.0
    positif = connu & (x > 0)
    if positif.any():
        note[positif] = 100.0 * pd.Series(x[positif]).rank(method="average").to_numpy() / positif.sum()
    return note


def trend(recent: float, previous: float, earlier: float = 0) -> str:
    """Tendance entre deux fenêtres de même durée, sans seuil : la comparaison est exacte.

    `earlier` : cas confirmés avant la fenêtre précédente. Des cas récents sans cas dans la fenêtre précédente sont un « nouveau foyer »
    si l'unité n'avait jamais eu de cas confirmé dans le fichier, une « reprise » sinon.
    """
    if recent == 0 and previous == 0:
        return "aucun cas"
    if previous == 0:
        return "reprise" if earlier > 0 else "nouveau foyer"
    if recent == 0:
        return "plus de cas"
    return "hausse" if recent > previous else "baisse" if recent < previous else "stable"


def importation_pressure(flows: np.ndarray, pressure: np.ndarray) -> dict:
    """Pression d'importation de chaque zone d'arrivée. flows[j, i] : flux publié de j vers i ; pressure[j] : cas récents par habitant (nan si inconnue).

    Renvoie value (somme sur les origines à pression connue), contributions (matrice j, i), flow_unknown (flux venant d'origines sans pression connue).
    """
    connue = np.isfinite(pressure)
    contributions = flows * np.where(connue, pressure, 0.0)[:, None]
    return {"value": contributions.sum(axis=0), "contributions": contributions, "flow_unknown": flows[~connue].sum(axis=0), "flow_in": flows.sum(axis=0)}


def diversity(row: np.ndarray) -> float:
    """Nombre effectif de destinations (exponentielle de l'entropie de Shannon des flux sortants) : 1 si tout part vers une seule zone."""
    x = row[row > 0]
    if not len(x):
        return 0.0
    p = x / x.sum()
    return float(np.exp(-(p * np.log(p)).sum()))


def weight_grid(step: float) -> np.ndarray:
    """Tous les jeux de trois poids positifs ou nuls, multiples du pas, de somme 1."""
    n = int(round(1 / step))
    if n < 1 or abs(n * step - 1) > 1e-9:
        raise RiskError("risk_index.sensitivity_step doit diviser 1 (0,1 ; 0,2 ; 0,25…)")
    return np.array([(a / n, b / n, (n - a - b) / n) for a in range(n + 1) for b in range(n + 1 - a)])


def combined(scores: np.ndarray, weights) -> np.ndarray:
    """Indice combiné : moyenne pondérée des notes (colonnes : local, importation, diffusion) ; manquant dès qu'une note à poids non nul manque."""
    w = np.asarray(weights, dtype=float)
    if (w < 0).any() or w.sum() <= 0:
        raise RiskError("risk_index.weights : il faut au moins un poids positif, et aucun poids négatif")
    utile = w > 0
    manque = ~np.isfinite(scores[:, utile]).all(axis=1)
    valeur = np.nansum(np.where(np.isfinite(scores), scores, 0.0) * w, axis=1) / w.sum()
    return np.where(manque, np.nan, valeur)


def sensitivity(scores: np.ndarray, step: float, n_high: int) -> dict:
    """Rangs de chaque zone pour tous les jeux de poids de la grille : meilleur rang, plus mauvais rang, part des jeux où la zone est dans les n_high premières.

    Seules les zones dont les trois notes sont connues sont classées (les autres restent manquantes).
    """
    complet = np.isfinite(scores).all(axis=1)
    grille = weight_grid(step)
    meilleur, pire, haut = np.full(len(scores), np.nan), np.full(len(scores), np.nan), np.full(len(scores), np.nan)
    if complet.any():
        rangs = np.vstack([pd.Series(-(scores[complet] @ w)).rank(method="min").to_numpy() for w in grille])
        meilleur[complet], pire[complet] = rangs.min(axis=0), rangs.max(axis=0)
        haut[complet] = (rangs <= n_high).mean(axis=0) if n_high > 0 else 0.0
    return {"rank_best": meilleur, "rank_worst": pire, "high_share": haut, "weight_sets": int(len(grille))}


def high_flags(values: np.ndarray, share: float) -> tuple:
    """Zones du groupe « élevé » : la part voulue des zones qui ont une valeur, prises par valeurs décroissantes, valeurs nulles exclues. Renvoie (drapeaux, effectif du groupe)."""
    x = np.asarray(values, dtype=float)
    connu = np.isfinite(x)
    n = int(np.ceil(share * connu.sum())) if connu.any() else 0
    drapeau = np.zeros(len(x), dtype=bool)
    if n:
        seuil = np.sort(x[connu])[::-1][n - 1]
        drapeau = connu & (x >= seuil) & (x > 0)
    return drapeau, n


def run(settings: Settings, parameters: dict, log=None) -> dict:
    epi, mobilite, population = settings.processed / "epidemiology", settings.processed / "mobility", settings.processed / "population"
    entrees = {"cas": epi / "cases_by_zone_week.csv", "rapport_epi": epi / "epidemiology_report.json", "zones": population / "population_zones.csv",
               "flux": mobilite / "observed_flows.csv", "rapport_flux": mobilite / "observed_flows_report.json"}
    manquants = [str(p.relative_to(settings.root)) for p in entrees.values() if not p.exists()]
    if manquants:
        raise RiskError("entrées absentes : " + ", ".join(manquants))
    cfg = parameters.get("risk_index") or {}
    fenetre = int(_valeur(cfg, "window_weeks", 4))
    part_haute = float(_valeur(cfg, "high_class_share", 0.2))
    pas = float(_valeur(cfg, "sensitivity_step", 0.1))
    poids_cfg = cfg.get("weights")
    if fenetre < 1 or not 0 < part_haute < 1:
        raise RiskError("risk_index : window_weeks doit valoir au moins 1 et high_class_share être strictement entre 0 et 1")
    poids = None
    if poids_cfg:
        inconnus = sorted(set(poids_cfg) - set(DIMENSIONS))
        if inconnus:
            raise RiskError("risk_index.weights : dimensions inconnues " + ", ".join(inconnus) + " ; dimensions admises : " + ", ".join(DIMENSIONS))
        poids = np.array([float(poids_cfg.get(d) or 0) for d in DIMENSIONS])

    # ---- zones du périmètre, population et signalements
    zones = pd.read_csv(entrees["zones"]).sort_values(["province_name", "zs_name"]).reset_index(drop=True)
    if "plausibility" not in zones.columns:
        zones["plausibility"] = None
    ids = zones["zs_id"].tolist()
    rang = {z: i for i, z in enumerate(ids)}
    n = len(ids)
    pop = pd.to_numeric(zones["population"], errors="coerce").to_numpy(float)
    pop = np.where(pop > 0, pop, np.nan)
    signalee = zones["plausibility"].eq(FLAGGED).to_numpy()

    # ---- cas par zone et par semaine ; fenêtres de semaines complètes
    cas = pd.read_csv(entrees["cas"])
    cas = cas[cas["zs_id"].isin(rang) & cas["week_start"].notna()]
    rapport_epi = json.loads(entrees["rapport_epi"].read_text(encoding="utf-8"))
    date_donnees = (rapport_epi.get("file") or {}).get("date_in_name") or (rapport_epi.get("dates") or {}).get("max")
    if not date_donnees:
        raise RiskError("date des données introuvable dans epidemiology_report.json")
    toutes = sorted(cas["week_start"].astype(str).unique())
    debut, fin = dt.date.fromisoformat(toutes[0]), dt.date.fromisoformat(toutes[-1])
    calendrier = [(debut + dt.timedelta(days=7 * k)).isoformat() for k in range((fin - debut).days // 7 + 1)]          # une semaine sans aucune alerte reste dans le calendrier
    completes = [w for w in calendrier if w in set(complete_weeks(calendrier, date_donnees))]
    if len(completes) < 2 * fenetre:
        raise RiskError(f"il faut au moins {2 * fenetre} semaines complètes pour comparer deux fenêtres ; {len(completes)} disponibles")
    position = {w: k for k, w in enumerate(completes)}
    cas = cas[cas["week_start"].astype(str).isin(position)]
    grille_cas, grille_alertes = np.zeros((n, len(completes))), np.zeros((n, len(completes)))
    np.add.at(grille_cas, (cas["zs_id"].map(rang).to_numpy(), cas["week_start"].astype(str).map(position).to_numpy()), cas["cases"].to_numpy(float))
    np.add.at(grille_alertes, (cas["zs_id"].map(rang).to_numpy(), cas["week_start"].astype(str).map(position).to_numpy()), cas["alerts"].to_numpy(float))
    cumul_cas = np.cumsum(np.concatenate([np.zeros((n, 1)), grille_cas], axis=1), axis=1)
    glissant = cumul_cas[:, fenetre:] - cumul_cas[:, :-fenetre]                                       # cas des `fenetre` semaines qui s'achèvent à chaque semaine complète
    recents, precedents = glissant[:, -1], glissant[:, -1 - fenetre]
    anterieurs = cumul_cas[:, len(completes) - 2 * fenetre]                                             # cas confirmés avant la fenêtre précédente
    alertes_recentes = grille_alertes[:, -fenetre:].sum(axis=1)

    # ---- flux publiés de la matrice de référence, entre zones du périmètre
    rapport_flux = json.loads(entrees["rapport_flux"].read_text(encoding="utf-8"))
    reference = (rapport_flux.get("reference") or {}).get("file")
    if not reference:
        raise RiskError("aucune matrice de référence (config/mobility.yaml, observed_flows.reference) : relancer python -m src.mobility.observed_flows")
    flux = pd.read_csv(entrees["flux"])
    flux = flux[flux["source_file"] == reference]
    presentes = set(flux["origin_zs_id"]) | set(flux["destination_zs_id"])
    dans_matrice = np.array([z in presentes for z in ids])
    publies = flux[(flux["value_nature"] == OBSERVED) & (flux["flow"] > 0) & (flux["origin_zs_id"] != flux["destination_zs_id"]) & flux["origin_zs_id"].isin(rang) & flux["destination_zs_id"].isin(rang)]
    f = np.zeros((n, n))
    np.add.at(f, (publies["origin_zs_id"].map(rang).to_numpy(), publies["destination_zs_id"].map(rang).to_numpy()), publies["flow"].to_numpy(float))
    relie = (f.sum(axis=0) + f.sum(axis=1)) > 0                                                       # zone ayant au moins un flux publié avec une autre zone suivie

    # ---- 1. risque local
    incidence = 1e5 * recents / pop
    pression = np.where(recents > 0, recents / pop, 0.0)                                              # cas récents par habitant ; sans cas récent elle est nulle, avec des cas et sans population elle est inconnue
    tendances = [trend(a, b, c) for a, b, c in zip(recents, precedents, anterieurs)]

    # ---- 2. pression d'importation
    imp = importation_pressure(f, pression)
    incomplete = relie & (imp["flow_unknown"] > 0)                                                    # reçoit un flux d'une zone touchée dont la pression est inconnue : la somme serait un minimum, elle reste manquante
    importation = np.where(relie & ~incomplete, imp["value"], np.nan)
    part_signalee = np.divide((imp["contributions"] * signalee[:, None]).sum(axis=0), imp["value"], out=np.full(n, np.nan), where=imp["value"] > 0)
    flux_touche_entrant = (f * (recents > 0)[:, None]).sum(axis=0)

    # ---- 3. potentiel de diffusion
    sortant = np.where(relie, f.sum(axis=1), np.nan)
    destinations = np.where(relie, (f > 0).sum(axis=1), np.nan)
    diversite = np.array([diversity(f[i]) if relie[i] else np.nan for i in range(n)])
    flux_touche_sortant = np.where(relie, (f * (recents > 0)[None, :]).sum(axis=1), np.nan)
    exportation = np.where(relie, f.sum(axis=1) * pression, np.nan)
    centralite = np.full(n, np.nan)
    fichier_centralite = mobilite / "zone_centrality.csv"
    if fichier_centralite.exists():
        c = pd.read_csv(fichier_centralite)
        c = c[(c["source_file"] == reference) & c["zs_id"].isin(rang)]
        centralite[c["zs_id"].map(rang).to_numpy()] = pd.to_numeric(c["pagerank"], errors="coerce").to_numpy(float)

    # ---- notes sur une même échelle, indice combiné, sensibilité
    notes = np.column_stack([rank_score(incidence), rank_score(importation), rank_score(sortant)])
    indice = combined(notes, poids) if poids is not None else np.full(n, np.nan)
    classement = np.full(n, np.nan)
    classe = np.isfinite(indice)
    if classe.any():
        classement[classe] = pd.Series(-indice[classe]).rank(method="min").to_numpy()
    haut_local, _ = high_flags(incidence, part_haute)
    haut_import, _ = high_flags(importation, part_haute)
    haut_diffusion, _ = high_flags(sortant, part_haute)
    haut_combine, _ = high_flags(indice, part_haute)
    n_haut = int(np.ceil(part_haute * np.isfinite(notes).all(axis=1).sum()))                           # effectif du groupe « élevé » parmi les zones dont les trois notes sont connues
    sens = sensitivity(notes, pas, n_haut)
    a_renforcer = haut_import & (recents == 0)                                                         # exposée aux zones touchées, sans cas confirmé sur la fenêtre

    # ---- points de contrôle activés par zone (contexte, si le registre est importé)
    actives = np.full(n, np.nan)
    registre = settings.processed / "surveillance" / "control_points_registry.csv"
    if registre.exists():
        r = pd.read_csv(registre)
        r = r[r["zs_id"].isin(rang) & r["status"].astype(str).str.lower().eq("true")]
        actives = np.zeros(n)
        np.add.at(actives, r["zs_id"].map(rang).to_numpy(), 1.0)

    def raison(i: int):
        if not dans_matrice[i]:
            return "zone absente de la matrice de mobilité"
        if not relie[i]:
            return "aucun flux publié avec une autre zone suivie"
        if incomplete[i]:
            return "une zone d'origine touchée n'a pas de population connue"
        if not np.isfinite(pop[i]):
            return "population manquante"
        return None

    table = pd.DataFrame({
        "zs_id": ids, "zs_name": zones["zs_name"], "province_name": zones["province_name"], "population": pop, "population_flag": np.where(signalee, FLAGGED, None),
        "cases_recent": recents, "cases_previous": precedents, "cases_earlier": anterieurs, "alerts_recent": alertes_recentes, "trend": tendances, "incidence_per_100k": incidence,
        "importation_pressure": importation, "importation_share_from_flagged_origins": np.where(relie, part_signalee, np.nan), "inflow": np.where(relie, f.sum(axis=0), np.nan),
        "inflow_from_affected_zones": np.where(relie, flux_touche_entrant, np.nan), "inflow_from_origins_without_population": np.where(relie, imp["flow_unknown"], np.nan),
        "outflow": sortant, "destinations": destinations, "effective_destinations": diversite, "outflow_to_affected_zones": flux_touche_sortant, "exportation_pressure": exportation, "pagerank": centralite,
        "score_local": notes[:, 0], "score_importation": notes[:, 1], "score_diffusion": notes[:, 2], "risk_index": indice, "risk_rank": classement,
        "rank_best": sens["rank_best"], "rank_worst": sens["rank_worst"], "high_share_across_weights": sens["high_share"],
        "high_local": haut_local, "high_importation": haut_import, "high_diffusion": haut_diffusion, "high_combined": haut_combine, "strengthen_surveillance": a_renforcer,
        "activated_control_points": actives, "missing_reason": [raison(i) for i in range(n)], "value_nature": "calculee",
    })
    epi.mkdir(parents=True, exist_ok=True)
    table.to_csv(epi / "risk_by_zone.csv", index=False)

    # ---- d'où vient la pression d'importation de chaque zone
    j, i = np.nonzero(imp["contributions"] > 0)
    origines = pd.DataFrame({"destination_zs_id": [ids[k] for k in i], "origin_zs_id": [ids[k] for k in j], "flow": f[j, i], "origin_cases_recent": recents[j], "origin_population": pop[j],
                             "contribution": imp["contributions"][j, i], "origin_population_flag": np.where(signalee[j], FLAGGED, None)})
    origines = origines.sort_values(["destination_zs_id", "contribution"], ascending=[True, False])
    origines.to_csv(epi / "risk_importation_origins.csv", index=False)

    # ---- évolution : cas de la fenêtre glissante et pression d'importation, à chaque semaine complète
    fins = completes[fenetre - 1:]
    pression_t = np.where(glissant > 0, glissant / pop[:, None], 0.0)
    importation_t = f.T @ np.where(np.isfinite(pression_t), pression_t, 0.0)
    importation_t[(f.T @ (~np.isfinite(pression_t)).astype(float)) > 0] = np.nan                       # même règle que pour la fenêtre récente : une origine à pression inconnue laisse la somme manquante
    importation_t[~relie] = np.nan
    series = pd.DataFrame({"zs_id": np.repeat(ids, len(fins)), "window_end_week": np.tile(fins, n), "cases_window": glissant.ravel(), "incidence_per_100k": (1e5 * glissant / pop[:, None]).ravel(),
                           "importation_pressure": importation_t.ravel()})
    series.to_csv(epi / "risk_series_by_zone_week.csv", index=False)

    # ---- aires de santé : risque local seulement (la mobilité n'est connue qu'entre zones)
    aires_fichier, pop_aires = epi / "cases_by_area_week.csv", population / "population_areas.csv"
    n_aires = 0
    a = pd.read_csv(aires_fichier) if aires_fichier.exists() else None
    if a is not None and {"as_id", "as_name"} <= set(a.columns):                                       # sans identifiant d'aire, le tableau par aire n'est pas produit
        a = a[a["zs_id"].isin(rang) & a["as_id"].notna() & a["week_start"].astype(str).isin(position)]
        a["k"] = a["week_start"].astype(str).map(position)
        dernier = len(completes) - 1
        recente, precedente = a["k"] > dernier - fenetre, (a["k"] <= dernier - fenetre) & (a["k"] > dernier - 2 * fenetre)
        a = a.assign(cases_recent=np.where(recente, a["cases"], 0.0), cases_previous=np.where(precedente, a["cases"], 0.0), cases_earlier=np.where(a["k"] <= dernier - 2 * fenetre, a["cases"], 0.0),
                     alerts_recent=np.where(recente, a["alerts"], 0.0))
        t = a.groupby(["zs_id", "as_id", "as_name"], as_index=False)[["cases_recent", "cases_previous", "cases_earlier", "alerts_recent"]].sum()
        if pop_aires.exists():
            t = t.merge(pd.read_csv(pop_aires, usecols=["as_id", "population"]).drop_duplicates("as_id"), on="as_id", how="left")
        else:
            t["population"] = np.nan
        t["incidence_per_100k"] = np.where(t["population"] > 0, 1e5 * t["cases_recent"] / t["population"].where(t["population"] > 0), np.nan)
        t["trend"] = [trend(x, y, z) for x, y, z in zip(t["cases_recent"], t["cases_previous"], t["cases_earlier"])]
        t["zone_population_flag"] = t["zs_id"].map(dict(zip(ids, np.where(signalee, FLAGGED, None))))
        t["value_nature"] = "calculee"
        t.to_csv(epi / "risk_by_area.csv", index=False)
        n_aires = int(len(t))

    def compte(masque):
        return int(np.asarray(masque, dtype=bool).sum())

    rapport = {
        "generated_at": now_iso(), "module": "risk_index", "level": "zone de santé",
        "data_date": str(date_donnees)[:10], "window_weeks": fenetre, "window_weeks_status": (cfg.get("window_weeks") or {}).get("status") if isinstance(cfg.get("window_weeks"), dict) else None,
        "recent_weeks": completes[-fenetre:], "previous_weeks": completes[-2 * fenetre:-fenetre], "series_weeks": fins,
        "mobility_matrix": {"file": reference, "period_label": (rapport_flux.get("reference") or {}).get("period_label"), "provider": rapport_flux.get("provider"),
                            "orientation_status": (rapport_flux.get("orientation") or {}).get("status"), "published_links": int((f > 0).sum()), "published_total": float(f.sum())},
        "weights": None if poids is None else dict(zip(DIMENSIONS, poids.tolist())), "weights_status": cfg.get("status") if poids is not None else "non_fixes",
        "normalisation": "0 pour une valeur nulle ; sinon rang parmi les zones à valeur positive, ramené entre 0 et 100",
        "high_class_share": part_haute, "sensitivity": {"step": pas, "weight_sets": sens["weight_sets"], "high_group_size": n_haut},
        "totals": {"zones": n, "cases_recent": float(recents.sum()), "cases_previous": float(precedents.sum()), "zones_with_recent_cases": compte(recents > 0),
                   "zones_with_new_outbreak": compte(np.array(tendances) == "nouveau foyer"), "zones_with_resurgence": compte(np.array(tendances) == "reprise"), "zones_rising": compte(np.array(tendances) == "hausse"),
                   "zones_without_population": compte(~np.isfinite(pop)), "zones_population_flagged": compte(signalee), "zones_absent_from_matrix": compte(~dans_matrice),
                   "zones_without_published_link": compte(dans_matrice & ~relie), "zones_importation_incomplete": compte(incomplete), "zones_ranked": compte(classe), "zones_silent": compte((alertes_recentes == 0)),
                   "high_local": compte(haut_local), "high_importation": compte(haut_import), "high_diffusion": compte(haut_diffusion), "high_combined": compte(haut_combine),
                   "strengthen_surveillance": compte(a_renforcer), "areas": n_aires},
        "definitions": {
            "cases_recent": f"cas confirmés des {fenetre} dernières semaines complètes (classification retenue à l'import épidémiologique)",
            "incidence_per_100k": "cas récents pour 100 000 habitants (population reconstituée de bas en haut)",
            "trend": "comparaison exacte avec la fenêtre précédente : hausse, baisse, stable ; sans cas dans la fenêtre précédente : nouveau foyer (aucun cas confirmé auparavant dans le fichier) "
                     "ou reprise (des cas plus anciens) ; plus de cas ; aucun cas",
            "importation_pressure": "somme, sur les zones de départ, du flux publié vers la zone multiplié par les cas récents par habitant de la zone de départ ; indice de classement, pas un nombre de cas attendus ; "
                                    "manquante si une zone de départ touchée n'a pas de population connue",
            "outflow": "flux publiés sortant de la zone vers les autres zones suivies (potentiel de diffusion)",
            "effective_destinations": "nombre effectif de destinations : exponentielle de l'entropie de Shannon des flux sortants",
            "exportation_pressure": "flux sortants multipliés par les cas récents par habitant de la zone",
            "score_*": "note de 0 à 100 de chaque dimension : 0 pour une valeur nulle, sinon rang parmi les zones à valeur positive ramené à 100",
            "risk_index": "moyenne des trois notes pondérée par risk_index.weights ; manquant si une note manque",
            "rank_best / rank_worst": "meilleur et plus mauvais rang de la zone sur tous les jeux de poids de la grille de sensibilité",
            "high_share_across_weights": "part des jeux de poids pour lesquels la zone est dans le groupe « élevé »",
            "high_*": f"zone parmi les {100 * part_haute:.0f} % de zones les plus hautes pour la dimension (valeur positive)",
            "strengthen_surveillance": "pression d'importation élevée et aucun cas confirmé sur la fenêtre : zone exposée aux zones touchées, à surveiller de près",
        },
        "limits": [
            "Ces indices classent des zones ; ce ne sont ni des probabilités d'infection ni des prévisions.",
            "Les cas sont les cas confirmés ; une grande part des alertes n'est pas classée dans la liste linéaire : la pression épidémiologique est un minimum.",
            "La mobilité est celle de la matrice de référence (changements de zone de résidence, valeurs publiées seulement) ; elle ne suit pas l'évolution des déplacements pendant l'épidémie.",
            "La population de certaines zones est « à vérifier » : leur incidence, et la pression qu'elles exercent sur leurs voisines, sont à lire avec prudence.",
            "Une zone sans alerte notifiée sur la fenêtre peut être une zone sans surveillance plutôt qu'une zone sans cas.",
            "Le taux de reproduction (Rt) n'est pas estimé.",
            "Les flux avec les zones hors des provinces suivies, et avec les pays voisins, ne sont pas comptés.",
        ] + ([] if (rapport_flux.get("orientation") or {}).get("status") == "confirmee" else [
            "Le sens de lecture de la matrice de mobilité (zone de départ, zone d'arrivée) est déclaré et non vérifié : s'il était inversé, la pression d'importation et le potentiel de diffusion seraient échangés."]),
        "outputs": ["processed/epidemiology/risk_by_zone.csv", "processed/epidemiology/risk_by_area.csv", "processed/epidemiology/risk_importation_origins.csv",
                    "processed/epidemiology/risk_series_by_zone_week.csv"],
    }
    (epi / "risk_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    if log:
        t = rapport["totals"]
        log.info(f"Fenêtre : semaines du {rapport['recent_weeks'][0]} au {rapport['recent_weeks'][-1]} ; {t['cases_recent']:.0f} cas confirmés dans {t['zones_with_recent_cases']} zones "
                 f"(fenêtre précédente : {t['cases_previous']:.0f})")
        log.info(f"Zones classées : {t['zones_ranked']} sur {n} ; élevé — local {t['high_local']}, importation {t['high_importation']}, diffusion {t['high_diffusion']}, combiné {t['high_combined']} ; "
                 f"surveillance à renforcer : {t['strengthen_surveillance']}")
    return rapport


def main(argv=None) -> int:
    argparse.ArgumentParser(description="EMIP : indices de risque par zone de santé (local, importation, diffusion, combiné)").parse_args(argv)
    settings = load_settings()
    log = get_logger("emip.epidemiology", settings.logs, prefix="risk_index")
    try:
        run(settings, load_model_parameters(), log=log)
    except RiskError as e:
        log.error(f"Indices de risque non calculés : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
