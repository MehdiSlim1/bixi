"""Le modèle aide-t-il les tournées ? Mêmes nuits, planifiées avec la moyenne des 7 derniers jours.

Usage (depuis le dossier BIXI), après les scripts 26 et 40, avec l'environnement .venv312 :
    .venv312\\Scripts\\python scripts\\41_tournees_moyenne_7_jours.py

Analyse ajoutée après les mesures officielles, avec la règle simple. Une seule chose change : les
prévisions qui servent à planifier. Les résultats avec LightGBM sont relus dans `simulation_tournees`.

Sortie : table `comparaison_moyenne_7_jours` (année, camions, clients perdus par station et par jour).
"""
from concurrent.futures import ProcessPoolExecutor
import importlib.util
from pathlib import Path

import pandas as pd

_chemin = Path(__file__).resolve().parent / "26_tournees.py"
_spec = importlib.util.spec_from_file_location("tournees_26", _chemin)
m26 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m26)

SCENARIOS = [(annee, camions) for annee in (2025, 2026) for camions in (15, 20, 30)]


def perdus_moy7(scenario):
    annee, camions = scenario
    df = m26.simuler(annee, "simple", camions, "prevu", 0, None, table_courbes="inventaires_cibles_moy7",
                     table_soldes="soldes_nuit_moy7")[0]
    df = df[df["jour"] >= f"{annee}-04-25"]
    return (df["departs_refuses"].sum() + df["retours_refuses"].sum()) / len(df)


def main():
    with ProcessPoolExecutor(6) as ex:
        moy7 = list(ex.map(perdus_moy7, SCENARIOS))
    con = m26.connecter()
    res = pd.DataFrame(SCENARIOS, columns=["annee", "camions"]).assign(moyenne_7_jours=moy7)
    con.register("res", res)
    con.execute("""
        CREATE OR REPLACE TABLE comparaison_moyenne_7_jours AS
        SELECT r.annee, r.camions, m.lightgbm, r.moyenne_7_jours, 1 - m.lightgbm / r.moyenne_7_jours AS baisse_grace_au_modele
        FROM res r JOIN (
            SELECT year(jour) AS annee, camions, sum(departs_refuses + retours_refuses) / count(*) AS lightgbm
            FROM simulation_tournees
            WHERE politique = 'simple' AND etat = 'prevu' AND strftime(jour, '%m-%d') >= '04-25' GROUP BY 1, 2) m
        USING (annee, camions) ORDER BY 1, 2""")
    print(con.sql("SELECT annee, camions, round(lightgbm, 2) AS lightgbm, round(moyenne_7_jours, 2) AS moyenne_7_jours, "
                  "round(100 * baisse_grace_au_modele, 1) AS baisse_pct FROM comparaison_moyenne_7_jours"))
    con.close()


if __name__ == "__main__":
    main()
