"""Demande par station et par heure (couche 1, étape 1).

Usage (depuis le dossier BIXI), après le script 03 :
    .venv\\Scripts\\python scripts\\04_demande_station_heure.py

Entrée : la table `trajets` de bixi.duckdb.
Sortie : la table `demande_station_heure`, une ligne par station et par heure
(heure de Montréal) pour chaque jour actif de la station, avec 0 quand il n'y a
pas de trajet. La colonne `evenement` marque les heures hors normes. Règles : docs/plan_couche1.md et DECISIONS.md.
"""
from pathlib import Path
import time

import duckdb

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"

# Un trou de BOUCHE_TROU_JOURS jours ou moins entre deux jours actifs est comblé.
# À faire varier (3, 7, 14) pour le test de sensibilité.
BOUCHE_TROU_JOURS = 7

# Heure d'événement (DECISIONS.md) : au moins EVENEMENT_MIN départs (ou arrivées) et plus de
# EVENEMENT_FOIS fois le 99e centile des heures non nulles de la station. Marquée, pas supprimée :
# écartée de l'apprentissage et de l'évaluation du modèle de demande ordinaire.
EVENEMENT_MIN = 30
EVENEMENT_FOIS = 3

# Ce qui compte comme départ et comme arrivée (tableau du plan de nettoyage).
DEPART_COMPTE = "(anomalie IS NULL OR anomalie IN ('sans_fin', 'fin_sans_station', 'plus_24h'))"
# Les données s'arrêtent au dernier départ (31 oct. 2026). Après ce jour, seules les arrivées des
# trajets en cours sont connues : les garder créerait des jours « actifs » sans aucun départ possible,
# donc de faux zéros. On ne compte que les arrivées jusqu'à la fin du dernier jour de départ.
ARRIVEE_COMPTEE = """(anomalie IS NULL OR anomalie = 'plus_24h')
    AND fin < (SELECT CAST(max(CAST(debut AS DATE)) + 1 AS TIMESTAMP) FROM trajets)"""


def creer_demande(con, table="demande_station_heure", bouche_trou=BOUCHE_TROU_JOURS):
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {table} AS
        WITH departs AS (
            SELECT station_depart_id AS station_id, date_trunc('hour', debut) AS heure, count(*) AS departs
            FROM trajets
            WHERE station_depart_id IS NOT NULL AND {DEPART_COMPTE}
            GROUP BY ALL
        ),
        arrivees AS (
            SELECT station_arrivee_id AS station_id, date_trunc('hour', fin) AS heure, count(*) AS arrivees
            FROM trajets
            WHERE station_arrivee_id IS NOT NULL AND {ARRIVEE_COMPTEE}
            GROUP BY ALL
        ),
        jours_actifs AS (  -- au moins un départ ou une arrivée ce jour-là
            SELECT station_id, CAST(heure AS DATE) AS jour FROM departs
            UNION
            SELECT station_id, CAST(heure AS DATE) FROM arrivees
        ),
        suivants AS (
            SELECT station_id, jour,
                   datediff('day', jour, lead(jour) OVER (PARTITION BY station_id ORDER BY jour)) - 1 AS trou
            FROM jours_actifs
        ),
        jours AS (  -- le jour actif, plus les jours du trou qui suit s'il est court
            SELECT station_id, jour + CAST(k AS INTEGER) AS jour, k > 0 AS jour_comble
            FROM suivants,
                 unnest(range(CASE WHEN trou BETWEEN 1 AND {bouche_trou} THEN trou + 1 ELSE 1 END)) AS t(k)
        ),
        heures AS (
            -- Les heures sont générées en temps réel (UTC) puis converties en heure de Montréal :
            -- le jour du passage à l'heure d'été n'a que 23 heures (pas de 2 h), celui du retour
            -- à l'heure normale a deux fois 1 h, fusionnées comme dans les trajets.
            SELECT DISTINCT j.station_id, j.jour_comble,
                   u.instant AT TIME ZONE 'America/Montreal' AS heure
            FROM jours j,
                 LATERAL (
                     SELECT unnest(generate_series(
                         CAST(j.jour AS TIMESTAMP) AT TIME ZONE 'America/Montreal',
                         CAST(j.jour + 1 AS TIMESTAMP) AT TIME ZONE 'America/Montreal' - INTERVAL 1 HOUR,
                         INTERVAL 1 HOUR)) AS instant
                 ) u
        )
        SELECT
            h.station_id,
            s.reseau,
            h.heure,
            coalesce(d.departs, 0) AS departs,
            coalesce(a.arrivees, 0) AS arrivees,
            h.jour_comble
        FROM heures h
        JOIN stations s USING (station_id)
        LEFT JOIN departs d USING (station_id, heure)
        LEFT JOIN arrivees a USING (station_id, heure)
        ORDER BY h.station_id, h.heure
        """
    )


def marquer_evenements(con, table="demande_station_heure"):
    """Colonne `evenement` : départs ou arrivées hors normes pour la station."""
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {table} AS
        WITH seuils AS (
            SELECT station_id,
                   quantile_cont(departs, 0.99) FILTER (WHERE departs > 0) AS p99_departs,
                   quantile_cont(arrivees, 0.99) FILTER (WHERE arrivees > 0) AS p99_arrivees
            FROM {table}
            GROUP BY station_id
        )
        SELECT d.*,
               (d.departs >= {EVENEMENT_MIN} AND d.departs > {EVENEMENT_FOIS} * s.p99_departs)
               OR (d.arrivees >= {EVENEMENT_MIN} AND d.arrivees > {EVENEMENT_FOIS} * s.p99_arrivees)
               AS evenement
        FROM {table} d JOIN seuils s USING (station_id)
        ORDER BY d.station_id, d.heure
        """
    )


