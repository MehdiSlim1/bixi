"""Météo quotidienne de Montréal, prête pour le modèle (couche 1).

Usage (depuis le dossier BIXI) :
    .venv\\Scripts\\python scripts\\06_meteo.py

Entrée : les données climatiques quotidiennes d'Environnement Canada, station
Montréal-Pierre-Elliott-Trudeau (ID climatologique 7025251, stationID 51157),
un fichier par année dans Data/meteo/meteo_quotidienne_AAAA.csv, téléchargé depuis
https://climate.weather.gc.ca/climate_data/bulk_data_e.html?format=csv&stationID=51157&Year=AAAA&Month=1&Day=1&timeframe=2

Sortie : la table `meteo_jour` de bixi.duckdb, un jour par ligne.

Valeurs manquantes (DECISIONS.md), comblées avec les jours voisins :
- températures : interpolation entre le jour connu d'avant et celui d'après ;
- pluie, neige tombée, précipitations : 0 ;
- neige au sol : interpolation pour un trou de 3 jours ou moins ; 0 pour un trou
  plus long. Les longs trous sont les périodes où il n'y a rien à mesurer (d'avril
  à novembre) : il y tombe au plus 1 cm de neige. Les interpoler créerait de la
  neige fictive, par exemple tout octobre 2023 entre 0 et 2 cm.
La colonne `meteo_comblee` marque les jours où une valeur a été devinée (un 0 de
neige au sol n'est pas compté).
"""
from pathlib import Path

import duckdb
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"
DOSSIER = RACINE / "Data" / "meteo"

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
PRECIPITATIONS = ["pluie_mm", "neige_cm", "precip_mm"]
TROU_COURT_JOURS = 3  # neige au sol : au-delà, le trou vaut 0


def lire() -> pd.DataFrame:
    fichiers = sorted(DOSSIER.glob("meteo_quotidienne_*.csv"))
    meteo = pd.concat(
        (pd.read_csv(f, usecols=list(COLONNES), encoding="utf-8-sig") for f in fichiers),
        ignore_index=True,
    ).rename(columns=COLONNES)
    meteo["jour"] = pd.to_datetime(meteo["jour"])
    # Les jours à venir de l'année en cours sont vides : on s'arrête au dernier jour mesuré.
    dernier = meteo.loc[meteo["temp_moy"].notna(), "jour"].max()
    return meteo[meteo["jour"] <= dernier].set_index("jour").sort_index()


def combler(meteo: pd.DataFrame) -> pd.DataFrame:
    manquait = meteo[TEMPERATURES + PRECIPITATIONS].isna().any(axis=1)

    meteo[TEMPERATURES] = meteo[TEMPERATURES].interpolate(method="time", limit_direction="both")
    meteo[PRECIPITATIONS] = meteo[PRECIPITATIONS].fillna(0)

    vide = meteo["neige_sol_cm"].isna()
    groupe = (vide != vide.shift()).cumsum()
    longueur = vide.groupby(groupe).transform("sum")
    court = vide & (longueur <= TROU_COURT_JOURS)
    interpolee = meteo["neige_sol_cm"].interpolate(method="time", limit_direction="both")
    meteo["neige_sol_cm"] = meteo["neige_sol_cm"].where(~vide, interpolee.where(court, 0))

    meteo["meteo_comblee"] = manquait | (court & (meteo["neige_sol_cm"] > 0))
    return meteo.reset_index()


def main():
    meteo = combler(lire())
    con = duckdb.connect(BASE)
    con.register("meteo_df", meteo)
    con.execute(
        """
        CREATE OR REPLACE TABLE meteo_jour AS
        SELECT CAST(jour AS DATE) AS jour, * EXCLUDE (jour) FROM meteo_df ORDER BY jour
        """
    )
    print(con.sql(
        """
        SELECT year(jour) AS annee, count(*) AS jours,
               count(*) FILTER (WHERE meteo_comblee) AS jours_combles,
               round(avg(temp_moy), 1) AS temp_moy, round(sum(neige_cm)) AS neige_cm,
               round(sum(pluie_mm)) AS pluie_mm,
               count(*) FILTER (WHERE temp_moy IS NULL OR neige_sol_cm IS NULL) AS encore_vides
        FROM meteo_jour GROUP BY ALL ORDER BY annee
        """
    ))
    con.close()


if __name__ == "__main__":
    main()
