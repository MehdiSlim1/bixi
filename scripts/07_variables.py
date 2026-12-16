"""Table des variables du modèle de demande (couche 1).

Usage (depuis le dossier BIXI), après les scripts 04 et 06 :
    .venv\\Scripts\\python scripts\\07_variables.py

Entrées : `demande_station_heure`, `stations`, `meteo_jour`.
Sortie : la table `variables_modele`, une ligne par station et par heure, avec les
cibles (`departs`, `arrivees`), les colonnes de filtrage (`reseau`, `evenement`) et
les quatre groupes de variables (DECISIONS.md). Toutes les variables sont connues
la veille à minuit : rien ne vient du jour prévu, sauf la météo (observée, qui tient
lieu de prévision : limite notée).
"""
from datetime import date, timedelta
from pathlib import Path
import time

import duckdb
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"

RAYON_VOISINS_M = 500


def paques(annee: int) -> date:
    """Dimanche de Pâques (calendrier grégorien, algorithme anonyme)."""
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mois = (h + l - 7 * m + 114) // 31
    jour = (h + l - 7 * m + 114) % 31 + 1
    return date(annee, mois, jour)


def lundi(annee: int, mois: int, rang: int) -> date:
    """Le `rang`-ième lundi du mois."""
    premier = date(annee, mois, 1)
    return premier + timedelta(days=(7 - premier.weekday()) % 7 + 7 * (rang - 1))


def jours_feries(annee: int) -> list[date]:
    """Jours fériés du Québec, plus le lundi de Pâques (bureaux publics fermés)."""
    p = paques(annee)
    fete_nationale = date(annee, 6, 24)
    fete_canada = date(annee, 7, 1)
    # Reportés au lundi s'ils tombent un dimanche.
    if fete_nationale.weekday() == 6:
        fete_nationale += timedelta(days=1)
    if fete_canada.weekday() == 6:
        fete_canada += timedelta(days=1)
    patriotes = date(annee, 5, 24)
    while patriotes.weekday() != 0:  # lundi qui précède le 25 mai
        patriotes -= timedelta(days=1)
    return [
        date(annee, 1, 1), p - timedelta(days=2), p + timedelta(days=1), patriotes,
        fete_nationale, fete_canada, lundi(annee, 9, 1), lundi(annee, 10, 2), date(annee, 12, 25),
    ]


def creer_feries(con):
    jours = [j for annee in range(2023, 2028) for j in jours_feries(annee)]
    con.register("feries_df", pd.DataFrame({"jour": pd.to_datetime(jours).date}))
    con.execute("CREATE OR REPLACE TEMP TABLE feries AS SELECT CAST(jour AS DATE) AS jour FROM feries_df")


