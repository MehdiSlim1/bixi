"""Tournées de nuit : quantités par les courbes de coût, trajets par OR-Tools (couche 2).

Usage (depuis le dossier BIXI), après les scripts 22, 23 et 25, avec l'environnement .venv312 :
    .venv312\\Scripts\\python scripts\\26_tournees.py                       (saison 2025)
    .venv312\\Scripts\\python scripts\\26_tournees.py --nuits 10            (essai, rien n'est enregistré)
    .venv312\\Scripts\\python scripts\\26_tournees.py --camions 5 10 20 30  (courbe selon les moyens)
    .venv312\\Scripts\\python scripts\\26_tournees.py --annee 2026          (résultat final seulement)

Méthode (DECISIONS.md), chaque nuit à minuit :
1. État prévu à 5 h : état de minuit + solde prévu de minuit à 5 h. Aucun trajet d'après
   minuit n'est utilisé pour planifier.
2. Quantités : écart entre la répartition optimale des vélos et cet état. Un arrêt déplace de
   3 à 20 vélos (un écart plus grand est découpé) ; son gain est le nombre de clients sauvés
   selon la courbe de coût.
3. Trajets : tournée `simple` (chaque camion va à l'arrêt au meilleur gain par minute) ou
   `optimisee` (OR-Tools part de la tournée simple et cherche à l'améliorer ; un arrêt laissé
   de côté coûte son gain).
4. Exécution dans le simulateur : chaque arrêt a lieu à son heure, pendant que les clients
   roulent. Le camion prend ou dépose ce qui est possible.

Hypothèses : camions vides à minuit, premier arrêt sans trajet depuis un dépôt (emplacement
inconnu) ; vélos restants en fin de tournée déposés aux places libres les plus proches.
Distance corrigée du script 22, qui ignore les ponts (Laval, Longueuil).
La recherche d'OR-Tools est limitée en temps : deux lancements peuvent différer un peu.

Sorties : tables `simulation_tournees` (station, jour) et `tournees_arrets` (un arrêt par ligne).
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import heapq
import importlib.util
from pathlib import Path
import time

import duckdb
import numpy as np
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
import pandas as pd

_chemin = Path(__file__).resolve().parent / "25_simulation_nuits.py"
_spec = importlib.util.spec_from_file_location("simulation_25", _chemin)
m25 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m25)

CAPACITE_CAMION = 40
DUREE = 360  # minutes, de minuit à 6 h
MIN_ARRET, MIN_VELO = 3, 1
VITESSE = 25_000 / 60  # mètres par minute
VELOS_MIN, VELOS_MAX = 3, 20  # par arrêt
CANDIDATS = 550  # arrêts proposés à OR-Tools ; avec tous (environ 950), il progresse trop lentement
ECHELLE = 1000  # OR-Tools ne calcule qu'en entiers : 1 client = 1000
JOUR_S = 86_400


# --- 1 et 2 : quoi déplacer -------------------------------------------------------------------
def lister_arrets(stock, capacite, solde, courbes, gains):
    """Arrêts utiles de la nuit. velos > 0 : à charger ; velos < 0 : à déposer."""
    stations = np.array(sorted(s for s in courbes if capacite[s] > 0))
    prevu = np.zeros(len(stock), int)
    prevu[stations] = [min(max(round(stock[s] + solde[s]), 0), len(courbes[s]) - 1) for s in stations]
    cible = m25.repartir(int(prevu.sum()), *gains, len(stock))
    arrets = []
    for s in stations:
        courbe, x = courbes[s], prevu[s]
        while abs(cible[s] - x) >= VELOS_MIN:
            pas = int(np.clip(cible[s] - x, -VELOS_MAX, VELOS_MAX))
            arrets.append((int(s), -pas, float(courbe[x] - courbe[x + pas])))
            x += pas
    return arrets


# --- 3 : par où passer --------------------------------------------------------------------------
def matrice_minutes(arrets, u, v, facteur, detour):
    s = np.array([a[0] for a in arrets])
    metres = facteur * (np.abs(u[s][:, None] - u[s]) + np.abs(v[s][:, None] - v[s])) + detour
    # Arrondi au dixième de minute supérieur : mêmes durées pour les deux tournées et pour OR-Tools.
    return np.ceil(10 * np.where(s[:, None] == s, 0, metres) / VITESSE) / 10


def tournees_simples(arrets, trajet, camions, ralenti=None, arret=MIN_ARRET):
    """Le premier camion libre choisit l'arrêt au meilleur gain par minute.

    Il ne charge que s'il lui reste ensuite le temps de rouler et de décharger.
    ralenti(minute) : allongement des trajets selon l'heure, pour les tournées de jour (couche 3).
    arret : minutes fixes par arrêt.
    """
    velos = np.array([a[1] for a in arrets])
    gain = np.array([a[2] for a in arrets])
    travail = arret + MIN_VELO * np.abs(velos)
    libre = np.ones(len(arrets), bool)
    routes = [[] for _ in range(camions)]
    file = [(0.0, c, 0, -1) for c in range(camions)]
    while file:
        instant, c, charge, ici = heapq.heappop(file)
        lent = ralenti(instant) if ralenti else 1
        duree = travail + (np.ceil(10 * trajet[ici] * lent) / 10 if ici >= 0 else 0)
        fin = np.round(instant + duree, 1)
        # Réserve pour vider le camion : deux arrêts et un trajet de 5 minutes.
        reserve = 2 * arret + 5 * lent + MIN_VELO * (charge + velos)
        charger = (velos > 0) & (charge + velos <= CAPACITE_CAMION) & (fin + reserve <= DUREE)
        deposer = (velos < 0) & (charge + velos >= 0) & (fin <= DUREE)
        possible = libre & (charger | deposer)
        if not possible.any():
            continue
        score = np.where(possible, gain / duree, -np.inf)
        k = int(score.argmax())
        libre[k] = False
        routes[c].append(k)
        heapq.heappush(file, (float(fin[k]), c, int(charge + velos[k]), k))
    return routes


def tournees_optimisees(arrets, trajet, camions, secondes, depart):
    """Réduit le problème aux arrêts les plus rentables (et à ceux de la tournée simple), puis optimise."""
    velos = np.array([a[1] for a in arrets])
    ordre = np.argsort([-a[2] / (MIN_ARRET + MIN_VELO * abs(a[1]) + 4) for a in arrets], kind="stable")
    garder = sorted({k for r in depart for k in r} | set(ordre[velos[ordre] > 0][:CANDIDATS // 2].tolist())
                    | set(ordre[velos[ordre] < 0][:CANDIDATS // 2].tolist()))
    position = {k: p for p, k in enumerate(garder)}
    routes = resoudre([arrets[k] for k in garder], trajet[np.ix_(garder, garder)], camions, secondes,
                      [[position[k] for k in r] for r in depart])
    return [[garder[p] for p in r] for r in routes]


def resoudre(arrets, trajet, camions, secondes, depart):
    """OR-Tools : maximise les clients sauvés. Nœud 0 : départ et fin fictifs, à distance nulle."""
    n = len(arrets) + 1
    velos = [0] + [a[1] for a in arrets]
    travail = np.array([0] + [MIN_ARRET + MIN_VELO * abs(a[1]) for a in arrets])
    route = np.zeros((n, n))
    route[1:, 1:] = trajet
    duree = np.rint(10 * (travail[:, None] + route)).astype(int)  # en dixièmes de minute

    gestion = pywrapcp.RoutingIndexManager(n, camions, 0)
    modele = pywrapcp.RoutingModel(gestion)
    # Le temps de route ne sert qu'à départager : 1 minute = 0,002 client.
    cout = modele.RegisterTransitMatrix(np.ceil(2 * route).astype(int).tolist())
    modele.SetArcCostEvaluatorOfAllVehicles(cout)
    modele.AddDimension(modele.RegisterTransitMatrix(duree.tolist()), 0, 10 * DUREE, True, "temps")
    modele.AddDimension(modele.RegisterUnaryTransitVector(velos), 0, CAPACITE_CAMION, True, "charge")
    # Un vélo encore dans le camion à la fin coûte le gain moyen d'un vélo déposé.
    depots = [a for a in arrets if a[1] < 0]
    par_velo = sum(a[2] for a in depots) / max(1, -sum(a[1] for a in depots))
    charge = modele.GetDimensionOrDie("charge")
    for c in range(camions):
        charge.SetCumulVarSoftUpperBound(modele.End(c), 0, int(ECHELLE * max(par_velo, 0)))
    for k, a in enumerate(arrets, 1):
        modele.AddDisjunction([gestion.NodeToIndex(k)], max(0, round(ECHELLE * a[2])))

    p = pywrapcp.DefaultRoutingSearchParameters()
    p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    p.time_limit.FromMilliseconds(int(1000 * secondes))
    modele.CloseModelWithParameters(p)
    initiale = modele.ReadAssignmentFromRoutes([[k + 1 for k in r] for r in depart], True)
    assert initiale is not None, "la tournée simple n'est pas admissible pour OR-Tools"
    solution = modele.SolveFromAssignmentWithParameters(initiale, p)
    if solution is None:
        return depart
    routes = []
    for c in range(camions):
        i, r = solution.Value(modele.NextVar(modele.Start(c))), []
        while not modele.IsEnd(i):
            r.append(gestion.IndexToNode(i) - 1)
            i = solution.Value(modele.NextVar(i))
        routes.append(r)
    return routes


# --- 4 : la simulation --------------------------------------------------------------------------
class Reseau:
    """État du réseau, que l'on avance jusqu'à n'importe quelle seconde de la saison."""

    def __init__(self, donnees, parc):
        self.ids, self.jours, ev, self.capacites, self.gains, self.voisines, _ = donnees
        self.n = len(self.ids)
        self.k, self.s, self.t = (ev[c].to_numpy() for c in ("k", "rang", "seconde"))
        self.position, self.j, self.en_route, self.sorties = 0, -1, set(), []
        self.stock = m25.repartir(parc, *self.gains[0], self.n).tolist()
        self._ouvrir_jour()

    def _ouvrir_jour(self):
        self.j += 1
        self.capacite = self.capacites[self.j].tolist()
        m25.vider_fermees(self.stock, self.capacite, self.voisines)
        self.matin = list(self.stock)
        self.compteurs = ([0] * self.n, [0] * self.n, [0] * self.n)

    def fermer_jour(self):
        d, dr, rr = self.compteurs
        self.sorties.append(pd.DataFrame({
            "station_id": self.ids, "jour": self.jours[self.j], "capacite": self.capacites[self.j],
            "stock_matin": self.matin, "departs_demandes": d, "departs_refuses": dr, "retours_refuses": rr}))

    def _jouer(self, seconde):
        fin = int(np.searchsorted(self.t, seconde))
        a, b = self.position, fin
        if b > a:
            m25.jouer(self.k[a:b].tolist(), self.s[a:b].tolist(), self.stock, self.capacite, self.voisines,
                      self.en_route, self.compteurs)
            self.position = b

    def avancer(self, seconde):
        """Rejoue les trajets jusqu'à `seconde` ; change de journée à 5 h."""
        bascule = (self.j + 1) * JOUR_S + m25.HEURE_NUIT * 3600
        if seconde >= bascule and self.j + 1 < len(self.jours):
            self._jouer(bascule)
            self.fermer_jour()
            self._ouvrir_jour()
        self._jouer(seconde)


