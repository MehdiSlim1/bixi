"""Contrôle des inventaires cibles de 2025 (couche 2).

Usage (depuis le dossier BIXI), après le script 23 :
    .venv\\Scripts\\python scripts\\24_validation_inventaires.py

1. Le calcul est-il juste ? Comparaison à une formule exacte (départs seuls) et à une
   simulation au hasard.
2. Que valent les cibles ? Rejeu des vrais trajets de 5 h à minuit sur un échantillon de
   stations-jours (graine 42), à partir de la cible et de deux règles simples.
3. Pourquoi le calcul prévoit-il plus de clients perdus que le rejeu ? On remplace le hasard
   du calcul par les vrais comptes horaires (ordre mélangé dans l'heure), puis par l'ordre
   réel. On compare aussi la dérive réelle du solde à celle que suppose le calcul.

Limite : les trajets rejoués ont eu lieu, en partie grâce au rééquilibrage de BIXI. Les
usagers qui ont renoncé n'y sont pas. Ces chiffres comparent des règles entre elles.

Le rejeu compte les mêmes trajets que `demande_station_heure` (script 04), donc sans les faux
départs de moins d'une minute. Aucune table écrite. 2026 n'est pas lu.
"""
import importlib.util
from pathlib import Path
import time

import duckdb
import numpy as np
from scipy.stats import poisson

_chemin = Path(__file__).resolve().parent / "23_inventaires_cibles.py"
_spec = importlib.util.spec_from_file_location("inventaires_23", _chemin)
m23 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m23)

_spec = importlib.util.spec_from_file_location("demande_04", _chemin.with_name("04_demande_station_heure.py"))
m04 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m04)

ANNEE = 2025
GRAINE = 42
ECHANTILLON = 4000
SIMULATIONS = 40_000


