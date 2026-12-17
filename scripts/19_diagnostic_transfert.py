"""Diagnostic après coup du biais de niveau du modèle B à Sherbrooke (couche 1).

Usage (depuis le dossier BIXI), après le script 18 :
    .venv\\Scripts\\python scripts\\19_diagnostic_transfert.py

Question : le modèle B surestime Sherbrooke 2026 de 55 à 60 % chaque mois, alors qu'il voit
le même historique récent que le modèle local. Est-ce parce qu'à historique égal, une station
de Montréal fait plus de départs ensuite qu'une station de Sherbrooke ?

Méthode (DECISIONS.md) : chaque heure est classée selon les départs de la station à la même
heure sur les 7 jours précédents (variable dep_moy_7j_meme_heure × 7). Pour chaque classe :
départs réels moyens de l'heure, à Montréal (15 avril-31 octobre, 2023-2025 : les années
d'apprentissage du modèle B ; et 2026) et à Sherbrooke (2025 et 2026), puis prévisions
moyennes des modèles B et local sur Sherbrooke 2026. Heures `evenement` écartées.

Ce n'est pas une mesure de modèle : rien n'est réappris ni remesuré.
Sortie : table `diagnostic_transfert`.
"""
import duckdb

BASE = "bixi.duckdb"

# Classes de départs sur 7 jours à la même heure (bornes hautes incluses, en départs).
CLASSES = """
    CASE WHEN d7 = 0 THEN '0'
         WHEN d7 <= 1 THEN '1'
         WHEN d7 <= 2 THEN '2'
         WHEN d7 <= 3 THEN '3'
         WHEN d7 <= 6 THEN '4 à 6'
         WHEN d7 <= 14 THEN '7 à 14'
         ELSE '15 et plus' END
"""
ORDRE = ["0", "1", "2", "3", "4 à 6", "7 à 14", "15 et plus"]


def main():
    con = duckdb.connect(BASE)
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE h AS
        SELECT v.reseau, v.station_id, v.heure, v.departs,
               CASE WHEN v.reseau = 'montreal' AND year(v.heure) <= 2025 THEN 'montreal 2023-2025'
                    ELSE v.reseau || ' ' || year(v.heure) END AS groupe,
               {CLASSES} AS classe
        FROM (SELECT *, round(7 * dep_moy_7j_meme_heure, 6) AS d7 FROM variables_transfert) v
        WHERE NOT v.evenement AND v.dep_moy_7j_meme_heure IS NOT NULL
          AND year(v.heure) BETWEEN 2023 AND 2026
          AND strftime(v.heure, '%m-%d') BETWEEN '04-15' AND '10-31'
          AND (v.reseau = 'montreal' OR year(v.heure) >= 2025)
        """
    )
    con.execute(
        """
        CREATE OR REPLACE TABLE diagnostic_transfert AS
        WITH reel AS (
            SELECT groupe, classe, count(*) AS heures, avg(departs) AS departs_reels
            FROM h GROUP BY ALL
        ),
        prev AS (
            SELECT h.classe,
                   avg(p.prevision) FILTER (WHERE p.modele = 'lightgbm_transferable') AS prevu_b,
                   avg(p.prevision) FILTER (WHERE p.modele = 'lightgbm_local') AS prevu_local
            FROM h JOIN previsions_transfert p USING (station_id, heure)
            WHERE h.groupe = 'sherbrooke 2026'
            GROUP BY ALL
        )
        SELECT r.groupe, r.classe, r.heures, r.departs_reels,
               CASE WHEN r.groupe = 'sherbrooke 2026' THEN p.prevu_b END AS prevu_b,
               CASE WHEN r.groupe = 'sherbrooke 2026' THEN p.prevu_local END AS prevu_local
        FROM reel r LEFT JOIN prev p USING (classe)
        """
    )

    ordre = ", ".join(f"'{c}'" for c in ORDRE)
    print("Part des heures dans chaque classe (départs à la même heure sur les 7 jours précédents) :")
    print(con.sql(
        f"""
        PIVOT (SELECT groupe, classe, round(100 * heures / sum(heures) OVER (PARTITION BY groupe), 1) AS v
               FROM diagnostic_transfert)
        ON groupe USING first(v) ORDER BY list_position([{ordre}], classe)
        """
    ))
    print("Départs réels moyens dans l'heure, selon l'historique des 7 jours :")
    print(con.sql(
        f"""
        PIVOT (SELECT groupe, classe, round(departs_reels, 3) AS v FROM diagnostic_transfert)
        ON groupe USING first(v) ORDER BY list_position([{ordre}], classe)
        """
    ))
    print("Sherbrooke 2026 : réel et prévisions moyennes, par classe :")
    print(con.sql(
        f"""
        SELECT classe, heures, round(departs_reels, 3) AS reel, round(prevu_b, 3) AS modele_b,
               round(prevu_local, 3) AS modele_local,
               round(prevu_b / departs_reels, 2) AS b_sur_reel,
               round(prevu_local / departs_reels, 2) AS local_sur_reel,
               round((heures * (prevu_b - departs_reels))
                     / sum(heures * (prevu_b - departs_reels)) OVER (), 3) AS part_du_surplus_b
        FROM diagnostic_transfert WHERE groupe = 'sherbrooke 2026'
        ORDER BY list_position([{ordre}], classe)
        """
    ))
    con.close()


if __name__ == "__main__":
    main()
