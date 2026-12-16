"""Charger les trajets bruts 2023-2026 dans DuckDB et compter par année.

Usage (depuis le dossier BIXI) :
    .venv\\Scripts\\python scripts\\01_charger_trajets.py

Crée la table `trajets_bruts` dans bixi.duckdb, sans aucun nettoyage :
le nettoyage est l'étape suivante.
"""
from pathlib import Path
import time

import duckdb

RACINE = Path(__file__).resolve().parent.parent
CSV = (RACINE / "Data" / "data" / "*.csv").as_posix()
BASE = RACINE / "bixi.duckdb"

COLONNES = {
    "STARTSTATIONNAME": "VARCHAR",
    "STARTSTATIONARRONDISSEMENT": "VARCHAR",
    "STARTSTATIONLATITUDE": "DOUBLE",
    "STARTSTATIONLONGITUDE": "DOUBLE",
    "ENDSTATIONNAME": "VARCHAR",
    "ENDSTATIONARRONDISSEMENT": "VARCHAR",
    "ENDSTATIONLATITUDE": "DOUBLE",
    "ENDSTATIONLONGITUDE": "DOUBLE",
    "STARTTIMEMS": "BIGINT",
    "ENDTIMEMS": "BIGINT",
}

con = duckdb.connect(BASE)
debut = time.time()
con.execute(
    f"""
    CREATE OR REPLACE TABLE trajets_bruts AS
    SELECT
        *,
        CAST(regexp_extract(filename, '(\\d{{4}})\\.csv$', 1) AS INTEGER) AS annee_fichier
    FROM read_csv('{CSV}', header = true, columns = {COLONNES}, filename = true)
    """
)
con.execute("ALTER TABLE trajets_bruts DROP COLUMN filename")
print(f"Chargement : {time.time() - debut:.0f} s")

print("\nTrajets par fichier (année) :")
print(con.sql(
    """
    SELECT
        annee_fichier AS annee,
        count(*) AS trajets,
        count(*) FILTER (WHERE ENDTIMEMS IS NULL) AS sans_heure_fin,
        count(*) FILTER (WHERE ENDSTATIONNAME IS NULL) AS sans_station_arrivee,
        min(to_timestamp(STARTTIMEMS / 1000.0) AT TIME ZONE 'America/Montreal') AS premier_depart,
        max(to_timestamp(STARTTIMEMS / 1000.0) AT TIME ZONE 'America/Montreal') AS dernier_depart
    FROM trajets_bruts
    GROUP BY ALL
    ORDER BY annee
    """
))

print("Trajets par année de départ (heure de Montréal) :")
print(con.sql(
    """
    SELECT
        year(to_timestamp(STARTTIMEMS / 1000.0) AT TIME ZONE 'America/Montreal') AS annee_depart,
        count(*) AS trajets
    FROM trajets_bruts
    GROUP BY ALL
    ORDER BY annee_depart
    """
))
con.close()
