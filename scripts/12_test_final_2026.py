"""Test final unique sur 2026 (couche 1).

Usage (depuis le dossier BIXI), après les scripts 07 et 08 :
    .venv\\Scripts\\python scripts\\12_test_final_2026.py

Méthode fixée avant de regarder 2026 (DECISIONS.md) :
- apprentissage sur 2023-2025, prévision de 2026 (jusqu'au 31 octobre) ;
- réseau de Montréal, heures `evenement` écartées ;
- mêmes variables et réglages que `lightgbm_v1`, nombre d'arbres fixé à celui
  trouvé en validation (pas d'arrêt automatique : 2026 ne sert qu'à mesurer) ;
- les deux bases recalculées sur 2023-2025 ;
- stations connues (vues en 2023-2025) et nouvelles mesurées à part, détail par mois.

Ce script ne doit être lancé qu'une fois. Le relancer à l'identique redonne le même
résultat ; le modifier après avoir vu 2026 ferait de 2026 une seconde validation.

Sorties : lignes « test 2026 » dans `resultats_modeles`, table `test_2026_par_mois`,
modèles dans Data/modeles/.
"""
import importlib.util
from pathlib import Path
import time

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

_chemin = Path(__file__).resolve().parent / "08_modele_lightgbm.py"
_spec = importlib.util.spec_from_file_location("modele_08", _chemin)
m08 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m08)

APPRENTISSAGE = (2023, 2025)
TEST = 2026
PERIODE = f"test {TEST}"
ARBRES = {"departs": 1744, "arrivees": 2303}  # trouvés en validation (script 08)
MODELE = "lightgbm_final"
BASES = {"base_naive": ["jour_semaine", "h"], "base_saisonniere": ["mois", "jour_semaine", "h"]}


def previsions_bases(con) -> pd.DataFrame:
    """Prévisions des deux bases pour chaque heure de 2026 (moyennes apprises sur 2023-2025)."""
    a1, a2 = APPRENTISSAGE
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE donnees AS
        SELECT station_id, heure, departs, arrivees, year(heure) AS annee,
               month(heure) AS mois, dayofweek(heure) AS jour_semaine, hour(heure) AS h
        FROM demande_station_heure
        WHERE reseau = 'montreal' AND NOT evenement AND year(heure) BETWEEN {a1} AND {TEST}
        """
    )
    resultat = con.sql(f"SELECT station_id, heure FROM donnees WHERE annee = {TEST}").df()
    for modele, cles in BASES.items():
        c = ", ".join(cles)
        prev = con.sql(
            f"""
            WITH appr AS (SELECT * FROM donnees WHERE annee BETWEEN {a1} AND {a2}),
            s AS (SELECT station_id, {c}, avg(departs) AS d, avg(arrivees) AS a FROM appr GROUP BY ALL),
            t AS (SELECT {c}, avg(departs) AS d, avg(arrivees) AS a FROM appr GROUP BY ALL)
            SELECT v.station_id, v.heure,
                   coalesce(s.d, t.d, 0) AS {modele}_departs, coalesce(s.a, t.a, 0) AS {modele}_arrivees
            FROM donnees v
            LEFT JOIN s USING (station_id, {c})
            LEFT JOIN t USING ({c})
            WHERE v.annee = {TEST}
            """
        ).df()
        resultat = resultat.merge(prev, on=["station_id", "heure"], how="left")
    return resultat


def charger(con) -> pd.DataFrame:
    a1, _ = APPRENTISSAGE
    df = con.sql(
        f"""
        SELECT station_id, heure, year(heure) AS annee, departs, arrivees, {", ".join(m08.VARIABLES)}
        FROM variables_modele
        WHERE reseau = 'montreal' AND NOT evenement AND year(heure) BETWEEN {a1} AND {TEST}
        """
    ).df()
    for col in m08.VARIABLES:
        df[col] = df[col].astype("category" if col == "arrondissement" else "float32")
    return df


def mesures(reel, prevision):
    ecart = np.abs(reel - prevision)
    return {"heures": len(reel), "total_reel": float(reel.sum()), "wape": float(ecart.sum() / reel.sum()),
            "mae": float(ecart.mean()), "prevu_sur_reel": float(prevision.sum() / reel.sum())}


def main():
    con = duckdb.connect(m08.BASE)
    debut = time.time()
    df = charger(con)
    a1, a2 = APPRENTISSAGE
    appr = df[df["annee"].between(a1, a2)]
    test = df[df["annee"] == TEST].reset_index(drop=True)
    del df
    test = test.merge(previsions_bases(con), on=["station_id", "heure"], how="left", validate="one_to_one")
    connues = set(appr["station_id"].unique())
    test["groupe"] = np.where(test["station_id"].isin(connues), "connues", "nouvelles")
    print(f"Apprentissage {len(appr):,} lignes, test {len(test):,} lignes, "
          f"{(test['groupe'] == 'nouvelles').groupby(test['station_id']).first().sum()} stations nouvelles "
          f"({time.time() - debut:.0f} s)", flush=True)

    for cible, arbres in ARBRES.items():
        t = time.time()
        jeu = lgb.Dataset(appr[m08.VARIABLES], appr[cible], categorical_feature=["arrondissement"])
        modele = lgb.train(m08.PARAMETRES, jeu, num_boost_round=arbres)
        modele.save_model(m08.DOSSIER_MODELES / f"{MODELE}_{cible}.txt")
        test[f"{MODELE}_{cible}"] = modele.predict(test[m08.VARIABLES])
        print(f"{cible} : {arbres} arbres, {time.time() - t:.0f} s", flush=True)

    lignes, par_mois = [], []
    test["mois_num"] = test["heure"].dt.month
    for modele in (MODELE, *BASES):
        for cible in ARBRES:
            prev = f"{modele}_{cible}"
            for groupe, sous in [("toutes", test), *test.groupby("groupe")]:
                m = mesures(sous[cible].to_numpy(), sous[prev].to_numpy())
                lignes.append((modele, PERIODE, cible, groupe, m["heures"], m["total_reel"], m["wape"], m["mae"]))
            for mois, sous in test.groupby("mois_num"):
                m = mesures(sous[cible].to_numpy(), sous[prev].to_numpy())
                par_mois.append({"modele": modele, "cible": cible, "mois": int(mois), **m})

    con.execute("DELETE FROM resultats_modeles WHERE periode = ?", [PERIODE])
    con.executemany("INSERT INTO resultats_modeles VALUES (?, ?, ?, ?, ?, ?, ?, ?)", lignes)
    con.register("par_mois_df", pd.DataFrame(par_mois))
    con.execute("CREATE OR REPLACE TABLE test_2026_par_mois AS SELECT * FROM par_mois_df")

    print(con.sql(
        f"""
        SELECT cible, groupe, modele, heures, round(100 * wape, 1) AS wape_pct, round(mae, 3) AS mae_velos
        FROM resultats_modeles WHERE periode = '{PERIODE}'
        ORDER BY cible DESC, groupe DESC, wape
        """
    ))
    print(con.sql(
        f"""
        PIVOT (SELECT mois, modele, round(100 * wape, 1) AS w FROM test_2026_par_mois WHERE cible = 'departs')
        ON modele USING first(w) ORDER BY mois
        """
    ))
    print(con.sql(
        f"""
        SELECT mois, round(prevu_sur_reel, 2) AS prevu_sur_reel
        FROM test_2026_par_mois WHERE cible = 'departs' AND modele = '{MODELE}' ORDER BY mois
        """
    ))
    con.close()


if __name__ == "__main__":
    main()
