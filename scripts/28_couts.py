"""Coût des camions : ce que coûte chaque client sauvé, et combien de camions se justifient (couche 2).

Usage (depuis le dossier BIXI), après les scripts 25 et 26 pour 2025 et 2026 :
    .venv\\Scripts\\python scripts\\28_couts.py

Méthode (DECISIONS.md) :
- un camion coûte 900 $ par nuit (deux personnes) ; variante à 500 $ (une seule) ;
- clients sauvés = clients perdus sans tournée moins clients perdus avec les tournées ;
- coût marginal = coût des camions ajoutés / clients sauvés en plus, d'un palier au suivant,
  avec un intervalle à 95 % par blocs de 7 jours ;
- seuils : pour chaque valeur d'un client sauvé, on retient le palier au meilleur bilan
  (valeur des clients sauvés - coût). La valeur est laissée au décideur ; repère de 2 $, le
  revenu moyen par trajet de BIXI en 2024 ;
- deux lectures : tous les clients (départs et retours), ou les départs seuls, car un retour
  refusé n'est pas une vente perdue.

Seuls 5, 10, 15, 20 et 30 camions ont été simulés : les seuils sont donc approximatifs.
La référence `aucune tournée` n'est pas la situation actuelle de BIXI.

Sorties : tables `couts_camions` (un palier par ligne) et `couts_seuils`, refaites à chaque fois.
"""
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent.parent / "bixi.duckdb"
PREMIER = {2025: "2025-04-25", 2026: "2026-04-25"}  # fin de la mise en route (script 25)
COUTS = [900, 500]  # $ par camion et par nuit
LECTURES = ["tous", "departs"]
PARC = 11_000
BLOC, TIRAGES = 7, 5000


def charger(con, annee):
    """Clients perdus par jour : dictionnaires {(politique, camions): tableau de jours}, par lecture."""
    df = con.execute(
        f"""
        WITH u AS (
            SELECT politique, 0 AS camions, jour, departs_refuses, retours_refuses
            FROM simulation_station_jour WHERE politique = 'aucune' AND depart = 'optimal'
            UNION ALL
            SELECT politique, camions, jour, departs_refuses, retours_refuses
            FROM simulation_tournees WHERE etat = 'prevu' AND parc = {PARC})
        SELECT politique, camions, jour, sum(departs_refuses)::DOUBLE AS departs,
               sum(departs_refuses + retours_refuses)::DOUBLE AS tous
        FROM u WHERE year(jour) = {annee} AND jour >= '{PREMIER[annee]}' GROUP BY ALL ORDER BY jour
        """
    ).df()
    groupes = {cle: g for cle, g in df.groupby(["politique", "camions"])}
    jours = groupes[("aucune", 0)]["jour"].to_numpy()
    assert all(np.array_equal(g["jour"], jours) for g in groupes.values()), "jours différents selon les scénarios"
    return {l: {cle: g[l].to_numpy() for cle, g in groupes.items()} for l in LECTURES}, len(jours)


def tirer_jours(n):
    """Jours tirés par blocs de 7, pour garder la ressemblance entre jours voisins."""
    debuts = np.random.default_rng(0).integers(0, n - BLOC + 1, (TIRAGES, n // BLOC + 1))
    return (debuts[:, :, None] + np.arange(BLOC)).reshape(TIRAGES, -1)[:, :n]


def seuils(paliers, sauves, cout):
    """Paliers retenus quand la valeur d'un client augmente : [(valeur minimale, camions)]."""
    retenus, i = [(0.0, 0)], 0
    while i < len(paliers) - 1:
        # Prochain palier : celui qui devient rentable à la plus petite valeur (le plus grand si égalité).
        valeurs = [(cout * (paliers[k] - paliers[i]) / (sauves[k] - sauves[i]), -k)
                   for k in range(i + 1, len(paliers)) if sauves[k] > sauves[i]]
        if not valeurs:
            break
        valeur, k = min(valeurs)
        i = -k
        retenus.append((valeur, paliers[i]))
    return retenus


def tester_seuils():
    """Compare `seuils` au meilleur bilan calculé directement, sur des cas tirés au hasard."""
    alea = np.random.default_rng(1)
    paliers = [0, 5, 10, 15, 20, 30]
    for _ in range(200):
        sauves = np.concatenate([[0], alea.uniform(100, 5000, 5).cumsum()])
        retenus = seuils(paliers, sauves, 900)
        for v in alea.uniform(0, 10, 20):
            direct = paliers[int(np.argmax(v * sauves - 900 * np.array(paliers)))]
            assert direct == [c for s, c in retenus if s <= v][-1], "seuils faux"


def main():
    tester_seuils()
    con = duckdb.connect(BASE)
    lignes, lignes_seuils = [], []
    for annee in PREMIER:
        perdus, n = charger(con, annee)
        tirages = tirer_jours(n)
        for politique in ("optimisee", "simple"):
            for lecture in LECTURES:
                p = perdus[lecture]
                paliers = [0] + sorted(c for (pol, c) in p if pol == politique)
                sauves = [p[("aucune", 0)] - p[("aucune", 0) if c == 0 else (politique, c)] for c in paliers]
                for avant, apres, a, b in zip(paliers, paliers[1:], sauves, sauves[1:]):
                    plus = (b - a)[tirages].mean(axis=1)
                    assert plus.min() > 0, "palier sans gain"
                    for cout in COUTS:
                        bas, haut = np.quantile(cout * (apres - avant) / plus, [0.025, 0.975])
                        lignes.append((annee, politique, lecture, cout, avant, apres, b.mean(),
                                       cout * apres / b.mean(), (b - a).mean() / (apres - avant),
                                       cout * (apres - avant) / (b - a).mean(), bas, haut))
                for cout in COUTS:
                    for valeur, c in seuils(paliers, [s.mean() for s in sauves], cout):
                        lignes_seuils.append((annee, politique, lecture, cout, valeur, c))

    df = pd.DataFrame(lignes, columns=["annee", "politique", "lecture", "cout_camion", "camions_avant", "camions",
                                       "sauves_jour", "cout_moyen", "sauves_par_camion_ajoute", "cout_marginal",
                                       "marginal_bas", "marginal_haut"])
    ds = pd.DataFrame(lignes_seuils, columns=["annee", "politique", "lecture", "cout_camion", "valeur_min", "camions"])
    for table, d in (("couts_camions", df), ("couts_seuils", ds)):
        con.register("df_a_ecrire", d)
        con.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM df_a_ecrire")
        con.unregister("df_a_ecrire")
    con.close()

    pd.set_option("display.width", 200)
    for annee in (2026, 2025):
        print(f"\n{annee}, OR-Tools : coût par client sauvé ($)")
        d = df[(df["annee"] == annee) & (df["politique"] == "optimisee")]
        print(d.drop(columns=["annee", "politique"]).round(2).to_string(index=False))
    print("\nSeuils : à partir de cette valeur d'un client sauvé ($), nombre de camions au meilleur bilan")
    for cle, g in ds.groupby(["annee", "politique", "lecture", "cout_camion"]):
        print(f"  {cle} : " + " ; ".join(f"{v:.2f} $ -> {c}" for v, c in zip(g["valeur_min"], g["camions"])))


if __name__ == "__main__":
    main()
