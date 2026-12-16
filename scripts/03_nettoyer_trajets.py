"""Nettoyer les trajets : tables `stations` et `trajets` (dernière étape du nettoyage).

Usage (depuis le dossier BIXI), après le script 02 :
    .venv\\Scripts\\python scripts\\03_nettoyer_trajets.py

Entrées (bixi.duckdb) :
- `trajets_bruts`, jamais modifiée ;
- `correspondance_stations` et `stations_techniques`, créées par le script 02.

Sorties (bixi.duckdb) :
- `stations` : une ligne par station regroupée. Nom le plus récent, médiane des
  positions de sa dernière année, arrondissement de cette année, réseau.
- `trajets` : les trajets sans les copies exactes, en heure de Montréal, rattachés
  aux stations regroupées, avec les colonnes `reseau` et `anomalie`.
- vue `trajets_incomplets` : les trajets `sans_fin` ou `fin_sans_station`.
Le bilan par année s'affiche à la fin.

Toutes les règles viennent de DECISIONS.md et de docs/plan_nettoyage.md.
"""
from pathlib import Path
import time

import duckdb

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"

# Sherbrooke : entre ces deux longitudes. Un intervalle, pas une seule borne :
# une longitude nulle (0) passerait sinon pour Sherbrooke.
SHERBROOKE_LONGITUDE = (-72.5, -71.0)

# Motif de la colonne `anomalie` : NULL si le trajet est propre, sinon le premier
# motif dans l'ordre de priorité de DECISIONS.md. Colonnes disponibles :
#   nom_depart_brut, nom_arrivee_brut   noms d'origine (NULL si absents)
#   fin_ms, duree_ms                    heure de fin et durée en millisecondes
#   station_depart_id, station_arrivee_id   stations regroupées (NULL si technique ou absente)
#   depart_technique, arrivee_technique     vrai si la station est dans la liste des 15
REGLE_ANOMALIE = """
    CASE
        WHEN nom_depart_brut IS NULL THEN 'sans_depart'
        WHEN fin_ms IS NULL THEN 'sans_fin'
        WHEN nom_arrivee_brut IS NULL THEN 'fin_sans_station'
        WHEN depart_technique OR arrivee_technique THEN 'station_technique'
        WHEN duree_ms < 60000 AND station_depart_id = station_arrivee_id THEN 'moins_1min_meme_station'
        WHEN duree_ms > 86400000 THEN 'plus_24h'
    END
"""


def verifier_noms(con):
    """Chaque nom de station doit être soit regroupé, soit technique."""
    orphelins = con.sql(
        """
        WITH noms AS (
            SELECT STARTSTATIONNAME AS nom FROM trajets_bruts
            UNION SELECT ENDSTATIONNAME FROM trajets_bruts
        )
        SELECT nom FROM noms
        WHERE nom IS NOT NULL
          AND nom NOT IN (SELECT nom FROM correspondance_stations)
          AND nom NOT IN (SELECT nom FROM stations_techniques)
        """
    ).fetchall()
    if orphelins:
        raise SystemExit(f"Noms sans place (ni regroupés, ni techniques) : {orphelins}")


def creer_stations(con):
    o, e = SHERBROOKE_LONGITUDE
    con.execute(
        f"""
        CREATE OR REPLACE TABLE stations AS
        WITH passages AS (
            SELECT STARTSTATIONNAME AS nom, STARTSTATIONLATITUDE AS lat, STARTSTATIONLONGITUDE AS lon,
                   STARTSTATIONARRONDISSEMENT AS arrondissement, STARTTIMEMS AS t, annee_fichier AS annee
            FROM trajets_bruts
            UNION ALL
            SELECT ENDSTATIONNAME, ENDSTATIONLATITUDE, ENDSTATIONLONGITUDE,
                   ENDSTATIONARRONDISSEMENT, ENDTIMEMS, annee_fichier
            FROM trajets_bruts
        ),
        valides AS (  -- coordonnées nulles (0) ou fausses (-1) écartées
            SELECT c.station_id, c.nb_noms, p.*
            FROM passages p JOIN correspondance_stations c USING (nom)
            WHERE p.lat NOT IN (0, -1) AND p.t IS NOT NULL
        ),
        derniere AS (
            SELECT station_id, max(annee) AS annee FROM valides GROUP BY station_id
        )
        SELECT
            v.station_id,
            arg_max(v.nom, v.t) AS nom,
            median(v.lat) AS latitude,
            median(v.lon) AS longitude,
            mode(v.arrondissement) AS arrondissement,
            CASE WHEN median(v.lon) BETWEEN {o} AND {e} THEN 'sherbrooke' ELSE 'montreal' END AS reseau,
            any_value(v.nb_noms) AS nb_noms,
            any_value(d.annee) AS derniere_annee,
            count(*) AS passages_derniere_annee
        FROM valides v JOIN derniere d ON v.station_id = d.station_id AND v.annee = d.annee
        GROUP BY v.station_id
        ORDER BY v.station_id
        """
    )


