"""Validation des distances sur la grille contre des itinéraires routiers réels (couche 2).

Usage (depuis le dossier BIXI), après le script 21 :
    .venv\\Scripts\\python scripts\\22_validation_distances.py

Source externe : serveur public de démonstration d'OSRM (router.project-osrm.org, données
OpenStreetMap, profil voiture). On n'envoie que des coordonnées de stations, publiques.
Usage léger : une requête par seconde environ. Les réponses sont stockées dans
`validation_distances` ; une paire déjà interrogée ne l'est jamais deux fois.

Échantillon : 200 paires de stations actives en 2026, graine 42, quatre groupes de 50 :
secteur bien quadrillé ou non (selon l'arrondissement de la station de départ) × trajet court
(300 m à 2 km en ligne droite) ou long (2 à 8 km). Itinéraire dans les deux sens.

Règle de lecture, fixée avant les appels (DECISIONS.md) : chaque méthode est corrigée par
son meilleur facteur (médiane de route / distance estimée) ; on garde la grille si son erreur
relative médiane, après correction, est au plus de 15 %. On compare à la ligne droite
(option écartée) et on regarde où se concentrent les gros écarts.

Correction retenue (DECISIONS.md) : route = facteur_route × grille + detour_fixe_m, ajustée en
minimisant l'erreur relative absolue moyenne, et comparée au facteur seul par validation
croisée. Entre une station et elle-même, la distance reste nulle (pas de détour fixe).

Sorties : table `validation_distances` ; colonnes `facteur_route` et `detour_fixe_m` de
`grille_parametres`.
"""
import json
import time
import urllib.request

import duckdb
import numpy as np
import pandas as pd
from scipy.optimize import linprog

BASE = "bixi.duckdb"
SERVEUR = "https://router.project-osrm.org/route/v1/driving/"
CLIENT = "projet-portfolio-velopartage/1.0"
PAUSE = 1.1  # secondes entre deux requêtes
GRAINE = 42
PAR_GROUPE = 50
SEUIL_ERREUR = 0.15
BLOCS, REPETITIONS = 10, 20  # validation croisée de la correction
QUADRILLES = [
    "Le Plateau-Mont-Royal", "Rosemont - La Petite-Patrie", "Villeray—Saint-Michel—Parc-Extension",
    "Ville-Marie", "Ahuntsic-Cartierville",
]
LONGUEURS = {"court": (300, 2000), "long": (2000, 8000)}


def tirer_paires(con) -> pd.DataFrame:
    st = con.sql(
        """
        SELECT s.station_id, s.arrondissement, s.latitude, s.longitude, g.x_m, g.y_m, g.u_m, g.v_m
        FROM stations s JOIN coordonnees_grille g USING (station_id)
        WHERE s.station_id IN (SELECT DISTINCT station_id FROM capacite_station_jour
                               WHERE reseau = 'montreal' AND year(jour) = 2026)
        ORDER BY s.station_id
        """
    ).df()
    st["quadrille"] = st["arrondissement"].isin(QUADRILLES)
    rng = np.random.default_rng(GRAINE)
    paires = []
    for quadrille in (True, False):
        departs = st[st["quadrille"] == quadrille]
        for longueur, (dmin, dmax) in LONGUEURS.items():
            trouvees = 0
            while trouvees < PAR_GROUPE:
                a = departs.iloc[rng.integers(len(departs))]
                b = st.iloc[rng.integers(len(st))]
                droite = float(np.hypot(a.x_m - b.x_m, a.y_m - b.y_m))
                if dmin <= droite <= dmax:
                    paires.append({
                        "groupe": f"{'quadrillé' if quadrille else 'autre'} / {longueur}",
                        "station_a": int(a.station_id), "station_b": int(b.station_id),
                        "lat_a": a.latitude, "lon_a": a.longitude, "lat_b": b.latitude, "lon_b": b.longitude,
                        "arrondissement_a": a.arrondissement, "arrondissement_b": b.arrondissement,
                        "droite_m": droite,
                        "grille_m": float(abs(a.u_m - b.u_m) + abs(a.v_m - b.v_m)),
                    })
                    trouvees += 1
    return pd.DataFrame(paires)


