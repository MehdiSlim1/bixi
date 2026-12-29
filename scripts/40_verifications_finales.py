"""Vérifications finales : prévision simple récente, météo, hasard et seuils de midi.

Usage (depuis le dossier BIXI), après les scripts 12, 23, 33, 36 et 37 :
    .venv\\Scripts\\python scripts\\40_verifications_finales.py

Analyses ajoutées après toutes les mesures officielles : rien n'est appris ni réglé ici.
1. Prévision (Montréal, départs, 2026, même périmètre que le test final) : le modèle face à la moyenne des
   7 derniers jours à la même heure. Contrairement aux bases du script 05, elle voit l'année en cours,
   comme le modèle. Sans aucun jour récent, elle reprend la base saisonnière.
2. Météo : même modèle avec la météo de la veille à la place de celle du jour. C'est une borne pessimiste :
   une vraie prévision météo ferait mieux.
3. Hasard : erreur qui resterait si les départs suivaient une loi de Poisson dont le modèle donne le vrai taux.
4. Midi : ce que vaut chaque équipe ajoutée au-delà de 20, selon la valeur d'un retour et la durée d'un arrêt.
5. Prépare le script 41 : courbes de coût et soldes de nuit calculés avec la moyenne des 7 derniers jours.

Sorties : tables `verification_previsions`, `inventaires_cibles_moy7` et `soldes_nuit_moy7`.
"""
import importlib.util
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.stats import poisson


