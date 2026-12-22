"""Imprévus : la tournée de midi résiste-t-elle aux retards et aux absences ? (couche 3)

Usage (depuis le dossier BIXI), après le script 33 :
    .venv312\\Scripts\\python scripts\\34_imprevus.py 2025 --controle   (sans imprévus : doit redonner le script 33)
    .venv312\\Scripts\\python scripts\\34_imprevus.py 2025              (mise au point)
    .venv312\\Scripts\\python scripts\\34_imprevus.py 2026              (même test, sans rien changer)

Méthode (DECISIONS.md) : configuration déjà retenue, 20 équipes la nuit + 10 à midi, face à 30 la nuit.
- chaque trajet et chaque arrêt dure sa durée prévue × un facteur au hasard (log-normal, moyenne 1) ;
- chaque équipe est absente 5 fois sur 100 ; on le sait au départ, le plan compte les équipes présentes ;
- un camion en retard saute les arrêts qu'il n'a plus le temps de faire. Il garde de quoi se vider ;
- mêmes imprévus jour et nuit, puis arrêts de jour de plus en plus longs (partie fixe, en plus d'une
  minute par vélo ; le plan connaît cette durée), jusqu'à ce que midi ne batte plus la nuit.
Les deux politiques reçoivent les mêmes absences la nuit pour un même tirage.

Sortie : table `imprevus` (année, scénario, tirage, jour).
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
ABSENCE = 0.05
DISPERSION = 0.4  # écart-type du logarithme du facteur de durée
MIN_ARRET = m26.MIN_ARRET
# (équipes la nuit, équipes à midi, minutes fixes par arrêt de jour) : nombre de tirages
SCENARIOS = {(30, 0, 3): 5, (20, 10, 3): 5, (20, 10, 8): 3, (20, 10, 13): 3, (20, 10, 18): 3}


def camion(env, reseau, etiquette, c, route, arrets, trajet, journal, ralenti, arret, facteur, fins):
    """Un camion suit sa route avec des durées au hasard et saute ce qu'il n'a plus le temps de faire."""
    debut, charge, ici, rang = env.now, 0, None, 0
    for k in route:
        s, prevus, gain = arrets[k]
        lent = ralenti(env.now)
        minutes = 0 if ici is None else np.ceil(10 * trajet[ici, k] * lent) / 10
        velos = prevus if prevus > 0 else -min(-prevus, charge)
        if not velos:
            continue  # rien à déposer : le chargement prévu avant n'a pas eu lieu
        # Même règle qu'à la planification, avec les durées moyennes.
        fin = (env.now - debut) / 60 + minutes + arret + abs(velos)
        reserve = 2 * arret + 5 * lent + charge + velos if velos > 0 else 0
        if ici is not None and round(fin + reserve, 1) > m26.DUREE + (1 if facteur else m31.MARGE):
            continue
        yield env.timeout(round(60 * minutes * (facteur() if facteur else 1)))
        reseau.avancer(env.now)
        fait = m26.velos_possibles(reseau, s, prevus, charge)
        reseau.stock[s] -= fait
        charge += fait
        reseau.dans_camions += fait
        journal.append((*etiquette, c, rang, s, (env.now - debut) / 60, prevus, fait, gain))
        yield env.timeout(round(60 * (arret + abs(fait)) * (facteur() if facteur else 1)))
        ici, rang = k, rang + 1
    fins.append((env.now - debut) / 60)
    if charge:
        # Camion pas vide à la fin : dépôt aux places libres les plus proches.
        reseau.avancer(env.now)
        for v, pris in m26.vider_camion(reseau, arrets[ici][0], charge):
            journal.append((*etiquette, c, rang, v, (env.now - debut) / 60, 0, -pris, 0.0))
            reseau.dans_camions -= pris
    assert sum(reseau.stock) + reseau.dans_camions + len(reseau.en_route) == reseau.parc, "parc non conservé"


def faire_tournees(annee, nom, equipes, arret, tirage, fins):
    """Processus d'une tournée quotidienne, `nuit` ou `jour`. tirage None : aucun imprévu."""
    plan_jour = m31.charger_plan_jour(annee, DEPART) if nom == "jour" else None
    graine = 0 if nom == "nuit" else 1

    def tournees(env, reseau, plan, journal):
        donnees, courbes, solde, u, v, facteur_route, detour = plan
        jours, gains = donnees[1], donnees[4]
        ralenti = lambda seconde: 1
        if plan_jour:
            courbes, gains, solde = plan_jour
            ralenti = m31.faire_ralenti(jours[0])
        for j in range(0 if plan_jour else 1, len(jours)):
            debut = j * m26.JOUR_S + (DEPART * 3600 if plan_jour else 0)
            yield env.timeout(debut - env.now)
            presentes = equipes
            if tirage is not None:
                absents = np.random.default_rng([tirage, graine, j]).random(30)[:equipes] < ABSENCE
                presentes = int(equipes - absents.sum())
            reseau.avancer(env.now)
            arrets = m26.lister_arrets(reseau.stock, reseau.capacite, solde[j], courbes[j], gains[j])
            trajet = m26.matrice_minutes(arrets, u, v, facteur_route, detour)
            routes = m26.tournees_simples(arrets, trajet, presentes, lambda minute: ralenti(debut + 60 * minute), arret)
            for c, route in enumerate(routes):
                facteur = None
                if tirage is not None:
                    hasard = np.random.default_rng([tirage, graine, j, c])
                    facteur = lambda h=hasard: h.lognormal(-DISPERSION ** 2 / 2, DISPERSION)
                if route:
                    env.process(camion(env, reseau, (nom, jours[j]), c, route, arrets, trajet, journal, ralenti,
                                       arret, facteur, fins))
    return tournees


