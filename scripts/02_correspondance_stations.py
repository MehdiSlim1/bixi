"""Construire la correspondance nom -> station (étape 5 du nettoyage).

Usage (depuis le dossier BIXI) :
    .venv\\Scripts\\python scripts\\02_correspondance_stations.py

Méthode (voir DECISIONS.md, regroupement des noms) : on croise le texte, le lieu
et le temps, et on vérifie avec les archives de la carte officielle. Les cas
évidents sont tranchés par des règles ; seuls les vrais cas douteux vont à la
relecture manuelle.

Entrées :
- la table `trajets_bruts` de bixi.duckdb (lecture seule) ;
- les archives de la carte dans Data/gbfs/, copiées depuis web.archive.org
  (flux https://gbfs.velobixi.com/gbfs/en/station_information.json),
  fichier station_information_AAAA-MM-JJ.json <- archive AAAAMMJJhhmmss :
    2024-09-14 <- 20240914145440    2025-05-07 <- 20250507082429
    2025-11-04 <- 20251104052722    2025-12-19 <- 20251219040025
    2026-03-24 <- 20260324042932    2026-04-27 <- 20260427143539
    2026-06-08 <- 20260608072853    2026-11-06 <- 20261106182028
    2026-12-07 <- 20261207163438
- docs/stations_a_relire.csv, s'il existe : la relecture manuelle
  (colonne `decision` : oui = même station, non = deux stations ; vide = proposition).
  Fichier au format Excel français : séparateur « ; », encodage UTF-8 avec BOM.

Sorties :
- table `correspondance_stations` (nom, station_id, nb_noms) dans bixi.duckdb ;
- table `stations_techniques` (nom) : la liste ci-dessous, lue par le script 03 ;
- docs/stations_a_relire.csv : une question par cas douteux. Les décisions déjà
  notées sont conservées d'une exécution à l'autre.
"""
from pathlib import Path
import json
import unicodedata

import duckdb
import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bixi.duckdb"
DOSSIER_GBFS = RACINE / "Data" / "gbfs"
FICHIER_RELECTURE = RACINE / "docs" / "stations_a_relire.csv"

# Règles de tri (DECISIONS.md)
DISTANCE_MAX_M = 30          # au-delà, deux noms ne sont jamais fusionnés
MEME_ANCRAGE_M = 5           # en deçà, c'est le même point d'ancrage : même station
JOURS_ENSEMBLE_JUMELLES = 7  # actifs ensemble au moins 7 jours : deux stations (jumelles)
JOURS_ENSEMBLE_MAX_RELAIS = 2  # actifs ensemble 2 jours au plus : l'un remplace l'autre
RELAIS_COURT_JOURS = 30      # relais en 30 jours au plus : renommage

# Les 15 stations techniques (DECISIONS.md) : hors de la correspondance.
STATIONS_TECHNIQUES = [
    "cyclo", "Cyclo winter station", "Cyclo Gervais",
    "Cyclo - Station de contrôle principale", "Cyclo PBSC",
    "Entrepôt - Porte Henri Julien (entrée principale)",
    "Entrepôt - Porte de Gaspé (communément entrée hiver)",
    "9599 (test cyclochrome)", "Test ECO5.1.1", "MTL-ECO4-LAB",
    "MTL-ECO4-LAB-02", "MTL-ECO4-LAB-03", "MTL-ECO5.1-LAB", "MTL-lab-20-docks",
    "8043",
]


def normaliser_nom(nom: str) -> str:
    """Clé de comparaison prudente : deux noms qui donnent la même clé
    désignent la même station (s'ils sont aussi à moins de 30 m).

    Prudente veut dire : on efface les différences d'écriture (casse, accents,
    espaces, ordre des rues), mais on garde ce qui distingue deux stations
    voisines (le contenu des parenthèses, « sud », « nord », « 2 »...).
    """
    texte = nom.lower()
    texte = unicodedata.normalize("NFKD", texte)
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    avant, _, dedans = texte.partition("(")
    dedans = " ".join(dedans.rstrip(" )").split())
    rues = sorted(" ".join(r.split()) for r in avant.split("/"))
    return " / ".join(rues) + " (" + dedans + ")"


