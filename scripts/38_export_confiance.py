"""Tableau de bord, page 4 : exporte les prévisions face au réel et les intervalles du gain de midi.

Usage (depuis le dossier BIXI), après les scripts 12, 26, 31, 33 et 35 :
    .venv\\Scripts\\python scripts\\38_export_confiance.py

Le modèle final déjà appris (script 12) refait ses prévisions de 2026 : rien n'est appris ni réglé ici.
Même périmètre que le test final : Montréal, départs, 1er janvier au 31 octobre, heures d'événement écartées.

Sorties, dans Data/powerbi/ (non versionné) :
- `previsions_jour.parquet` : une ligne par station et par jour, avec les départs réels, prévus par le modèle et
  prévus par la base saisonnière, et les sommes des erreurs heure par heure (pour recalculer l'erreur horaire).
- `gains_midi.parquet`      : baisse des clients perdus avec 20 équipes la nuit + 10 à midi, face à 30 la nuit,
  avec son intervalle à 95 % (jours tirés par blocs de 7, comme au script 31).
"""
import importlib.util
from pathlib import Path
import time

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

_chemin = Path(__file__).resolve().parent / "12_test_final_2026.py"
_spec = importlib.util.spec_from_file_location("test_12", _chemin)
m12 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m12)
m08 = m12.m08

DOSSIER = Path("Data/powerbi")
MOIS = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août", "Septembre", "Octobre"]


def exporter_previsions(con):
    df = con.sql(
        f"""
        SELECT station_id, heure, departs AS reel, {", ".join(m08.VARIABLES)}
        FROM variables_modele WHERE reseau = 'montreal' AND NOT evenement AND year(heure) = {m12.TEST}
        """
    ).df()
    for col in m08.VARIABLES:
        df[col] = df[col].astype("category" if col == "arrondissement" else "float32")
    modele = lgb.Booster(model_file=str(m08.DOSSIER_MODELES / f"{m12.MODELE}_departs.txt"))
    df["prevu"] = modele.predict(df[m08.VARIABLES], num_threads=14)
    df = df[["station_id", "heure", "reel", "prevu"]].merge(
        m12.previsions_bases(con)[["station_id", "heure", "base_saisonniere_departs"]],
        on=["station_id", "heure"], validate="one_to_one")
    con.register("heures", df)
    con.execute("CREATE TEMP TABLE noms_mois AS SELECT unnest(range(1, 11))::INTEGER AS mois, unnest(?) AS nom_mois", [MOIS])
    fichier = (DOSSIER / "previsions_jour.parquet").as_posix()
    con.execute(
        f"""
        COPY (
            WITH jours AS (
                SELECT station_id, heure::DATE AS jour, count(*)::INTEGER AS heures, sum(reel)::INTEGER AS reel,
                       sum(prevu) AS prevu, sum(base_saisonniere_departs) AS prevu_simple,
                       sum(abs(reel - prevu)) AS erreur_heure, sum(abs(reel - base_saisonniere_departs)) AS erreur_heure_simple
                FROM heures GROUP BY ALL
            )
            SELECT j.*, m.mois, m.nom_mois, replace(s.arrondissement, 'LÎle-', 'L''Île-') AS arrondissement,
                   CASE WHEN isodow(jour) <= 5 THEN 'Semaine' ELSE 'Fin de semaine' END AS type_jour
            FROM jours j JOIN stations s USING (station_id) JOIN noms_mois m ON m.mois = month(jour)
            ORDER BY station_id, jour
        ) TO '{fichier}' (FORMAT parquet)
        """
    )


