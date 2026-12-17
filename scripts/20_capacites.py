"""Capacité de chaque station, jour par jour, d'après les archives GBFS (couche 2).

Usage (depuis le dossier BIXI), après le script 04 :
    .venv\\Scripts\\python scripts\\20_capacites.py

Source : archives du flux officiel `station_information` de BIXI (archive.org), dans
Data/gbfs/ (non versionnées), une par date : sept. 2024 à déc. 2026.

Méthode (DECISIONS.md) :
- rattachement par nom exact via `correspondance_stations` (l'identifiant GBFS est réutilisé
  pour d'autres lieux au fil des années : on ne s'y fie pas) ;
- capacité 0 traitée comme inconnue ;
- capacité passagère (moins de la moitié de la médiane de la station, station vue dans au moins
  3 archives) traitée comme inconnue, mais gardée dans `capacites_gbfs` avec `passagere` = vrai ;
- deux noms d'une même archive rattachés à la même station : capacités additionnées
  (points d'ancrage côte à côte, repérés à la couche 1) ;
- pour chaque jour actif de chaque station (table `demande_station_heure`) : capacité de
  l'archive la plus proche où la station figure, toutes années ; à égalité, la plus ancienne ;
- station sans aucune archive : médiane des capacités de l'archive la plus proche,
  `capacite_estimee` = vrai.

Sorties : tables `capacites_gbfs` (station, archive, capacité) et `capacite_station_jour`.
"""
from datetime import date
from pathlib import Path
import json

import duckdb
import pandas as pd

BASE = "bixi.duckdb"
DOSSIER = Path("Data/gbfs")
SEUIL_PASSAGERE = 0.5  # sous la moitié de la médiane de la station : valeur passagère
ARCHIVES_MIN = 3  # médiane calculée seulement pour une station vue dans au moins 3 archives


def lire_archives() -> pd.DataFrame:
    lignes = []
    for fichier in sorted(DOSSIER.glob("station_information_*.json")):
        archive = date.fromisoformat(fichier.stem.removeprefix("station_information_"))
        stations = json.loads(fichier.read_text(encoding="utf-8"))["data"]["stations"]
        for s in stations:
            lignes.append({"archive": archive, "nom": s["name"], "capacite": s.get("capacity")})
    return pd.DataFrame(lignes)


def main():
    con = duckdb.connect(BASE)
    brut = lire_archives()
    con.register("brut", brut)
    print(f"{len(brut):,} lignes lues dans {brut['archive'].nunique()} archives")

    con.execute(
        """
        CREATE OR REPLACE TABLE capacites_gbfs AS
        SELECT c.station_id, b.archive, sum(b.capacite)::INTEGER AS capacite, count(*) AS noms_gbfs
        FROM brut b
        JOIN (SELECT DISTINCT nom, station_id FROM correspondance_stations) c USING (nom)
        WHERE b.capacite > 0
        GROUP BY ALL
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE capacites_gbfs AS
        SELECT *, (count(*) OVER w >= {ARCHIVES_MIN}
                   AND capacite < {SEUIL_PASSAGERE} * median(capacite) OVER w) AS passagere
        FROM capacites_gbfs
        WINDOW w AS (PARTITION BY station_id)
        """
    )
    print("Capacités passagères écartées (moins de la moitié de la médiane de la station) :")
    print(con.sql(
        """
        SELECT s.nom, g.archive, g.capacite,
               (SELECT median(capacite) FROM capacites_gbfs x WHERE x.station_id = g.station_id) AS mediane
        FROM capacites_gbfs g JOIN stations s USING (station_id)
        WHERE g.passagere ORDER BY g.archive, s.nom
        """
    ))
    print("\nPar archive : stations GBFS, rattachées, capacité 0, stations à plusieurs noms")
    print(con.sql(
        """
        SELECT b.archive, count(*) AS noms, count(c.station_id) AS rattaches,
               count(*) FILTER (WHERE coalesce(b.capacite, 0) = 0) AS capacite_0,
               (SELECT count(*) FROM capacites_gbfs g WHERE g.archive = b.archive AND noms_gbfs > 1) AS plusieurs_noms
        FROM brut b LEFT JOIN (SELECT DISTINCT nom, station_id FROM correspondance_stations) c USING (nom)
        GROUP BY ALL ORDER BY b.archive
        """
    ))

    con.execute(
        """
        CREATE OR REPLACE TABLE capacite_station_jour AS
        WITH jours AS (
            SELECT DISTINCT station_id, reseau, heure::DATE AS jour FROM demande_station_heure
        ),
        archives AS (SELECT DISTINCT archive FROM capacites_gbfs),
        mediane AS (SELECT archive, median(capacite) AS capacite FROM capacites_gbfs WHERE NOT passagere GROUP BY ALL),
        connue AS (
            SELECT j.station_id, j.jour, g.archive, g.capacite
            FROM jours j JOIN capacites_gbfs g USING (station_id)
            WHERE NOT g.passagere
            QUALIFY row_number() OVER (
                PARTITION BY j.station_id, j.jour
                ORDER BY abs(date_diff('day', g.archive, j.jour)), g.archive) = 1
        ),
        plus_proche AS (
            SELECT j.station_id, j.jour, a.archive
            FROM jours j CROSS JOIN archives a
            QUALIFY row_number() OVER (
                PARTITION BY j.station_id, j.jour
                ORDER BY abs(date_diff('day', a.archive, j.jour)), a.archive) = 1
        )
        SELECT j.station_id, j.reseau, j.jour,
               coalesce(c.capacite, m.capacite)::INTEGER AS capacite,
               c.capacite IS NULL AS capacite_estimee,
               coalesce(c.archive, p.archive) AS archive,
               abs(date_diff('day', coalesce(c.archive, p.archive), j.jour)) AS ecart_jours
        FROM jours j
        LEFT JOIN connue c USING (station_id, jour)
        JOIN plus_proche p USING (station_id, jour)
        JOIN mediane m ON m.archive = p.archive
        """
    )

    print("Contrôles, Montréal, par année :")
    print(con.sql(
        """
        SELECT year(jour) AS annee, count(*) AS station_jours, count(DISTINCT station_id) AS stations,
               count(DISTINCT station_id) FILTER (WHERE capacite_estimee) AS stations_estimees,
               round(100 * avg(capacite_estimee::INT), 2) AS pct_jours_estimes,
               round(median(capacite), 1) AS capacite_mediane, min(capacite) AS mini, max(capacite) AS maxi,
               round(median(ecart_jours)) AS ecart_median_jours, max(ecart_jours) AS ecart_max_jours
        FROM capacite_station_jour WHERE reseau = 'montreal' GROUP BY 1 ORDER BY 1
        """
    ))
    print("Part des départs de 2026 sur des jours à capacité estimée :")
    print(con.sql(
        """
        SELECT round(100 * sum(d.departs) FILTER (WHERE c.capacite_estimee) / sum(d.departs), 2) AS pct_departs
        FROM demande_station_heure d JOIN capacite_station_jour c
          ON c.station_id = d.station_id AND c.jour = d.heure::DATE
        WHERE d.reseau = 'montreal' AND year(d.heure) = 2026
        """
    ))
    print("Contrôle : une seule ligne par station et par jour :",
          con.sql("SELECT count(*) = count(DISTINCT (station_id, jour)) FROM capacite_station_jour").fetchall()[0][0])
    con.close()


if __name__ == "__main__":
    main()