def lancer(annee, scenario, tirage):
    nuit, jour, arret = scenario
    fins = []  # durée réelle de chaque tournée, en minutes
    autres = [faire_tournees(annee, "nuit", nuit, MIN_ARRET, tirage, fins)]
    if jour:
        autres.append(faire_tournees(annee, "jour", jour, arret, tirage, fins))
    df, a = m30.simuler(annee, 0, autres=autres)
    df = df.assign(perdus=df["departs_refuses"] + df["retours_refuses"]).groupby("jour")["perdus"]
    df = df.agg(perdus="sum", stations="size").reset_index()
    arrets = a[a["velos_prevus"] != 0].groupby("tournee").size() / df["jour"].nunique()
    df = df.assign(annee=annee, equipes_nuit=nuit, equipes_jour=jour, arret_jour=arret, tirage=-1 if tirage is None else tirage)
    return df[df["jour"] >= f"{annee}-04-25"], arrets.round().astype(int).to_dict(), float((np.array(fins) > m26.DUREE + 15).mean())


def comparer(a, b):
    """Gain moyen de b face à a (tirages appariés) et intervalle à 95 % par blocs de jours."""
    t = sorted(set(a["tirage"]) & set(b["tirage"]))
    x, y = (d[d["tirage"].isin(t)].groupby("jour")["perdus"].mean().to_numpy() for d in (a, b))
    n = a[a["tirage"] == t[0]].sort_values("jour")["stations"].to_numpy()
    e, b7 = x - y, m31.tirer_blocs(len(n))
    bas, haut = np.quantile(e[b7].sum(axis=1) / n[b7].sum(axis=1), [0.025, 0.975])
    par_tirage = [(a[a["tirage"] == i]["perdus"].sum() - b[b["tirage"] == i]["perdus"].sum()) / n.sum() for i in t]
    return e.sum() / n.sum(), bas, haut, 100 * e.sum() / x.sum(), min(par_tirage), max(par_tirage)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("annee", type=int, choices=(2025, 2026))
    ap.add_argument("--controle", action="store_true", help="sans imprévus, rien n'est enregistré")
    o = ap.parse_args()
    debut = time.time()
    if o.controle:
        taches = [((30, 0, 3), None), ((20, 10, 3), None), ((20, 10, 5), None)]
    else:
        taches = [(s, t) for s, n in SCENARIOS.items() for t in range(n)]
    with ProcessPoolExecutor(6) as ex:
        resultats = list(ex.map(lancer, [o.annee] * len(taches), *zip(*taches)))
    df = pd.concat([r[0] for r in resultats], ignore_index=True)
    if not o.controle:
        con = m26.connecter()
        con.register("df_a_ecrire", df)
        con.execute("CREATE TABLE IF NOT EXISTS imprevus AS SELECT * FROM df_a_ecrire LIMIT 0")
        con.execute(f"DELETE FROM imprevus WHERE annee = {o.annee}")
        con.execute("INSERT INTO imprevus BY NAME SELECT * FROM df_a_ecrire")
        con.close()

    print(f"{o.annee}, clients perdus par station et par jour ; gain face à 30 équipes la nuit")
    groupes = {s: df[(df["equipes_nuit"] == s[0]) & (df["arret_jour"] == s[2])] for s in dict(taches)}
    nuit = groupes[30, 0, 3]
    seuils = []
    for s, d in groupes.items():
        _, arrets, retards = resultats[[t[0] for t in taches].index(s)]
        ligne = f"  {s[0]} nuit + {s[1]:2d} midi, arrêts de jour {s[2]:2d} min : {d['perdus'].sum() / d['stations'].sum():5.2f}"
        if s[1]:
            g, bas, haut, pct, mini, maxi = comparer(nuit, d)
            seuils.append((s[2], g))
            ligne += f" ; gain {g:5.2f} ({bas:.2f} à {haut:.2f}), {pct:.1f} % ; selon le tirage {mini:.2f} à {maxi:.2f}"
        print(ligne + f" ; arrêts par jour {arrets} ; équipes finissant plus de 15 min en retard {100 * retards:.1f} %")
    for (a, x), (b, y) in zip(seuils, seuils[1:]):
        if x > 0 >= y:
            print(f"Point de bascule : environ {a + (b - a) * x / (x - y):.0f} minutes fixes par arrêt de jour")
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
