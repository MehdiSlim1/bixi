"""Table des variables du test de transfert vers Sherbrooke (couche 1).

Usage (depuis le dossier BIXI), après les scripts 07 et 13 :
    .venv\\Scripts\\python scripts\\14_variables_transfert.py

Entrées : `variables_modele` (script 07), `meteo_jour_sherbrooke` (script 13), `stations`.
Sortie : la table `variables_transfert`, mêmes lignes et colonnes que `variables_modele`, avec :
- la météo de Sherbrooke pour les lignes de Sherbrooke. Le script 07 joint `meteo_jour`
  par date sans regarder le réseau : ces lignes y ont la météo de Montréal (anomalie
  sans effet sur les modèles de Montréal, qui écartent Sherbrooke) ;
- une colonne `position_relative` (DECISIONS.md, 17 déc. 2026) : distance de la station
  au centre de son réseau (moyenne des positions de toutes ses stations dans `stations`),
  divisée par la distance médiane de ces stations à ce centre. Calculée une fois par
  réseau : la valeur d'une station ne dépend pas de l'année.

Latitude, longitude et arrondissement restent dans la table : c'est le modèle B qui ne
les utilise pas.
"""
from pathlib import Path
import time

import duckdb

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"

METEO = ["temp_moy", "temp_min", "temp_max", "pluie_mm", "neige_cm", "neige_sol_cm", "meteo_comblee"]

# Distance en mètres sur la sphère (même formule que le script 07).
DISTANCE = """6371000 * 2 * asin(sqrt(
    pow(sin(radians(s.latitude - c.lat_centre) / 2), 2)
    + cos(radians(c.lat_centre)) * cos(radians(s.latitude))
    * pow(sin(radians(s.longitude - c.lon_centre) / 2), 2)))"""


def creer_positions(con):
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE positions AS
        WITH centre AS (
            SELECT reseau, avg(latitude) AS lat_centre, avg(longitude) AS lon_centre
            FROM stations GROUP BY reseau
        ),
        distances AS (
            SELECT s.station_id, s.reseau, {DISTANCE} AS distance_m
            FROM stations s JOIN centre c USING (reseau)
        ),
        echelle AS (
            SELECT reseau, median(distance_m) AS mediane_m FROM distances GROUP BY reseau
        )
        SELECT d.station_id, d.reseau, d.distance_m, e.mediane_m,
               d.distance_m / e.mediane_m AS position_relative
        FROM distances d JOIN echelle e USING (reseau)
        """
    )


def creer_variables(con):
    # Pour chaque colonne météo : celle de Sherbrooke sur les lignes de Sherbrooke.
    remplacements = ",\n            ".join(
        f"CASE WHEN v.reseau = 'sherbrooke' THEN ms.{c} ELSE v.{c} END AS {c}" for c in METEO
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE variables_transfert AS
        SELECT v.* REPLACE (
            {remplacements}
        ),
        p.position_relative
        FROM variables_modele v
        JOIN positions p USING (station_id)
        LEFT JOIN meteo_jour_sherbrooke ms
               ON v.reseau = 'sherbrooke' AND ms.jour = CAST(v.heure AS DATE)
        ORDER BY v.station_id, v.heure
        """
    )


def verifier(con):
    lignes = con.sql("SELECT count(*) FROM variables_transfert").fetchall()[0][0]
    attendu = con.sql("SELECT count(*) FROM variables_modele").fetchall()[0][0]
    print(f"Lignes : {lignes:,} (variables_modele : {attendu:,})")
    if lignes != attendu:
        raise SystemExit("variables_transfert n'a pas le même nombre de lignes que variables_modele.")

    # Montréal : météo inchangée (sommes identiques colonne par colonne ; arrondies, car
    # l'ordre d'addition en parallèle peut changer les dernières décimales).
    sommes = ", ".join(f"round(sum(CAST({c} AS DOUBLE)), 3)" for c in METEO)
    avant = con.sql(f"SELECT {sommes} FROM variables_modele WHERE reseau = 'montreal'").fetchall()[0]
    apres = con.sql(f"SELECT {sommes} FROM variables_transfert WHERE reseau = 'montreal'").fetchall()[0]
    print(f"Montréal, météo inchangée : {avant == apres}")
    if avant != apres:
        raise SystemExit("La météo de Montréal a changé.")

    # Sherbrooke : météo complète et identique à meteo_jour_sherbrooke.
    print(con.sql(
        f"""
        SELECT count(*) AS lignes_sherbrooke,
               count(*) FILTER (WHERE {' OR '.join(f'v.{c} IS NULL' for c in METEO)}) AS meteo_vide,
               count(*) FILTER (WHERE {' OR '.join(f'v.{c} IS DISTINCT FROM ms.{c}' for c in METEO)}) AS meteo_differente,
               count(*) FILTER (WHERE v.temp_moy IS DISTINCT FROM vm.temp_moy) AS temp_changee,
               count(*) FILTER (WHERE v.pluie_mm IS DISTINCT FROM vm.pluie_mm) AS pluie_changee
        FROM variables_transfert v
        JOIN meteo_jour_sherbrooke ms ON ms.jour = CAST(v.heure AS DATE)
        JOIN variables_modele vm USING (station_id, heure)
        WHERE v.reseau = 'sherbrooke'
        """
    ))

    # Position relative : médiane 1 dans chaque réseau, par construction (sur les stations).
    print(con.sql(
        """
        SELECT reseau, count(*) AS stations, round(any_value(mediane_m)) AS echelle_m,
               round(min(position_relative), 2) AS minimum,
               round(quantile_cont(position_relative, 0.1), 2) AS p10,
               round(median(position_relative), 2) AS mediane,
               round(quantile_cont(position_relative, 0.9), 2) AS p90,
               round(max(position_relative), 2) AS maximum
        FROM positions GROUP BY reseau ORDER BY reseau
        """
    ))
    # Sur les lignes (station × heure) : les stations actives pèsent selon leurs heures.
    print(con.sql(
        """
        SELECT reseau, year(heure) AS annee,
               round(median(position_relative), 2) AS mediane_lignes,
               count(*) FILTER (WHERE position_relative IS NULL) AS vides
        FROM variables_transfert GROUP BY ALL ORDER BY reseau, annee
        """
    ))


def main():
    con = duckdb.connect(BASE)
    debut = time.time()
    creer_positions(con)
    creer_variables(con)
    print(f"Table variables_transfert : {time.time() - debut:.0f} s")
    verifier(con)
    con.close()


if __name__ == "__main__":
    main()
