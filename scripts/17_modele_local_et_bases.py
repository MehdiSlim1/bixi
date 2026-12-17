"""Modèle local et bases de Sherbrooke, pour le test de transfert (couche 1).

Usage (depuis le dossier BIXI), après les scripts 14 et 15 :
    .venv\\Scripts\\python scripts\\17_modele_local_et_bases.py

Ce que ferait un exploitant de Sherbrooke avec ses seules données (2025 : du 4 juillet au
16 novembre), pour savoir si Montréal apporte plus que l'historique local.
Méthode fixée avant de regarder Sherbrooke 2026 (DECISIONS.md, docs/plan_couche1.md section 4) :

1. Bases, apprises sur toute l'année 2025 :
   - naïve : moyenne de la station par jour de la semaine × heure ; station nouvelle :
     moyenne du réseau pour la même case ;
   - saisonnière : moyenne de la station par mois × jour de la semaine × heure, puis du
     réseau ; un mois jamais vu (avril à juin) reprend la base naïve au lieu de 0.
2. Modèle local : mêmes 23 variables que le modèle B (script 15).
   - Deux réglages comparés, appris sur le 4 juillet-31 août 2025, arrêt automatique sur
     septembre-octobre 2025 (50 arbres sans progrès) : ceux de Montréal (255 feuilles,
     200 heures par feuille au moins) et la taille d'arbre par défaut de LightGBM
     (31 feuilles, 20 heures), le reste identique. Le meilleur WAPE de validation par
     station et par jour l'emporte (mesure principale du test, DECISIONS.md).
   - Réappris sur toute l'année 2025 avec son nombre d'arbres.

Sorties : prévisions de Sherbrooke 2026 des trois méthodes dans `previsions_transfert`,
SANS mesure (elle se fait dans le script 18) ; validation 2025 affichée (2025 seulement) ;
`importance_variables` ; modèle dans Data/modeles/.
"""
import importlib.util
from pathlib import Path
import time

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd


def _charger_module(nom, fichier):
    spec = importlib.util.spec_from_file_location(nom, Path(__file__).resolve().parent / fichier)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m08 = _charger_module("modele_08", "08_modele_lightgbm.py")
m15 = _charger_module("modele_15", "15_modele_transferable.py")

MODELE = "lightgbm_local"
CIBLE = m15.CIBLE
VARIABLES = m15.VARIABLES
ANNEE_APPR = 2025
TEST = 2026
DEBUT_VALIDATION = pd.Timestamp("2025-09-01")
FIN_VALIDATION = pd.Timestamp("2025-11-01")  # exclue
REGLAGES = {
    "montreal": m08.PARAMETRES,
    "taille_par_defaut": {**m08.PARAMETRES, "num_leaves": 31, "min_data_in_leaf": 20},
}
CLES_NAIVE = ["jour_semaine", "heure_du_jour"]
CLES_SAISON = ["mois", "jour_semaine", "heure_du_jour"]


def charger(con) -> pd.DataFrame:
    df = con.sql(
        f"""
        SELECT station_id, heure, year(heure) AS annee, {CIBLE}, {", ".join(VARIABLES)}
        FROM variables_transfert
        WHERE reseau = 'sherbrooke' AND NOT evenement AND year(heure) IN ({ANNEE_APPR}, {TEST})
        """
    ).df()
    for col in VARIABLES:
        df[col] = df[col].astype("float32")
    return df


def wape(reel, prevision):
    return float(np.abs(reel - prevision).sum() / reel.sum())


def wape_station_jour(df: pd.DataFrame, prevision) -> float:
    """WAPE sur les départs additionnés par station et par jour (mesure principale du test,
    DECISIONS.md) : à l'heure, 86 % des heures de Sherbrooke sont vides et le WAPE classe
    « zéro partout » devant une prévision juste de la moyenne."""
    jours = df[["station_id", CIBLE]].assign(jour=df["heure"].dt.date, prevision=np.asarray(prevision))
    totaux = jours.groupby(["station_id", "jour"])[[CIBLE, "prevision"]].sum()
    return wape(totaux[CIBLE].to_numpy(), totaux["prevision"].to_numpy())


# ---------------------------------------------------------------------------
# 1. Bases
# ---------------------------------------------------------------------------

def moyenne(appr, test, cles):
    """Moyenne de la station pour la case, sinon du réseau (NaN si la case n'existe nulle part)."""
    par_station = appr.groupby(["station_id", *cles])[CIBLE].mean().rename("s")
    par_reseau = appr.groupby(cles)[CIBLE].mean().rename("r")
    t = test[["station_id", *cles]].join(par_station, on=["station_id", *cles]).join(par_reseau, on=cles)
    return t["s"].fillna(t["r"])


