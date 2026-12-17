"""Mesure unique du test de transfert vers Sherbrooke (couche 1).

Usage (depuis le dossier BIXI), après les scripts 12 et 15 à 17 :
    .venv\\Scripts\\python scripts\\18_mesure_transfert.py

Ce script ne doit être lancé qu'une fois. Tout ce qui le précède (méthode, modèles,
prévisions, mesure, règle de lecture) est commité avant. Le relancer à l'identique
redonne le même résultat ; le modifier après avoir vu les chiffres ferait de Sherbrooke
2026 un test vu deux fois.

Méthode (DECISIONS.md, docs/plan_couche1.md section 4) :
1. Essai à blanc, avant de regarder Sherbrooke : « zéro partout » doit donner 100 %, et
   le code doit redonner les WAPE horaires déjà publiés pour Montréal 2026 (modèle final,
   modèle B, base saisonnière). Sinon, arrêt.
2. Montréal 2026 au WAPE par station et par jour (modèle final, modèle B, base
   saisonnière), pour comparer les deux villes à la même échelle.
3. Sherbrooke 2026, cinq méthodes (et « zéro partout » comme repère), trois périodes
   (toute la saison ; mois vus : 4 juillet-31 octobre ; mois non vus : 15 avril-3 juillet) :
   WAPE et MAE par station et par jour (mesure principale), déviance de Poisson horaire,
   WAPE horaire, prévu / réel.
4. Règle de lecture : écarts modèle B − modèle local et B pondéré − B au WAPE par station
   et par jour, intervalle à 95 % par tirage des stations avec remise (2 000 tirages,
   graine 42). Écart net si l'intervalle ne contient pas 0.

Sorties : tables `resultats_transfert` et `comparaisons_transfert`.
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
m12 = _charger_module("modele_12", "12_test_final_2026.py")
m15 = _charger_module("modele_15", "15_modele_transferable.py")

TEST = 2026
CIBLE = "departs"
DEBUT_MOIS_VUS = pd.Timestamp("2026-07-04")  # Sherbrooke 2025 commence le 4 juillet
METHODES = ["base_naive", "base_saisonniere", "lightgbm_local", "lightgbm_transferable", "lightgbm_pondere"]
COMPARAISONS = [
    ("Montréal apporte-t-il quelque chose ? (B − local)", "lightgbm_transferable", "lightgbm_local"),
    ("La pondération aide-t-elle ? (B pondéré − B)", "lightgbm_pondere", "lightgbm_transferable"),
]
TIRAGES = 2000
GRAINE = 42
TOLERANCE = 1e-6


# ---------------------------------------------------------------------------
# Mesures (df : une ligne par station et par heure, colonnes station_id, heure, reel, prevision)
# ---------------------------------------------------------------------------

def par_station_jour(df: pd.DataFrame) -> pd.DataFrame:
    return (df.assign(jour=df["heure"].dt.date)
              .groupby(["station_id", "jour"], as_index=False)[["reel", "prevision"]].sum())


def wape(reel, prevision) -> float:
    return float(np.abs(reel - prevision).sum() / reel.sum())


def deviance_poisson(reel, prevision) -> float:
    p = np.maximum(prevision, 1e-9)
    terme = np.where(reel > 0, reel * np.log(np.where(reel > 0, reel, 1) / p), 0.0)
    return float(2 * np.mean(terme - (reel - p)))


def mesures(df: pd.DataFrame) -> dict:
    j = par_station_jour(df)
    return {
        "wape_station_jour": wape(j["reel"].to_numpy(), j["prevision"].to_numpy()),
        "mae_station_jour": float(np.abs(j["reel"] - j["prevision"]).mean()),
        "deviance_horaire": deviance_poisson(df["reel"].to_numpy(), df["prevision"].to_numpy()),
        "wape_horaire": wape(df["reel"].to_numpy(), df["prevision"].to_numpy()),
        "prevu_sur_reel": float(df["prevision"].sum() / df["reel"].sum()),
        "heures": float(len(df)),
        "stations": float(df["station_id"].nunique()),
    }


def ecart_avec_intervalle(df_a: pd.DataFrame, df_b: pd.DataFrame, rng) -> tuple:
    """WAPE station-jour de A − celui de B, intervalle à 95 % par tirage des stations."""
    def sommes(df):
        j = par_station_jour(df)
        j["erreur"] = np.abs(j["reel"] - j["prevision"])
        return j.groupby("station_id")[["erreur", "reel"]].sum()

    a, b = sommes(df_a), sommes(df_b).reindex(sommes(df_a).index)
    err_a, err_b, reel = a["erreur"].to_numpy(), b["erreur"].to_numpy(), a["reel"].to_numpy()
    ecart = err_a.sum() / reel.sum() - err_b.sum() / reel.sum()
    n = len(reel)
    tirages = rng.integers(0, n, size=(TIRAGES, n))
    r = reel[tirages].sum(axis=1)
    ecarts = err_a[tirages].sum(axis=1) / r - err_b[tirages].sum(axis=1) / r
    bas, haut = np.quantile(ecarts, [0.025, 0.975])
    return float(ecart), float(bas), float(haut)


# ---------------------------------------------------------------------------
# 1-2. Montréal 2026 : essai à blanc et WAPE par station et par jour
# ---------------------------------------------------------------------------

def previsions_montreal(con) -> dict:
    """Prévisions horaires de Montréal 2026 : modèle final, modèle B, base saisonnière."""
    final = con.sql(
        f"""
        SELECT station_id, heure, {CIBLE} AS reel, {", ".join(m08.VARIABLES)}
        FROM variables_modele WHERE reseau = 'montreal' AND NOT evenement AND year(heure) = {TEST}
        """
    ).df()
    for col in m08.VARIABLES:
        final[col] = final[col].astype("category" if col == "arrondissement" else "float32")
    modele = lgb.Booster(model_file=str(m08.DOSSIER_MODELES / "lightgbm_final_departs.txt"))
    final["prevision"] = modele.predict(final[m08.VARIABLES])

    b = con.sql(
        f"""
        SELECT station_id, heure, {CIBLE} AS reel, {", ".join(m15.VARIABLES)}
        FROM variables_transfert WHERE reseau = 'montreal' AND NOT evenement AND year(heure) = {TEST}
        """
    ).df()
    for col in m15.VARIABLES:
        b[col] = b[col].astype("float32")
    modele = lgb.Booster(model_file=str(m08.DOSSIER_MODELES / "lightgbm_transferable_departs.txt"))
    b["prevision"] = modele.predict(b[m15.VARIABLES])

    bases = m12.previsions_bases(con).merge(final[["station_id", "heure", "reel"]], on=["station_id", "heure"])
    garder = ["station_id", "heure", "reel", "prevision"]
    return {
        "lightgbm_final": final[garder],
        "lightgbm_transferable": b[garder],
        "base_saisonniere": bases.rename(columns={"base_saisonniere_departs": "prevision"})[garder],
    }


def essai_a_blanc(con, mtl: dict):
    publies = {
        "lightgbm_final": ("lightgbm_final", f"test {TEST}"),
        "lightgbm_transferable": ("lightgbm_transferable", f"cout transfert {TEST}"),
        "base_saisonniere": ("base_saisonniere", f"test {TEST}"),
    }
    print("1. Essai à blanc (Montréal 2026, WAPE horaire, toutes les stations)")
    zero = mtl["lightgbm_final"].assign(prevision=0.0)
    w0 = wape(zero["reel"].to_numpy(), zero["prevision"].to_numpy())
    print(f"   zéro partout : {100 * w0:.4f} %")
    ok = abs(w0 - 1) < TOLERANCE
    for nom, (modele, periode) in publies.items():
        attendu = con.sql(
            f"""
            SELECT wape FROM resultats_modeles
            WHERE modele = '{modele}' AND periode = '{periode}' AND cible = '{CIBLE}' AND groupe = 'toutes'
            """
        ).fetchall()[0][0]
        obtenu = wape(mtl[nom]["reel"].to_numpy(), mtl[nom]["prevision"].to_numpy())
        print(f"   {nom:22s} : publié {100 * attendu:.4f} %, recalculé {100 * obtenu:.4f} %")
        ok &= abs(obtenu - attendu) < TOLERANCE
    if not ok:
        raise SystemExit("Essai à blanc raté : rien n'est mesuré sur Sherbrooke.")
    print("   essai réussi\n")


# ---------------------------------------------------------------------------
# 3-4. Sherbrooke 2026
# ---------------------------------------------------------------------------

def periodes(df: pd.DataFrame) -> dict:
    return {
        "toute la saison": df,
        "mois vus (4 juil.-31 oct.)": df[df["heure"] >= DEBUT_MOIS_VUS],
        "mois non vus (15 avril-3 juil.)": df[df["heure"] < DEBUT_MOIS_VUS],
    }


def main():
    con = duckdb.connect(m08.BASE)
    debut = time.time()

    mtl = previsions_montreal(con)
    essai_a_blanc(con, mtl)

    lignes = []
    for nom, df in mtl.items():
        for mesure, valeur in mesures(df).items():
            lignes.append(("montreal", nom, "toute la saison", mesure, valeur))
    del mtl

    sher = con.sql(
        f"""
        SELECT modele, station_id, heure, {CIBLE} AS reel, prevision
        FROM previsions_transfert ORDER BY modele, station_id, heure
        """
    ).df()
    par_methode = {m: sher[sher["modele"] == m].drop(columns="modele").reset_index(drop=True) for m in METHODES}
    par_methode["zero"] = par_methode["base_naive"].assign(prevision=0.0)
    reference = par_methode["base_naive"][["station_id", "heure", "reel"]]
    for m, df in par_methode.items():
        if len(df) != len(reference) or not df[["station_id", "heure", "reel"]].equals(reference):
            raise SystemExit(f"Prévisions de {m} non alignées sur les autres méthodes.")

    for m, df in par_methode.items():
        for periode, sous in periodes(df).items():
            for mesure, valeur in mesures(sous).items():
                lignes.append(("sherbrooke", m, periode, mesure, valeur))

    rng = np.random.default_rng(GRAINE)
    comparaisons = []
    for question, a, b in COMPARAISONS:
        pa, pb = periodes(par_methode[a]), periodes(par_methode[b])
        for periode in pa:
            ecart, bas, haut = ecart_avec_intervalle(pa[periode], pb[periode], rng)
            net = not (bas <= 0 <= haut)
            comparaisons.append((question, periode, ecart, bas, haut, net))

    resultats = pd.DataFrame(lignes, columns=["reseau", "modele", "periode", "mesure", "valeur"])
    comp = pd.DataFrame(comparaisons, columns=["question", "periode", "ecart", "bas", "haut", "net"])
    con.register("resultats_df", resultats)
    con.register("comp_df", comp)
    con.execute("CREATE OR REPLACE TABLE resultats_transfert AS SELECT * FROM resultats_df")
    con.execute("CREATE OR REPLACE TABLE comparaisons_transfert AS SELECT * FROM comp_df")

    # Affichage, une fois tout calculé et stocké.
    pd.set_option("display.width", 200)
    print("2. Montréal 2026 (toutes les stations) :")
    print(con.sql(
        """
        PIVOT (SELECT modele, mesure, round(valeur, 3) AS v FROM resultats_transfert WHERE reseau = 'montreal'
               AND mesure IN ('wape_station_jour', 'mae_station_jour', 'wape_horaire', 'prevu_sur_reel'))
        ON mesure USING first(v) ORDER BY wape_station_jour
        """
    ))
    print("3. Sherbrooke 2026, WAPE par station et par jour (mesure principale) :")
    print(con.sql(
        """
        PIVOT (SELECT modele, periode, round(100 * valeur, 1) AS v FROM resultats_transfert
               WHERE reseau = 'sherbrooke' AND mesure = 'wape_station_jour')
        ON periode USING first(v) ORDER BY "toute la saison"
        """
    ))
    print("   Sherbrooke 2026, toute la saison, toutes les mesures :")
    print(con.sql(
        """
        PIVOT (SELECT modele, mesure, round(valeur, 3) AS v FROM resultats_transfert
               WHERE reseau = 'sherbrooke' AND periode = 'toute la saison' AND mesure NOT IN ('heures', 'stations'))
        ON mesure USING first(v) ORDER BY wape_station_jour
        """
    ))
    print("4. Règle de lecture (WAPE station-jour, écart en points ; négatif = la première méthode fait mieux) :")
    print(con.sql(
        """
        SELECT question, periode, round(100 * ecart, 1) AS ecart_points,
               round(100 * bas, 1) AS bas, round(100 * haut, 1) AS haut,
               CASE WHEN net THEN 'net' ELSE 'pas de différence nette' END AS lecture
        FROM comparaisons_transfert
        """
    ).df().to_string(index=False))
    con.close()
    print(f"\nTotal : {time.time() - debut:.0f} s")


if __name__ == "__main__":
    main()
