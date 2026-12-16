# Plan de la couche 1 : prévision de la demande

Point de départ : la table `trajets` (script 03). Réseau `montreal` pour le modèle ; `sherbrooke` gardé pour le test de transfert à la fin.
Chaque décision se prend une à la fois (options, compromis, recommandation), puis va dans `DECISIONS.md`.

## 1. Le tableau de demande (une ligne par station et par heure)
- Départs et arrivées comptés selon la colonne `anomalie` (tableau du plan de nettoyage) :
  - départs : `anomalie` NULL, `sans_fin`, `fin_sans_station` ou `plus_24h` ;
  - arrivées : `anomalie` NULL ou `plus_24h`.
- Décidé : les lignes sont les 24 heures de chaque jour actif de la station, avec 0 quand il n'y a pas de trajet. Jour actif = au moins un départ ou une arrivée comptés ; un trou de 7 jours ou moins entre deux jours actifs est comblé (voir `DECISIONS.md`).
- Script `04_demande_station_heure.py`, table `demande_station_heure`.
  - Résultat : Montréal 1 608 stations, 21,7 M lignes, 46,6 % d'heures sans départ, 2,4 départs par heure en moyenne ; Sherbrooke 29 stations, 0,2 M lignes, 86,2 % sans départ. Tous les départs (51 853 669) et arrivées (51 605 608) comptés se retrouvent dans le tableau. Le jour du passage à l'heure d'été a 23 heures.
  - Fin des données : le tableau s'arrête le 31 oct. 2026 à 23 h, jour du dernier départ. Les 350 arrivées plus tardives (trajets en cours à la fin des données) sont exclues : elles créaient des jours « actifs » sans départ possible, soit 4 224 heures de faux zéros (176 stations le 1er nov. 2026). Corrigé le 16 déc.
  - Anomalie à étudier : des pics de 280 à 354 départs en une heure à une seule station, le soir en été (`Parc Jeanne-Mance (du Parc)` le 6 août 2024 à 21 h, `Jean-Langlois / Fullum` plusieurs jeudis de juillet 2025 vers 22 h, `Parc Jean-Drapeau`). Bien plus que la capacité d'une station : probablement des événements avec dépôt et valets. Décidé : colonne `evenement` (au moins 30 et plus de 3 fois le 99e centile de la station, départs ou arrivées) : 323 heures, 99 jours, 57 stations, 0,05 % des départs ; écartées de l'apprentissage et de l'évaluation (voir `DECISIONS.md`).
    - Vérifié : les pics ne viennent pas des fusions de noms. Dans 7 pics sur 8, tous les départs de l'heure viennent d'un seul nom brut ; dans le 8e (`des Pins / Hutchison`, 27 sept. 2026), 313 des 346.
  - Fusions de noms actifs en même temps (7 jours ou plus) : 4 stations, toutes au même endroit (0 à 20 m) : `Métro St-Laurent` avec son « dépôt 2 » et sa « 2 » (2023), `Milton / Hutchison` et « (ouest) » (2025, mêmes coordonnées), `des Pins / Hutchison` et `Hutchison / des Pins` (une seule station sur la carte officielle, identifiant 324), `Parc Joseph-Robin (18e avenue / Everett)` et `8e avenue / Everett` (mêmes coordonnées, 2023). Pour la demande d'un lieu, la fusion est juste. Pour la couche 2, la capacité d'un tel lieu est la somme de ses points d'ancrage.

## 2. Évaluation
- Décidé : apprentissage 2023-2024, validation 2025 (comparer et régler), puis réapprentissage 2023-2025 et test unique sur 2026. Heures `evenement` écartées. Erreur des 222 nouvelles stations de 2026 mesurée à part.
- Décidé : WAPE (mesure principale) et MAE, départs et arrivées, toujours comparées à la base simple (moyenne historique station × jour de la semaine × heure).

## 3. Modèles
- D'abord la base simple, mesurée sur la validation 2025.
- Puis les modèles, comparés à la base sur 2025.

## Limites à reprendre dans le rapport
- Demande censurée : une station vide ne montre pas les usagers qui renoncent (voir le plan de nettoyage).
- Jours perdus en début et en fin de saison, trous de 8 à 60 jours exclus.

## À faire plus tard
- Calendrier d'événements comme variable du modèle (amélioration possible, à partir de la colonne `evenement`).
- Test de sensibilité du seuil du bouche-trou (3, 7 et 14 jours) une fois le modèle prêt.
- Test de transfert sur Sherbrooke, méthode fixée avant de regarder les résultats.
