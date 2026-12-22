"""Goulot : quelle contrainte desserrer en premier pour perdre moins de clients (couche 2), sur 2025.

Usage (depuis le dossier BIXI), après les scripts 25, 26, et 23 avec `--variante` places20, matin et midi :
    .venv312\\Scripts\\python scripts\\29_goulot.py

Méthode (DECISIONS.md) : on desserre une seule contrainte à la fois, depuis deux points de départ.
- `camions15` : tournée simple avec 15 camions ;
- `parfaite`  : replacement parfait chaque nuit, sans limite de camions.
Contraintes :
- camions   : 30 camions au lieu de 15 (sans limite : c'est l'autre point de départ) ;
- prevision : le plan connaît les vrais trajets du lendemain et de la nuit. Information du futur,
  utilisée exprès : c'est un plafond de ce que vaudrait un meilleur modèle, pas une politique ;
- places    : 20 % de places en plus à chaque station, prises en compte dans les cibles ;
- velos     : 12 600 vélos au lieu de 11 000 ;
- midi      : un deuxième replacement parfait à midi, avec les prévisions de minuit
  (depuis `parfaite` seulement ; les tournées de midi sont l'affaire de la couche 3).

Courbe de coût de `prevision` : pertes de la station si l'on rejoue ses vrais trajets de 5 h à minuit,
pour chaque inventaire possible à 5 h. Beaucoup d'inventaires sont alors à égalité : 1 % de la courbe
prévue les départage. Chaque station y est vue seule, donc le plafond est approximatif.

Sorties : tables `goulot_jour` (scénario, jour), `goulot_heure` (tournée parfaite, par heure),
`inventaires_cibles_reel` et `soldes_nuit_reel`, refaites à chaque fois.
"""
from concurrent.futures import ProcessPoolExecutor
import importlib.util
from pathlib import Path
import time

import duckdb
import numpy as np
import pandas as pd

_chemin = Path(__file__).resolve().parent / "26_tournees.py"
_spec = importlib.util.spec_from_file_location("tournees_26", _chemin)
m26 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m26)
m25 = m26.m25

ANNEE = 2025
PREMIER = "2025-04-25"  # fin de la mise en route (script 25)
CAMIONS = 15
LOT = 2000
PART_PREVUE = 0.01  # départage les inventaires à égalité dans la courbe réelle
JOUR_S = 86_400
VARIANTES = {
    "reference": {},
    "camions": {"camions": 30},
    "prevision": {"table_courbes": "inventaires_cibles_reel", "table_soldes": "soldes_nuit_reel"},
    "places": {"table_courbes": "inventaires_cibles_places20", "places": 20},
    "velos": {"parc": 12_600},
    "midi": {"midi": True},
}
SCENARIOS = ([("camions15", v) for v in ("reference", "camions", "prevision", "places", "velos")]
             + [("parfaite", v) for v in ("reference", "prevision", "places", "velos", "midi")])
SOMMES = ["departs_demandes", "departs_refuses", "retours_refuses"]


# --- Courbes avec les vrais trajets --------------------------------------------------------------
def _pertes_lot(sens, debuts, longueurs, capacites):
    """Pertes de chaque journée-station pour tous les inventaires de départ. Triées par longueur décroissante."""
    etat = np.tile(np.arange(capacites.max() + 1, dtype=np.int16), (len(debuts), 1))
    pertes = np.zeros_like(etat)
    plein = capacites[:, None].astype(np.int16)
    for t in range(longueurs[0]):
        m = int(np.searchsorted(-longueurs, -t))  # journées qui ont encore un trajet
        e = etat[:m]
        e += sens[debuts[:m] + t][:, None]
        pertes[:m] += (e < 0) | (e > plein[:m])
        np.clip(e, 0, plein[:m], out=e)
    return [pertes[i, :c + 1].astype(float) for i, c in enumerate(capacites)]


