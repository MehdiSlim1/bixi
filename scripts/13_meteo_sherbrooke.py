"""Météo quotidienne de Sherbrooke, pour le test de transfert (couche 1).

Usage (depuis le dossier BIXI) :
    .venv\\Scripts\\python scripts\\13_meteo_sherbrooke.py

Entrées : données climatiques quotidiennes d'Environnement Canada, 2025-2026, dans
Data/meteo/sherbrooke/ (sous-dossier : le script 06 lit tous les
Data/meteo/meteo_quotidienne_*.csv) :
- station SHERBROOKE (ID climatologique 7028123) : températures et précipitations totales ;
- station LENNOXVILLE (ID climatologique 7024280, à 12,9 km) : neige au sol.
Téléchargées depuis
https://climate.weather.gc.ca/climate_data/bulk_data_e.html?format=csv&climate_id=ID&Year=AAAA&Month=1&Day=1&timeframe=2

Méthode (DECISIONS.md, 17 déc. 2026). Ces stations ne donnent ni la pluie ni la neige
tombée, que le modèle utilise. Les précipitations totales comptent comme pluie si la
température moyenne du jour est d'au moins 0 °C, sinon comme neige (1 mm d'eau compté
comme 1 cm de neige).

1. Vérification de cette règle sur Montréal-Trudeau, qui mesure pluie, neige et
   précipitations totales : on applique la règle au total et on compare à la vérité.
   Résultats affichés, sans rien changer à la règle.
2. Table `meteo_jour_sherbrooke`, mêmes colonnes que `meteo_jour` (script 06). Valeurs
   manquantes comblées avec les règles du script 06, avant le partage pluie / neige :
   températures interpolées, précipitations à 0, neige au sol interpolée pour un trou
   de 3 jours ou moins, 0 au-delà. `meteo_comblee` marque les jours où une température
   ou les précipitations totales manquaient (le partage, fait tous les jours, n'est
   pas compté).
"""
from pathlib import Path

import duckdb
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"
DOSSIER_MONTREAL = RACINE / "Data" / "meteo"
DOSSIER = DOSSIER_MONTREAL / "sherbrooke"

COLONNES = {
    "Date/Time": "jour",
    "Mean Temp (°C)": "temp_moy",
    "Min Temp (°C)": "temp_min",
    "Max Temp (°C)": "temp_max",
    "Total Rain (mm)": "pluie_mm",
    "Total Snow (cm)": "neige_cm",
    "Total Precip (mm)": "precip_mm",
    "Snow on Grnd (cm)": "neige_sol_cm",
}
TEMPERATURES = ["temp_moy", "temp_min", "temp_max"]
TROU_COURT_JOURS = 3  # neige au sol : au-delà, le trou vaut 0 (comme le script 06)
SEUIL_PLUIE_C = 0.0  # température moyenne à partir de laquelle les précipitations sont de la pluie
# Mois où roule le réseau de Sherbrooke (4 juillet-16 novembre 2025, 15 avril-31 octobre 2026)
MOIS_SAISON = range(4, 12)


def lire(fichiers) -> pd.DataFrame:
    meteo = pd.concat(
        (pd.read_csv(f, usecols=list(COLONNES), encoding="utf-8-sig") for f in fichiers),
        ignore_index=True,
    ).rename(columns=COLONNES)
    meteo["jour"] = pd.to_datetime(meteo["jour"])
    return meteo.set_index("jour").sort_index()


