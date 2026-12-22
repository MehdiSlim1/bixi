"""Distances entre stations sur la grille de rues pivotée de Montréal (couche 2).

Usage (depuis le dossier BIXI), après le script 03 :
    .venv\\Scripts\\python scripts\\21_grille_distances.py

Méthode (DECISIONS.md) :
1. Coordonnées en mètres : projection locale autour du centre des stations
   (x vers l'est, y vers le nord).
2. Angle de la grille : beaucoup de stations sont aux intersections, donc le segment entre
   deux stations voisines suit souvent une rue. Pour chaque station, segments vers ses
   3 plus proches voisines (entre 80 et 500 m) ; direction dominante à 90° près, par la
   moyenne circulaire de 4 × l'angle (les quatre directions d'une grille se confondent).
3. Coordonnées pivotées (u, v) dans le repère de la grille. Distance entre deux stations :
   |Δu| + |Δv| (distance de Manhattan). Elle se calcule à la volée : on ne stocke pas les
   1,2 million de paires.

Sorties : tables `grille_parametres` et `coordonnees_grille`.
Attention : ce script recrée `grille_parametres` sans la correction routière. Toujours
relancer le script 22 ensuite (il ne refait aucun appel externe pour les paires déjà en base).
"""
import duckdb
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

BASE = "bixi.duckdb"
RESEAU = "montreal"
RAYON_TERRE = 6_371_000.0
VOISINS = 3
DISTANCE_MIN, DISTANCE_MAX = 80.0, 500.0  # en mètres : ni doublons, ni segments qui coupent un quartier


def projeter(lat, lon, lat0, lon0):
    """Projection locale en mètres (erreur négligeable à l'échelle de l'île)."""
    x = np.radians(lon - lon0) * RAYON_TERRE * np.cos(np.radians(lat0))
    y = np.radians(lat - lat0) * RAYON_TERRE
    return x, y


def pivoter(x, y, angle):
    """Coordonnées dans le repère de la grille, tourné de `angle` (radians) par rapport à l'est."""
    c, s = np.cos(angle), np.sin(angle)
    return c * x + s * y, -s * x + c * y


def distance_grille(u1, v1, u2, v2):
    return np.abs(u1 - u2) + np.abs(v1 - v2)


def estimer_angle(x, y):
    points = np.column_stack([x, y])
    arbre = cKDTree(points)
    distances, indices = arbre.query(points, k=VOISINS + 1)
    dx = x[indices[:, 1:]] - x[:, None]
    dy = y[indices[:, 1:]] - y[:, None]
    garder = (distances[:, 1:] >= DISTANCE_MIN) & (distances[:, 1:] <= DISTANCE_MAX)
    theta = np.arctan2(dy[garder], dx[garder])
    resultante = np.exp(4j * theta).mean()
    angle = np.angle(resultante) / 4
    ecart = (np.degrees(theta - angle) + 45) % 90 - 45  # écart à l'axe de grille le plus proche
    return angle, abs(resultante), ecart, garder.sum()


def main():
    con = duckdb.connect(BASE)
    st = con.sql(
        f"""
        SELECT station_id, nom, arrondissement, latitude, longitude, derniere_annee
        FROM stations WHERE reseau = '{RESEAU}' AND latitude IS NOT NULL
        """
    ).df()
    lat0, lon0 = st["latitude"].mean(), st["longitude"].mean()
    st["x_m"], st["y_m"] = projeter(st["latitude"].to_numpy(), st["longitude"].to_numpy(), lat0, lon0)

    # Angle estimé sur les stations récentes (coordonnées plus précises).
    recentes = st[st["derniere_annee"] >= 2025]
    angle, concentration, ecart, segments = estimer_angle(recentes["x_m"].to_numpy(), recentes["y_m"].to_numpy())
    print(f"Angle de la grille : {np.degrees(angle):.1f}° par rapport à l'est (à 90° près), "
          f"estimé sur {segments:,} segments entre {len(recentes):,} stations récentes")
    print(f"  concentration {concentration:.2f} (0 : aucune direction dominante, 1 : grille parfaite)")
    print(f"  segments à moins de 10° d'un axe de la grille : {100 * np.mean(np.abs(ecart) < 10):.0f} % "
          f"(22 % attendus au hasard)")

    print("\nAngle par arrondissement (au moins 40 stations récentes) :")
    lignes = []
    for arr, g in recentes.groupby("arrondissement"):
        if len(g) >= 40:
            a, c, _, n = estimer_angle(g["x_m"].to_numpy(), g["y_m"].to_numpy())
            ecart_global = (np.degrees(a - angle) + 45) % 90 - 45
            lignes.append((arr, len(g), round(np.degrees(a), 1), round(ecart_global, 1), round(c, 2)))
    print(pd.DataFrame(lignes, columns=["arrondissement", "stations", "angle", "ecart_au_global", "concentration"])
          .sort_values("ecart_au_global").to_string(index=False))

    st["u_m"], st["v_m"] = pivoter(st["x_m"].to_numpy(), st["y_m"].to_numpy(), angle)

    # Contrôle 1 : les stations d'une même grande rue doivent être alignées sur un axe.
    print("\nÉtalement des stations d'une même rue (écart-type en mètres, axe u / axe v) :")
    for rue in ["St-Denis", "St-Laurent", "Ste-Catherine", "Sherbrooke", "Rachel"]:
        g = recentes.assign(u=st["u_m"], v=st["v_m"])[recentes["nom"].str.contains(f"/ {rue}$|^{rue} /", regex=True)]
        g = g if len(g) else None
        if g is not None and len(g) >= 4:
            print(f"  {rue:14s} {len(g):3d} stations : u {g['u'].std():7.0f}   v {g['v'].std():7.0f}")

    # Contrôle 2 : rapport grille / ligne droite sur des paires de 300 m à 3 km.
    rng = np.random.default_rng(42)
    i, j = rng.integers(0, len(recentes), size=(2, 200_000))
    r = recentes.assign(u=st["u_m"], v=st["v_m"])
    droite = np.hypot(r["x_m"].to_numpy()[i] - r["x_m"].to_numpy()[j], r["y_m"].to_numpy()[i] - r["y_m"].to_numpy()[j])
    grille = distance_grille(r["u"].to_numpy()[i], r["v"].to_numpy()[i], r["u"].to_numpy()[j], r["v"].to_numpy()[j])
    garder = (droite >= 300) & (droite <= 3000)
    rapport = grille[garder] / droite[garder]
    print(f"\nRapport grille / ligne droite ({garder.sum():,} paires de 300 m à 3 km) : moyenne {rapport.mean():.3f} "
          f"(1,273 attendu si les directions sont uniformes), min {rapport.min():.3f}, max {rapport.max():.3f}")

    con.execute(
        "CREATE OR REPLACE TABLE grille_parametres AS SELECT ? AS reseau, ? AS angle_deg, ? AS lat0, ? AS lon0",
        [RESEAU, float(np.degrees(angle)), float(lat0), float(lon0)],
    )
    con.register("st_df", st[["station_id", "x_m", "y_m", "u_m", "v_m"]])
    con.execute(f"CREATE OR REPLACE TABLE coordonnees_grille AS SELECT '{RESEAU}' AS reseau, * FROM st_df")
    print(f"\nTable coordonnees_grille : {len(st):,} stations")
    con.close()


if __name__ == "__main__":
    main()