def courbes_reelles(ev, cles, capacites, n):
    """ev : mouvements en ordre de temps. cles : j × n + rang de chaque journée-station."""
    heure = ev["seconde"].to_numpy() - ev["j"].to_numpy() * JOUR_S
    garder = heure < JOUR_S  # de 5 h à minuit, comme les courbes prévues
    groupe = (ev["j"].to_numpy() * n + ev["rang"].to_numpy())[garder]
    sens = np.where(ev["k"].to_numpy()[garder] >= 0, -1, 1).astype(np.int16)
    ordre = np.argsort(groupe, kind="stable")
    groupe, sens = groupe[ordre], sens[ordre]
    debuts = np.searchsorted(groupe, cles)
    longueurs = np.searchsorted(groupe, cles, side="right") - debuts
    tri = np.argsort(-longueurs, kind="stable")
    resultat = [None] * len(cles)
    for i in range(0, len(tri), LOT):
        lot = tri[i:i + LOT]
        for k, c in zip(lot, _pertes_lot(sens, debuts[lot], longueurs[lot], capacites[lot])):
            resultat[k] = c
    return resultat


def verifier_courbes(ev, cles, capacites, courbes, n, essais=30):
    """Compare quelques courbes à un calcul direct, inventaire par inventaire."""
    for i in np.random.default_rng(0).integers(0, len(cles), essais):
        j, s = divmod(int(cles[i]), n)
        g = ev[(ev["j"] == j) & (ev["rang"] == s) & (ev["seconde"] < (j + 1) * JOUR_S)]
        for x0 in range(capacites[i] + 1):
            x, perdus = x0, 0
            for k in g["k"]:
                y = x + (-1 if k >= 0 else 1)
                if 0 <= y <= capacites[i]:
                    x = y
                else:
                    perdus += 1
            assert perdus == courbes[i][x0], "courbe réelle fausse"
    assert min(np.diff(c, 2).min() for c in courbes if len(c) > 2) >= 0, "courbe réelle non convexe"