def verifier(con):
    """Chaque départ et chaque arrivée comptés doivent se retrouver dans le tableau."""
    attendu = con.sql(
        f"""
        SELECT count(*) FILTER (WHERE station_depart_id IS NOT NULL AND {DEPART_COMPTE}),
               count(*) FILTER (WHERE station_arrivee_id IS NOT NULL AND {ARRIVEE_COMPTEE})
        FROM trajets
        """
    ).fetchall()[0]
    obtenu = con.sql("SELECT sum(departs), sum(arrivees) FROM demande_station_heure").fetchall()[0]
    doublons = con.sql(
        "SELECT count(*) - count(DISTINCT (station_id, heure)) FROM demande_station_heure"
    ).fetchall()[0][0]
    print(f"Départs : {obtenu[0]:,} dans le tableau pour {attendu[0]:,} trajets comptés")
    print(f"Arrivées : {obtenu[1]:,} dans le tableau pour {attendu[1]:,} trajets comptés")
    print(f"Lignes en double (station, heure) : {doublons}")
    if tuple(obtenu) != tuple(attendu) or doublons:
        raise SystemExit("Le tableau ne correspond pas aux trajets.")


def bilan(con):
    print(con.sql(
        """
        SELECT reseau,
               count(DISTINCT station_id) AS stations,
               count(*) AS lignes,
               round(100 * avg(CAST(departs = 0 AS INTEGER)), 1) AS pct_sans_depart,
               round(100 * avg(CAST(jour_comble AS INTEGER)), 1) AS pct_jours_combles,
               round(avg(departs), 2) AS departs_moyens,
               max(departs) AS departs_max,
               count(*) FILTER (WHERE evenement) AS heures_evenement,
               round(100 * sum(departs) FILTER (WHERE evenement) / sum(departs), 2) AS pct_departs_evenement
        FROM demande_station_heure
        GROUP BY reseau
        ORDER BY reseau
        """
    ))


def main():
    con = duckdb.connect(BASE)
    debut = time.time()
    creer_demande(con)
    marquer_evenements(con)
    print(f"Tableau de demande : {time.time() - debut:.0f} s")
    verifier(con)
    bilan(con)
    con.close()


if __name__ == "__main__":
    main()
