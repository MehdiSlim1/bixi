"""Tournée de jour : plafond d'une prévision refaite à midi, et solidité du résultat (couche 3, 2025).

Usage (depuis le dossier BIXI), après le script 31 :
    .venv312\\Scripts\\python scripts\\32_verifications_jour.py

Pour les meilleures configurations de 20 et de 30 équipes (15 + 5 et 20 + 10, départ à midi) :
- `prevision` : le plan de jour connaît les vrais trajets de midi à minuit. Information du futur, utilisée
  exprès : c'est un plafond de ce que vaudraient des prévisions refaites à midi, pas une politique.
  Plafond approximatif : chaque station y est vue seule (comme au script 29) et le plan ne compte que
  les pertes de 15 h à minuit. Il peut donc faire un peu moins bien que le plan prévu ;
- `fixe`      : vitesse de jour constante de 17 km/h, au lieu d'une vitesse par heure et par jour ;
- `arrets`    : arrêts de jour de 5 minutes au lieu de 3 (stationnement).
La tournée de nuit ne change jamais. Sorties : tables `verifications_jour` (scénario, jour) et
`inventaires_cibles_h15_reel`.
"""
from concurrent.futures import ProcessPoolExecutor
import importlib.util
from pathlib import Path
import time

import duckdb
import numpy as np
import pandas as pd


def _charger(fichier):
    spec = importlib.util.spec_from_file_location(fichier, Path(__file__).resolve().parent / f"{fichier}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m31, m29 = _charger("31_deuxieme_tournee"), _charger("29_goulot")
m30, m26, m25 = m31.m30, m31.m26, m31.m25

ANNEE, PREMIER = m31.ANNEE, m31.PREMIER
DEPART = 12
VISE = DEPART + m31.MILIEU
TABLE = f"inventaires_cibles_{m31.COURBES[DEPART]}"
VITESSE_FIXE = 17  # km/h
SCENARIOS = [(n, j, v) for n, j in ((15, 5), (20, 10)) for v in ("prevision", "fixe", "arrets")]


def preparer():
    """Courbes de 15 h à minuit calculées avec les vrais trajets."""
    ids, jours, ev = m25.charger(ANNEE)[:3]
    n = len(ids)
    con = m26.connecter()
    df = con.execute(f"SELECT * FROM {TABLE} WHERE year(jour) = {ANNEE}").df()
    rang = pd.Series(np.arange(n), index=ids)
    cles = (df["jour"] - jours[0]).dt.days.to_numpy() * n + rang[df["station_id"]].to_numpy()
    capacites = df["capacite"].to_numpy(int)
    soir = ev[ev["seconde"] - ev["j"] * m26.JOUR_S >= VISE * 3600]
    reelles = m29.courbes_reelles(soir, cles, capacites, n)
    m29.verifier_courbes(soir, cles, capacites, reelles, n)
    df["courbe"] = [r + m29.PART_PREVUE * np.asarray(p) for r, p in zip(reelles, df["courbe"])]
    con.register("df_a_ecrire", df)
    con.execute(f"CREATE OR REPLACE TABLE {TABLE}_reel AS SELECT * FROM df_a_ecrire")
    con.close()


def soldes_reels():
    """Arrivées moins départs réels, du départ de la tournée à l'heure visée."""
    ids, jours, ev = m25.charger(ANNEE)[:3]
    heure = ev["seconde"] % m26.JOUR_S
    g = ev[(heure >= DEPART * 3600) & (heure < VISE * 3600) & (ev["seconde"] < len(jours) * m26.JOUR_S)]
    solde = np.zeros((len(jours), len(ids)))
    np.add.at(solde, (g["seconde"].to_numpy() // m26.JOUR_S, g["rang"].to_numpy()), np.where(g["k"] >= 0, -1, 1))
    return solde


def lancer(scenario):
    nuit, jour, variante = scenario
    options = {"fixe": {"fixe": 25 / VITESSE_FIXE}, "arrets": {"arret": 5}}.get(variante, {})
    if variante == "prevision":
        courbes, gains, _ = m31.charger_plan_jour(ANNEE, DEPART, f"{TABLE}_reel")
        options["plan_jour"] = (courbes, gains, soldes_reels())
    df = m30.simuler(ANNEE, nuit, autres=[m31.faire_tournees_de_jour(ANNEE, jour, DEPART, **options)])[0]
    return resumer(df).assign(equipes_nuit=nuit, equipes_jour=jour, variante=variante)


def resumer(df):
    g = df.assign(perdus=df["departs_refuses"] + df["retours_refuses"]).groupby("jour")["perdus"]
    return g.agg(perdus="sum", stations="size").reset_index()


def main():
    debut = time.time()
    preparer()
    print(f"Courbes réelles vérifiées ({time.time() - debut:.0f} s)", flush=True)
    with ProcessPoolExecutor(6) as ex:
        resultats = list(ex.map(lancer, SCENARIOS))
    con = m26.connecter()
    con.register("df_a_ecrire", pd.concat(resultats, ignore_index=True))
    con.execute("CREATE OR REPLACE TABLE verifications_jour AS SELECT * FROM df_a_ecrire")
    reference = {}
    for n, j in ((15, 5), (20, 10), (20, 0), (30, 0), (25, 5)):
        reference[n, j] = resumer(con.execute(
            f"""SELECT * FROM simulation_deux_tournees
                WHERE equipes_nuit = {n} AND equipes_jour = {j} AND depart = {DEPART if j else 0}""").df())
    con.close()

    def comparer(nom, a, b):
        """Gain de b face à a, par station et par jour."""
        a, b = (x[x["jour"] >= PREMIER].sort_values("jour") for x in (a, b))
        e, n = a["perdus"].to_numpy() - b["perdus"].to_numpy(), a["stations"].to_numpy()
        t = m31.tirer_blocs(len(e))
        bas, haut = np.quantile(e[t].sum(axis=1) / n[t].sum(axis=1), [0.025, 0.975])
        print(f"  {nom:42s} : {b['perdus'].sum() / n.sum():5.2f} ; gain {e.sum() / n.sum():5.2f} "
              f"({bas:.2f} à {haut:.2f}), {100 * e.sum() / a['perdus'].sum():.1f} %")

    print("Clients perdus par station et par jour, départ à midi ; gain et intervalle à 95 %")
    comparer("20 + 10 face à 25 + 5", reference[25, 5], reference[20, 10])
    for (n, j, v), d in zip(SCENARIOS, resultats):
        comparer(f"{n} + {j}, {v}, face à {n} + {j}", reference[n, j], d)
        comparer(f"{n} + {j}, {v}, face à {n + j} la nuit", reference[n + j, 0], d)
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
