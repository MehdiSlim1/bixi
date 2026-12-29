"""Tableau de bord, page 1 : exporte la demande type de chaque station pour Power BI.

Usage (depuis le dossier BIXI), après les scripts 04 et 20 :
    .venv\\Scripts\\python scripts\\36_export_demande.py

Période : Montréal, du 15 avril au 31 octobre 2026. Les heures d'événement (feux d'artifice, etc.) sont
laissées de côté : elles fausseraient la journée type.

Sorties, dans Data/powerbi/ (non versionné) :
- `stations.parquet`     : une ligne par station. `capacite` est la médiane de ses capacités sur ses jours
  actifs ; `capacite_estimee` est vrai si la station n'est dans aucune archive GBFS.
- `demande_type.parquet` : une ligne par station, mois, type de jour et heure, avec le total des départs, le
  total des arrivées et le nombre de jours. On exporte des totaux, jamais des moyennes : une moyenne de
  moyennes serait fausse dès qu'on filtre sur plusieurs mois.

Un jour férié compte selon son jour de la semaine.
"""
from pathlib import Path

import duckdb

BASE = "bixi.duckdb"
DOSSIER = Path("Data/powerbi")
DEBUT, FIN = "2026-04-15", "2026-11-01"  # fin exclue
HEURES = f"reseau = 'montreal' AND NOT evenement AND heure >= '{DEBUT}' AND heure < '{FIN}'"

DEMANDE = f"""
    SELECT station_id,
           month(heure)::INTEGER AS mois,
           CASE WHEN isodow(heure) <= 5 THEN 'Semaine' ELSE 'Fin de semaine' END AS type_jour,
           hour(heure)::INTEGER AS heure,
           sum(departs)::INTEGER AS departs,
           sum(arrivees)::INTEGER AS arrivees,
           count(*)::INTEGER AS jours
    FROM demande_station_heure
    WHERE {HEURES}
    GROUP BY ALL
    ORDER BY ALL
"""

STATIONS = f"""
    WITH actives AS (
        SELECT DISTINCT station_id, heure::DATE AS jour FROM demande_station_heure WHERE {HEURES}
    ),
    capacites AS (
        SELECT station_id,
               quantile_disc(k.capacite, 0.5)::INTEGER AS capacite,
               bool_or(k.capacite_estimee) AS capacite_estimee,
               count(*)::INTEGER AS jours_actifs
        FROM actives JOIN capacite_station_jour k USING (station_id, jour)
        GROUP BY station_id
    )
    SELECT station_id, s.nom, replace(s.arrondissement, 'LÎle-', 'L''Île-') AS arrondissement, s.latitude, s.longitude, c.capacite, c.capacite_estimee, c.jours_actifs
    FROM capacites c JOIN stations s USING (station_id)
    ORDER BY station_id
"""


def main():
    DOSSIER.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(BASE, read_only=True)
    for nom, requete in (("stations", STATIONS), ("demande_type", DEMANDE)):
        fichier = (DOSSIER / f"{nom}.parquet").as_posix()
        con.execute(f"COPY ({requete}) TO '{fichier}' (FORMAT parquet)")
        n = con.execute(f"SELECT count(*) FROM '{fichier}'").fetchone()[0]
        print(f"{fichier} : {n} lignes")

    # Contrôles sur les fichiers écrits, pas sur les requêtes.
    d, s = f"'{(DOSSIER / 'demande_type.parquet').as_posix()}'", f"'{(DOSSIER / 'stations.parquet').as_posix()}'"
    base = con.execute(f"SELECT sum(departs), sum(arrivees), count(*) FROM demande_station_heure WHERE {HEURES}").fetchone()
    export = con.execute(f"SELECT sum(departs), sum(arrivees), sum(jours) FROM {d}").fetchone()
    assert base == export, f"totaux différents : {base} et {export}"
    doublons, manques = con.execute(f"""
        SELECT (SELECT count(*) - count(DISTINCT station_id) FROM {s}),
               (SELECT count(DISTINCT station_id) FROM {d} FULL JOIN {s} s USING (station_id)
                WHERE s.nom IS NULL OR departs IS NULL)""").fetchone()
    assert doublons == 0 and manques == 0, "les stations ne correspondent pas entre les deux tables"
    assert con.execute(f"SELECT count(*) FROM {s} WHERE capacite IS NULL OR capacite <= 0").fetchone()[0] == 0
    ecartes = con.execute(f"""SELECT count(*), sum(departs), sum(arrivees) FROM demande_station_heure
        WHERE reseau = 'montreal' AND evenement AND heure >= '{DEBUT}' AND heure < '{FIN}'""").fetchone()
    print(f"Contrôle : {export[0]:.0f} départs et {export[1]:.0f} arrivées, comme dans la base")
    print(f"Heures d'événement écartées : {ecartes[0]} ({ecartes[1]:.0f} départs, {ecartes[2]:.0f} arrivées)")
    con.close()


if __name__ == "__main__":
    main()