def preparer():
    """Écrit les courbes et les soldes de nuit calculés avec les vrais trajets."""
    ids, jours, ev = m25.charger(ANNEE)[:3]
    n = len(ids)
    con = duckdb.connect(m25.BASE)
    con.execute("SET enable_progress_bar = false")
    df = con.execute(f"SELECT station_id, jour, capacite, courbe FROM inventaires_cibles WHERE year(jour) = {ANNEE}").df()
    rang = pd.Series(np.arange(n), index=ids)
    cles = (df["jour"] - jours[0]).dt.days.to_numpy() * n + rang[df["station_id"]].to_numpy()
    capacites = df["capacite"].to_numpy(int)
    reelles = courbes_reelles(ev, cles, capacites, n)
    verifier_courbes(ev, cles, capacites, reelles, n)
    df["courbe"] = [r + PART_PREVUE * np.asarray(p) for r, p in zip(reelles, df["courbe"])]

    # Mouvements de minuit à 5 h : rattachés au jour civil, pas à la journée de 5 h à 5 h.
    nuit = ev[ev["seconde"] % JOUR_S < m25.HEURE_NUIT * 3600]
    nuit = pd.DataFrame({"j": nuit["seconde"] // JOUR_S, "rang": nuit["rang"], "solde_prevu": np.where(nuit["k"] >= 0, -1.0, 1.0)})
    nuit = nuit[nuit["j"] < len(jours)].groupby(["j", "rang"], as_index=False)["solde_prevu"].sum()
    soldes = pd.DataFrame({"station_id": ids[nuit["rang"]], "jour": jours[nuit["j"]], "solde_prevu": nuit["solde_prevu"]})
    for table, d in (("inventaires_cibles_reel", df), ("soldes_nuit_reel", soldes)):
        con.register("df_a_ecrire", d)
        con.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM df_a_ecrire")
        con.unregister("df_a_ecrire")
    con.close()


# --- Simulations ------------------------------------------------------------------------------------
def simuler_parfaite(table_courbes="inventaires_cibles", places=0, parc=m25.PARC, midi=False, table_soldes=None):
    """Replacement parfait à 5 h, et à midi si demandé. Compte les pertes par heure."""
    if midi:
        table_courbes = "inventaires_cibles_matin"
    ids, jours, ev, capacite, gains, voisines, _ = m25.charger(ANNEE, table_courbes, places)
    gains_midi = m25.charger(ANNEE, "inventaires_cibles_midi", places)[4] if midi else None
    n = len(ids)
    k, s, t = (ev[c].to_numpy() for c in ("k", "rang", "seconde"))

    def replacer(stock, g, cap):
        soir = np.array(stock)
        fixes = np.where((cap > 0) & ~np.isin(np.arange(n), g[1]), soir, 0)  # ouvertes sans prévision
        return (fixes + m25.repartir(int(soir.sum() - fixes.sum()), *g, n)).tolist()

    stock, en_route, sorties, heures = m25.repartir(parc, *gains[0], n).tolist(), set(), [], []
    for j, jour in enumerate(jours):
        cap = capacite[j].tolist()
        m25.vider_fermees(stock, cap, voisines)
        if j > 0:
            stock = replacer(stock, gains[j], capacite[j])
        compteurs = ([0] * n, [0] * n, [0] * n)
        avant = (0, 0, 0)
        for h in range(m25.HEURE_NUIT, 24 + m25.HEURE_NUIT):
            if midi and h == 12:
                stock = replacer(stock, gains_midi[j], capacite[j])
            a, b = np.searchsorted(t, [j * JOUR_S + h * 3600, j * JOUR_S + (h + 1) * 3600])
            m25.jouer(k[a:b].tolist(), s[a:b].tolist(), stock, cap, voisines, en_route, compteurs)
            apres = tuple(map(sum, compteurs))
            heures.append((jour, h % 24, *(y - x for x, y in zip(avant, apres))))
            avant = apres
        assert sum(stock) + len(en_route) == parc, "parc non conservé"
        sorties.append(pd.DataFrame({"station_id": ids, "jour": jour, "capacite": cap,
                                     **dict(zip(SOMMES, compteurs))}))
    df = pd.concat(sorties, ignore_index=True)
    return df[df["capacite"] > 0], pd.DataFrame(heures, columns=["jour", "heure", *SOMMES])


def lancer(scenario):
    depart, variante = scenario
    options = dict(VARIANTES[variante])
    heures = None
    if depart == "camions15":
        df = m26.simuler(ANNEE, "simple", options.pop("camions", CAMIONS), "prevu", 0, None, **options)[0]
    else:
        df, heures = simuler_parfaite(**options)
        heures.insert(0, "variante", variante)
    jours = df.groupby("jour")[SOMMES].sum()
    jours.insert(0, "stations", df.groupby("jour").size())
    return jours.reset_index().assign(point_depart=depart, variante=variante), heures


def main():
    debut = time.time()
    preparer()
    print(f"Courbes avec les vrais trajets : vérifiées et enregistrées ({time.time() - debut:.0f} s)", flush=True)
    with ProcessPoolExecutor(6) as ex:
        resultats = list(ex.map(lancer, SCENARIOS))
    df = pd.concat([r[0] for r in resultats], ignore_index=True)
    heures = pd.concat([r[1] for r in resultats if r[1] is not None], ignore_index=True)
    con = duckdb.connect(m25.BASE)
    for table, d in (("goulot_jour", df), ("goulot_heure", heures)):
        con.register("df_a_ecrire", d)
        con.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM df_a_ecrire")
        con.unregister("df_a_ecrire")
    con.close()

    df = df[df["jour"] >= PREMIER]
    df["perdus"] = df["departs_refuses"] + df["retours_refuses"]
    n = df["jour"].nunique()
    blocs = (np.random.default_rng(0).integers(0, n - 6, (5000, n // 7 + 1))[:, :, None] + np.arange(7)).reshape(5000, -1)[:, :n]
    print("\nClients perdus par station et par jour ; gain face à la référence (intervalle à 95 %) ; départs et retours refusés")
    for depart, variante in SCENARIOS:
        g = df[(df["point_depart"] == depart) & (df["variante"] == variante)].sort_values("jour")
        x, st = g["perdus"].to_numpy(), g["stations"].to_numpy()
        if variante == "reference":
            ref = x
        e = ref - x
        bas, haut = np.quantile(e[blocs].sum(axis=1) / st[blocs].sum(axis=1), [0.025, 0.975])
        print(f"  {depart:9s} {variante:9s} : {x.sum() / st.sum():5.2f} ; gain {e.sum() / st.sum():5.2f} ({bas:.2f} à {haut:.2f}), "
              f"{100 * e.sum() / ref.sum():5.1f} % ; {g['departs_refuses'].sum() / st.sum():5.2f} + {g['retours_refuses'].sum() / st.sum():5.2f}")
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
