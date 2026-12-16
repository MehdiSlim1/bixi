"""Test de sensibilité du bouche-trou (couche 1).

Usage (depuis le dossier BIXI), après les scripts 07 et 08 :
    .venv\\Scripts\\python scripts\\11_sensibilite_bouche_trou.py

Question : le choix de combler les trous de 7 jours ou moins (DECISIONS.md)
change-t-il les conclusions ? On refait la demande et les variables avec 3 et
14 jours, on réentraîne le modèle des départs (mêmes réglages que `lightgbm_v1`)
et on compare sur 2025.

Les trois tableaux n'ont pas les mêmes lignes : un bouche-trou plus long ajoute des
heures à 0. On compare donc deux choses :
- chaque modèle sur ses propres heures de 2025 (ce que chaque règle « croit » mesurer) ;
- les trois modèles sur les mêmes heures : celles de la règle à 3 jours, présentes
  dans les trois tableaux.

Les tables intermédiaires (`demande_bt3`, `variables_bt3`…) sont supprimées à la fin.
Sortie : la table `sensibilite_bouche_trou`.
"""
import importlib.util
from pathlib import Path
import time

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

DOSSIER = Path(__file__).resolve().parent


def charger_script(nom):
    spec = importlib.util.spec_from_file_location(nom.replace(".py", ""), DOSSIER / nom)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m04 = charger_script("04_demande_station_heure.py")
m07 = charger_script("07_variables.py")
m08 = charger_script("08_modele_lightgbm.py")

CIBLE = "departs"
VALEURS = (3, 7, 14)
REFERENCE = 7  # valeur retenue : ses tables et son modèle existent déjà


def tables(n):
    if n == REFERENCE:
        return "demande_station_heure", "variables_modele"
    return f"demande_bt{n}", f"variables_bt{n}"


def charger(con, table_variables):
    a1, _ = m08.APPRENTISSAGE
    df = con.sql(
        f"""
        SELECT station_id, heure, year(heure) AS annee, {CIBLE}, {", ".join(m08.VARIABLES)}
        FROM {table_variables}
        WHERE reseau = 'montreal' AND NOT evenement
          AND year(heure) BETWEEN {a1} AND {m08.VALIDATION}
        """
    ).df()
    for col in m08.VARIABLES:
        df[col] = df[col].astype("category" if col == "arrondissement" else "float32")
    return df


def wape(reel, prevision):
    return float(np.abs(reel - prevision).sum() / reel.sum())


def main():
    con = duckdb.connect(m08.BASE)
    m07.creer_feries(con)
    m07.creer_voisins(con)

    for n in VALEURS:
        if n == REFERENCE:
            continue
        t = time.time()
        demande, variables = tables(n)
        m04.creer_demande(con, table=demande, bouche_trou=n)
        m04.marquer_evenements(con, table=demande)
        m07.creer_variables(con, source=demande, cible=variables)
        print(f"Tables à {n} jours : {time.time() - t:.0f} s", flush=True)

    # Heures communes : celles de la règle la plus courte, en 2025.
    communes = con.sql(
        f"""
        SELECT station_id, heure FROM {tables(min(VALEURS))[1]}
        WHERE reseau = 'montreal' AND NOT evenement AND year(heure) = {m08.VALIDATION}
        """
    ).df()
    communes["commune"] = True

    lignes = []
    for n in VALEURS:
        t = time.time()
        df = charger(con, tables(n)[1])
        a1, a2 = m08.APPRENTISSAGE
        appr = df[df["annee"].between(a1, a2)]
        valid = df[df["annee"] == m08.VALIDATION]
        if n == REFERENCE:
            booster = lgb.Booster(model_file=str(m08.DOSSIER_MODELES / f"{m08.MODELE}_{CIBLE}.txt"))
            arbres = booster.num_trees()
            prevision = booster.predict(valid[m08.VARIABLES])
        else:
            jeu_appr = lgb.Dataset(appr[m08.VARIABLES], appr[CIBLE], categorical_feature=["arrondissement"],
                                   free_raw_data=False)
            jeu_valid = lgb.Dataset(valid[m08.VARIABLES], valid[CIBLE], reference=jeu_appr)
            booster = lgb.train(
                m08.PARAMETRES, jeu_appr, num_boost_round=m08.TOURS_MAX, valid_sets=[jeu_valid],
                callbacks=[lgb.early_stopping(m08.ARRET_SANS_PROGRES, verbose=False)],
            )
            arbres = booster.best_iteration
            prevision = booster.predict(valid[m08.VARIABLES], num_iteration=arbres)

        reel = valid[CIBLE].to_numpy()
        dans_communes = (
            valid[["station_id", "heure"]].merge(communes, on=["station_id", "heure"], how="left")["commune"]
            .fillna(False).to_numpy(bool)
        )
        lignes.append({
            "bouche_trou_jours": n,
            "heures_apprentissage": len(appr),
            "pct_zeros_apprentissage": float((appr[CIBLE] == 0).mean()),
            "heures_validation": len(valid),
            "wape_ses_heures": wape(reel, prevision),
            "heures_communes": int(dans_communes.sum()),
            "wape_heures_communes": wape(reel[dans_communes], prevision[dans_communes]),
            "prevu_sur_reel_communes": float(prevision[dans_communes].sum() / reel[dans_communes].sum()),
            "arbres": arbres,
        })
        print(f"{n} jours : {arbres} arbres, {time.time() - t:.0f} s", flush=True)
        del df, appr, valid

    resultat = pd.DataFrame(lignes)
    con.register("resultat_df", resultat)
    con.execute("CREATE OR REPLACE TABLE sensibilite_bouche_trou AS SELECT * FROM resultat_df")
    for n in VALEURS:
        if n != REFERENCE:
            for table in tables(n):
                con.execute(f"DROP TABLE IF EXISTS {table}")
    print(con.sql(
        """
        SELECT bouche_trou_jours, heures_apprentissage, round(100 * pct_zeros_apprentissage, 1) AS pct_zeros,
               round(100 * wape_ses_heures, 1) AS wape_ses_heures_pct,
               round(100 * wape_heures_communes, 1) AS wape_communes_pct,
               round(prevu_sur_reel_communes, 3) AS prevu_sur_reel, arbres
        FROM sensibilite_bouche_trou ORDER BY bouche_trou_jours
        """
    ))
    con.close()


if __name__ == "__main__":
    main()