def itineraire(lat1, lon1, lat2, lon2):
    url = f"{SERVEUR}{lon1:.6f},{lat1:.6f};{lon2:.6f},{lat2:.6f}?overview=false"
    requete = urllib.request.Request(url, headers={"User-Agent": CLIENT})
    for essai in range(3):
        try:
            with urllib.request.urlopen(requete, timeout=30) as reponse:
                r = json.loads(reponse.read().decode("utf-8"))
            if r.get("code") != "Ok":
                return None, None, None
            accroche = max(w["distance"] for w in r["waypoints"])  # distance de la station à la rue
            return r["routes"][0]["distance"], r["routes"][0]["duration"], accroche
        except Exception:
            time.sleep(5 * (essai + 1))
    return None, None, None


def interroger(con, paires: pd.DataFrame):
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS validation_distances (
            groupe VARCHAR, station_a BIGINT, station_b BIGINT, arrondissement_a VARCHAR,
            arrondissement_b VARCHAR, droite_m DOUBLE, grille_m DOUBLE,
            route_ab_m DOUBLE, route_ba_m DOUBLE, duree_ab_s DOUBLE, duree_ba_s DOUBLE, accroche_max_m DOUBLE)
        """
    )
    deja = set(con.sql("SELECT station_a, station_b FROM validation_distances").fetchall())
    a_faire = [p for p in paires.itertuples() if (p.station_a, p.station_b) not in deja]
    print(f"{len(paires)} paires, {len(a_faire)} à interroger ({2 * len(a_faire)} requêtes)")
    for n, p in enumerate(a_faire, 1):
        d_ab, t_ab, acc_ab = itineraire(p.lat_a, p.lon_a, p.lat_b, p.lon_b)
        time.sleep(PAUSE)
        d_ba, t_ba, acc_ba = itineraire(p.lat_b, p.lon_b, p.lat_a, p.lon_a)
        time.sleep(PAUSE)
        accroche = max(x for x in (acc_ab, acc_ba, 0) if x is not None)
        con.execute(
            "INSERT INTO validation_distances VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [p.groupe, p.station_a, p.station_b, p.arrondissement_a, p.arrondissement_b,
             p.droite_m, p.grille_m, d_ab, d_ba, t_ab, t_ba, accroche],
        )
        if n % 25 == 0:
            print(f"  {n} paires faites", flush=True)


def lire(con):
    df = con.sql("SELECT * FROM validation_distances WHERE route_ab_m IS NOT NULL AND route_ba_m IS NOT NULL").df()
    df["route_m"] = (df["route_ab_m"] + df["route_ba_m"]) / 2
    print(f"\n{len(df)} paires avec itinéraire dans les deux sens ; accroche à la rue : médiane "
          f"{df['accroche_max_m'].median():.0f} m, max {df['accroche_max_m'].max():.0f} m")

    resultats = {}
    for methode in ("grille_m", "droite_m"):
        facteur = float(np.median(df["route_m"] / df[methode]))
        erreur = np.abs(facteur * df[methode] - df["route_m"]) / df["route_m"]
        df[f"erreur_{methode}"] = erreur
        resultats[methode] = (facteur, erreur)
        print(f"{methode:9s} : facteur {facteur:.3f} ; erreur relative médiane {100 * erreur.median():.1f} %, "
              f"3e quartile {100 * erreur.quantile(0.75):.1f} %, 90e centile {100 * erreur.quantile(0.9):.1f} %")
    rang = df[["grille_m", "droite_m", "route_m"]].rank()
    print(f"Corrélation des rangs avec la route : grille {rang['grille_m'].corr(rang['route_m']):.3f}, "
          f"ligne droite {rang['droite_m'].corr(rang['route_m']):.3f}")

    print("\nPar groupe (erreur relative médiane après correction, en %) :")
    print(df.groupby("groupe").agg(
        paires=("route_m", "size"),
        grille=("erreur_grille_m", lambda e: round(100 * e.median(), 1)),
        droite=("erreur_droite_m", lambda e: round(100 * e.median(), 1)),
        route_sur_grille=("route_m", lambda r: round(float(np.median(r / df.loc[r.index, "grille_m"])), 3)),
    ).to_string())

    asym = np.abs(df["route_ab_m"] - df["route_ba_m"]) / df["route_m"]
    print(f"\nAsymétrie aller / retour (sens uniques) : médiane {100 * asym.median():.1f} %, "
          f"90e centile {100 * asym.quantile(0.9):.1f} %")
    print(f"Vitesse moyenne OSRM (sans circulation) : {3.6 * df['route_m'].sum() / ((df['duree_ab_s'] + df['duree_ba_s']) / 2).sum():.1f} km/h")

    print("\nLes 10 plus gros écarts de la grille :")
    print(df.sort_values("erreur_grille_m", ascending=False)
            .head(10)[["arrondissement_a", "arrondissement_b", "droite_m", "grille_m", "route_m", "erreur_grille_m"]]
            .round({"droite_m": 0, "grille_m": 0, "route_m": 0, "erreur_grille_m": 2}).to_string(index=False))

    erreur_grille = resultats["grille_m"][1].median()
    verdict = "on garde la grille" if erreur_grille <= SEUIL_ERREUR else "seuil dépassé : réseau routier à envisager"
    print(f"\nRègle de lecture : erreur médiane de la grille {100 * erreur_grille:.1f} % "
          f"(seuil {100 * SEUIL_ERREUR:.0f} %) : {verdict}")
    return df


def ajuster_facteur(grille, route):
    """Facteur seul : médiane de route / grille, sans détour fixe."""
    return float(np.median(route / grille)), 0.0


def ajuster_facteur_detour(grille, route):
    """Facteur et détour fixe qui minimisent la moyenne de |facteur × grille + détour - route| / route.

    Programme linéaire : une variable d'erreur e_i par paire, e_i >= +écart_i et e_i >= -écart_i.
    """
    n = len(grille)
    a = np.column_stack([grille / route, 1 / route])
    contraintes = np.block([[a, -np.eye(n)], [-a, -np.eye(n)]])
    bornes = np.concatenate([np.ones(n), -np.ones(n)])
    cout = np.concatenate([[0, 0], np.full(n, 1 / n)])
    r = linprog(cout, A_ub=contraintes, b_ub=bornes, bounds=[(0, None)] * (n + 2), method="highs")
    if not r.success:
        raise RuntimeError(f"Ajustement de la correction impossible : {r.message}")
    return float(r.x[0]), float(r.x[1])


def valider_correction(df):
    """Compare les deux corrections, chaque paire étant prédite sans avoir servi à l'ajustement."""
    grille, route = df["grille_m"].to_numpy(), df["route_m"].to_numpy()
    print(f"\nCorrection de la grille, validation croisée ({BLOCS} blocs, {REPETITIONS} répétitions) :")
    for nom, ajuster in (("facteur seul", ajuster_facteur), ("facteur + détour", ajuster_facteur_detour)):
        prevu = np.zeros((REPETITIONS, len(df)))
        for rep in range(REPETITIONS):
            bloc = np.random.default_rng(GRAINE + rep).permutation(len(df)) % BLOCS
            for k in range(BLOCS):
                test = bloc == k
                facteur, detour = ajuster(grille[~test], route[~test])
                prevu[rep, test] = facteur * grille[test] + detour
        erreur = 100 * np.abs(prevu - route) / route
        rapport = prevu.mean(axis=0) / route
        tranches = [np.median(rapport[m]) for m in
                    (grille < 1000, (grille >= 1000) & (grille < 3000), grille >= 3000)]
        print(f"  {nom:16s} : erreur médiane {np.median(erreur, axis=1).mean():.1f} %, moyenne {erreur.mean():.1f} %, "
              f"90e centile {np.quantile(erreur, 0.9, axis=1).mean():.1f} % ; prévu / réel "
              f"{tranches[0]:.2f} (< 1 km), {tranches[1]:.2f} (1 à 3 km), {tranches[2]:.2f} (> 3 km)")
    return ajuster_facteur_detour(grille, route)


def main():
    con = duckdb.connect(BASE)
    paires = tirer_paires(con)
    interroger(con, paires)
    df = lire(con)
    # Correction retenue : distance routière ≈ facteur × grille + détour fixe (DECISIONS.md).
    facteur, detour = valider_correction(df)
    con.execute("ALTER TABLE grille_parametres ADD COLUMN IF NOT EXISTS facteur_route DOUBLE")
    con.execute("ALTER TABLE grille_parametres ADD COLUMN IF NOT EXISTS detour_fixe_m DOUBLE")
    con.execute("UPDATE grille_parametres SET facteur_route = ?, detour_fixe_m = ?", [facteur, detour])
    print(f"Correction enregistrée dans grille_parametres : route = {facteur:.3f} × grille + {detour:.0f} m")
    con.close()


if __name__ == "__main__":
    main()
