"""Deuxième tournée en journée : à quelle heure, et à partir de combien d'équipes ? (couche 3, 2025)

Usage (depuis le dossier BIXI), après le script 23 avec `--variante` midi, h15, h18 et h21, et le script 30 :
    .venv312\\Scripts\\python scripts\\31_deuxieme_tournee.py              (18 scénarios)

Méthode (DECISIONS.md) :
- budget égal, 20 ou 30 équipes : toutes la nuit, ou une partie en journée (départ à 9, 12, 15 ou 18 h) ;
- plan de jour fait au départ, avec l'état réel des stations à cet instant et les prévisions de minuit.
  Il vise l'état utile au milieu de la tournée (départ + 3 h) et compte les pertes de là à minuit ;
- vitesse de jour : 25 km/h × vitesse du trafic à cette heure / vitesse du trafic de minuit à 6 h,
  selon le jour de la semaine (TomTom Traffic Index, Montréal 2025). Le plan connaît ce trafic moyen ;
- règle simple pour toutes les tournées. La tournée de nuit est celle de la couche 2.

Sorties : tables `simulation_deux_tournees` (scénario, station, jour) et `arrets_deux_tournees`.
"""
from concurrent.futures import ProcessPoolExecutor
import importlib.util
from pathlib import Path
import time

import duckdb
import numpy as np
import pandas as pd

_chemin = Path(__file__).resolve().parent / "30_simulateur.py"
_spec = importlib.util.spec_from_file_location("simulateur_30", _chemin)
m30 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m30)
m26, m25 = m30.m26, m30.m25

ANNEE = 2025
PREMIER = "2025-04-25"  # fin de la mise en route (script 25)
MILIEU = 3  # heures entre le départ et l'état visé
COURBES = {9: "midi", 12: "h15", 15: "h18", 18: "h21"}  # départ -> variante du script 23
MARGE = 20  # minutes de dépassement tolérées : un camion en avance peut tomber sur une heure plus lente
SCENARIOS = [(20, 0, None), (30, 0, None)] + [(n, j, h) for n, j in ((15, 5), (10, 10), (25, 5), (20, 10)) for h in COURBES]

# Vitesse moyenne du trafic (km/h) à Montréal en 2025 : une ligne par heure, du lundi au dimanche.
# Source : TomTom Traffic Index, zone « City », consulté le 2026-12-22.
TRAFIC = np.array("""
32 32 31 32 30 30 29  32 33 31 32 31 30 30  33 33 32 32 31 30 30  35 36 35 34 33 31 31
43 44 42 43 40 34 34  45 44 44 45 45 40 39  36 35 35 35 38 42 41  27 25 25 25 29 40 40
24 21 21 21 26 37 38  27 24 24 24 28 33 36  28 26 26 26 27 29 32  27 26 25 25 25 27 29
26 25 24 24 24 25 27  26 25 24 24 23 24 26  25 23 23 22 22 24 26  23 22 21 21 21 24 26
22 20 19 19 20 24 26  23 19 19 18 21 23 26  26 23 22 21 23 24 27  28 27 26 25 24 25 29
30 29 28 27 26 27 30  31 30 29 27 27 27 30  31 30 30 28 28 27 31  32 31 30 28 28 28 32
""".split(), float).reshape(24, 7)
LENT = TRAFIC[:6].mean() / TRAFIC  # allongement des trajets par rapport à la nuit