def controler_calcul():
    """Formule exacte, puis simulation événement par événement."""
    taux = np.array([[0.3, 2.0, 5.5], [1.0, 0.0, 12.0]])
    capacites = np.array([12, 20])
    courbes = m23.courbes_de_cout(taux, np.zeros_like(taux), capacites)
    ecart = 0.0
    for t, c, courbe in zip(taux.sum(axis=1), capacites, courbes):
        n = np.arange(400)
        exact = [(np.maximum(n - s, 0) * poisson.pmf(n, t)).sum() for s in range(c + 1)]
        ecart = max(ecart, np.abs(courbe - exact).max())
    print(f"Départs seuls, écart maximal à la formule exacte : {ecart:.1e} client")
    assert ecart < 1e-5

    rng = np.random.default_rng(GRAINE)
    departs = np.array([[1, 6, 9, 3, 2, 1.0], [0.2, 0.5, 1, 2, 1, 0.3], [10, 30, 5, 8, 20, 4.0]])
    arrivees = np.array([[2, 1, 2, 5, 9, 4.0], [0.4, 0.2, 1, 1, 2, 0.5], [25, 8, 6, 9, 5, 15.0]])
    capacites = np.array([15, 10, 31])
    pire = 0.0
    for i, courbe in enumerate(m23.courbes_de_cout(departs, arrivees, capacites)):
        for s0 in (0, capacites[i] // 2, capacites[i]):
            stock, perdus = np.full(SIMULATIONS, s0), np.zeros(SIMULATIONS)
            for d, a in zip(departs[i], arrivees[i]):
                nb = rng.poisson(d + a, SIMULATIONS)
                for k in range(nb.max()):
                    actif, depart = nb > k, rng.random(SIMULATIONS) < d / (d + a)
                    refus = actif & np.where(depart, stock == 0, stock == capacites[i])
                    perdus += refus
                    stock += (actif & ~refus) * np.where(depart, -1, 1)
            z = (perdus.mean() - courbe[s0]) / (perdus.std() / np.sqrt(SIMULATIONS))
            pire = max(pire, abs(z))
            print(f"  station {i}, départ à {s0:2d} : calcul {courbe[s0]:7.3f}, simulation {perdus.mean():7.3f} ({z:+.1f} erreur-type)")
    assert pire < 4, "le calcul ne correspond pas à la simulation"


def charger(con):
    ech = con.execute(
        f"""
        SELECT row_number() OVER () - 1 AS i, * FROM (
            SELECT * FROM (SELECT station_id, jour, capacite, cible, courbe FROM inventaires_cibles
                           WHERE year(jour) = {ANNEE} AND NOT capacite_estimee ORDER BY station_id, jour)
            USING SAMPLE reservoir({ECHANTILLON} ROWS) REPEATABLE ({GRAINE}))
        """
    ).df()
    con.register("ech_df", ech[["i", "station_id", "jour"]])
    h = con.sql(
        """
        SELECT e.i, p.departs_prevus, p.arrivees_prevus, d.departs, d.arrivees
        FROM ech_df e
        JOIN previsions_couche2 p ON p.station_id = e.station_id AND p.heure::DATE = e.jour
        JOIN demande_station_heure d ON d.station_id = p.station_id AND d.heure = p.heure AND d.reseau = 'montreal'
        ORDER BY e.i, p.heure
        """
    ).df()
    assert len(h) == len(ech) * m23.HEURES
    ev = con.sql(
        f"""
        SELECT i, epoch(debut) - epoch(e.jour::TIMESTAMP) AS t, -1 AS sens
        FROM trajets JOIN ech_df e ON station_depart_id = station_id AND debut::DATE = e.jour
        WHERE hour(debut) >= {m23.HEURE_DEBUT} AND {m04.DEPART_COMPTE}
        UNION ALL
        SELECT i, epoch(fin) - epoch(e.jour::TIMESTAMP), 1
        FROM trajets JOIN ech_df e ON station_arrivee_id = station_id AND fin::DATE = e.jour
        WHERE hour(fin) >= {m23.HEURE_DEBUT} AND {m04.ARRIVEE_COMPTEE}
        ORDER BY i, t, sens
        """
    ).df()
    return ech, h, ev


def rejouer(ech, i, sens):
    """Trajets refusés (départs, retours) pour chaque inventaire initial possible."""
    capacites = ech["capacite"].to_numpy()
    bornes = np.searchsorted(i, np.arange(len(ech) + 1))
    departs, retours = [], []
    for n, c in enumerate(capacites):
        stock = np.arange(c + 1)
        rd, rr = np.zeros(c + 1), np.zeros(c + 1)
        for s in sens[bornes[n]:bornes[n + 1]]:
            refus = stock == (0 if s < 0 else c)
            (rd if s < 0 else rr)[:] += refus
            stock = np.where(refus, stock, stock + s)
        departs.append(rd)
        retours.append(rr)
    return departs, retours


def main():
    debut = time.time()
    controler_calcul()
    con = duckdb.connect(m23.m08.BASE, read_only=True)
    ech, h, ev = charger(con)
    con.close()
    forme = (-1, m23.HEURES)
    c, cible = ech["capacite"].to_numpy(), ech["cible"].to_numpy()
    dp, ap = (h[x].to_numpy().reshape(forme) for x in ("departs_prevus", "arrivees_prevus"))
    dr, ar = (h[x].to_numpy().reshape(forme) for x in ("departs", "arrivees"))
    i, sens = ev["i"].to_numpy(), ev["sens"].to_numpy()
    assert len(ev) == dr.sum() + ar.sum(), "le rejeu et les comptes horaires diffèrent"
    print(f"\n{len(ech):,} stations-jours, {len(ev):,} mouvements (mêmes totaux que les comptes horaires)")

    rd, rr = rejouer(ech, i, sens)
    solde = np.concatenate([np.zeros((len(c), 1)), np.cumsum(ap - dp, axis=1)], axis=1)
    regles = {
        "moitié pleine": np.round(c / 2).astype(int),
        "solde prévu centré": np.clip(np.round((c - solde.max(axis=1) - solde.min(axis=1)) / 2), 0, c).astype(int),
        "cible (script 23)": cible,
        "meilleur après coup": np.array([(a + b).argmin() for a, b in zip(rd, rr)]),
    }
    print("Rejeu des vrais trajets, trajets refusés par station et par jour :")
    prendre = lambda courbes, s0: np.array([x[s] for x, s in zip(courbes, s0)])
    for nom, s0 in regles.items():
        d, r = prendre(rd, s0), prendre(rr, s0)
        print(f"  {nom:20s} : {(d + r).mean():5.2f} (départs {d.mean():.2f}, retours {r.mean():.2f}), "
              f"{100 * (d + r).sum() / len(ev):.1f} % des mouvements")

    # 3. D'où vient l'écart ? Même inventaire de départ (la cible) partout.
    rng = np.random.default_rng(GRAINE)
    heure = ev["t"].to_numpy() // 3600
    melange = np.lexsort((rng.random(len(ev)), heure, i))
    md, mr = rejouer(ech, i, sens[melange])
    etapes = [
        ("calcul, prévisions", prendre(ech["courbe"], cible)),
        ("vrais comptes, ordre mélangé dans l'heure", prendre(md, cible) + prendre(mr, cible)),
        ("vrais trajets, ordre réel", prendre(rd, cible) + prendre(rr, cible)),
    ]
    print("\nDu calcul au rejeu, trajets refusés à partir de la cible :")
    for nom, x in etapes:
        print(f"  {nom:42s} : {x.mean():5.2f}")

    print(f"\nPrévu / réel : départs {dp.sum() / dr.sum():.3f}, arrivées {ap.sum() / ar.sum():.3f}")
    print("Erreur sur le solde cumulé depuis 5 h, variance réelle / variance de Poisson (1 : hypothèse exacte) :")
    erreur = np.cumsum((ar - dr) - (ap - dp), axis=1)
    attendue = np.cumsum(ap + dp, axis=1)
    for k in (1, 3, 6, 12, 19):
        print(f"  {k:2d} h : {(erreur[:, k - 1] ** 2).sum() / attendue[:, k - 1].sum():.2f}")
    e = (ar - dr) - (ap - dp)
    print(f"  heure par heure, sans cumul : {(e ** 2).sum() / attendue[:, -1].sum():.2f}")
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
