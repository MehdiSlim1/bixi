"""Bases de comparaison de la couche 1 : les barres que tout modèle devra battre.

Usage (depuis le dossier BIXI), après le script 04 :
    .venv\\Scripts\\python scripts\\05_base_simple.py

Méthode (DECISIONS.md) : deux moyennes historiques par station, apprises sur
2023-2024 et mesurées sur 2025 (validation), réseau de Montréal, heures
`evenement` écartées :
- base naïve : même jour de la semaine et même heure ;
- base saisonnière : même mois, même jour de la semaine et même heure (la barre à battre).
Quand une station n'a pas d'historique pour la case demandée (station ouverte en
2025, ou jamais active ce mois-là), elle reçoit la moyenne de toutes les stations
pour la même case. L'erreur des stations nouvelles est mesurée à part.

Sortie : la table `resultats_modeles` (modèle, période, cible, groupe de stations :
WAPE, MAE). Chaque modèle futur y ajoute ses lignes.
"""
from pathlib import Path

import duckdb

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"

APPRENTISSAGE = (2023, 2024)
VALIDATION = 2025

# nom du modèle -> colonnes qui définissent la « case » de la moyenne
BASES = {
    "base_naive": ["jour_semaine", "h"],
    "base_saisonniere": ["mois", "jour_semaine", "h"],
}


def preparer(con):
    a1, _ = APPRENTISSAGE
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS resultats_modeles (
            modele VARCHAR, periode VARCHAR, cible VARCHAR, groupe VARCHAR,
            heures BIGINT, total_reel DOUBLE, wape DOUBLE, mae DOUBLE
        )
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE donnees AS
        SELECT station_id, heure, departs, arrivees,
               month(heure) AS mois, dayofweek(heure) AS jour_semaine, hour(heure) AS h,
               year(heure) AS annee
        FROM demande_station_heure
        WHERE reseau = 'montreal' AND NOT evenement
          AND year(heure) BETWEEN {a1} AND {VALIDATION}
        """
    )


def mesurer(con, modele, cles):
    a1, a2 = APPRENTISSAGE
    cles_sql = ", ".join(cles)
    con.execute("DELETE FROM resultats_modeles WHERE modele = ?", [modele])
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE previsions AS
        WITH apprentissage AS (SELECT * FROM donnees WHERE annee BETWEEN {a1} AND {a2}),
        par_station AS (
            SELECT station_id, {cles_sql},
                   avg(departs) AS prev_departs, avg(arrivees) AS prev_arrivees
            FROM apprentissage GROUP BY ALL
        ),
        toutes_stations AS (
            SELECT {cles_sql}, avg(departs) AS prev_departs, avg(arrivees) AS prev_arrivees
            FROM apprentissage GROUP BY ALL
        ),
        connues AS (SELECT DISTINCT station_id FROM apprentissage)
        SELECT v.station_id, v.heure, v.mois, v.departs, v.arrivees,
               CASE WHEN c.station_id IS NULL THEN 'nouvelles' ELSE 'connues' END AS groupe,
               coalesce(s.prev_departs, t.prev_departs, 0) AS prev_departs,
               coalesce(s.prev_arrivees, t.prev_arrivees, 0) AS prev_arrivees
        FROM donnees v
        LEFT JOIN connues c USING (station_id)
        LEFT JOIN par_station s USING (station_id, {cles_sql})
        LEFT JOIN toutes_stations t USING ({cles_sql})
        WHERE v.annee = {VALIDATION}
        """
    )
    for cible in ("departs", "arrivees"):
        con.execute(
            f"""
            INSERT INTO resultats_modeles
            SELECT ?, 'validation {VALIDATION}', '{cible}', groupe,
                   count(*), sum({cible}),
                   sum(abs({cible} - prev_{cible})) / sum({cible}),
                   avg(abs({cible} - prev_{cible}))
            FROM (SELECT * FROM previsions
                  UNION ALL SELECT * REPLACE ('toutes' AS groupe) FROM previsions)
            GROUP BY groupe
            """,
            [modele],
        )


def main():
    con = duckdb.connect(BASE)
    preparer(con)
    for modele, cles in BASES.items():
        mesurer(con, modele, cles)
    print(con.sql(
        """
        SELECT modele, cible, groupe, heures,
               round(100 * wape, 1) AS wape_pct, round(mae, 3) AS mae_velos
        FROM resultats_modeles WHERE modele LIKE 'base_%'
        ORDER BY cible DESC, groupe DESC, modele
        """
    ))
    con.close()


if __name__ == "__main__":
    main()
