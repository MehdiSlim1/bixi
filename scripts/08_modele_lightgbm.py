"""Premier modèle de demande : LightGBM, objectif Poisson (couche 1).

Usage (depuis le dossier BIXI), après le script 07 :
    .venv\\Scripts\\python scripts\\08_modele_lightgbm.py

Méthode (DECISIONS.md) : un modèle global pour les départs, un autre pour les
arrivées, réseau de Montréal, heures `evenement` écartées. Apprentissage sur
2023-2024, validation sur 2025 (arrêt de l'apprentissage quand l'erreur sur 2025
ne baisse plus, et comparaison aux deux bases). 2026 n'est pas lu.

Sorties :
- lignes `lightgbm_v1` dans la table `resultats_modeles` (WAPE, MAE) ;
- table `importance_variables` : part de chaque variable dans le gain du modèle ;
- modèles enregistrés dans Data/modeles/ (non versionnés).
"""
from pathlib import Path
import time

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"
DOSSIER_MODELES = RACINE / "Data" / "modeles"

MODELE = "lightgbm_v1"
APPRENTISSAGE = (2023, 2024)
VALIDATION = 2025

VARIABLES = [
    # 1. Calendrier
    "heure_du_jour", "jour_semaine", "mois", "jour_annee", "ferie", "veille_ferie",
    # 2. Météo du jour
    "temp_moy", "temp_min", "temp_max", "pluie_mm", "neige_cm", "neige_sol_cm",
    # 3. Station
    "latitude", "longitude", "arrondissement", "anciennete_jours", "voisins_500m",
    # 4. Historique récent
    "dep_veille_meme_heure", "dep_7j_avant_meme_heure", "dep_moy_7j_meme_heure",
    "arr_veille_meme_heure", "arr_7j_avant_meme_heure", "arr_moy_7j_meme_heure",
    "dep_total_veille", "arr_total_veille",
]
PARAMETRES = {
    "objective": "poisson",
    "learning_rate": 0.05,
    "num_leaves": 255,
    "min_data_in_leaf": 200,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "seed": 42,
    "num_threads": 16,
    "verbose": -1,
}
TOURS_MAX = 3000
ARRET_SANS_PROGRES = 50


def charger(con) -> pd.DataFrame:
    a1, _ = APPRENTISSAGE
    df = con.sql(
        f"""
        SELECT station_id, year(heure) AS annee, departs, arrivees, {", ".join(VARIABLES)}
        FROM variables_modele
        WHERE reseau = 'montreal' AND NOT evenement
          AND year(heure) BETWEEN {a1} AND {VALIDATION}
        """
    ).df()
    for col in VARIABLES:
        if col == "arrondissement":
            df[col] = df[col].astype("category")
        else:
            df[col] = df[col].astype("float32")
    return df


def mesurer(con, cible, valid, prevision, connues):
    reel = valid[cible].to_numpy()
    groupe = np.where(valid["station_id"].isin(connues), "connues", "nouvelles")
    lignes = []
    for nom, masque in [("toutes", np.ones(len(valid), bool)), ("connues", groupe == "connues"),
                        ("nouvelles", groupe == "nouvelles")]:
        ecart = np.abs(reel[masque] - prevision[masque])
        lignes.append((MODELE, f"validation {VALIDATION}", cible, nom, int(masque.sum()),
                       float(reel[masque].sum()), float(ecart.sum() / reel[masque].sum()), float(ecart.mean())))
    con.executemany("INSERT INTO resultats_modeles VALUES (?, ?, ?, ?, ?, ?, ?, ?)", lignes)


def main():
    con = duckdb.connect(BASE)
    debut = time.time()
    df = charger(con)
    a1, a2 = APPRENTISSAGE
    appr = df[df["annee"].between(a1, a2)]
    valid = df[df["annee"] == VALIDATION]
    connues = set(appr["station_id"].unique())
    print(f"Données : {len(appr):,} lignes d'apprentissage, {len(valid):,} de validation ({time.time() - debut:.0f} s)")

    con.execute("DELETE FROM resultats_modeles WHERE modele = ?", [MODELE])
    con.execute(
        "CREATE TABLE IF NOT EXISTS importance_variables (modele VARCHAR, cible VARCHAR, variable VARCHAR, part_gain DOUBLE)"
    )
    con.execute("DELETE FROM importance_variables WHERE modele = ?", [MODELE])
    DOSSIER_MODELES.mkdir(parents=True, exist_ok=True)

    for cible in ("departs", "arrivees"):
        t = time.time()
        jeu_appr = lgb.Dataset(appr[VARIABLES], appr[cible], categorical_feature=["arrondissement"], free_raw_data=False)
        jeu_valid = lgb.Dataset(valid[VARIABLES], valid[cible], reference=jeu_appr)
        modele = lgb.train(
            PARAMETRES, jeu_appr, num_boost_round=TOURS_MAX, valid_sets=[jeu_valid],
            callbacks=[lgb.early_stopping(ARRET_SANS_PROGRES, verbose=False), lgb.log_evaluation(200)],
        )
        prevision = modele.predict(valid[VARIABLES], num_iteration=modele.best_iteration)
        mesurer(con, cible, valid, prevision, connues)
        modele.save_model(DOSSIER_MODELES / f"{MODELE}_{cible}.txt", num_iteration=modele.best_iteration)

        gain = modele.feature_importance("gain", iteration=modele.best_iteration)
        con.executemany(
            "INSERT INTO importance_variables VALUES (?, ?, ?, ?)",
            [(MODELE, cible, v, float(g / gain.sum())) for v, g in zip(VARIABLES, gain)],
        )
        print(f"{cible} : {modele.best_iteration} arbres, {time.time() - t:.0f} s")

    print(con.sql(
        """
        SELECT cible, groupe, modele, round(100 * wape, 1) AS wape_pct, round(mae, 3) AS mae_velos
        FROM resultats_modeles WHERE periode = 'validation 2025'
        ORDER BY cible DESC, groupe DESC, wape
        """
    ))
    print(con.sql(
        """
        SELECT variable, round(100 * part_gain, 1) AS pct_gain_departs
        FROM importance_variables WHERE modele = ? AND cible = 'departs'
        ORDER BY part_gain DESC LIMIT 12
        """,
        params=[MODELE],
    ))
    con.close()


if __name__ == "__main__":
    main()