def creer_trajets(con):
    con.execute(
        f"""
        CREATE OR REPLACE TABLE trajets AS
        WITH uniques AS (  -- copies exactes retirées : une ligne par groupe
            SELECT DISTINCT * FROM trajets_bruts
        ),
        base AS (
            SELECT
                u.annee_fichier,
                u.STARTSTATIONNAME AS nom_depart_brut,
                u.ENDSTATIONNAME AS nom_arrivee_brut,
                cd.station_id AS station_depart_id,
                ca.station_id AS station_arrivee_id,
                u.STARTTIMEMS AS debut_ms,
                u.ENDTIMEMS AS fin_ms,
                u.ENDTIMEMS - u.STARTTIMEMS AS duree_ms,  -- millisecondes : insensible au changement d'heure
                u.STARTSTATIONNAME IN (SELECT nom FROM stations_techniques) AS depart_technique,
                coalesce(u.ENDSTATIONNAME IN (SELECT nom FROM stations_techniques), false) AS arrivee_technique,
                u.STARTSTATIONLATITUDE, u.STARTSTATIONLONGITUDE
            FROM uniques u
            LEFT JOIN correspondance_stations cd ON cd.nom = u.STARTSTATIONNAME
            LEFT JOIN correspondance_stations ca ON ca.nom = u.ENDSTATIONNAME
        )
        SELECT
            row_number() OVER (ORDER BY b.debut_ms, b.nom_depart_brut, b.fin_ms, b.nom_arrivee_brut,
                                        b.STARTSTATIONLATITUDE, b.STARTSTATIONLONGITUDE) AS trajet_id,
            b.annee_fichier,
            to_timestamp(b.debut_ms / 1000.0) AT TIME ZONE 'America/Montreal' AS debut,
            to_timestamp(b.fin_ms / 1000.0) AT TIME ZONE 'America/Montreal' AS fin,
            b.duree_ms / 1000.0 AS duree_s,
            b.station_depart_id,
            b.station_arrivee_id,
            b.nom_depart_brut,
            b.nom_arrivee_brut,
            coalesce(sd.reseau, sa.reseau) AS reseau,
            {REGLE_ANOMALIE} AS anomalie
        FROM base b
        LEFT JOIN stations sd ON sd.station_id = b.station_depart_id
        LEFT JOIN stations sa ON sa.station_id = b.station_arrivee_id
        ORDER BY trajet_id
        """
    )
    con.execute(
        """
        CREATE OR REPLACE VIEW trajets_incomplets AS
        SELECT * FROM trajets WHERE anomalie IN ('sans_fin', 'fin_sans_station')
        """
    )


def bilan(con):
    print("\nStations par réseau :")
    print(con.sql("SELECT reseau, count(*) AS stations, sum(nb_noms) AS noms FROM stations GROUP BY ALL ORDER BY 1"))

    print("Trajets par année (fichier) :")
    print(con.sql(
        """
        WITH bruts AS (SELECT annee_fichier, count(*) AS bruts FROM trajets_bruts GROUP BY ALL),
        propres AS (
            SELECT annee_fichier,
                   count(*) AS gardes,
                   count(*) FILTER (WHERE anomalie IS NULL) AS propres,
                   count(*) FILTER (WHERE anomalie = 'sans_depart') AS sans_depart,
                   count(*) FILTER (WHERE anomalie = 'sans_fin') AS sans_fin,
                   count(*) FILTER (WHERE anomalie = 'fin_sans_station') AS fin_sans_station,
                   count(*) FILTER (WHERE anomalie = 'station_technique') AS technique,
                   count(*) FILTER (WHERE anomalie = 'moins_1min_meme_station') AS moins_1min,
                   count(*) FILTER (WHERE anomalie = 'plus_24h') AS plus_24h,
                   count(*) FILTER (WHERE reseau = 'sherbrooke') AS sherbrooke
            FROM trajets GROUP BY ALL
        )
        SELECT b.annee_fichier AS annee, b.bruts, b.bruts - p.gardes AS copies_retirees, p.* EXCLUDE (annee_fichier)
        FROM bruts b JOIN propres p USING (annee_fichier)
        ORDER BY annee
        """
    ))

    print("Trajets entre les deux réseaux (à signaler) :")
    print(con.sql(
        """
        SELECT t.trajet_id, t.debut, sd.nom AS depart, sa.nom AS arrivee, t.anomalie
        FROM trajets t
        JOIN stations sd ON sd.station_id = t.station_depart_id
        JOIN stations sa ON sa.station_id = t.station_arrivee_id
        WHERE sd.reseau <> sa.reseau
        """
    ))


def main():
    con = duckdb.connect(BASE)
    debut = time.time()
    verifier_noms(con)
    creer_stations(con)
    creer_trajets(con)
    print(f"Nettoyage : {time.time() - debut:.0f} s")
    bilan(con)
    con.close()


if __name__ == "__main__":
    main()