def velos_possibles(reseau, s, prevus, charge):
    """Vélos vraiment chargés (> 0) ou déposés (< 0) à la station, selon son état et celui du camion."""
    if reseau.capacite[s] == 0:
        return 0
    if prevus > 0:
        return min(prevus, reseau.stock[s], CAPACITE_CAMION - charge)
    return -min(-prevus, max(reseau.capacite[s] - reseau.stock[s], 0), charge)


def vider_camion(reseau, s, charge):
    """Dépose les vélos restants aux places libres les plus proches. Renvoie [(station, vélos)]."""
    depots = []
    for v in reseau.voisines[s]:
        pris = min(charge, max(reseau.capacite[v] - reseau.stock[v], 0))
        if pris:
            reseau.stock[v] += pris
            charge -= pris
            depots.append((v, pris))
        if charge == 0:
            break
    return depots


def executer(reseau, arrets, routes, trajet, minuit, etiquette):
    """Chaque camion suit sa route. Un arrêt plus court que prévu avance les suivants."""
    lignes, charge = [], [0] * len(routes)
    file = [(0.0, c, 0) for c, r in enumerate(routes) if r]
    heapq.heapify(file)
    while file:
        minute, c, rang = heapq.heappop(file)
        k = routes[c][rang]
        s, prevus, gain = arrets[k]
        reseau.avancer(minuit + int(60 * minute))
        fait = velos_possibles(reseau, s, prevus, charge[c])
        reseau.stock[s] -= fait
        charge[c] += fait
        lignes.append((*etiquette, c, rang, s, minute, prevus, fait, gain))
        fin = minute + MIN_ARRET + MIN_VELO * abs(fait)
        if rang + 1 < len(routes[c]):
            heapq.heappush(file, (fin + trajet[k, routes[c][rang + 1]], c, rang + 1))
        elif charge[c]:
            # Camion pas vide : dépôt aux places libres les plus proches.
            for v, pris in vider_camion(reseau, s, charge[c]):
                charge[c] -= pris
                lignes.append((*etiquette, c, rang + 1, v, fin, 0, -pris, 0.0))
        assert fin <= DUREE + 1e-6, "tournée de plus de 6 h"
        assert sum(reseau.stock) + sum(charge) + len(reseau.en_route) == reseau.parc, "parc non conservé"
    return lignes


