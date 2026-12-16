"""Courbe d'apprentissage : une année d'historique contre deux (couche 1).

Usage (depuis le dossier BIXI), après le script 08 :
    .venv\\Scripts\\python scripts\\10_courbe_apprentissage.py

Question : une année de données en plus (2022) aiderait-elle le modèle ?
On ne l'a pas sur le disque ; on mesure donc ce qu'a apporté la dernière année
ajoutée. Le modèle des départs est réentraîné sur 2024 seule, avec les mêmes
réglages que `lightgbm_v1` (appris sur 2023-2024), et comparé sur 2025.

Les groupes « connues » et « nouvelles » gardent la définition de `lightgbm_v1`
(stations vues en 2023-2024), pour comparer les mêmes stations.

Sortie : lignes `lightgbm_2024_seule` dans `resultats_modeles`.
"""
import importlib.util
from pathlib import Path
import time

import lightgbm as lgb
import numpy as np
import duckdb

_chemin = Path(__file__).resolve().parent / "08_modele_lightgbm.py"
_spec = importlib.util.spec_from_file_location("modele_08", _chemin)
m08 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m08)

CIBLE = "departs"
MODELE = "lightgbm_2024_seule"
ANNEES = (2024,)


def main():
    con = duckdb.connect(m08.BASE)
    df = m08.charger(con)
    a1, a2 = m08.APPRENTISSAGE
    connues = set(df.loc[df["annee"].between(a1, a2), "station_id"].unique())
    appr = df[df["annee"].isin(ANNEES)]
    valid = df[df["annee"] == m08.VALIDATION]
    print(f"Apprentissage : {len(appr):,} lignes ({', '.join(map(str, ANNEES))})", flush=True)

    t = time.time()
    jeu_appr = lgb.Dataset(appr[m08.VARIABLES], appr[CIBLE], categorical_feature=["arrondissement"], free_raw_data=False)
    jeu_valid = lgb.Dataset(valid[m08.VARIABLES], valid[CIBLE], reference=jeu_appr)
    booster = lgb.train(
        m08.PARAMETRES, jeu_appr, num_boost_round=m08.TOURS_MAX, valid_sets=[jeu_valid],
        callbacks=[lgb.early_stopping(m08.ARRET_SANS_PROGRES, verbose=False)],
    )
    prevision = booster.predict(valid[m08.VARIABLES], num_iteration=booster.best_iteration)
    print(f"{booster.best_iteration} arbres, {time.time() - t:.0f} s", flush=True)

    reel = valid[CIBLE].to_numpy()
    nouvelle = ~valid["station_id"].isin(connues).to_numpy()
    lignes = []
    for nom, masque in [("toutes", np.ones(len(valid), bool)), ("connues", ~nouvelle), ("nouvelles", nouvelle)]:
        ecart = np.abs(reel[masque] - prevision[masque])
        lignes.append((MODELE, f"validation {m08.VALIDATION}", CIBLE, nom, int(masque.sum()),
                       float(reel[masque].sum()), float(ecart.sum() / reel[masque].sum()), float(ecart.mean())))
    con.execute("DELETE FROM resultats_modeles WHERE modele = ?", [MODELE])
    con.executemany("INSERT INTO resultats_modeles VALUES (?, ?, ?, ?, ?, ?, ?, ?)", lignes)

    print(con.sql(
        f"""
        SELECT groupe, modele, round(100 * wape, 1) AS wape_pct, round(mae, 3) AS mae_velos
        FROM resultats_modeles
        WHERE cible = '{CIBLE}' AND periode = 'validation {m08.VALIDATION}'
          AND modele IN ('{MODELE}', '{m08.MODELE}')
        ORDER BY groupe DESC, modele
        """
    ))
    con.close()


if __name__ == "__main__":
    main()
