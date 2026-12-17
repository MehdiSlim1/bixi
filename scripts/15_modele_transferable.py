"""Modèle B (transférable) du test de transfert vers Sherbrooke (couche 1).

Usage (depuis le dossier BIXI), après le script 14 :
    .venv\\Scripts\\python scripts\\15_modele_transferable.py

Méthode fixée avant de regarder Sherbrooke (DECISIONS.md, docs/plan_couche1.md section 4) :
- appris sur Montréal 2023-2025 (heures `evenement` écartées), départs seulement ;
- variables du script 08 sans latitude, longitude ni arrondissement (elles décrivent un
  lieu de Montréal), plus `position_relative` (script 14) ;
- réglages du script 08 tels quels, 1 744 arbres fixes (nombre trouvé en validation),
  sans arrêt automatique.

Sorties :
- prévisions de Sherbrooke 2026 dans `previsions_transfert`, SANS les comparer à la
  réalité : la mesure se fait une seule fois, dans le dernier script du test, quand
  tous les modèles existent. Contrôles seulement : prévisions complètes et positives,
  moyenne du même ordre que la demande de Sherbrooke 2025 ;
- coût du retrait de la position absolue, mesuré sur Montréal 2026 (déjà utilisé comme
  test par le script 12, rien n'y est réglé) : lignes « cout transfert 2026 » dans
  `resultats_modeles`, à comparer à `lightgbm_final` ;
- part de chaque variable dans le gain (`importance_variables`) ; modèle dans Data/modeles/.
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

MODELE = "lightgbm_transferable"
CIBLE = "departs"
ARBRES = 1744  # trouvé en validation pour les départs (script 08)
APPRENTISSAGE = (2023, 2025)
TEST = 2026
PERIODE_MONTREAL = f"cout transfert {TEST}"
RETIREES = ["latitude", "longitude", "arrondissement"]
VARIABLES = [v for v in m08.VARIABLES if v not in RETIREES] + ["position_relative"]


def charger(con) -> pd.DataFrame:
    a1, _ = APPRENTISSAGE
    df = con.sql(
        f"""
        SELECT station_id, heure, reseau, year(heure) AS annee, {CIBLE}, {", ".join(VARIABLES)}
        FROM variables_transfert
        WHERE NOT evenement
          AND ((reseau = 'montreal' AND year(heure) BETWEEN {a1} AND {TEST})
               OR (reseau = 'sherbrooke' AND year(heure) = {TEST}))
        """
    ).df()
    for col in VARIABLES:
        df[col] = df[col].astype("float32")
    return df


def mesures(reel, prevision):
    ecart = np.abs(reel - prevision)
    return len(reel), float(reel.sum()), float(ecart.sum() / reel.sum()), float(ecart.mean())


def cout_sur_montreal(con, mtl, connues):
    """WAPE du modèle B sur Montréal 2026, à côté du modèle final (avec position absolue)."""
    mtl = mtl.assign(groupe=np.where(mtl["station_id"].isin(connues), "connues", "nouvelles"))
    lignes = [
        (MODELE, PERIODE_MONTREAL, CIBLE, groupe, *mesures(sous[CIBLE].to_numpy(), sous["prevision"].to_numpy()))
        for groupe, sous in [("toutes", mtl), *mtl.groupby("groupe")]
    ]
    con.execute("DELETE FROM resultats_modeles WHERE modele = ? AND periode = ?", [MODELE, PERIODE_MONTREAL])
    con.executemany("INSERT INTO resultats_modeles VALUES (?, ?, ?, ?, ?, ?, ?, ?)", lignes)
    print(con.sql(
        f"""
        SELECT b.groupe, b.heures, f.heures AS heures_final,
               round(100 * f.wape, 1) AS wape_final_pct, round(100 * b.wape, 1) AS wape_b_pct,
               round(100 * (b.wape - f.wape), 1) AS cout_points,
               round(f.mae, 3) AS mae_final, round(b.mae, 3) AS mae_b
        FROM resultats_modeles b
        JOIN resultats_modeles f ON f.groupe = b.groupe AND f.cible = b.cible
             AND f.modele = 'lightgbm_final' AND f.periode = 'test {TEST}'
        WHERE b.modele = '{MODELE}' AND b.periode = '{PERIODE_MONTREAL}' AND b.cible = '{CIBLE}'
        ORDER BY b.groupe DESC
        """
    ))


def stocker_sherbrooke(con, sher):
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS previsions_transfert (
            modele VARCHAR, station_id BIGINT, heure TIMESTAMP, departs BIGINT, prevision DOUBLE)
        """
    )
    con.execute("DELETE FROM previsions_transfert WHERE modele = ?", [MODELE])
    con.register("sher_df", sher[["station_id", "heure", CIBLE, "prevision"]])
    con.execute(f"INSERT INTO previsions_transfert SELECT '{MODELE}', station_id, heure, {CIBLE}, prevision FROM sher_df")


def controler_sherbrooke(con, sher):
    """Contrôles sans regarder la demande réelle de 2026."""
    prev = sher["prevision"]
    reference = con.sql(
        f"""
        SELECT avg({CIBLE}) FROM demande_station_heure
        WHERE reseau = 'sherbrooke' AND NOT evenement AND year(heure) = {TEST - 1}
        """
    ).fetchall()[0][0]
    print(f"Sherbrooke {TEST} : {len(sher):,} heures, {sher['station_id'].nunique()} stations ; "
          f"prévisions vides {prev.isna().sum()}, négatives {(prev < 0).sum()}")
    print(f"  moyenne prévue {prev.mean():.3f} départ par heure "
          f"(demande réelle de {TEST - 1} : {reference:.3f}, pour l'ordre de grandeur)")
    if prev.isna().any() or (prev < 0).any():
        raise SystemExit("Prévisions de Sherbrooke incomplètes ou négatives.")


def main():
    con = duckdb.connect(m08.BASE)
    debut = time.time()
    df = charger(con)
    a1, a2 = APPRENTISSAGE
    est_mtl = df["reseau"] == "montreal"
    appr = df[est_mtl & df["annee"].between(a1, a2)]
    mtl = df[est_mtl & (df["annee"] == TEST)].reset_index(drop=True)
    sher = df[df["reseau"] == "sherbrooke"].reset_index(drop=True)
    connues = set(appr["station_id"].unique())
    print(f"{len(VARIABLES)} variables ; apprentissage {len(appr):,} heures, Montréal {TEST} {len(mtl):,}, "
          f"Sherbrooke {TEST} {len(sher):,} ({time.time() - debut:.0f} s)", flush=True)

    t = time.time()
    jeu = lgb.Dataset(appr[VARIABLES], appr[CIBLE])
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

    mtl["prevision"] = modele.predict(mtl[VARIABLES])
    sher["prevision"] = modele.predict(sher[VARIABLES])

    print("\nCoût du retrait de la position absolue, Montréal 2026 (départs) :")
    cout_sur_montreal(con, mtl, connues)
    print()
    stocker_sherbrooke(con, sher)
    controler_sherbrooke(con, sher)
    print("\nPart du gain par variable (apprentissage, Montréal) :")
    print(con.sql(
        f"""
        SELECT variable, round(100 * part_gain, 1) AS part_pct FROM importance_variables
        WHERE modele = '{MODELE}' ORDER BY part_gain DESC
        """
    ))
    con.close()
    print(f"Total : {time.time() - debut:.0f} s")


if __name__ == "__main__":
    main()
