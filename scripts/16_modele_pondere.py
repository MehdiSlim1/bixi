"""Modèle B pondéré du test de transfert vers Sherbrooke (couche 1).

Usage (depuis le dossier BIXI), après les scripts 14 et 15 :
    .venv\\Scripts\\python scripts\\16_modele_pondere.py

Méthode fixée avant de regarder Sherbrooke 2026 (DECISIONS.md, docs/plan_couche1.md section 4) :
1. Chaque station est décrite par six chiffres : départs moyens par heure, part d'heures
   sans départ, part des départs de 7 h à 9 h (heures 7 et 8), part des départs de 16 h à
   19 h (heures 16 à 18), position relative, voisins à 500 m (moyenne). Sherbrooke sur
   2025, Montréal sur 2023-2025, les deux sur les mêmes dates : du 4 juillet au 16 novembre.
   Heures `evenement` écartées. Seules les stations d'au moins 7 jours actifs sur ces dates
   sont décrites : une description sur moins de jours n'est pas fiable (DECISIONS.md).
2. Une régression logistique (variables standardisées, réglages par défaut de
   scikit-learn) devine « Montréal ou Sherbrooke ». Poids d'une station de Montréal :
   p / (1 - p), plafonné au 99e centile, puis ramené à une moyenne de 1. Les stations
   de Montréal sans description (actives seulement hors de ces dates, ou moins de 7 jours)
   reçoivent 1.
3. Le modèle B (script 15 : mêmes 23 variables, réglages et 1 744 arbres) est réappris
   sur Montréal 2023-2025, chaque heure portant le poids de sa station.

Sorties : prévisions de Sherbrooke 2026 dans `previsions_transfert`, SANS mesure (elle se
fait dans le dernier script du test) ; table `poids_transfert` ; diagnostics affichés
(précision de la régression par validation croisée, coefficients, description moyenne
dans chaque ville avant et après pondération, taille effective) ; `importance_variables` ;
modèle dans Data/modeles/.
"""
import importlib.util
from pathlib import Path
import time

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def _charger_module(nom, fichier):
    spec = importlib.util.spec_from_file_location(nom, Path(__file__).resolve().parent / fichier)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m08 = _charger_module("modele_08", "08_modele_lightgbm.py")
m15 = _charger_module("modele_15", "15_modele_transferable.py")

MODELE = "lightgbm_pondere"
CIBLE = m15.CIBLE
ARBRES = m15.ARBRES
VARIABLES = m15.VARIABLES
APPRENTISSAGE = m15.APPRENTISSAGE
TEST = m15.TEST
DATES = ("07-04", "11-16")  # du 4 juillet au 16 novembre (Sherbrooke 2025)
DESCRIPTION = ["dep_moy", "part_sans_depart", "part_7h_9h", "part_16h_19h", "position_relative", "voisins_500m"]
CENTILE_PLAFOND = 0.99
JOURS_MIN = 7  # jours actifs minimum sur les dates de description


def decrire(con) -> pd.DataFrame:
    a1, a2 = APPRENTISSAGE
    d1, d2 = DATES
    return con.sql(
        f"""
        WITH d AS (
            SELECT reseau, station_id, departs, CAST(heure AS DATE) AS jour, hour(heure) AS h,
                   position_relative, voisins_500m
            FROM variables_transfert
            WHERE NOT evenement AND strftime(heure, '%m-%d') BETWEEN '{d1}' AND '{d2}'
              AND ((reseau = 'montreal' AND year(heure) BETWEEN {a1} AND {a2})
                   OR (reseau = 'sherbrooke' AND year(heure) = {TEST - 1}))
        )
        SELECT reseau, station_id, count(*) AS heures, count(DISTINCT jour) AS jours,
               sum(departs) AS total_departs,
               avg(departs) AS dep_moy,
               avg(CAST(departs = 0 AS DOUBLE)) AS part_sans_depart,
               -- Sans aucun départ, les parts horaires n'existent pas : 0 (stations comptées à part).
               coalesce(sum(departs) FILTER (WHERE h IN (7, 8)) / nullif(sum(departs), 0), 0) AS part_7h_9h,
               coalesce(sum(departs) FILTER (WHERE h IN (16, 17, 18)) / nullif(sum(departs), 0), 0) AS part_16h_19h,
               any_value(position_relative) AS position_relative,
               avg(voisins_500m) AS voisins_500m
        FROM d GROUP BY reseau, station_id
        HAVING count(DISTINCT jour) >= {JOURS_MIN}
        """
    ).df()


def ponderer(desc: pd.DataFrame) -> pd.DataFrame:
    x = desc[DESCRIPTION].to_numpy()
    y = (desc["reseau"] == "sherbrooke").astype(int).to_numpy()
    regression = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))

    plis = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    p_croisee = cross_val_predict(regression, x, y, cv=plis, method="predict_proba")[:, 1]
    print(f"Précision de la régression (AUC, validation croisée en 5 plis) : {roc_auc_score(y, p_croisee):.3f}")

    regression.fit(x, y)
    coefs = regression[-1].coef_[0]
    print("Coefficients (variables standardisées ; positif = plutôt Sherbrooke) :")
    for nom, c in sorted(zip(DESCRIPTION, coefs), key=lambda t: -abs(t[1])):
        print(f"  {nom:18s} {c:+.2f}")

    mtl = desc[desc["reseau"] == "montreal"].copy()
    p = regression.predict_proba(mtl[DESCRIPTION].to_numpy())[:, 1]
    rapport = p / (1 - p)
    plafond = np.quantile(rapport, CENTILE_PLAFOND)
    mtl["p"] = p
    mtl["poids"] = np.minimum(rapport, plafond)
    mtl["poids"] /= mtl["poids"].mean()
    print(f"Poids : {(rapport > plafond).sum()} stations plafonnées au 99e centile")
    return mtl