def controler_previsions(con):
    """Les erreurs publiées dans le bilan de la couche 1 doivent se retrouver dans le fichier."""
    fichier = (DOSSIER / "previsions_jour.parquet").as_posix()
    m = con.execute(
        f"""
        SELECT count(*), sum(heures), sum(abs(reel - prevu)) / sum(reel), sum(abs(reel - prevu_simple)) / sum(reel),
               sum(erreur_heure) / sum(reel), sum(erreur_heure_simple) / sum(reel), sum(erreur_heure) / sum(heures),
               count(*) FILTER (arrondissement IS NULL)
        FROM '{fichier}'
        """
    ).fetchall()[0]
    publie = dict(con.sql("SELECT modele, wape FROM resultats_modeles WHERE periode = 'test 2026' AND cible = 'departs' "
                          "AND groupe = 'toutes'").fetchall())
    par_jour = dict(con.sql("SELECT modele, valeur FROM resultats_transfert WHERE reseau = 'montreal' "
                            "AND mesure = 'wape_station_jour'").fetchall())
    for obtenu, attendu in ((m[2], par_jour["lightgbm_final"]), (m[3], par_jour["base_saisonniere"]),
                            (m[4], publie["lightgbm_final"]), (m[5], publie["base_saisonniere"])):
        assert abs(obtenu - attendu) < 1e-4, (obtenu, attendu)
    print(f"{fichier} : {m[0]:,} lignes, {m[1]:,} heures ; erreur par jour {100 * m[2]:.1f} % (base {100 * m[3]:.1f} %), "
          f"par heure {100 * m[4]:.1f} % (base {100 * m[5]:.1f} %), {m[6]:.2f} vélo ; {m[7]} sans arrondissement")


def exporter_gains(con):
    perdus = "sum(departs_refuses + retours_refuses)::DOUBLE"
    sources = {
        (1, "2025, simples"): ("simulation_deux_tournees", "equipes_nuit = 30 AND equipes_jour = 0",
                                        "equipes_nuit = 20 AND equipes_jour = 10 AND depart = 12", 2025),
        (2, "2026, simples (officiel)"): ("mesure_deux_tournees", "scenario = '30 nuit'",
                                                            "scenario = '20 nuit + 10 midi'", 2026),
        (3, "2025, OR-Tools"): (None, None, None, 2025),
        (4, "2026, OR-Tools"): (None, None, None, 2026),
    }
    lignes = []
    for (ordre, nom), (table, nuit, midi, annee) in sources.items():
        periode = f"year(jour) = {annee} AND jour >= '{annee}-04-25'"
        if table:
            a, b = f"FROM {table} WHERE {nuit}", f"FROM {table} WHERE {midi}"
        else:
            a = "FROM simulation_tournees WHERE politique = 'optimisee' AND camions = 30 AND etat = 'prevu' AND parc = 11000"
            b = "FROM simulation_midi_ortools WHERE true"
        x, y = (con.sql(f"SELECT jour, {perdus} AS p, count(*) AS n {s} AND {periode} GROUP BY 1 ORDER BY 1").df() for s in (a, b))
        assert len(x) > 0 and (x["n"] == y["n"]).all() and (x["jour"] == y["jour"]).all(), nom
        e, p, n = (x["p"] - y["p"]).to_numpy(), x["p"].to_numpy(), len(x)
        debuts = np.random.default_rng(0).integers(0, n - 6, (5000, n // 7 + 1))
        t = (debuts[:, :, None] + np.arange(7)).reshape(5000, -1)[:, :n]
        bas, haut = np.quantile(e[t].sum(axis=1) / p[t].sum(axis=1), [0.025, 0.975])
        lignes.append((ordre, nom, e.sum() / p.sum(), bas, haut, haut - bas))
        print(f"  {nom} : {100 * lignes[-1][2]:.1f} % ({100 * bas:.1f} à {100 * haut:.1f})")
    gains = pd.DataFrame(lignes, columns=["ordre", "mesure", "gain", "bas", "haut", "etendue"])
    for obtenu, attendu in zip(gains["gain"], (0.096, 0.050, 0.109, 0.072)):
        assert abs(obtenu - attendu) < 0.0006, (obtenu, attendu)
    con.register("gains", gains)
    con.execute(f"COPY gains TO '{(DOSSIER / 'gains_midi.parquet').as_posix()}' (FORMAT parquet)")


def main():
    debut = time.time()
    con = duckdb.connect(str(m08.BASE), read_only=True)
    exporter_gains(con)
    exporter_previsions(con)
    controler_previsions(con)
    print(f"Terminé ({time.time() - debut:.0f} s)")


if __name__ == "__main__":
    main()
