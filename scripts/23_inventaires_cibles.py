"""Inventaires cibles du matin et courbes de coût par station et par jour (couche 2).

Usage (depuis le dossier BIXI), après les scripts 08, 12 et 20 :
    .venv\\Scripts\\python scripts\\23_inventaires_cibles.py          (2025, mise au point)
    .venv\\Scripts\\python scripts\\23_inventaires_cibles.py 2026     (résultat final seulement)
    .venv\\Scripts\\python scripts\\23_inventaires_cibles.py 2025 --variante poids2   (scripts 27 et 29)

Méthode (DECISIONS.md) :
- pour chaque station et chaque jour, départs et arrivées prévus heure par heure (couche 1),
  supposés de Poisson et indépendants, à taux constant dans l'heure ;
- pour chaque inventaire possible à 5 h (de 0 à la capacité), nombre attendu de clients
  perdus jusqu'à minuit : départs quand la station est vide, retours quand elle est pleine,
  à poids égaux ;
- la cible est l'inventaire qui en perd le moins (le plus petit en cas d'égalité).

2025 est prévu par `lightgbm_v1` (appris sur 2023-2024) : la mise au point se fait sans
regarder 2026. 2026 est prévu par `lightgbm_final` et ne sert qu'au résultat final.
Saison : 15 avril au 31 octobre. Un jour dont une heure manque (événement, trou) est écarté.

Sorties : tables `previsions_couche2` (station, heure) et `inventaires_cibles` (station, jour ;
`courbe` : clients perdus attendus pour 0, 1, ..., capacité vélos), et `soldes_nuit` (station,
jour ; arrivées moins départs prévus de minuit à 5 h, pour planifier les tournées à minuit).
Seule l'année demandée est remplacée. Avec `--variante`, seules les courbes sont recalculées, à partir
de `previsions_couche2`, dans `inventaires_cibles_<variante>` : les tables principales ne changent pas.
Variantes : `poids2` (retour impossible compté 2 fois), `places20` (20 % de places en plus),
`matin` (pertes de 5 h à midi) et `midi` (inventaire à midi, pertes de midi à minuit) ;
`h15`, `h18`, `h21` : comme `midi`, à partir de 15 h, 18 h et 21 h (tournées de jour, script 31).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
from pathlib import Path
import time

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

_chemin = Path(__file__).resolve().parent / "08_modele_lightgbm.py"
_spec = importlib.util.spec_from_file_location("modele_08", _chemin)
m08 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m08)

MODELES = {2025: "lightgbm_v1", 2026: "lightgbm_final"}
HEURE_DEBUT = 5
HEURES = 24 - HEURE_DEBUT
SAISON = ("04-15", "10-31")
POIDS_RETOUR = 1.0
LOT = 300  # stations-jours calculés ensemble (petits lots : 7 fois plus rapide que 4 000)
FILS = 8
VARIANTES = {"poids2": {"poids": 2.0}, "places20": {"places": 20}, "matin": {"heures": (5, 12)}, "midi": {"heures": (12, 24)},
             "h15": {"heures": (15, 24)}, "h18": {"heures": (18, 24)}, "h21": {"heures": (21, 24)}}


def _courbes_lot(departs, arrivees, capacites, poids_retour):
    n, heures = departs.shape
    inventaires = np.arange(capacites.max() + 1)
    possible = inventaires <= capacites[:, None]
    vide = inventaires == 0
    plein = inventaires == capacites[:, None]
    valeur = np.zeros((n, len(inventaires)))

    for h in range(heures - 1, -1, -1):
        d, a = departs[:, h, None], arrivees[:, h, None]
        total = d + a
        p_depart = d / total
        # Coût moyen d'un événement selon l'inventaire au moment où il arrive.
        cout = p_depart * vide + poids_retour * (1 - p_depart) * plein

        def avancer(v):
            """Moyenne de v après un événement : un départ, une arrivée, ou un client refusé."""
            apres_depart = np.concatenate([v[:, :1], v[:, :-1]], axis=1)
            apres_arrivee = np.where(plein, v, np.concatenate([v[:, 1:], v[:, -1:]], axis=1))
            return p_depart * apres_depart + (1 - p_depart) * apres_arrivee

        # Nombre d'événements de l'heure ~ Poisson(total). Somme sur k = 0, 1, 2... :
        # P(N = k) × valeur après k événements + P(N > k) × coût du (k + 1)-ième.
        k_max = int(np.ceil(total.max() + 8 * np.sqrt(total.max()) + 12))
        proba = np.exp(-total)
        reste = 1 - proba
        nouvelle = np.zeros_like(valeur)
        for k in range(k_max + 1):
            nouvelle += proba * valeur + reste * cout
            valeur, cout = avancer(valeur), avancer(cout)
            proba = proba * total / (k + 1)
            reste = np.maximum(reste - proba, 0)
        valeur = nouvelle
    return [valeur[i, possible[i]] for i in range(n)]


def courbes_de_cout(departs, arrivees, capacites, poids_retour=POIDS_RETOUR):
    """Clients perdus attendus pour chaque inventaire initial.

    departs, arrivees : tableaux (stations, heures) des nombres prévus ; capacites : (stations,).
    Renvoie une liste de tableaux, celui de la station i ayant capacites[i] + 1 valeurs.
    """
    departs = np.clip(np.asarray(departs, float), 1e-9, None)
    arrivees = np.clip(np.asarray(arrivees, float), 1e-9, None)
    capacites = np.asarray(capacites, int)
    # Lots de stations d'activité et de capacité semblables : moins de calcul inutile.
    pointe = (departs + arrivees).max(axis=1)
    ordre = np.lexsort((capacites, np.ceil(pointe / 3)))
    lots = [ordre[i:i + LOT] for i in range(0, len(ordre), LOT)]
    with ThreadPoolExecutor(FILS) as fils:
        resultats = fils.map(lambda l: _courbes_lot(departs[l], arrivees[l], capacites[l], poids_retour), lots)
        courbes = [None] * len(ordre)
        for lot, res in zip(lots, resultats):
            for i, courbe in zip(lot, res):
                courbes[i] = courbe
    return courbes


def calculer_soldes_nuit(con, annee):
    """Solde prévu de minuit à 5 h, avec les prévisions faites à minuit."""
    df = con.execute(
        f"""
        SELECT station_id, heure::DATE AS jour, {", ".join(m08.VARIABLES)}
        FROM variables_modele
        WHERE reseau = 'montreal' AND NOT evenement AND hour(heure) < {HEURE_DEBUT}
          AND heure::DATE BETWEEN '{annee}-{SAISON[0]}' AND '{annee}-{SAISON[1]}'
        """
    ).df()
    prevoir(df, MODELES[annee])
    df["solde_prevu"] = df["arrivees_prevus"] - df["departs_prevus"]
    soldes = df.groupby(["station_id", "jour"], as_index=False)["solde_prevu"].sum()
    enregistrer(con, "soldes_nuit", soldes, annee, "jour")
    print(f"soldes_nuit : {len(soldes):,} stations-jours")


def charger(con, annee) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT v.station_id, v.heure, v.heure::DATE AS jour, c.capacite, c.capacite_estimee,
               {", ".join("v." + x for x in m08.VARIABLES)}
        FROM variables_modele v
        JOIN capacite_station_jour c ON c.station_id = v.station_id AND c.jour = v.heure::DATE
        WHERE v.reseau = 'montreal' AND c.reseau = 'montreal' AND NOT v.evenement
          AND hour(v.heure) >= {HEURE_DEBUT}
          AND v.heure::DATE BETWEEN '{annee}-{SAISON[0]}' AND '{annee}-{SAISON[1]}'
        ORDER BY v.station_id, v.heure
        """
    ).df()
    nb = df.groupby(["station_id", "jour"])["heure"].transform("size")
    assert nb.max() <= HEURES, "heures en double"
    ecartes = df.loc[nb < HEURES, ["station_id", "jour"]].drop_duplicates()
    print(f"Stations-jours incomplets écartés : {len(ecartes):,}")
    return df[nb == HEURES].reset_index(drop=True)