COLONNES = ["politique", "camions", "etat", "jour", "camion", "ordre", "station_id", "minute", "velos_prevus",
            "velos_faits", "gain_prevu"]


def charger_plan(annee, etat="prevu", table_courbes="inventaires_cibles", table_soldes="soldes_nuit", places=0):
    """Tout ce qu'il faut pour planifier : données du réseau, courbes et soldes par jour, positions, distances."""
    donnees = m25.charger(annee, table_courbes, places)
    ids, jours = donnees[0], donnees[1]
    rang = {s: i for i, s in enumerate(ids)}
    con = duckdb.connect(m25.BASE, read_only=True)
    st = con.sql("SELECT u_m, v_m FROM coordonnees_grille ORDER BY station_id").df()
    facteur, detour = con.sql("SELECT facteur_route, detour_fixe_m FROM grille_parametres").fetchall()[0]
    courbes = [{} for _ in jours]
    solde = np.zeros((len(jours), len(ids)))
    decalage = f"datediff('day', DATE '{jours[0]:%Y-%m-%d}', jour)"
    for s, j, c in con.execute(
            f"SELECT station_id, {decalage}, courbe FROM {table_courbes} WHERE year(jour) = {annee}").fetchall():
        courbes[j][rang[s]] = c
    if etat == "prevu":
        for s, j, x in con.execute(
                f"SELECT station_id, {decalage}, solde_prevu FROM {table_soldes} WHERE year(jour) = {annee}").fetchall():
            if s in rang:
                solde[j, rang[s]] = x
    con.close()
    return donnees, courbes, solde, st["u_m"].to_numpy(), st["v_m"].to_numpy(), facteur, detour


