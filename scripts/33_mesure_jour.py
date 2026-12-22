"""Mesure unique de la tournée de jour sur 2026 (couche 3).

Usage (depuis le dossier BIXI) :
    .venv312\\Scripts\\python scripts\\33_mesure_jour.py 2025    (essai : doit redonner les scripts 31 et 32)
    .venv\\Scripts\\python scripts\\23_inventaires_cibles.py 2026 --variante h15
    .venv312\\Scripts\\python scripts\\33_mesure_jour.py 2026    (une seule fois, protocole dans docs/plan_couche3.md)

Configuration retenue sur 2025 : 20 équipes la nuit et 10 à midi, comparées à 30 équipes la nuit.
`arrets` : même configuration avec des arrêts de jour de 5 minutes au lieu de 3.
Sortie : table `mesure_deux_tournees` (scénario, station, jour), pour 2026 seulement.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import importlib.util
from pathlib import Path
import time

import numpy as np
import pandas as pd

_chemin = Path(__file__).resolve().parent / "31_deuxieme_tournee.py"
_spec = importlib.util.spec_from_file_location("deuxieme_tournee_31", _chemin)
m31 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m31)
m30, m26 = m31.m30, m31.m26

DEPART = 12
COUT_EQUIPE = 900  # $ par tournée (DECISIONS.md)
SCENARIOS = {"20 nuit": (20, 0, 3), "30 nuit": (30, 0, 3), "20 nuit + 10 midi": (20, 10, 3),
             "20 nuit + 10 midi, arrets": (20, 10, 5)}


def lancer(annee, nom):
    nuit, jour, arret = SCENARIOS[nom]
    autres = [m31.faire_tournees_de_jour(annee, jour, DEPART, arret=arret)] if jour else []
    df = m30.simuler(annee, nuit, autres=autres)[0]
    df.insert(0, "scenario", nom)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("annee", type=int, choices=(2025, 2026))
    annee = ap.parse_args().annee
    debut = time.time()
    with ProcessPoolExecutor(4) as ex:
        resultats = dict(zip(SCENARIOS, ex.map(lancer, [annee] * len(SCENARIOS), SCENARIOS)))
    if annee == 2026:
        con = m26.connecter()
        con.register("df_a_ecrire", pd.concat(resultats.values(), ignore_index=True))
        con.execute("CREATE TABLE mesure_deux_tournees AS SELECT * FROM df_a_ecrire")  # échoue si déjà mesuré
        con.close()

    perdus = {}
    for nom, df in resultats.items():
        d = df[df["jour"] >= f"{annee}-04-25"]
        perdus[nom] = (d["departs_refuses"] + d["retours_refuses"]).groupby(d["jour"]).sum().to_numpy()
        n = d.groupby("jour").size().to_numpy()  # stations ouvertes : les mêmes dans tous les scénarios
    print(f"{annee}, {len(n)} jours, {n.mean():.0f} stations par jour. Clients perdus par station et par jour")
    for nom, x in perdus.items():
        print(f"  {nom:26s} : {x.sum() / n.sum():5.2f}")
    tirages = m31.tirer_blocs(len(n))
    print("Gain (intervalle à 95 %)")
    for a, b in (("30 nuit", "20 nuit + 10 midi"), ("30 nuit", "20 nuit + 10 midi, arrets"),
                 ("20 nuit", "20 nuit + 10 midi"), ("20 nuit", "30 nuit")):
        e = perdus[a] - perdus[b]
        bas, haut = np.quantile(e[tirages].sum(axis=1) / n[tirages].sum(axis=1), [0.025, 0.975])
        pbas, phaut = np.quantile(e[tirages].sum(axis=1) / perdus[a][tirages].sum(axis=1), [0.025, 0.975])
        cout = f" ; {10 * COUT_EQUIPE / e.mean():.2f} $ par client sauvé" if a == "20 nuit" else ""
        print(f"  {b} face à {a} : {e.sum() / n.sum():.2f} ({bas:.2f} à {haut:.2f}), "
              f"{100 * e.sum() / perdus[a].sum():.1f} % ({100 * pbas:.1f} à {100 * phaut:.1f}), {e.mean():.0f} clients par jour{cout}")
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