def partager(temp_moy: pd.Series, precip: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Précipitations totales -> (pluie en mm, neige en cm), selon la température moyenne."""
    pluie = precip.where(temp_moy >= SEUIL_PLUIE_C, 0.0)
    neige = precip.where(temp_moy < SEUIL_PLUIE_C, 0.0)
    return pluie, neige


# ---------------------------------------------------------------------------
# 1. Vérification de la règle sur Montréal
# ---------------------------------------------------------------------------

def verifier_sur_montreal():
    # Seuls les fichiers de Montréal (une année en 4 chiffres), pas le sous-dossier.
    fichiers = sorted(DOSSIER_MONTREAL.glob("meteo_quotidienne_[0-9][0-9][0-9][0-9].csv"))
    m = lire(fichiers)
    # Jours où tout est mesuré : la vérité et ce qu'il faut pour appliquer la règle.
    m = m.dropna(subset=["temp_moy", "pluie_mm", "neige_cm", "precip_mm"]).copy()
    m["pluie_regle"], m["neige_regle"] = partager(m["temp_moy"], m["precip_mm"])

    print("1. Vérification de la règle sur Montréal-Trudeau "
          f"({m.index.min().date()} au {m.index.max().date()}, {len(m)} jours complets)\n")

    # Type de précipitations : vérité et règle.
    precip = m[m["precip_mm"] > 0]
    pluie_seule = (precip["pluie_mm"] > 0) & (precip["neige_cm"] == 0)
    neige_seule = (precip["neige_cm"] > 0) & (precip["pluie_mm"] == 0)
    mixte = (precip["pluie_mm"] > 0) & (precip["neige_cm"] > 0)
    regle_pluie = precip["temp_moy"] >= SEUIL_PLUIE_C
    print(f"   Jours de précipitations : {len(precip)}")
    print(f"     pluie seule {pluie_seule.sum()}, neige seule {neige_seule.sum()}, "
          f"mixtes {mixte.sum()}, autres (traces) {(~(pluie_seule | neige_seule | mixte)).sum()}")
    bon_pluie = (pluie_seule & regle_pluie).sum()
    bon_neige = (neige_seule & ~regle_pluie).sum()
    print(f"     bon type : pluie seule {bon_pluie}/{pluie_seule.sum()} "
          f"({100 * bon_pluie / pluie_seule.sum():.1f} %), "
          f"neige seule {bon_neige}/{neige_seule.sum()} ({100 * bon_neige / neige_seule.sum():.1f} %)")
    print(f"     jours mixtes classés pluie : {(mixte & regle_pluie).sum()}/{mixte.sum()}")

    # Erreur sur la pluie et la neige, toute l'année et pendant la saison de Sherbrooke.
    print("\n   Erreur de la règle (tous les jours complets) :")
    for nom, part in (("toute l'année", m), ("avril à novembre", m[m.index.month.isin(MOIS_SAISON)])):
        mae_pluie = (part["pluie_regle"] - part["pluie_mm"]).abs().mean()
        mae_neige = (part["neige_regle"] - part["neige_cm"]).abs().mean()
        print(f"     {nom:17s} : pluie MAE {mae_pluie:.2f} mm/jour, total règle / réel "
              f"{part['pluie_regle'].sum() / part['pluie_mm'].sum():.3f} ; "
              f"neige MAE {mae_neige:.2f} cm/jour, total règle / réel "
              f"{part['neige_regle'].sum() / max(part['neige_cm'].sum(), 1e-9):.3f} "
              f"({len(part)} jours)")

    # Rapport neige / eau les jours de neige seule.
    ns = precip[neige_seule & (precip["precip_mm"] >= 1)]
    rapport = ns["neige_cm"] / ns["precip_mm"]
    print(f"\n   Rapport neige (cm) / eau (mm), jours de neige seule d'au moins 1 mm ({len(ns)} jours) : "
          f"médiane {rapport.median():.2f}, quartiles {rapport.quantile(0.25):.2f} à {rapport.quantile(0.75):.2f}")


# ---------------------------------------------------------------------------
# 2. Table meteo_jour_sherbrooke
# ---------------------------------------------------------------------------

def construire_sherbrooke() -> pd.DataFrame:
    sherb = lire(sorted(DOSSIER.glob("meteo_quotidienne_sherbrooke_*.csv")))
    lennox = lire(sorted(DOSSIER.glob("meteo_quotidienne_lennoxville_*.csv")))
    # Les jours à venir de l'année en cours sont vides : on s'arrête au dernier jour mesuré.
    dernier = sherb.loc[sherb["temp_moy"].notna()].index.max()
    meteo = sherb.loc[:dernier, TEMPERATURES + ["precip_mm"]].join(lennox[["neige_sol_cm"]], how="left")

    # Combler (règles du script 06), avant le partage.
    manquait = meteo[TEMPERATURES + ["precip_mm"]].isna().any(axis=1)
    meteo[TEMPERATURES] = meteo[TEMPERATURES].interpolate(method="time", limit_direction="both")
    meteo["precip_mm"] = meteo["precip_mm"].fillna(0)

    vide = meteo["neige_sol_cm"].isna()
    groupe = (vide != vide.shift()).cumsum()
    longueur = vide.groupby(groupe).transform("sum")
    court = vide & (longueur <= TROU_COURT_JOURS)
    interpolee = meteo["neige_sol_cm"].interpolate(method="time", limit_direction="both")
    meteo["neige_sol_cm"] = meteo["neige_sol_cm"].where(~vide, interpolee.where(court, 0))

    # Partage des précipitations totales.
    meteo["pluie_mm"], meteo["neige_cm"] = partager(meteo["temp_moy"], meteo["precip_mm"])

    meteo["meteo_comblee"] = manquait | (court & (meteo["neige_sol_cm"] > 0))
    # Même ordre de colonnes que meteo_jour, qui suit l'ordre des fichiers (max, min, moyenne).
    ordre = ["temp_max", "temp_min", "temp_moy", "pluie_mm", "neige_cm", "precip_mm",
             "neige_sol_cm", "meteo_comblee"]
    return meteo[ordre].reset_index()


def main():
    verifier_sur_montreal()

    meteo = construire_sherbrooke()
    con = duckdb.connect(BASE)
    con.register("meteo_df", meteo)
    con.execute(
        """
        CREATE OR REPLACE TABLE meteo_jour_sherbrooke AS
        SELECT CAST(jour AS DATE) AS jour, * EXCLUDE (jour) FROM meteo_df ORDER BY jour
        """
    )
    memes_colonnes = (
        con.sql("SELECT column_name, column_type FROM (DESCRIBE meteo_jour)").fetchall()
        == con.sql("SELECT column_name, column_type FROM (DESCRIBE meteo_jour_sherbrooke)").fetchall()
    )
    print(f"\n2. Table meteo_jour_sherbrooke (mêmes colonnes et types que meteo_jour : {memes_colonnes})\n")
    print(con.sql(
        """
        SELECT CASE WHEN jour BETWEEN DATE '2025-07-04' AND DATE '2025-11-16'
                      OR jour BETWEEN DATE '2026-04-15' AND DATE '2026-10-31'
                    THEN 'saison BIXI' ELSE 'hors saison' END AS periode,
               year(jour) AS annee, count(*) AS jours,
               count(*) FILTER (WHERE meteo_comblee) AS jours_combles,
               round(avg(temp_moy), 1) AS temp_moy,
               round(sum(pluie_mm)) AS pluie_mm, round(sum(neige_cm)) AS neige_cm,
               count(*) FILTER (WHERE neige_cm > 0) AS jours_neige,
               round(max(neige_sol_cm)) AS neige_sol_max,
               count(*) FILTER (WHERE temp_moy IS NULL OR neige_sol_cm IS NULL) AS encore_vides
        FROM meteo_jour_sherbrooke GROUP BY ALL ORDER BY annee, periode DESC
        """
    ))
    con.close()


if __name__ == "__main__":
    main()