def bases(appr, test) -> dict:
    naive = moyenne(appr, test, CLES_NAIVE)
    saison = moyenne(appr, test, CLES_SAISON)
    repli = saison.isna()
    print(f"Base saisonnière : {repli.sum():,} heures sur {len(test):,} sans mois vu en {ANNEE_APPR}, "
          f"reprises de la base naïve ; base naïve sans aucune case : {naive.isna().sum()}")
    return {"base_naive": naive.fillna(0), "base_saisonniere": saison.fillna(naive).fillna(0)}


# ---------------------------------------------------------------------------
# 2. Modèle local
# ---------------------------------------------------------------------------

def choisir_reglages(annee: pd.DataFrame):
    appr = annee[annee["heure"] < DEBUT_VALIDATION]
    valid = annee[(annee["heure"] >= DEBUT_VALIDATION) & (annee["heure"] < FIN_VALIDATION)]
    print(f"Choix des réglages : apprentissage {len(appr):,} heures (4 juillet-31 août), "
          f"validation {len(valid):,} (septembre-octobre)")
    resultats = {}
    for nom, parametres in REGLAGES.items():
        jeu_appr = lgb.Dataset(appr[VARIABLES], appr[CIBLE], free_raw_data=False)
        jeu_valid = lgb.Dataset(valid[VARIABLES], valid[CIBLE], reference=jeu_appr)
        modele = lgb.train(
            parametres, jeu_appr, num_boost_round=m08.TOURS_MAX, valid_sets=[jeu_valid],
            callbacks=[lgb.early_stopping(m08.ARRET_SANS_PROGRES, verbose=False)],
        )
        arbres = modele.best_iteration
        prevision = modele.predict(valid[VARIABLES], num_iteration=arbres)
        w = wape_station_jour(valid, prevision)
        resultats[nom] = (w, arbres)
        print(f"  {nom:18s} : WAPE station-jour de validation {100 * w:.1f} % "
              f"(horaire {100 * wape(valid[CIBLE].to_numpy(), prevision):.1f} %), {arbres} arbres")
    choix = min(resultats, key=lambda n: resultats[n][0])
    print(f"  retenu : {choix}")
    return choix, resultats[choix][1]


def stocker(con, test, modele, prevision):
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS previsions_transfert (
            modele VARCHAR, station_id BIGINT, heure TIMESTAMP, departs BIGINT, prevision DOUBLE)
        """
    )
    con.execute("DELETE FROM previsions_transfert WHERE modele = ?", [modele])
    df = test[["station_id", "heure", CIBLE]].assign(prevision=np.asarray(prevision, dtype=float))
    con.register("prev_df", df)
    con.execute(f"INSERT INTO previsions_transfert SELECT '{modele}', station_id, heure, {CIBLE}, prevision FROM prev_df")
    con.unregister("prev_df")
    print(f"\n{modele} :")
    m15.controler_sherbrooke(con, df)


def main():
    con = duckdb.connect(m08.BASE)
    debut = time.time()
    df = charger(con)
    annee = df[df["annee"] == ANNEE_APPR].reset_index(drop=True)
    test = df[df["annee"] == TEST].reset_index(drop=True)
    nouvelles = set(test["station_id"]) - set(annee["station_id"])
    print(f"Sherbrooke {ANNEE_APPR} : {len(annee):,} heures ; {TEST} : {len(test):,} heures, "
          f"{test['station_id'].nunique()} stations dont {len(nouvelles)} nouvelles\n")

    previsions = bases(annee, test)

    print()
    choix, arbres = choisir_reglages(annee)
    jeu = lgb.Dataset(annee[VARIABLES], annee[CIBLE])
    modele = lgb.train(REGLAGES[choix], jeu, num_boost_round=arbres)
    modele.save_model(m08.DOSSIER_MODELES / f"{MODELE}_{CIBLE}.txt")
    print(f"Réappris sur toute l'année {ANNEE_APPR} : {arbres} arbres, réglages « {choix} »")
    previsions[MODELE] = modele.predict(test[VARIABLES])

    gain = modele.feature_importance(importance_type="gain")
    con.execute("DELETE FROM importance_variables WHERE modele = ?", [MODELE])
    con.executemany(
        "INSERT INTO importance_variables VALUES (?, ?, ?, ?)",
        [(MODELE, CIBLE, v, float(g / gain.sum())) for v, g in zip(VARIABLES, gain)],
    )

    for nom, prevision in previsions.items():
        stocker(con, test, nom, prevision)

    print("\nPart du gain du modèle local, 8 premières variables :")
    print(con.sql(
        f"""
        SELECT variable, round(100 * part_gain, 1) AS part_pct FROM importance_variables
        WHERE modele = '{MODELE}' ORDER BY part_gain DESC LIMIT 8
        """
    ))
    print(con.sql("SELECT modele, count(*) AS heures FROM previsions_transfert GROUP BY modele ORDER BY modele"))
    con.close()
    print(f"Total : {time.time() - debut:.0f} s")


if __name__ == "__main__":
    main()
