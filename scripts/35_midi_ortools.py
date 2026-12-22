"""La tournée de midi avec OR-Tools (couche 3).

Usage (depuis le dossier BIXI), après les scripts 26 et 33 :
    .venv312\\Scripts\\python scripts\\35_midi_ortools.py 2025 --politique simple   (contrôle : redonne le script 33)
    .venv312\\Scripts\\python scripts\\35_midi_ortools.py 2025 --jours 3            (essai, rien n'est enregistré)
    .venv312\\Scripts\\python scripts\\35_midi_ortools.py 2025                      (plus de 2 h : 40 s de recherche par jour)

Question : 20 équipes la nuit + 10 à midi battent-elles encore 30 la nuit quand toutes les tournées sont
construites avec OR-Tools ? Même configuration, mêmes réglages qu'à la couche 2 (20 s de recherche par
tournée, 550 candidats). La nuit seule avec OR-Tools vient de la table `simulation_tournees` (script 26).

Trafic de jour : OR-Tools utilise l'allongement moyen des trajets de midi à 18 h, selon le jour de la semaine.
Le camion roule ensuite dans le trafic de chaque heure. Il peut donc finir un peu avant ou après 18 h ;
ces écarts sont affichés.

Sortie : table `simulation_midi_ortools` (année, station, jour).
"""
import argparse
import importlib.util
from pathlib import Path
import time

import numpy as np

_chemin = Path(__file__).resolve().parent / "31_deuxieme_tournee.py"
_spec = importlib.util.spec_from_file_location("deuxieme_tournee_31", _chemin)
m31 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m31)
m30, m26 = m31.m30, m31.m26

NUIT, JOUR, DEPART = 20, 10, 12
SECONDES = 20
MARGE = 40  # minutes de dépassement tolérées, voir plus haut


def tournees_de_nuit(nombre):
    def processus(env, reseau, plan, journal):
        donnees, courbes, solde, u, v, facteur, detour = plan
        jours, gains = donnees[1], donnees[4]
        for j in range(1, len(jours) if nombre is None else nombre + 1):
            yield env.timeout(j * m26.JOUR_S - env.now)
            reseau.avancer(env.now)
            arrets = m26.lister_arrets(reseau.stock, reseau.capacite, solde[j], courbes[j], gains[j])
            trajet = m26.matrice_minutes(arrets, u, v, facteur, detour)
            simple = m26.tournees_simples(arrets, trajet, NUIT)
            for c, route in enumerate(m26.tournees_optimisees(arrets, trajet, NUIT, SECONDES, simple)):
                if route:
                    env.process(m30.camion(env, reseau, ("nuit", jours[j]), c, route, arrets, trajet, journal))
            if j % 20 == 0:
                print(f"  {jours[j]:%Y-%m-%d} ({time.strftime('%H:%M')})", flush=True)
    return processus


