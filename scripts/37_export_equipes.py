"""Tableau de bord, page 2 : exporte les clients perdus selon le nombre d'équipes et leur horaire.

Usage (depuis le dossier BIXI), après les scripts 25, 26, 34, 35 et 36 :
    .venv\\Scripts\\python scripts\\37_export_equipes.py

Période : Montréal, du 25 avril au 31 octobre 2026 (190 jours, sans la mise en route de la simulation).
Tournées construites avec OR-Tools, sauf la durée des arrêts, simulée avec la règle simple et des imprévus.

Sorties, dans Data/powerbi/ (non versionné) :
- `scenarios.parquet`      : une ligne par scénario (équipes la nuit, équipes à midi, libellé, ordre).
- `clients_perdus.parquet` : une ligne par scénario, station, mois et type de jour, avec le total des départs
  refusés, le total des retours refusés, et `jours_periode`, le nombre de jours de ce mois et de ce type.
- `duree_arrets.parquet`   : baisse des clients perdus avec 10 équipes à midi, selon la durée fixe d'un arrêt.
"""
from pathlib import Path

import duckdb

BASE = "bixi.duckdb"
DOSSIER = Path("Data/powerbi")
PERIODE = "jour >= '2026-04-25' AND year(jour) = 2026"
MOIS = "CASE mois WHEN 4 THEN 'Avril' WHEN 5 THEN 'Mai' WHEN 6 THEN 'Juin' WHEN 7 THEN 'Juillet' " \
       "WHEN 8 THEN 'Août' WHEN 9 THEN 'Septembre' ELSE 'Octobre' END"

SCENARIOS = """
    SELECT * FROM (VALUES
        (1, 0, 0, 'Aucune équipe'), (2, 5, 0, '5 la nuit'), (3, 10, 0, '10 la nuit'), (4, 15, 0, '15 la nuit'),
        (5, 20, 0, '20 la nuit'), (6, 30, 0, '30 la nuit'), (7, 20, 10, '20 la nuit + 10 à midi')
    ) v(scenario_id, equipes_nuit, equipes_midi, scenario)
"""

CLIENTS = f"""
    WITH brut AS (
        SELECT 0 AS nuit, 0 AS midi, station_id, jour, departs_refuses, retours_refuses FROM simulation_station_jour
        WHERE politique = 'aucune' AND depart = 'optimal' AND parc = 11000 AND {PERIODE}
        UNION ALL
        SELECT camions, 0, station_id, jour, departs_refuses, retours_refuses FROM simulation_tournees
        WHERE politique = 'optimisee' AND etat = 'prevu' AND parc = 11000 AND {PERIODE}
        UNION ALL
        SELECT 20, 10, station_id, jour, departs_refuses, retours_refuses FROM simulation_midi_ortools WHERE {PERIODE}
    ),
    dates AS (
        SELECT *, month(jour)::INTEGER AS mois,
               CASE WHEN isodow(jour) <= 5 THEN 'Semaine' ELSE 'Fin de semaine' END AS type_jour
        FROM brut
    ),
    periodes AS (SELECT mois, type_jour, count(DISTINCT jour)::INTEGER AS jours_periode FROM dates GROUP BY ALL)
    SELECT s.scenario_id, d.station_id, mois, {MOIS} AS nom_mois, type_jour,
           sum(departs_refuses)::INTEGER AS departs_refuses, sum(retours_refuses)::INTEGER AS retours_refuses,
           count(*)::INTEGER AS jours_station, any_value(jours_periode) AS jours_periode
    FROM dates d JOIN periodes USING (mois, type_jour)
    JOIN ({SCENARIOS}) s ON s.equipes_nuit = d.nuit AND s.equipes_midi = d.midi
    GROUP BY ALL
    ORDER BY ALL
"""

# Comme au script 34 : on ne compare que les tirages communs aux deux scénarios.
DUREES = """
    WITH midi AS (SELECT annee, arret_jour, tirage, sum(perdus) AS perdus FROM imprevus WHERE equipes_jour = 10 GROUP BY ALL),
         nuit AS (SELECT annee, tirage, sum(perdus) AS perdus FROM imprevus WHERE equipes_jour = 0 GROUP BY ALL)
    SELECT annee::VARCHAR AS annee, arret_jour::INTEGER AS minutes_arret,
           1 - sum(midi.perdus)::DOUBLE / sum(nuit.perdus) AS baisse
    FROM midi JOIN nuit USING (annee, tirage)
    GROUP BY ALL
    ORDER BY ALL
"""


def main():
    con = duckdb.connect(BASE, read_only=True)
    for nom, requete in (("scenarios", SCENARIOS), ("clients_perdus", CLIENTS), ("duree_arrets", DUREES)):
        fichier = (DOSSIER / f"{nom}.parquet").as_posix()
        con.execute(f"COPY ({requete}) TO '{fichier}' (FORMAT parquet)")
        print(f"{fichier} : {con.execute(f'''SELECT count(*) FROM '{fichier}' ''').fetchone()[0]} lignes")

    # Contrôles sur les fichiers écrits : résultats déjà publiés dans les bilans des couches 2 et 3.
    clients = f"'{(DOSSIER / 'clients_perdus.parquet').as_posix()}'"
    attendus = {1: 27.56, 2: 24.58, 3: 21.15, 4: 17.63, 5: 14.35, 6: 10.68, 7: 9.91}
    lignes = con.execute(f"""SELECT scenario_id, sum(departs_refuses + retours_refuses) / sum(jours_station),
        sum(departs_refuses + retours_refuses) / 190, sum(jours_station) FROM {clients} GROUP BY 1 ORDER BY 1""").fetchall()
    assert len(lignes) == len(attendus) and len({x[3] for x in lignes}) == 1, "scénarios incomplets"
    for scenario, moyenne, par_jour, _ in lignes:
        assert abs(moyenne - attendus[scenario]) < 0.006, f"scénario {scenario} : {moyenne}"
        print(f"  scénario {scenario} : {moyenne:.2f} par station et par jour, {par_jour:.0f} clients par jour")
    jours = con.execute(f"SELECT sum(j) FROM (SELECT DISTINCT mois, type_jour, jours_periode AS j FROM {clients})").fetchone()[0]
    orphelines = con.execute(f"""SELECT count(DISTINCT station_id) FROM {clients}
        WHERE station_id NOT IN (SELECT station_id FROM '{(DOSSIER / 'stations.parquet').as_posix()}')""").fetchone()[0]
    assert jours == 190 and orphelines == 0
    for annee, minutes, baisse in con.execute(DUREES).fetchall():
        print(f"  {annee}, arrêts de {minutes:2d} min : {100 * baisse:5.1f} %")
    con.close()


if __name__ == "__main__":
    main()