def simuler(annee, politique, camions, etat, secondes, nuits, parc=m25.PARC, table_courbes="inventaires_cibles",
            table_soldes="soldes_nuit", places=0):
    donnees, courbes, solde, u, v, facteur, detour = charger_plan(annee, etat, table_courbes, table_soldes, places)
    ids, jours = donnees[0], donnees[1]
    reseau = Reseau(donnees, parc)
    reseau.parc = parc
    lignes, bilan = [], []
    dernier = len(jours) if nuits is None else nuits + 1
    for j in range(1, dernier):
        minuit = j * JOUR_S
        reseau.avancer(minuit)
        # Seules les stations déjà ouvertes à minuit peuvent être servies.
        arrets = lister_arrets(reseau.stock, reseau.capacite, solde[j], courbes[j], donnees[4][j])
        trajet = matrice_minutes(arrets, u, v, facteur, detour)
        routes = tournees_simples(arrets, trajet, camions)
        gain_simple = sum(arrets[k][2] for r in routes for k in r)
        if politique == "optimisee":
            routes = tournees_optimisees(arrets, trajet, camions, secondes, routes)
        gain = sum(arrets[k][2] for r in routes for k in r)
        bilan.append((len(arrets), gain_simple, gain, sum(max(a[2], 0) for a in arrets)))
        lignes += executer(reseau, arrets, routes, trajet, minuit, (politique, camions, etat, jours[j]))
    reseau.avancer(dernier * JOUR_S + m25.HEURE_NUIT * 3600 - 1)
    reseau.fermer_jour()

    df = pd.concat(reseau.sorties, ignore_index=True)
    df = df[df["capacite"] > 0]
    for i, (nom, x) in enumerate((("politique", politique), ("camions", camions), ("etat", etat), ("parc", parc))):
        df.insert(i, nom, x)
    a = pd.DataFrame(lignes, columns=COLONNES)
    a["station_id"] = ids[a["station_id"].to_numpy()]
    return df, a, np.array(bilan)


