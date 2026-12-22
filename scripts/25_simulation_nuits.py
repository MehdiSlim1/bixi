"""Simulation des nuits enchaînées : l'état des stations d'un jour à l'autre (couche 2).

Usage (depuis le dossier BIXI), après les scripts 21 et 23 :
    .venv\\Scripts\\python scripts\\25_simulation_nuits.py          (2025, mise au point)
    .venv\\Scripts\\python scripts\\25_simulation_nuits.py 2026     (résultat final seulement)

Méthode (DECISIONS.md) :
- parc fixe de vélos, réparti le premier jour (15 avril) au mieux selon les courbes de coût ;
- la journée va de 5 h à 5 h. Les vrais trajets sont rejoués dans l'ordre sur tout le réseau :
  un départ d'une station vide est perdu, et son arrivée est supprimée ; un retour à une
  station pleine va à la station ouverte la plus proche (distance sur la grille) qui a une place ;
- à 5 h, une politique reçoit l'état des stations et rend le nouvel état. Ici, deux repères
  sans camions : `aucune` (rien ne bouge) et `parfaite` (vélos replacés au mieux selon les
  prévisions, sans limite). Les tournées s'y brancheront plus tard ;
- mise en route : `aucune` est lancée depuis deux états de départ (réparti au mieux, même
  remplissage partout). Elle dure jusqu'au jour à partir duquel la moyenne sur 7 jours des
  clients perdus diffère de moins de 2 % entre les deux, jusqu'à la fin de la saison.

Trajets écartés : sans fin ou sans station d'arrivée (chacun ferait disparaître un vélo du
parc), et faux départs de moins d'une minute. Quand une station ferme, ses vélos vont à 5 h,
avant la politique, aux stations ouvertes les plus proches qui ont une place.

Sortie : table `simulation_station_jour` (politique, départ, parc, station, jour). Seule
l'année demandée est remplacée.
"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import time

import duckdb
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent.parent / "bixi.duckdb"
HEURE_NUIT = 5
SAISON = ("04-15", "10-31")
PARC = 11_000
SEUIL_MISE_EN_ROUTE = 0.02
SCENARIOS = [("aucune", "optimal"), ("parfaite", "optimal"), ("aucune", "egal")]


def jouer(trajets, stations, stock, capacite, voisines, en_route, compteurs):
    """Rejoue des mouvements dans l'ordre. Modifie `stock`, `en_route` et `compteurs`.

    trajets : numéro k du trajet pour un départ, ~k (négatif) pour son arrivée.
    capacite : 0 pour une station fermée. en_route : trajets partis et pas encore rendus.
    compteurs : trois listes par station (départs demandés, départs refusés, retours refusés).
    """
    demandes, departs_refuses, retours_refuses = compteurs
    for k, s in zip(trajets, stations):
        if k >= 0:
            demandes[s] += 1
            if stock[s] > 0:
                stock[s] -= 1
                en_route.add(k)
            else:
                departs_refuses[s] += 1
        elif ~k in en_route:
            en_route.remove(~k)
            if stock[s] < capacite[s]:
                stock[s] += 1
            else:
                retours_refuses[s] += 1
                for v in voisines[s]:
                    if stock[v] < capacite[v]:
                        stock[v] += 1
                        break
                else:
                    raise RuntimeError("toutes les stations sont pleines")


def vider_fermees(stock, capacite, voisines):
    """Vélos des stations fermées (capacité 0) envoyés à la plus proche qui a une place. Modifie `stock`."""
    deplaces = 0
    for s, velos in enumerate(stock):
        if capacite[s] == 0 and velos > 0:
            for v in voisines[s]:
                pris = min(stock[s], max(capacite[v] - stock[v], 0))
                stock[v] += pris
                stock[s] -= pris
                deplaces += pris
                if stock[s] == 0:
                    break
            else:
                raise RuntimeError("toutes les stations sont pleines")
    return deplaces


def repartir(velos, gains, stations, n):
    """Répartition optimale : chaque vélo va là où il évite le plus de clients perdus.

    gains, stations : variation de coût de chaque vélo ajouté, triée de la meilleure à la pire.
    Les courbes sont convexes : prendre les `velos` premières variations est optimal.
    """
    assert velos <= len(gains), "plus de vélos que de places"
    return np.bincount(stations[:velos], minlength=n)


def remplissage_egal(velos, capacite):
    """Même taux de remplissage partout, arrondi aux plus forts restes."""
    exact = velos * capacite / capacite.sum()
    stock = np.floor(exact).astype(int)
    stock[np.argsort(stock - exact, kind="stable")[:velos - stock.sum()]] += 1
    return stock


def charger(annee, table_courbes="inventaires_cibles", places=0):
    """places : % de places en plus à chaque station (script 29)."""
    con = duckdb.connect(BASE, read_only=True)
    con.execute("SET enable_progress_bar = false")
    debut, fin = f"{annee}-{SAISON[0]}", f"{annee}-{SAISON[1]}"
    st = con.sql("SELECT station_id, u_m, v_m FROM coordonnees_grille ORDER BY station_id").df()
    rang = pd.Series(np.arange(len(st)), index=st["station_id"])
    con.register("rangs", pd.DataFrame({"station_id": st["station_id"], "rang": np.arange(len(st))}))

    # Mouvements de la saison : un trajet = un départ, puis une arrivée.
    con.execute(
        f"""
        CREATE TEMP TABLE t AS
        SELECT row_number() OVER (ORDER BY debut, trajet_id) - 1 AS k, debut, fin,
               station_depart_id AS sd, station_arrivee_id AS sa,
               anomalie IS NOT NULL AND anomalie <> 'plus_24h' AS sans_retour
        FROM trajets
        WHERE reseau = 'montreal' AND station_depart_id IS NOT NULL
          AND (anomalie IS NULL OR anomalie IN ('sans_fin', 'fin_sans_station', 'plus_24h'))
          AND debut >= TIMESTAMP '{debut}' + INTERVAL {HEURE_NUIT} HOUR
          AND debut < TIMESTAMP '{fin}' + INTERVAL {24 + HEURE_NUIT} HOUR
        """
    )
    total, ecartes, hors_reseau, inverses = con.sql(
        """
        SELECT count(*), count(*) FILTER (WHERE sans_retour),
               count(*) FILTER (WHERE NOT sans_retour AND (sa IS NULL OR sa NOT IN (SELECT station_id FROM rangs)
                                                           OR sd NOT IN (SELECT station_id FROM rangs))),
               count(*) FILTER (WHERE fin < debut)
        FROM t
        """
    ).fetchall()[0]
    ev = con.sql(
        f"""
        WITH g AS (
            SELECT k, debut, fin, a.rang AS rd, b.rang AS ra
            FROM t JOIN rangs a ON a.station_id = sd JOIN rangs b ON b.station_id = sa
            WHERE NOT sans_retour AND fin >= debut
        ), e AS (
            SELECT k, debut AS instant, rd AS rang, 0 AS arrivee FROM g
            UNION ALL
            SELECT -k - 1, fin, ra, 1 FROM g
        )
        SELECT k, rang, datediff('day', DATE '{debut}', (instant - INTERVAL {HEURE_NUIT} HOUR)::DATE) AS j,
               datediff('second', TIMESTAMP '{debut}', instant) AS seconde  -- depuis minuit du premier jour
        FROM e ORDER BY instant, arrivee, k
        """
    ).df()

    jours = pd.date_range(debut, fin, freq="D")
    # Une journée déborde jusqu'à 5 h le lendemain : à défaut, capacité du lendemain.
    cap = con.sql(
        f"""
        SELECT rang, datediff('day', DATE '{debut}', jour) AS j, capacite
        FROM capacite_station_jour JOIN rangs USING (station_id)
        WHERE reseau = 'montreal' AND jour BETWEEN '{debut}' AND DATE '{fin}' + 1
        """
    ).df()
    brut = np.zeros((len(jours) + 1, len(st)), int)
    brut[cap["j"], cap["rang"]] = cap["capacite"]
    capacite = np.where(brut[:-1] > 0, brut[:-1], brut[1:])
    capacite = (capacite * (100 + places) + 99) // 100

    courbes = con.sql(
        f"""
        SELECT datediff('day', DATE '{debut}', jour) AS j, rang, courbe
        FROM {table_courbes} JOIN rangs USING (station_id)
        WHERE year(jour) = {annee} ORDER BY j, rang
        """
    ).df()
    con.close()
    gains = {}
    for j, g in courbes.groupby("j"):
        pas = [np.diff(c) for c in g["courbe"]]
        valeurs = np.concatenate(pas)
        station = np.repeat(g["rang"].to_numpy(), [len(p) for p in pas])
        ordre = np.argsort(valeurs, kind="stable")
        gains[j] = (valeurs[ordre], station[ordre])
    assert len(gains) == len(jours), "jour sans courbe de coût"

    u, v = st["u_m"].to_numpy(), st["v_m"].to_numpy()
    distance = np.abs(u[:, None] - u) + np.abs(v[:, None] - v)
    voisines = np.argsort(distance, axis=1, kind="stable").tolist()
    bilan = {"total": total, "ecartes": ecartes, "hors_reseau": hors_reseau, "inverses": inverses}
    return st["station_id"].to_numpy(), jours, ev, capacite, gains, voisines, bilan


def simuler(annee, politique, depart, parc=PARC, table_courbes="inventaires_cibles"):
    ids, jours, ev, capacite, gains, voisines, bilan = charger(annee, table_courbes)
    n = len(ids)
    bornes = np.searchsorted(ev["j"].to_numpy(), np.arange(len(jours) + 1))
    k_tous, s_tous = ev["k"].to_numpy(), ev["rang"].to_numpy()
    ouverte_courbe = [np.isin(np.arange(n), gains[j][1]) for j in range(len(jours))]

    stock = remplissage_egal(parc, capacite[0]) if depart == "egal" else repartir(parc, *gains[0], n)
    stock = stock.tolist()
    en_route, sorties, velos_fermes = set(), [], 0
    for j, jour in enumerate(jours):
        fermes = vider_fermees(stock, capacite[j].tolist(), voisines)
        soir = np.array(stock)
        if politique == "parfaite" and j > 0:
            # Les rares stations ouvertes sans prévision gardent leurs vélos.
            fixes = np.where((capacite[j] > 0) & ~ouverte_courbe[j], soir, 0)
            stock = fixes + repartir(int(soir.sum() - fixes.sum()), *gains[j], n)
        matin = np.array(stock)
        assert matin.sum() + len(en_route) == parc, f"parc non conservé le {jour:%Y-%m-%d}"
        stock = matin.tolist()
        a, b = bornes[j], bornes[j + 1]
        demandes, dr, rr = [0] * n, [0] * n, [0] * n
        jouer(k_tous[a:b].tolist(), s_tous[a:b].tolist(), stock, capacite[j].tolist(), voisines, en_route,
              (demandes, dr, rr))
        assert min(stock) >= 0 and matin[capacite[j] == 0].sum() == 0
        velos_fermes += fermes
        sorties.append(pd.DataFrame({
            "station_id": ids, "jour": jour, "capacite": capacite[j], "stock_avant": soir, "stock_matin": matin,
            "departs_demandes": demandes, "departs_refuses": dr, "retours_refuses": rr,
        }))
    df = pd.concat(sorties, ignore_index=True)
    assert df.loc[df["capacite"] == 0, ["departs_demandes", "retours_refuses"]].to_numpy().sum() == 0, \
        "mouvement dans une station fermée"
    df = df[df["capacite"] > 0]
    df.insert(0, "politique", politique)
    df.insert(1, "depart", depart)
    df.insert(2, "parc", parc)
    return df, {**bilan, "velos_fermes": velos_fermes / len(jours)}


def mise_en_route(df):
    """Premier jour à partir duquel les deux départs donnent le même résultat, à 2 % près."""
    a = df[df["politique"] == "aucune"]
    perdus = (a["departs_refuses"] + a["retours_refuses"]).groupby([a["jour"], a["depart"]]).sum().unstack()
    mobile = perdus.rolling(7).mean().dropna()
    ecart = (mobile["egal"] / mobile["optimal"] - 1).abs()
    trop = np.flatnonzero(ecart.to_numpy() > SEUIL_MISE_EN_ROUTE)
    print("\nÉcart entre les deux départs (moyenne sur 7 jours, en %) :")
    print("  " + ", ".join(f"{j:%d/%m} : {100 * e:.1f}" for j, e in ecart.iloc[::14].items()))
    if len(trop) and trop[-1] == len(ecart) - 1:
        return None
    return ecart.index[trop[-1] + 1] if len(trop) else ecart.index[0]


def main():
    annee = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
    debut = time.time()
    with ProcessPoolExecutor(len(SCENARIOS)) as ex:
        resultats = list(ex.map(simuler, [annee] * len(SCENARIOS), *zip(*SCENARIOS)))
    df = pd.concat([r[0] for r in resultats], ignore_index=True)
    b = resultats[0][1]
    print(f"{b['total']:,} départs ; écartés : {b['ecartes']:,} sans retour connu, {b['hors_reseau']:,} vers un autre "
          f"réseau, {b['inverses']:,} avec une fin avant le début ({time.time() - debut:.0f} s)")

    print("Vélos retirés de stations qui ferment, par nuit : "
          + ", ".join(f"{p} / {d} {r[1]['velos_fermes']:.1f}" for (p, d), r in zip(SCENARIOS, resultats)))

    con = duckdb.connect(BASE)
    con.register("df_a_ecrire", df)
    con.execute("CREATE TABLE IF NOT EXISTS simulation_station_jour AS SELECT * FROM df_a_ecrire LIMIT 0")
    con.execute("BEGIN")
    con.execute(f"DELETE FROM simulation_station_jour WHERE year(jour) = {annee}")
    con.execute("INSERT INTO simulation_station_jour BY NAME SELECT * FROM df_a_ecrire")
    con.execute("COMMIT")

    premier = mise_en_route(df)
    if premier is None:
        print("Mise en route : les deux départs ne se rejoignent pas à 2 % près.")
        premier = df["jour"].min()
    else:
        print(f"Mise en route : jours comptés à partir du {premier:%Y-%m-%d}")
    print(con.sql(
        f"""
        SELECT politique, depart, sum(departs_demandes) AS departs_demandes,
               round(sum(departs_refuses + retours_refuses) / count(*) FILTER (WHERE capacite > 0), 2) AS perdus_station_jour,
               round(100 * sum(departs_refuses) / sum(departs_demandes), 2) AS pct_departs_refuses,
               round(100 * sum(retours_refuses) / sum(departs_demandes), 2) AS pct_retours_refuses,
               round(sum(greatest(stock_matin - stock_avant, 0)) / count(DISTINCT jour)) AS velos_deplaces_nuit
        FROM simulation_station_jour WHERE jour >= '{premier:%Y-%m-%d}' AND year(jour) = {annee}
        GROUP BY ALL ORDER BY perdus_station_jour
        """
    ).df().to_string(index=False))
    con.close()
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