def faire_ralenti(premier_jour):
    """Allongement des trajets à un instant donné, en secondes depuis minuit du premier jour."""
    decalage = premier_jour.dayofweek

    def ralenti(seconde):
        heures = int(seconde // 3600)
        return LENT[heures % 24, (heures // 24 + decalage) % 7]
    return ralenti


def charger_plan_jour(annee, depart, table=None):
    """Courbes à partir du milieu de la tournée, et solde prévu du départ à ce milieu."""
    table = table or f"inventaires_cibles_{COURBES[depart]}"
    donnees, courbes = m26.charger_plan(annee, table_courbes=table)[:2]
    ids, jours, gains = donnees[0], donnees[1], donnees[4]
    con = duckdb.connect(m25.BASE, read_only=True)
    df = con.execute(
        f"""
        SELECT station_id, datediff('day', DATE '{jours[0]:%Y-%m-%d}', heure::DATE) AS j,
               sum(arrivees_prevus - departs_prevus) AS solde
        FROM previsions_couche2 WHERE year(heure) = {annee} AND hour(heure) BETWEEN {depart} AND {depart + MILIEU - 1}
        GROUP BY ALL
        """
    ).df()
    con.close()
    solde = np.zeros((len(jours), len(ids)))
    rang = pd.Series(np.arange(len(ids)), index=ids)
    solde[df["j"], rang[df["station_id"]]] = df["solde"]
    return courbes, gains, solde


def faire_tournees_de_jour(annee, camions, depart, plan_jour=None, fixe=None, arret=m26.MIN_ARRET):
    """Processus qui planifie et lance la tournée de jour, chaque jour à `depart`.

    fixe : allongement constant des trajets, au lieu du trafic par heure. arret : minutes fixes par arrêt.
    """
    courbes, gains, solde = plan_jour or charger_plan_jour(annee, depart)

    def tournees_de_jour(env, reseau, plan, journal):
        donnees, _, _, u, v, facteur, detour = plan
        jours = donnees[1]
        ralenti = (lambda s: fixe) if fixe else faire_ralenti(jours[0])
        for j in range(len(jours)):
            debut = j * m26.JOUR_S + depart * 3600
            yield env.timeout(debut - env.now)
            reseau.avancer(env.now)
            arrets = m26.lister_arrets(reseau.stock, reseau.capacite, solde[j], courbes[j], gains[j])
            trajet = m26.matrice_minutes(arrets, u, v, facteur, detour)
            routes = m26.tournees_simples(arrets, trajet, camions, lambda minute: ralenti(debut + 60 * minute),
                                          arret)
            for c, route in enumerate(routes):
                if route:
                    env.process(m30.camion(env, reseau, ("jour", jours[j]), c, route, arrets, trajet, journal,
                                           ralenti, MARGE, arret))
    return tournees_de_jour


def lancer(scenario):
    nuit, jour, depart = scenario
    autres = [faire_tournees_de_jour(ANNEE, jour, depart)] if jour else []
    df, a = m30.simuler(ANNEE, nuit, autres=autres)
    for d in (df, a):
        for i, (nom, x) in enumerate((("equipes_nuit", nuit), ("equipes_jour", jour), ("depart", depart or 0))):
            d.insert(i, nom, x)
    return df, a


def tirer_blocs(n):
    """Jours tirés par blocs de 7, pour les intervalles à 95 %."""
    debuts = np.random.default_rng(0).integers(0, n - 6, (5000, n // 7 + 1))
    return (debuts[:, :, None] + np.arange(7)).reshape(5000, -1)[:, :n]


def main():
    debut = time.time()
    with ProcessPoolExecutor(6) as ex:
        resultats = list(ex.map(lancer, SCENARIOS))
    con = m26.connecter()
    for table, i in (("simulation_deux_tournees", 0), ("arrets_deux_tournees", 1)):
        con.register("df_a_ecrire", pd.concat([r[i] for r in resultats], ignore_index=True))
        con.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM df_a_ecrire")
        con.unregister("df_a_ecrire")
    con.close()

    print("Clients perdus par station et par jour ; gain face à toutes les équipes la nuit (intervalle à 95 %)")
    base = {}
    for (nuit, jour, depart), (df, a) in zip(SCENARIOS, resultats):
        d = df[df["jour"] >= PREMIER]
        x = (d["departs_refuses"] + d["retours_refuses"]).groupby(d["jour"]).sum().to_numpy()
        n = d.groupby("jour").size().to_numpy()
        if not jour:
            base[nuit] = x
        e = base[nuit + jour] - x
        b = tirer_blocs(len(e))
        bas, haut = np.quantile(e[b].sum(axis=1) / n[b].sum(axis=1), [0.025, 0.975])
        s = a[(a["jour"] >= PREMIER) & (a["tournee"] == "jour")]
        detail = (f" ; par équipe de jour : {(s['velos_prevus'] != 0).sum() / len(e) / jour:.1f} arrêts, "
                  f"{s['velos_faits'].clip(lower=0).sum() / len(e) / jour:.0f} vélos") if jour else ""
        print(f"  {nuit:2d} nuit + {jour:2d} jour {f'à {depart} h' if jour else '':7s} : {x.sum() / n.sum():5.2f} ; "
              f"gain {e.sum() / n.sum():5.2f} ({bas:.2f} à {haut:.2f}){detail}")
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