def prevoir(df, modele):
    x = df[m08.VARIABLES].copy()
    for col in m08.VARIABLES:
        x[col] = x[col].astype("category" if col == "arrondissement" else "float32")
    for cible in ("departs", "arrivees"):
        fichier = m08.DOSSIER_MODELES / f"{modele}_{cible}.txt"
        df[f"{cible}_prevus"] = lgb.Booster(model_file=fichier).predict(x, num_threads=m08.PARAMETRES["num_threads"])


def enregistrer(con, table, df, annee, colonne_date):
    con.register("df_a_ecrire", df)
    con.execute(f"CREATE TABLE IF NOT EXISTS {table} AS SELECT * FROM df_a_ecrire LIMIT 0")
    con.execute(f"DELETE FROM {table} WHERE year({colonne_date}) = {annee}")
    con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM df_a_ecrire")
    con.unregister("df_a_ecrire")


def agrandir(capacite, places):
    """Capacité avec `places` % de places en plus, arrondie au-dessus."""
    return (capacite * (100 + places) + 99) // 100


def courbes_variante(annee, variante):
    """Mêmes prévisions, une seule hypothèse changée (voir VARIANTES)."""
    debut = time.time()
    v = {"poids": POIDS_RETOUR, "places": 0, "heures": (HEURE_DEBUT, 24), **VARIANTES[variante]}
    con = duckdb.connect(m08.BASE, read_only=True)
    df = con.execute(
        f"""
        SELECT p.station_id, p.heure::DATE AS jour, p.heure, p.departs_prevus, p.arrivees_prevus, c.capacite
        FROM previsions_couche2 p
        JOIN inventaires_cibles c ON c.station_id = p.station_id AND c.jour = p.heure::DATE
        WHERE year(p.heure) = {annee} ORDER BY p.station_id, p.heure
        """
    ).df()
    con.close()
    cles = df[["station_id", "jour"]].to_numpy().reshape(-1, HEURES, 2)
    assert (cles == cles[:, :1]).all(), "journée incomplète"
    cibles = df.iloc[::HEURES][["station_id", "jour", "capacite"]].reset_index(drop=True)
    cibles["capacite"] = agrandir(cibles["capacite"], v["places"])
    heures = slice(v["heures"][0] - HEURE_DEBUT, v["heures"][1] - HEURE_DEBUT)
    departs, arrivees = (df[x].to_numpy().reshape(-1, HEURES)[:, heures] for x in ("departs_prevus", "arrivees_prevus"))
    courbes = courbes_de_cout(departs, arrivees, cibles["capacite"].to_numpy(), v["poids"])
    # La répartition vélo par vélo n'est optimale que si les courbes sont convexes.
    print(f"Plus petite courbure : {min(np.diff(c, 2).min() for c in courbes if len(c) > 2):.1e} (convexe si >= 0)")
    cibles["variante"] = variante
    cibles["courbe"] = courbes
    con = duckdb.connect(m08.BASE)
    enregistrer(con, f"inventaires_cibles_{variante}", cibles, annee, "jour")
    con.close()
    print(f"inventaires_cibles_{variante} : {len(cibles):,} courbes ({time.time() - debut:.0f} s)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("annee", type=int, nargs="?", default=2025)
    ap.add_argument("--variante", choices=VARIANTES, help="courbes seulement, une hypothèse changée")
    o = ap.parse_args()
    if o.variante:
        return courbes_variante(o.annee, o.variante)
    annee = o.annee
    modele = MODELES[annee]
    debut = time.time()
    con = duckdb.connect(m08.BASE)
    df = charger(con, annee)
    prevoir(df, modele)
    df["modele"] = modele
    print(f"{annee}, {modele} : {len(df):,} heures prévues ({time.time() - debut:.0f} s)", flush=True)

    forme = (-1, HEURES)
    cibles = df.iloc[::HEURES][["station_id", "jour", "modele", "capacite", "capacite_estimee"]].reset_index(drop=True)
    courbes = courbes_de_cout(df["departs_prevus"].to_numpy().reshape(forme),
                              df["arrivees_prevus"].to_numpy().reshape(forme), cibles["capacite"].to_numpy())
    cibles["cible"] = [int(c.argmin()) for c in courbes]
    cibles["perdus_attendus"] = [float(c.min()) for c in courbes]
    cibles["courbe"] = courbes
    print(f"{len(cibles):,} courbes calculées ({time.time() - debut:.0f} s)", flush=True)

    con.execute("BEGIN")
    enregistrer(con, "previsions_couche2",
                df[["station_id", "heure", "modele", "departs_prevus", "arrivees_prevus"]], annee, "heure")
    enregistrer(con, "inventaires_cibles", cibles, annee, "jour")
    con.execute("COMMIT")
    calculer_soldes_nuit(con, annee)

    print(con.sql(
        f"""
        SELECT count(*) AS stations_jours, count(DISTINCT station_id) AS stations, count(DISTINCT jour) AS jours,
               round(avg(cible / capacite), 2) AS remplissage_moyen, round(avg(perdus_attendus), 2) AS perdus_attendus,
               round(100 * avg((cible = 0)::INT), 1) AS pct_cible_vide,
               round(100 * avg((cible = capacite)::INT), 1) AS pct_cible_pleine,
               bool_and(len(courbe) = capacite + 1) AS longueurs_ok
        FROM inventaires_cibles WHERE year(jour) = {annee}
        """
    ))
    print(con.sql(
        f"""
        SELECT quantile_cont(t, 0.1)::INT AS velos_10e_centile, median(t)::INT AS velos_median, max(t) AS velos_max
        FROM (SELECT jour, sum(cible) AS t FROM inventaires_cibles WHERE year(jour) = {annee} GROUP BY jour)
        """
    ))
    con.close()
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
