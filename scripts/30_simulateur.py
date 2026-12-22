"""Simulateur de la couche 3 : les camions en processus SimPy, les clients rejoués par le moteur de la couche 2.

Usage (depuis le dossier BIXI), après le script 26, avec l'environnement .venv312 :
    .venv312\\Scripts\\python scripts\\30_simulateur.py        (contrôle : redonne la couche 2 ?)

Méthode (DECISIONS.md) :
- une seule horloge SimPy, en secondes depuis minuit du premier jour de la saison ;
- un processus par camion : rouler, s'arrêter, charger ou déposer, repartir. Avant d'agir, il fait
  avancer les clients (classe `Reseau` du script 26) jusqu'à l'instant présent ;
- un processus planificateur lance la tournée de nuit chaque jour à minuit ; d'autres peuvent s'ajouter
  (tournées de jour, script 31).

Contrôle : mêmes tournées de nuit que le script 26 (règle simple, 15 camions, 2025), sans imprévu.
Les clients perdus doivent être les mêmes à 0,001 près : ici les arrêts tombent à la seconde arrondie, dans
le script 26 à la seconde tronquée. Avec le même arrondi, les deux moteurs donnent des résultats identiques.
"""
import importlib.util
from pathlib import Path
import time

import duckdb
import numpy as np
import pandas as pd
import simpy

_chemin = Path(__file__).resolve().parent / "26_tournees.py"
_spec = importlib.util.spec_from_file_location("tournees_26", _chemin)
m26 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m26)
m25 = m26.m25


def camion(env, reseau, etiquette, c, route, arrets, trajet, journal, ralenti=None, marge=0,
           arret=m26.MIN_ARRET):
    """Un camion suit sa route. Un arrêt plus court que prévu avance les suivants.

    ralenti(seconde) : allongement des trajets selon l'heure. marge : dépassement toléré, en minutes.
    arret : minutes fixes par arrêt.
    """
    debut, charge = env.now, 0
    for rang, k in enumerate(route):
        if rang:
            minutes = trajet[route[rang - 1], k]
            if ralenti:
                minutes = np.ceil(10 * minutes * ralenti(env.now)) / 10
            yield env.timeout(round(60 * minutes))
        s, prevus, gain = arrets[k]
        reseau.avancer(env.now)
        fait = m26.velos_possibles(reseau, s, prevus, charge)
        reseau.stock[s] -= fait
        charge += fait
        reseau.dans_camions += fait
        journal.append((*etiquette, c, rang, s, (env.now - debut) / 60, prevus, fait, gain))
        if rang == len(route) - 1 and charge:
            # Camion pas vide à la fin : dépôt aux places libres les plus proches.
            for v, pris in m26.vider_camion(reseau, s, charge):
                journal.append((*etiquette, c, rang + 1, v, (env.now - debut) / 60, 0, -pris, 0.0))
                reseau.dans_camions -= pris
        assert sum(reseau.stock) + reseau.dans_camions + len(reseau.en_route) == reseau.parc, "parc non conservé"
        yield env.timeout(60 * (arret + m26.MIN_VELO * abs(fait)))
    assert env.now - debut <= 60 * (m26.DUREE + marge), "tournée trop longue"


def tournees_de_nuit(env, reseau, plan, camions, journal):
    """Chaque jour à minuit : planifie avec ce qui est connu, puis lance les camions."""
    donnees, courbes, solde, u, v, facteur, detour = plan
    jours, gains = donnees[1], donnees[4]
    for j in range(1, len(jours)):
        yield env.timeout(j * m26.JOUR_S - env.now)
        reseau.avancer(env.now)
        arrets = m26.lister_arrets(reseau.stock, reseau.capacite, solde[j], courbes[j], gains[j])
        trajet = m26.matrice_minutes(arrets, u, v, facteur, detour)
        for c, route in enumerate(m26.tournees_simples(arrets, trajet, camions)):
            if route:
                env.process(camion(env, reseau, ("nuit", jours[j]), c, route, arrets, trajet, journal))


def simuler(annee, camions, parc=m25.PARC, autres=()):
    """autres : fonctions (env, reseau, plan, journal) qui rendent un processus à lancer en plus."""
    plan = m26.charger_plan(annee)
    ids, jours = plan[0][0], plan[0][1]
    env, journal = simpy.Environment(), []
    reseau = m26.Reseau(plan[0], parc)
    reseau.parc, reseau.dans_camions = parc, 0
    if camions:
        env.process(tournees_de_nuit(env, reseau, plan, camions, journal))
    for processus in autres:
        env.process(processus(env, reseau, plan, journal))
    env.run()
    reseau.avancer(len(jours) * m26.JOUR_S + m25.HEURE_NUIT * 3600 - 1)
    reseau.fermer_jour()
    df = pd.concat(reseau.sorties, ignore_index=True)
    a = pd.DataFrame(journal, columns=["tournee", "jour", "camion", "ordre", "station_id", "minute", "velos_prevus",
                                       "velos_faits", "gain_prevu"])
    a["station_id"] = ids[a["station_id"].to_numpy()]
    return df[df["capacite"] > 0], a


def main():
    debut = time.time()
    df, a = simuler(2025, 15)
    print(f"Simulation SimPy : {time.time() - debut:.0f} s")
    con = duckdb.connect(m25.BASE, read_only=True)
    con.register("df", df)
    con.register("a", a)
    ou = "politique = 'simple' AND camions = 15 AND etat = 'prevu' AND parc = 11000 AND year(jour) = 2025"
    print(con.sql(
        f"""
        SELECT count(*) AS stations_jours, count(*) FILTER (WHERE r.station_id IS NULL OR df.station_id IS NULL) AS sans_pair,
               count(*) FILTER (WHERE df.departs_refuses <> r.departs_refuses OR df.retours_refuses <> r.retours_refuses
                                OR df.stock_matin <> r.stock_matin) AS differentes,
               round(avg(df.departs_refuses + df.retours_refuses) FILTER (WHERE jour >= '2025-04-25'), 4) AS perdus_simpy,
               round(avg(r.departs_refuses + r.retours_refuses) FILTER (WHERE jour >= '2025-04-25'), 4) AS perdus_couche2
        FROM df FULL JOIN (SELECT * FROM simulation_tournees WHERE {ou}) r USING (station_id, jour)
        """
    ).df().to_string(index=False))
    print(con.sql(
        f"""
        SELECT 'SimPy' AS source, count(*) AS arrets, sum(greatest(velos_faits, 0)) AS velos FROM a
        UNION ALL
        SELECT 'couche 2', count(*), sum(greatest(velos_faits, 0)) FROM tournees_arrets
        WHERE politique = 'simple' AND camions = 15 AND etat = 'prevu' AND year(jour) = 2025
        """
    ).df().to_string(index=False))
    con.close()


if __name__ == "__main__":
    main()
