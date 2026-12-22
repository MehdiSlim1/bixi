"""Sensibilité des résultats de la couche 2 au parc et au poids des retours, sur 2025.

Usage (depuis le dossier BIXI), après les scripts 23 (dont `--variante poids2`), 25 et 26 :
    .venv312\\Scripts\\python scripts\\27_sensibilite.py

Méthode (DECISIONS.md) : on change une seule hypothèse à la fois.
- parc : 10 000 et 12 600 vélos au lieu de 11 000 ;
- poids : un retour impossible compte 2 fois dans les courbes de coût, donc dans les cibles et
  le choix des arrêts. Le résultat est lu avec les deux poids.
Chaque variante compare `aucune`, la tournée `simple` à 15 camions et `parfaite`. La tournée
simple remplace OR-Tools, trop long à relancer pour chaque variante. Le cas de référence est
recalculé pour vérifier qu'il redonne les résultats des scripts 25 et 26.

Sortie : table `sensibilite_couche2` (une ligne par scénario et par jour), refaite à chaque fois.
"""
from concurrent.futures import ProcessPoolExecutor
import importlib.util
from pathlib import Path
import time

import duckdb
import pandas as pd

_chemin = Path(__file__).resolve().parent / "26_tournees.py"
_spec = importlib.util.spec_from_file_location("tournees_26", _chemin)
m26 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m26)
m25 = m26.m25

ANNEE = 2025
PREMIER = "2025-04-25"  # fin de la mise en route du parc de référence (script 25)
CAMIONS = 15
VARIANTES = [(11_000, 1), (10_000, 1), (12_600, 1), (11_000, 2)]  # (parc, poids d'un retour)
# `egal` : second état de départ, pour vérifier la mise en route avec chaque parc.
POLITIQUES = [("simple", "optimal"), ("aucune", "optimal"), ("parfaite", "optimal"), ("aucune", "egal")]
SOMMES = ["departs_demandes", "departs_refuses", "retours_refuses"]


def lancer(scenario):
    (parc, poids), (politique, depart) = scenario
    table = "inventaires_cibles" if poids == 1 else f"inventaires_cibles_poids{poids}"
    if politique == "simple":
        df = m26.simuler(ANNEE, politique, CAMIONS, "prevu", 0, None, parc, table)[0]
    else:
        df = m25.simuler(ANNEE, politique, depart, parc, table)[0]
    jours = df.groupby("jour")[SOMMES].sum()
    jours.insert(0, "stations", df.groupby("jour").size())
    return jours.reset_index().assign(parc=parc, poids_retour=poids, politique=politique, depart=depart)


def main():
    debut = time.time()
    scenarios = [(v, p) for p in POLITIQUES for v in VARIANTES if p[1] == "optimal" or v[1] == 1]
    with ProcessPoolExecutor(6) as ex:
        df = pd.concat(ex.map(lancer, scenarios), ignore_index=True)

    con = duckdb.connect(m25.BASE)
    con.register("df_a_ecrire", df)
    con.execute("CREATE OR REPLACE TABLE sensibilite_couche2 AS SELECT * FROM df_a_ecrire")
    print(con.sql(
        f"""
        WITH r AS (
            SELECT parc, poids_retour, politique, sum(departs_refuses + retours_refuses) / sum(stations) AS perdus,
                   sum(departs_refuses + 2 * retours_refuses) / sum(stations) AS perdus_poids2,
                   100 * sum(departs_refuses) / sum(departs_demandes) AS pct_departs,
                   100 * sum(retours_refuses) / sum(departs_demandes) AS pct_retours
            FROM sensibilite_couche2 WHERE depart = 'optimal' AND jour >= '{PREMIER}' GROUP BY ALL)
        SELECT parc, poids_retour AS poids, politique, round(perdus, 2) AS perdus,
               round(100 * (perdus / first(perdus) OVER w - 1), 1) AS pct_vs_aucune,
               round(perdus_poids2, 2) AS perdus_poids2,
               round(100 * (perdus_poids2 / first(perdus_poids2) OVER w - 1), 1) AS pct_vs_aucune_poids2,
               round(pct_departs, 1) AS pct_departs_refuses, round(pct_retours, 1) AS pct_retours_refuses
        FROM r WINDOW w AS (PARTITION BY parc, poids_retour ORDER BY politique)  -- `aucune` vient en premier
        ORDER BY poids, parc, perdus DESC
        """
    ).df().to_string(index=False))
    con.close()
    for parc in sorted({v[0] for v in VARIANTES}):
        premier = m25.mise_en_route(df[(df["parc"] == parc) & (df["poids_retour"] == 1)])
        print(f"Parc {parc:,} : mise en route jusqu'au {premier}")
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