def connecter(essais=60):
    """Ouvre la base en écriture ; attend si un autre programme la lit, pour ne pas perdre un long calcul."""
    for _ in range(essais):
        try:
            return duckdb.connect(m25.BASE)
        except duckdb.IOException:
            time.sleep(10)
    return duckdb.connect(m25.BASE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--annee", type=int, default=2025)
    ap.add_argument("--camions", type=int, nargs="+", default=[15])
    ap.add_argument("--politiques", nargs="+", default=["simple", "optimisee"])
    ap.add_argument("--etats", nargs="+", default=["prevu"], help="prevu (à 5 h) ou minuit")
    ap.add_argument("--secondes", type=float, default=20, help="temps de recherche d'OR-Tools par nuit")
    ap.add_argument("--nuits", type=int, help="essai sur les premières nuits, sans rien enregistrer")
    ap.add_argument("--processus", type=int, default=6)
    o = ap.parse_args()
    debut = time.time()
    scenarios = [(o.annee, p, c, e, o.secondes, o.nuits) for p in o.politiques for c in o.camions for e in o.etats]
    with ProcessPoolExecutor(min(o.processus, len(scenarios))) as ex:
        resultats = list(ex.map(simuler, *zip(*scenarios)))

    for s, (df, a, b) in zip(scenarios, resultats):
        premier = df["jour"].min() + pd.Timedelta(days=1 if o.nuits else 10)
        d, x = df[df["jour"] >= premier], a[a["jour"] >= premier]
        nb = x["jour"].nunique()
        perdus = (d["departs_refuses"].sum() + d["retours_refuses"].sum()) / len(d)
        print(f"{s[1]:9s} {s[2]:2d} camions, état {s[3]:6s} : {perdus:5.2f} perdus par station et par jour ; par nuit : "
              f"{(x['velos_prevus'] != 0).sum() / nb:.0f} arrêts sur {b[:, 0].mean():.0f} possibles, "
              f"{x['velos_faits'].clip(lower=0).sum() / nb:.0f} vélos chargés sur "
              f"{x['velos_prevus'].clip(lower=0).sum() / nb:.0f} prévus, "
              f"gain prévu {b[:, 2].mean():.0f} clients (simple {b[:, 1].mean():.0f}, tous les arrêts {b[:, 3].mean():.0f})")

    if o.nuits is None:
        con = connecter()
        for table, i in (("simulation_tournees", 0), ("tournees_arrets", 1)):
            con.register("df_a_ecrire", pd.concat([r[i] for r in resultats], ignore_index=True))
            con.execute(f"CREATE TABLE IF NOT EXISTS {table} AS SELECT * FROM df_a_ecrire LIMIT 0")
            con.execute(f"""DELETE FROM {table} t WHERE year(jour) = {o.annee} AND EXISTS (
                SELECT 1 FROM df_a_ecrire d WHERE (d.politique, d.camions, d.etat) = (t.politique, t.camions, t.etat))""")
            con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM df_a_ecrire")
            con.unregister("df_a_ecrire")
        con.close()
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
