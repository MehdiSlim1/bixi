# BIXI

## Objectif
Prévoir la demande BIXI (Montréal) et proposer un meilleur rééquilibrage des vélos. Projet de portfolio : chaque choix doit pouvoir être expliqué et défendu en entretien.

## Couches, dans l'ordre
1. Nettoyage des trajets dans DuckDB
2. Couche 1 : prévision de la demande par station et par heure
3. Couche 2 : optimisation du rééquilibrage (OR-Tools)
4. Couche 3 : simulation des politiques (SimPy), avec un résultat chiffré
5. Tableau de bord Power BI
6. Rapport en structure Minto
7. Dépôt GitHub propre

Chaque couche est un livrable à elle seule. On avance étape par étape, sans parler d'échéances.

Où on en est : nettoyage terminé (scripts 01 à 03) : tables `stations` et `trajets` dans `bixi.duckdb`. Couche 1 terminée (scripts 04 à 19) : modèle LightGBM de la demande par station et par heure, test unique sur 2026, test de transfert vers Sherbrooke ; résultats dans `docs/bilan_couche1.md`, détail dans `docs/plan_couche1.md`, décisions dans `DECISIONS.md`. Couche 2 terminée (scripts 20 à 29) : inventaires cibles, simulation des nuits et tournées de camions mis au point sur 2025, mesure unique sur 2026 et analyses des coûts et du goulot faites ; résultats dans `docs/bilan_couche2.md`, détail dans `docs/plan_couche2.md`. Couche 3 terminée (scripts 30 à 35) : simulateur SimPy, tournée de jour choisie sur 2025, mesure unique sur 2026, test des imprévus et test avec OR-Tools faits ; résultats dans `docs/bilan_couche3.md`, détail dans `docs/plan_couche3.md`. Tableau de bord Power BI terminé : décisions dans `DECISIONS.md` ; les quatre pages (la demande, les équipes, le coût, « Peut-on s'y fier ? ») sont construites dans `dashboard/bixi_dashboard.pbip`, données exportées par les scripts 36 à 38. Rapport Minto terminé : `docs/rapport.md`, DMAIC en annexe C (graphiques : script 39). Vérifications finales avant publication : scripts 40 et 41. README écrit, avec les quatre pages du tableau de bord en images (`docs/images/tableau_*.png`). Les scripts 26, 27, 29 à 35 et 41 se lancent avec `.venv312\Scripts\python`.

## Faits sur les données
- Source : données ouvertes BIXI, un CSV par année dans `Data/data/` (2023 à 2026). Les archives zip sont dans `Data/data_zipped/`.
- Colonnes : `STARTSTATIONNAME`, `STARTSTATIONARRONDISSEMENT`, `STARTSTATIONLATITUDE`, `STARTSTATIONLONGITUDE`, les mêmes en `END...`, puis `STARTTIMEMS` et `ENDTIMEMS`.
- Les heures sont en millisecondes epoch UTC. On les convertit avec `to_timestamp(ms / 1000.0) AT TIME ZONE 'America/Montreal'`.
- Les stations n'ont pas d'identifiant, seulement un nom. La précision des coordonnées change selon l'année.
- Environ 0,4 à 0,5 % des trajets n'ont ni heure de fin ni station d'arrivée. En 2023, environ 6 700 trajets ont une heure de fin mais pas de station d'arrivée.
- Années partielles : 2023 commence le 12 avril, 2026 s'arrête le 31 octobre.
- Volume : 52,6 M de trajets bruts, dans la table `trajets_bruts` de `bixi.duckdb`, qu'on ne modifie jamais.

## Conventions
- Tout en français : code, commentaires, noms de tables et de colonnes créées, documents.
- Scripts numérotés dans `scripts/` (`01_...py`, `02_...py`), à lancer depuis la racine avec `.venv\Scripts\python`.
- Base : `bixi.duckdb` à la racine. Une table par étape ; les tables brutes restent intactes.
- `Data/`, `bixi.duckdb` et `.venv/` ne sont jamais versionnés.
- Python 3.15 dans `.venv`. Python 3.12 est aussi installé, en secours (OR-Tools par exemple).
- Toute décision de méthode ou de données est consignée dans `DECISIONS.md`.

## Méthode
Projet réalisé avec Claude Code. Les décisions principales et la méthode de travail sont celles de Mehdi.