def importer(nom):
    spec = importlib.util.spec_from_file_location(nom, Path(__file__).resolve().parent / f"{nom}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m12, m23 = importer("12_test_final_2026"), importer("23_inventaires_cibles")
m08 = m12.m08
METEO = ["temp_moy", "temp_min", "temp_max", "pluie_mm", "neige_cm", "neige_sol_cm"]
PRIX, VALEUR, JOURS = 900, 2, 190  # $ par équipe ; $ par client sauvé ; 25 avril au 31 octobre 2026


def erreur_poisson(taux, prevu):
    """Écart absolu moyen entre un comptage de Poisson et la valeur prévue."""
    k = np.floor(prevu)
    return taux - prevu + 2 * (prevu * poisson.cdf(k, taux) - taux * poisson.cdf(k - 1, taux))


def previsions(con):
    df = con.sql(
        f"""
        SELECT station_id, heure, departs AS reel, {", ".join(m08.VARIABLES)}
        FROM variables_modele WHERE reseau = 'montreal' AND NOT evenement AND year(heure) = {m12.TEST}
        """
    ).df()
    x = df[m08.VARIABLES].copy()
    for col in m08.VARIABLES:
        x[col] = x[col].astype("category" if col == "arrondissement" else "float32")
    modele = lgb.Booster(model_file=str(m08.DOSSIER_MODELES / f"{m12.MODELE}_departs.txt"))
    df["modele"] = modele.predict(x, num_threads=14)
    veille = con.sql(f"SELECT jour + INTERVAL 1 DAY AS jour, {', '.join(METEO)} FROM meteo_jour").df().set_index("jour")
    veille = veille.reindex(df["heure"].dt.normalize())
    for col in METEO:
        x[col] = veille[col].to_numpy("float32")
    df["meteo_veille"] = modele.predict(x, num_threads=14)
    df = df.merge(m12.previsions_bases(con)[["station_id", "heure", "base_saisonniere_departs"]],
                  on=["station_id", "heure"], validate="one_to_one")
    df["moyenne_7_jours"] = df["dep_moy_7j_meme_heure"].fillna(df["base_saisonniere_departs"])
    df["mois"], df["jour"] = df["heure"].dt.month, df["heure"].dt.normalize()

    noms = ["modele", "moyenne_7_jours", "base_saisonniere_departs", "meteo_veille"]
    jours = df.groupby(["station_id", "jour", "mois"], as_index=False)[["reel", *noms]].sum()
    total = df["reel"].sum()
    lignes = [(n, 0, (df[n] - df["reel"]).abs().sum() / total, (jours[n] - jours["reel"]).abs().sum() / total) for n in noms]
    for mois, j in jours.groupby("mois"):
        h = df[df["mois"] == mois]
        lignes += [(n, mois, (h[n] - h["reel"]).abs().sum() / h["reel"].sum(),
                    (j[n] - j["reel"]).abs().sum() / j["reel"].sum()) for n in noms]
    res = pd.DataFrame(lignes, columns=["prevision", "mois", "wape_heure", "wape_jour"])  # mois 0 : toute la période
    print("1 et 2. Erreur en 2026, départs\n", res[res["mois"] == 0].round(4).to_string(index=False))
    print(res.pivot(index="mois", columns="prevision", values="wape_jour").round(3).to_string())

    t, tj = df["modele"].to_numpy(), jours["modele"].to_numpy()
    print(f"3. Hasard seul, à l'heure : {erreur_poisson(t, t).sum() / t.sum():.1%} si on prévoit la moyenne, "
          f"{erreur_poisson(t, poisson.median(t)).sum() / t.sum():.1%} si on prévoit la médiane ; "
          f"par jour : {erreur_poisson(tj, tj).sum() / tj.sum():.1%}")
    return res


def seuils_midi(con):
    lignes = con.sql("""SELECT scenario_id, sum(departs_refuses), sum(retours_refuses)
                        FROM 'Data/powerbi/clients_perdus.parquet' WHERE scenario_id >= 5 GROUP BY 1""").fetchall()
    perdus = {s: (d / JOURS, r / JOURS) for s, d, r in lignes}  # 5 : 20 la nuit ; 6 : 30 la nuit ; 7 : 20 + 10 à midi
    gain = {s: [(perdus[5][i] - perdus[s][i]) / 10 for i in (0, 1)] for s in (6, 7)}
    print(f"4. Valeur d'une équipe de la 21e à la 30e, départ à {VALEUR} $ (2026, OR-Tools)")
    for w in (1, 0.87, 0.8, 0.65, 0.5, 0):
        nuit, midi = (VALEUR * (gain[s][0] + w * gain[s][1]) for s in (6, 7))
        print(f"   retour à {w:4.0%} d'un départ : nuit {nuit:4.0f} $, midi {midi:4.0f} $")
    print(f"   midi vaut {PRIX} $ si un retour vaut {(PRIX / VALEUR - gain[7][0]) / gain[7][1]:.0%} d'un départ")
    print(con.sql(f"""
        WITH s AS (SELECT scenario, sum(departs_refuses + retours_refuses) / {JOURS} AS p
                   FROM mesure_deux_tournees WHERE jour >= '2026-04-25' GROUP BY 1)
        SELECT scenario, round(p) AS perdus_par_jour,
               round(((SELECT p FROM s WHERE scenario = '20 nuit') - p) * {VALEUR} / 10) AS valeur_par_equipe_ajoutee
        FROM s ORDER BY scenario"""))


def preparer_tournees(con):
    """Mêmes courbes qu'au script 23, avec la moyenne des 7 derniers jours à la place du modèle."""
    con.execute("""
        CREATE OR REPLACE TABLE soldes_nuit_moy7 AS
        SELECT station_id, heure::DATE AS jour,
               sum(coalesce(arr_moy_7j_meme_heure, 0) - coalesce(dep_moy_7j_meme_heure, 0)) AS solde_prevu
        FROM variables_modele
        WHERE reseau = 'montreal' AND NOT evenement AND hour(heure) < 5 AND year(heure) IN (2025, 2026)
          AND strftime(heure, '%m-%d') BETWEEN '04-15' AND '10-31'
        GROUP BY ALL""")
    df = con.sql("""
        SELECT v.station_id, i.jour, i.capacite, coalesce(v.dep_moy_7j_meme_heure, 0) AS d, coalesce(v.arr_moy_7j_meme_heure, 0) AS a
        FROM variables_modele v JOIN inventaires_cibles i ON i.station_id = v.station_id AND i.jour = v.heure::DATE
        WHERE v.reseau = 'montreal' AND NOT v.evenement AND hour(v.heure) >= 5 ORDER BY v.station_id, v.heure""").df()
    cles = df[["station_id", "jour"]].to_numpy().reshape(-1, m23.HEURES, 2)
    assert (cles == cles[:, :1]).all(), "journée incomplète"
    cibles = df.iloc[::m23.HEURES][["station_id", "jour", "capacite"]].reset_index(drop=True)
    assert len(cibles) == con.sql("SELECT count(*) FROM inventaires_cibles").fetchall()[0][0]
    cibles["courbe"] = m23.courbes_de_cout(*(df[c].to_numpy().reshape(-1, m23.HEURES) for c in "da"), cibles["capacite"].to_numpy())
    con.register("cibles", cibles)
    con.execute("CREATE OR REPLACE TABLE inventaires_cibles_moy7 AS SELECT * FROM cibles")
    print(f"5. inventaires_cibles_moy7 : {len(cibles):,} courbes")


def main():
    con = duckdb.connect(m08.BASE)
    res = previsions(con)
    con.register("res", res)
    con.execute("CREATE OR REPLACE TABLE verification_previsions AS SELECT * FROM res")
    seuils_midi(con)
    preparer_tournees(con)
    con.close()


if __name__ == "__main__":
    main()