def diagnostics(desc: pd.DataFrame, mtl: pd.DataFrame):
    sher = desc[desc["reseau"] == "sherbrooke"]
    w = mtl["poids"].to_numpy()
    lignes = {
        "Sherbrooke 2025": sher[DESCRIPTION].mean(),
        "Montréal": mtl[DESCRIPTION].mean(),
        "Montréal pondéré": pd.Series(np.average(mtl[DESCRIPTION], axis=0, weights=w), index=DESCRIPTION),
    }
    print("\nDescription moyenne des stations (4 juillet-16 novembre) :")
    print(pd.DataFrame(lignes).T.round(3).to_string())

    effective = w.sum() ** 2 / (w ** 2).sum()
    ordre = np.sort(w)[::-1]
    dixieme = max(1, len(w) // 10)
    print(f"\nStations de Montréal décrites : {len(w)} ; sans aucun départ sur ces dates : "
          f"{(mtl['total_departs'] == 0).sum()} (Sherbrooke : {(sher['total_departs'] == 0).sum()})")
    print(f"Taille effective : {effective:.0f} stations ; les 10 % les plus lourdes portent "
          f"{100 * ordre[:dixieme].sum() / w.sum():.1f} % du poids ; poids max {w.max():.1f}, "
          f"médian {np.median(w):.3f}")


def stocker_poids(con, mtl):
    con.register("poids_df", mtl[["station_id", "p", "poids"]])
    con.execute(
        "CREATE OR REPLACE TABLE poids_transfert AS SELECT station_id, p, poids FROM poids_df ORDER BY poids DESC"
    )


def charger(con) -> pd.DataFrame:
    a1, a2 = APPRENTISSAGE
    df = con.sql(
        f"""
        SELECT v.station_id, v.heure, v.reseau, v.{CIBLE}, {", ".join("v." + c for c in VARIABLES)},
               coalesce(p.poids, 1.0) AS poids
        FROM variables_transfert v
        LEFT JOIN poids_transfert p USING (station_id)
        WHERE NOT v.evenement
          AND ((v.reseau = 'montreal' AND year(v.heure) BETWEEN {a1} AND {a2})
               OR (v.reseau = 'sherbrooke' AND year(v.heure) = {TEST}))
        """
    ).df()
    for col in VARIABLES:
        df[col] = df[col].astype("float32")
    return df


def main():
    con = duckdb.connect(m08.BASE)
    debut = time.time()

    desc = decrire(con)
    mtl = ponderer(desc)
    diagnostics(desc, mtl)
    stocker_poids(con, mtl)

    df = charger(con)
    appr = df[df["reseau"] == "montreal"]
    sher = df[df["reseau"] == "sherbrooke"].reset_index(drop=True)
    sans_description = appr.loc[~appr["station_id"].isin(mtl["station_id"]), "station_id"].nunique()
    print(f"\nApprentissage {len(appr):,} heures ({sans_description} stations sans description, poids 1), "
          f"Sherbrooke {TEST} {len(sher):,} ({time.time() - debut:.0f} s)", flush=True)

    t = time.time()
    jeu = lgb.Dataset(appr[VARIABLES], appr[CIBLE], weight=appr["poids"])
    modele = lgb.train(m08.PARAMETRES, jeu, num_boost_round=ARBRES)
    modele.save_model(m08.DOSSIER_MODELES / f"{MODELE}_{CIBLE}.txt")
    print(f"Apprentissage : {ARBRES} arbres, {time.time() - t:.0f} s", flush=True)
    del appr, jeu

    gain = modele.feature_importance(importance_type="gain")
    con.execute("DELETE FROM importance_variables WHERE modele = ?", [MODELE])
    con.executemany(
        "INSERT INTO importance_variables VALUES (?, ?, ?, ?)",
        [(MODELE, CIBLE, v, float(g / gain.sum())) for v, g in zip(VARIABLES, gain)],
    )

    # Prévisions de Sherbrooke 2026, stockées sans mesure.
    sher["prevision"] = modele.predict(sher[VARIABLES])
    con.execute("DELETE FROM previsions_transfert WHERE modele = ?", [MODELE])
    con.register("sher_df", sher[["station_id", "heure", CIBLE, "prevision"]])
    con.execute(f"INSERT INTO previsions_transfert SELECT '{MODELE}', station_id, heure, {CIBLE}, prevision FROM sher_df")
    m15.controler_sherbrooke(con, sher)

    print("\nPart du gain, 8 premières variables :")
    print(con.sql(
        f"""
        SELECT variable, round(100 * part_gain, 1) AS part_pct FROM importance_variables
        WHERE modele = '{MODELE}' ORDER BY part_gain DESC LIMIT 8
        """
    ))
    con.close()
    print(f"Total : {time.time() - debut:.0f} s")


if __name__ == "__main__":
    main()