def creer_voisins(con, source="demande_station_heure"):
    """Pour chaque station et chaque jour : stations ouvertes avant ce jour à moins de 500 m."""
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE premier_jour AS
        SELECT station_id, min(CAST(heure AS DATE)) AS premier_jour
        FROM {source} GROUP BY station_id
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE paires_voisines AS
        SELECT a.station_id, v.premier_jour AS ouverture_voisin
        FROM stations a JOIN stations b ON a.station_id <> b.station_id AND a.reseau = b.reseau
        JOIN premier_jour v ON v.station_id = b.station_id
        WHERE 6371000 * 2 * asin(sqrt(
                  pow(sin(radians(b.latitude - a.latitude) / 2), 2)
                  + cos(radians(a.latitude)) * cos(radians(b.latitude))
                  * pow(sin(radians(b.longitude - a.longitude) / 2), 2))) <= {RAYON_VOISINS_M}
        """
    )


def creer_variables(con, source="demande_station_heure", cible="variables_modele"):
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {cible} AS
        WITH d AS (
            SELECT *, CAST(heure AS DATE) AS jour, hour(heure) AS h
            FROM {source}
        ),
        totaux AS (
            SELECT station_id, jour, sum(departs) AS total_departs, sum(arrivees) AS total_arrivees
            FROM d GROUP BY ALL
        ),
        historique AS (
            -- Fenêtres par station et par heure de la journée : seuls les jours d'avant comptent.
            SELECT station_id, heure,
                   sum(departs) OVER veille AS dep_veille_meme_heure,
                   sum(arrivees) OVER veille AS arr_veille_meme_heure,
                   sum(departs) OVER semaine_avant AS dep_7j_avant_meme_heure,
                   sum(arrivees) OVER semaine_avant AS arr_7j_avant_meme_heure,
                   avg(departs) OVER sept_jours AS dep_moy_7j_meme_heure,
                   avg(arrivees) OVER sept_jours AS arr_moy_7j_meme_heure
            FROM d
            WINDOW
                veille AS (PARTITION BY station_id, h ORDER BY heure
                           RANGE BETWEEN INTERVAL 1 DAY PRECEDING AND INTERVAL 1 DAY PRECEDING),
                semaine_avant AS (PARTITION BY station_id, h ORDER BY heure
                                  RANGE BETWEEN INTERVAL 7 DAY PRECEDING AND INTERVAL 7 DAY PRECEDING),
                sept_jours AS (PARTITION BY station_id, h ORDER BY heure
                               RANGE BETWEEN INTERVAL 7 DAY PRECEDING AND INTERVAL 1 DAY PRECEDING)
        ),
        voisins AS (
            SELECT p.station_id, p.jour, count(v.ouverture_voisin) AS voisins_500m
            FROM (SELECT DISTINCT station_id, jour FROM d) p
            LEFT JOIN paires_voisines v ON v.station_id = p.station_id AND v.ouverture_voisin < p.jour
            GROUP BY ALL
        )
        SELECT
            d.station_id, d.heure, d.reseau, d.evenement, d.departs, d.arrivees,
            -- 1. Calendrier
            d.h AS heure_du_jour,
            isodow(d.heure) AS jour_semaine,
            month(d.heure) AS mois,
            dayofyear(d.heure) AS jour_annee,
            d.jour IN (SELECT jour FROM feries) AS ferie,
            (d.jour + 1) IN (SELECT jour FROM feries) AS veille_ferie,
            -- 2. Météo du jour
            m.temp_moy, m.temp_min, m.temp_max, m.pluie_mm, m.neige_cm, m.neige_sol_cm, m.meteo_comblee,
            -- 3. Station
            s.latitude, s.longitude, s.arrondissement,
            datediff('day', pj.premier_jour, d.jour) AS anciennete_jours,
            v.voisins_500m,
            -- 4. Historique récent (jusqu'à la veille)
            hi.dep_veille_meme_heure, hi.dep_7j_avant_meme_heure, hi.dep_moy_7j_meme_heure,
            hi.arr_veille_meme_heure, hi.arr_7j_avant_meme_heure, hi.arr_moy_7j_meme_heure,
            t.total_departs AS dep_total_veille,
            t.total_arrivees AS arr_total_veille
        FROM d
        JOIN stations s USING (station_id)
        JOIN premier_jour pj USING (station_id)
        LEFT JOIN meteo_jour m ON m.jour = d.jour
        LEFT JOIN historique hi USING (station_id, heure)
        LEFT JOIN totaux t ON t.station_id = d.station_id AND t.jour = d.jour - 1
        LEFT JOIN voisins v ON v.station_id = d.station_id AND v.jour = d.jour
        ORDER BY d.station_id, d.heure
        """
    )


def verifier(con):
    lignes = con.sql("SELECT count(*) FROM variables_modele").fetchall()[0][0]
    attendu = con.sql("SELECT count(*) FROM demande_station_heure").fetchall()[0][0]
    print(f"Lignes : {lignes:,} (demande : {attendu:,})")
    if lignes != attendu:
        raise SystemExit("La table des variables n'a pas le même nombre de lignes que la demande.")
    print(con.sql(
        """
        SELECT year(heure) AS annee,
               round(100 * avg(CAST(ferie AS INTEGER)), 2) AS pct_ferie,
               round(100 * avg(CAST(temp_moy IS NULL AS INTEGER)), 2) AS pct_meteo_vide,
               round(100 * avg(CAST(dep_veille_meme_heure IS NULL AS INTEGER)), 1) AS pct_sans_veille,
               round(100 * avg(CAST(dep_moy_7j_meme_heure IS NULL AS INTEGER)), 1) AS pct_sans_7j,
               round(avg(voisins_500m), 1) AS voisins_moyens
        FROM variables_modele WHERE reseau = 'montreal'
        GROUP BY ALL ORDER BY annee
        """
    ))


def main():
    con = duckdb.connect(BASE)
    debut = time.time()
    creer_feries(con)
    creer_voisins(con)
    creer_variables(con)
    print(f"Table des variables : {time.time() - debut:.0f} s")
    verifier(con)
    con.close()


if __name__ == "__main__":
    main()