def profil_des_noms(con) -> pd.DataFrame:
    """Une ligne par nom public : passages, position médiane, période et jours d'activité."""
    con.execute("CREATE OR REPLACE TABLE stations_techniques AS SELECT unnest(?) AS nom", [STATIONS_TECHNIQUES])
    return con.sql(
        """
        WITH passages AS (
            SELECT STARTSTATIONNAME AS nom, STARTSTATIONLATITUDE AS lat,
                   STARTSTATIONLONGITUDE AS lon, STARTTIMEMS AS t
            FROM trajets_bruts
            UNION ALL
            SELECT ENDSTATIONNAME, ENDSTATIONLATITUDE, ENDSTATIONLONGITUDE, ENDTIMEMS
            FROM trajets_bruts
        )
        SELECT nom, count(*) AS passages,
               median(lat) AS lat, median(lon) AS lon,
               min(t) AS debut_ms, max(t) AS fin_ms,
               list(DISTINCT CAST(to_timestamp(t / 1000.0) AT TIME ZONE 'America/Montreal' AS DATE)) AS jours
        FROM passages
        WHERE nom IS NOT NULL AND lat <> 0
          AND nom NOT IN (SELECT nom FROM stations_techniques)
        GROUP BY nom
        ORDER BY nom  -- ordre fixe : mêmes paires (nom_a, nom_b) à chaque exécution
        """
    ).df()


def charger_carte() -> list[dict[str, str]]:
    """Pour chaque archive de la carte : {nom: identifiant BIXI}."""
    versions = []
    for fichier in sorted(DOSSIER_GBFS.glob("station_information_*.json")):
        stations = json.loads(fichier.read_text(encoding="utf-8"))["data"]["stations"]
        versions.append({s["name"]: s["station_id"] for s in stations})
    if not versions:
        raise FileNotFoundError(f"Aucune archive de la carte dans {DOSSIER_GBFS}")
    return versions


def verdict_carte(nom_a: str, nom_b: str, versions: list[dict[str, str]]) -> str:
    """Ce que disent les archives de la carte sur deux noms.

    - 'distinctes' : les deux noms sont dans la même version avec deux identifiants ;
    - 'meme_identifiant' : les deux noms ont porté le même identifiant (renommage) ;
    - 'inconnu' : les archives ne permettent pas de trancher.
    """
    for v in versions:
        if nom_a in v and nom_b in v and v[nom_a] != v[nom_b]:
            return "distinctes"
    ids_a = {v[nom_a] for v in versions if nom_a in v}
    ids_b = {v[nom_b] for v in versions if nom_b in v}
    return "meme_identifiant" if ids_a & ids_b else "inconnu"


def paires_proches(profil: pd.DataFrame) -> pd.DataFrame:
    """Toutes les paires de noms à moins de DISTANCE_MAX_M mètres."""
    lat = np.radians(profil["lat"].to_numpy())
    lon = np.radians(profil["lon"].to_numpy())
    dlat = lat[:, None] - lat[None, :]
    dlon = lon[:, None] - lon[None, :]
    h = np.sin(dlat / 2) ** 2 + np.cos(lat[:, None]) * np.cos(lat[None, :]) * np.sin(dlon / 2) ** 2
    distance = 2 * 6_371_000 * np.arcsin(np.sqrt(h))
    i, j = np.where(np.triu(distance <= DISTANCE_MAX_M, k=1))
    a, b = profil.iloc[i].reset_index(drop=True), profil.iloc[j].reset_index(drop=True)
    ecart_ms = np.maximum(b["debut_ms"] - a["fin_ms"], a["debut_ms"] - b["fin_ms"]).clip(lower=0)

    def periode(x):
        def date(ms):
            return pd.to_datetime(ms, unit="ms", utc=True).dt.tz_convert("America/Montreal").dt.strftime("%Y-%m")
        return "de " + date(x["debut_ms"]) + " à " + date(x["fin_ms"])

    return pd.DataFrame({
        "nom_a": a["nom"], "nom_b": b["nom"],
        "passages_a": a["passages"], "passages_b": b["passages"],
        "periode_a": periode(a), "periode_b": periode(b),
        "distance_m": distance[i, j].round(0).astype(int),
        # Jours où les deux noms ont des trajets : des centaines pour des jumelles,
        # 0 à 2 quand un nom en remplace un autre (le jour du changement).
        "jours_ensemble": [len(set(x) & set(y)) for x, y in zip(a["jours"], b["jours"])],
        "ecart_jours": (ecart_ms / 86_400_000).round(0).astype(int),
        "meme_cle": a["cle"].to_numpy() == b["cle"].to_numpy(),
    })


