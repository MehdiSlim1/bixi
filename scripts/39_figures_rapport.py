"""Rapport : dessine les trois graphiques de docs/rapport.md.

Usage (depuis le dossier BIXI), après les scripts 36 à 38 :
    .venv\\Scripts\\python scripts\\39_figures_rapport.py

Sorties, dans docs/images/ (versionnées) : equipes_valeur.png, midi_quartiers.png, erreur_mois.png.
"""
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

DONNEES = "Data/powerbi"
SORTIE = Path("docs/images")
FONCE, CLAIR, ROUGE, TEXTE = "#4A5560", "#B4BAC0", "#D95F02", "#333333"
PRIX, VALEUR = 900, 2  # $ par équipe ; $ par client sauvé
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11, "text.color": TEXTE, "axes.labelcolor": TEXTE,
                     "xtick.color": TEXTE, "ytick.color": TEXTE, "axes.spines.top": False, "axes.spines.right": False})


def nombre(x, signe=False):
    return f"{x:{'+' if signe else ''},.0f}".replace(",", "\u202f").replace("-", "−")


def enregistrer(fig, nom):
    fig.savefig(SORTIE / nom, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"docs/images/{nom}")


def equipes_valeur(con):
    perdus = dict(con.sql(f"SELECT scenario_id, sum(departs_refuses + retours_refuses) / 190 FROM '{DONNEES}/clients_perdus.parquet' GROUP BY 1").fetchall())
    etapes = [("1 à 5", 1, 2, 5), ("6 à 10", 2, 3, 5), ("11 à 15", 3, 4, 5), ("16 à 20", 4, 5, 5),
              ("21 à 30,\nla nuit", 5, 6, 10), ("21 à 30,\nà midi", 5, 7, 10)]
    valeurs = [(perdus[a] - perdus[b]) * VALEUR / n for _, a, b, n in etapes]
    fig, ax = plt.subplots(figsize=(8.5, 4))
    barres = ax.bar([e[0] for e in etapes], valeurs, width=0.6, color=[FONCE if v >= PRIX else CLAIR for v in valeurs])
    for barre, v in zip(barres, valeurs):  # sous le prix, l'étiquette va dans la barre pour ne pas toucher la ligne
        ax.annotate(f"{nombre(v)} $", (barre.get_x() + barre.get_width() / 2, v), xytext=(0, 5 if v >= PRIX else -6),
                    textcoords="offset points", ha="center", va="bottom" if v >= PRIX else "top")
    ax.axhline(PRIX, color=ROUGE, linewidth=1.5, linestyle="--")
    ax.text(5.42, PRIX + 95, "prix d'une équipe :\n900 $", color=ROUGE, va="bottom", ha="left", fontsize=10)
    ax.set(xlabel="Équipes ajoutées", ylim=(0, 1700))
    ax.yaxis.set_visible(False)
    ax.spines["left"].set_visible(False)
    enregistrer(fig, "equipes_valeur.png")


def midi_quartiers(con):
    lignes = con.sql(
        f"""
        SELECT arrondissement, (sum(p) FILTER (scenario_id = 6) - sum(p) FILTER (scenario_id = 7)) / 190 AS gain
        FROM (SELECT scenario_id, station_id, departs_refuses + retours_refuses AS p FROM '{DONNEES}/clients_perdus.parquet')
        JOIN '{DONNEES}/stations.parquet' USING (station_id) GROUP BY 1 ORDER BY abs(gain) DESC LIMIT 6
        """
    ).fetchall()
    lignes.sort(key=lambda x: x[1])
    fig, ax = plt.subplots(figsize=(8.5, 3.2))
    barres = ax.barh([x[0].replace("—", ", ").replace(" - ", "–") for x in lignes], [x[1] for x in lignes], height=0.6,
                     color=[FONCE if x[1] > 0 else ROUGE for x in lignes])
    ax.bar_label(barres, [nombre(x[1], True) for x in lignes], padding=4)
    ax.axvline(0, color=TEXTE, linewidth=0.8)
    ax.set_xlim(-750, 1850)
    ax.xaxis.set_visible(False)
    ax.tick_params(axis="y", length=0)
    for c in ("left", "bottom"):
        ax.spines[c].set_visible(False)
    enregistrer(fig, "midi_quartiers.png")


def erreur_mois(con):
    lignes = con.sql(
        f"""
        SELECT nom_mois, 100 * sum(abs(reel - prevu)) / sum(reel), 100 * sum(abs(reel - prevu_simple)) / sum(reel)
        FROM '{DONNEES}/previsions_jour.parquet' WHERE mois >= 4 GROUP BY mois, nom_mois ORDER BY mois
        """
    ).fetchall()
    fig, ax = plt.subplots(figsize=(8.5, 3.4))
    for k, (nom, couleur) in enumerate((("Modèle", FONCE), ("Moyenne des années passées", CLAIR))):
        barres = ax.bar([i + (k - 0.5) * 0.38 for i in range(len(lignes))], [x[k + 1] for x in lignes], width=0.36, color=couleur, label=nom)
        ax.bar_label(barres, [f"{x[k + 1]:.0f} %" for x in lignes], padding=3, fontsize=10)
    ax.set_xticks(range(len(lignes)), [x[0] for x in lignes])
    ax.set_ylim(0, 70)
    ax.yaxis.set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.legend(frameon=False, ncols=2, loc="upper right")
    enregistrer(fig, "erreur_mois.png")


def main():
    SORTIE.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    for dessiner in (equipes_valeur, midi_quartiers, erreur_mois):
        dessiner(con)


if __name__ == "__main__":
    main()
