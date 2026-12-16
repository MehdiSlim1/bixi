"""Apport de chaque groupe de variables (couche 1).

Usage (depuis le dossier BIXI), après le script 08 :
    .venv\\Scripts\\python scripts\\09_apport_groupes.py

Méthode : on retire un groupe à la fois (calendrier, météo, station, historique),
on réentraîne le modèle des départs avec les mêmes réglages que `lightgbm_v1`, et
on mesure de combien l'erreur de la validation 2025 remonte. Plus l'erreur remonte,
plus le groupe apporte une information que les autres ne donnent pas.

Départs seulement : les arrivées se comportent de la même façon (script 08) et
chaque entraînement prend environ 25 minutes.

Sortie : lignes `lightgbm_sans_<groupe>` dans `resultats_modeles`.
"""
import importlib.util
from pathlib import Path
import time

import duckdb
import lightgbm as lgb
import numpy as np

# Le script 08 commence par un chiffre : on le charge par son chemin pour réutiliser
# ses réglages et sa liste de variables, sans les recopier.
_chemin = Path(__file__).resolve().parent / "08_modele_lightgbm.py"
_spec = importlib.util.spec_from_file_location("modele_08", _chemin)
m08 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m08)

CIBLE = "departs"
GROUPES = {
    "calendrier": ["heure_du_jour", "jour_semaine", "mois", "jour_annee", "ferie", "veille_ferie"],
    "meteo": ["temp_moy", "temp_min", "temp_max", "pluie_mm", "neige_cm", "neige_sol_cm"],
    "station": ["latitude", "longitude", "arrondissement", "anciennete_jours", "voisins_500m"],
    "historique": [
        "dep_veille_meme_heure", "dep_7j_avant_meme_heure", "dep_moy_7j_meme_heure",
        "arr_veille_meme_heure", "arr_7j_avant_meme_heure", "arr_moy_7j_meme_heure",
        "dep_total_veille", "arr_total_veille",
    ],
}


def mesurer(con, modele, valid, prevision, connues):
    reel = valid[CIBLE].to_numpy()
    nouvelle = ~valid["station_id"].isin(connues).to_numpy()
    lignes = []
    for nom, masque in [("toutes", np.ones(len(valid), bool)), ("connues", ~nouvelle), ("nouvelles", nouvelle)]:
        ecart = np.abs(reel[masque] - prevision[masque])
        lignes.append((modele, f"validation {m08.VALIDATION}", CIBLE, nom, int(masque.sum()),
                       float(reel[masque].sum()), float(ecart.sum() / reel[masque].sum()), float(ecart.mean())))
    con.executemany("INSERT INTO resultats_modeles VALUES (?, ?, ?, ?, ?, ?, ?, ?)", lignes)


def main():
    # Les groupes doivent couvrir exactement les variables du modèle complet.
    assert sorted(v for g in GROUPES.values() for v in g) == sorted(m08.VARIABLES)

    con = duckdb.connect(m08.BASE)
    df = m08.charger(con)
    a1, a2 = m08.APPRENTISSAGE
    appr = df[df["annee"].between(a1, a2)]
    valid = df[df["annee"] == m08.VALIDATION]
    connues = set(appr["station_id"].unique())

    for groupe, retirees in GROUPES.items():
        t = time.time()
        modele = f"lightgbm_sans_{groupe}"
        variables = [v for v in m08.VARIABLES if v not in retirees]
        categorielles = ["arrondissement"] if "arrondissement" in variables else []
        jeu_appr = lgb.Dataset(appr[variables], appr[CIBLE], categorical_feature=categorielles, free_raw_data=False)
        jeu_valid = lgb.Dataset(valid[variables], valid[CIBLE], reference=jeu_appr)
        booster = lgb.train(
            m08.PARAMETRES, jeu_appr, num_boost_round=m08.TOURS_MAX, valid_sets=[jeu_valid],
            callbacks=[lgb.early_stopping(m08.ARRET_SANS_PROGRES, verbose=False)],
        )
        prevision = booster.predict(valid[variables], num_iteration=booster.best_iteration)
        con.execute("DELETE FROM resultats_modeles WHERE modele = ? AND cible = ?", [modele, CIBLE])
        mesurer(con, modele, valid, prevision, connues)
        print(f"Sans {groupe} : {booster.best_iteration} arbres, {time.time() - t:.0f} s", flush=True)

    print(con.sql(
        f"""
        WITH r AS (SELECT * FROM resultats_modeles
                   WHERE cible = '{CIBLE}' AND periode = 'validation {m08.VALIDATION}'
                     AND modele LIKE 'lightgbm%')
        SELECT r.groupe, r.modele, round(100 * r.wape, 1) AS wape_pct,
               round(100 * (r.wape - c.wape), 1) AS hausse_points
        FROM r JOIN r c ON c.groupe = r.groupe AND c.modele = '{m08.MODELE}'
        ORDER BY r.groupe DESC, r.wape
        """
    ))
    con.close()


if __name__ == "__main__":
    main()