def proposer(p, versions) -> tuple[str, str, bool]:
    """Applique les règles, dans l'ordre. Renvoie (proposition, raison, à relire ?)."""
    carte = verdict_carte(p.nom_a, p.nom_b, versions)
    relais = p.jours_ensemble <= JOURS_ENSEMBLE_MAX_RELAIS
    if carte == "distinctes":
        return "separees", "carte : deux identifiants", False
    if p.meme_cle:
        return "fusion", "même nom une fois normalisé", False
    if carte == "meme_identifiant" and relais:
        return "fusion", "carte : renommage confirmé", False
    if p.distance_m <= MEME_ANCRAGE_M:
        return "fusion", "même point d'ancrage (5 m au plus)", False
    if p.jours_ensemble >= JOURS_ENSEMBLE_JUMELLES:
        return "separees", "jumelles : actives les mêmes jours", False
    if relais and p.ecart_jours <= RELAIS_COURT_JOURS:
        return "fusion", "relais court (30 jours au plus)", False
    if relais:
        return "fusion", "relais long : à confirmer", True
    return "separees", "quelques jours ensemble : à confirmer", True


def question(p) -> str:
    """La question posée au relecteur, en clair."""
    if p.jours_ensemble <= JOURS_ENSEMBLE_MAX_RELAIS:
        temps = f"l'une prend le relais de l'autre après {p.ecart_jours} jours"
    else:
        temps = f"elles ont des trajets les mêmes jours pendant {p.jours_ensemble} jours"
    return (
        f"« {p.nom_a} » ({p.periode_a}, {p.passages_a} passages) et "
        f"« {p.nom_b} » ({p.periode_b}, {p.passages_b} passages) : "
        f"à {p.distance_m} m, {temps}. Même station ?"
    )