def tournees_de_jour(annee, nombre, gains_plan):
    courbes, gains, solde = m31.charger_plan_jour(annee, DEPART)

    def processus(env, reseau, plan, journal):
        donnees, _, _, u, v, facteur, detour = plan
        jours = donnees[1]
        ralenti = m31.faire_ralenti(jours[0])
        for j in range(len(jours) if nombre is None else nombre + 1):
            debut = j * m26.JOUR_S + DEPART * 3600
            yield env.timeout(debut - env.now)
            reseau.avancer(env.now)
            arrets = m26.lister_arrets(reseau.stock, reseau.capacite, solde[j], courbes[j], gains[j])
            trajet = m26.matrice_minutes(arrets, u, v, facteur, detour)
            moyen = np.mean([ralenti(debut + 3600 * h) for h in range(6)])
            lent = np.ceil(10 * trajet * moyen) / 10
            simple = m26.tournees_simples(arrets, lent, JOUR)
            routes = m26.tournees_optimisees(arrets, lent, JOUR, SECONDES, simple)
            gains_plan.append([sum(arrets[k][2] for r in x for k in r) for x in (simple, routes)])
            for c, route in enumerate(routes):
                if route:
                    env.process(m30.camion(env, reseau, ("jour", jours[j]), c, route, arrets, trajet, journal,
                                           ralenti, MARGE))
    return processus


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("annee", type=int, choices=(2025, 2026))
    ap.add_argument("--politique", choices=("simple", "optimisee"), default="optimisee")
    ap.add_argument("--jours", type=int, help="essai sur les premiers jours, sans rien enregistrer")
    o = ap.parse_args()
    debut = time.time()
    if o.politique == "simple":
        m26.tournees_optimisees = lambda arrets, trajet, camions, secondes, simple: simple
    gains_plan = []
    df, a = m30.simuler(o.annee, 0, autres=[tournees_de_nuit(o.jours), tournees_de_jour(o.annee, o.jours, gains_plan)])
    if o.jours is None and o.politique == "optimisee":
        con = m26.connecter()
        df.insert(0, "annee", o.annee)
        con.register("df_a_ecrire", df)
        con.execute("CREATE TABLE IF NOT EXISTS simulation_midi_ortools AS SELECT * FROM df_a_ecrire LIMIT 0")
        con.execute(f"DELETE FROM simulation_midi_ortools WHERE annee = {o.annee}")
        con.execute("INSERT INTO simulation_midi_ortools BY NAME SELECT * FROM df_a_ecrire")
        con.close()

    j = a[(a["tournee"] == "jour") & (a["velos_prevus"] != 0)]
    fins = (j["minute"] + m26.MIN_ARRET + j["velos_faits"].abs()).groupby([j["jour"], j["camion"]]).max()
    simple, retenu = np.mean(gains_plan, axis=0)
    print(f"Plans de midi : {retenu:.0f} clients promis par jour, contre {simple:.0f} avec la règle simple")
    print(f"Fin des tournées de midi : {fins.mean():.0f} min en moyenne, {fins.max():.0f} au plus, "
          f"{100 * (fins > m26.DUREE).mean():.1f} % après 6 h, {100 * (fins > m26.DUREE + 15).mean():.1f} % après 6 h 15")
    if o.jours is None:
        d = df[df["jour"] >= f"{o.annee}-04-25"]
        con = m26.connecter()
        nuit = con.execute(
            f"""SELECT jour, sum(departs_refuses) AS dep, sum(retours_refuses) AS ret, count(*) AS n FROM simulation_tournees
                WHERE politique = '{o.politique}' AND camions = 30 AND etat = 'prevu' AND year(jour) = {o.annee}
                  AND jour >= '{o.annee}-04-25' GROUP BY jour ORDER BY jour""").df()
        con.close()
        midi = d.groupby("jour").agg(dep=("departs_refuses", "sum"), ret=("retours_refuses", "sum"), n=("jour", "size"))
        assert (midi["n"].to_numpy() == nuit["n"].to_numpy()).all(), "stations différentes"
        n, t = nuit["n"].to_numpy(), m31.tirer_blocs(len(nuit))
        for nom, x in (("30 nuit", nuit), (f"{NUIT} nuit + {JOUR} midi", midi)):
            print(f"  {nom:17s} : {x['dep'].sum() / n.sum():5.2f} départs + {x['ret'].sum() / n.sum():5.2f} retours "
                  f"= {(x['dep'] + x['ret']).sum() / n.sum():5.2f}")
        ref = (nuit["dep"] + nuit["ret"]).to_numpy()
        e = ref - (midi["dep"] + midi["ret"]).to_numpy()
        bas, haut = np.quantile(e[t].sum(axis=1) / n[t].sum(axis=1), [0.025, 0.975])
        print(f"  Gain de midi : {e.sum() / n.sum():.2f} ({bas:.2f} à {haut:.2f}), {100 * e.sum() / ref.sum():.1f} %")
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