def regrouper(noms, fusions, separees, versions):
    """Union-find avec interdits : chaque nom reçoit l'identifiant de son groupe.

    Les fusions s'enchaînent (A = B et B = C donnent A = B = C). Pour qu'une
    chaîne ne réunisse pas deux stations distinctes, une fusion est refusée si
    elle mettrait dans le même groupe :
    - deux noms présents dans la même version de la carte (deux stations à ce moment-là) ;
    - deux noms d'une paire gardée séparée (jumelles, ou « non » à la relecture).
    Renvoie (groupes, fusions refusées).
    """
    parent = {n: n for n in noms}
    membres = {n: {n} for n in noms}
    dans_carte = {n: {k for k, v in enumerate(versions) if n in v} for n in noms}
    interdits = {frozenset(p) for p in separees}

    def racine(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    refusees = []
    for a, b in fusions:
        ra, rb = racine(a), racine(b)
        if ra == rb:
            continue
        if dans_carte[ra] & dans_carte[rb] or any(
            frozenset((x, y)) in interdits for x in membres[ra] for y in membres[rb]
        ):
            refusees.append((a, b))
            continue
        parent[ra] = rb
        membres[rb] |= membres.pop(ra)
        dans_carte[rb] |= dans_carte.pop(ra)
    # Numéro de station stable : les groupes sont rangés par leur plus petit nom.
    groupes = {}
    for n in noms:
        groupes.setdefault(racine(n), []).append(n)
    ordre = sorted(groupes.values(), key=min)
    return {n: k + 1 for k, membres_groupe in enumerate(ordre) for n in membres_groupe}, refusees


def main():
    con = duckdb.connect(BASE)
    profil = profil_des_noms(con)
    profil["cle"] = profil["nom"].map(normaliser_nom)
    versions = charger_carte()
    print(f"{len(profil)} noms publics, {len(versions)} archives de la carte")

    paires = paires_proches(profil)
    resultats = [proposer(p, versions) for p in paires.itertuples()]
    paires["proposition"] = [r[0] for r in resultats]
    paires["raison"] = [r[1] for r in resultats]
    paires["a_relire"] = [r[2] for r in resultats]

    # Relecture : une question par cas douteux ; on garde les décisions déjà notées.
    relecture = paires[paires["a_relire"]].copy()
    relecture["question"] = [question(p) for p in relecture.itertuples()]
    relecture["decision"] = ""
    if FICHIER_RELECTURE.exists():
        ancienne = pd.read_csv(FICHIER_RELECTURE, dtype=str, sep=";", encoding="utf-8-sig").fillna("")
        if "decision" in ancienne:
            # Clé sans ordre : (A, B) et (B, A) désignent la même paire.
            notees = {frozenset(k): d for k, d in zip(zip(ancienne["nom_a"], ancienne["nom_b"]), ancienne["decision"])}
            relecture["decision"] = [notees.get(frozenset(k), "") for k in zip(relecture["nom_a"], relecture["nom_b"])]
    relecture["passages"] = relecture["passages_a"] + relecture["passages_b"]
    relecture.sort_values("passages", ascending=False)[
        ["nom_a", "nom_b", "question", "proposition", "decision"]
    ].to_csv(FICHIER_RELECTURE, index=False, sep=";", encoding="utf-8-sig")

    # Fusions retenues : la décision de la relecture l'emporte sur la proposition.
    decision = dict(zip(zip(relecture["nom_a"], relecture["nom_b"]), relecture["decision"].str.strip().str.lower()))

    def retenue(p):
        d = decision.get((p.nom_a, p.nom_b), "")
        return d == "oui" if d in ("oui", "non") else p.proposition == "fusion"

    # Les fusions sûres d'abord, puis les relais les plus courts : en cas de
    # conflit dans une chaîne, c'est la fusion la plus sûre qui l'emporte.
    garder = [retenue(p) for p in paires.itertuples()]
    retenues = paires[garder].sort_values(["a_relire", "ecart_jours", "distance_m"])
    separees = paires[[not g for g in garder]]
    groupes, refusees = regrouper(
        profil["nom"].tolist(),
        list(zip(retenues["nom_a"], retenues["nom_b"])),
        list(zip(separees["nom_a"], separees["nom_b"])),
        versions,
    )

    corresp = pd.DataFrame({"nom": list(groupes), "station_id": list(groupes.values())})
    corresp["nb_noms"] = corresp.groupby("station_id")["nom"].transform("size")
    con.register("corresp_df", corresp)
    con.execute("CREATE OR REPLACE TABLE correspondance_stations AS SELECT * FROM corresp_df")
    con.close()

    print(f"{len(paires)} paires à moins de {DISTANCE_MAX_M} m :")
    print(paires.groupby(["proposition", "raison"]).size().to_string())
    print(f"\n{len(refusees)} fusions refusées dans les chaînes (elles réuniraient deux stations distinctes)")
    print(f"{corresp['station_id'].nunique()} stations pour {len(corresp)} noms")
    non_notees = (relecture["decision"].str.strip() == "").sum()
    print(f"{len(relecture)} questions dans {FICHIER_RELECTURE.relative_to(RACINE)}, dont {non_notees} sans réponse")


if __name__ == "__main__":
    main()
