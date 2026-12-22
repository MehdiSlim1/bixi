# Plan de la couche 3 : une deuxième tournée en journée

Point de départ : le planificateur et le simulateur de la couche 2, et son goulot (`docs/bilan_couche2.md`). Une fois les camions de nuit suffisants, les pertes viennent de la journée : 82 % arrivent après midi. Un replacement parfait à midi, sans limite de camions, enlèverait 33 % de ces pertes.

Question : à quelle heure faire une deuxième tournée, et combien de clients sauverait-elle avec de vrais camions ?

Chaque décision se prend une à la fois, puis va dans `DECISIONS.md`. Mise au point sur 2025 ; 2026 reste réservé à une mesure unique, avec un protocole commité avant.

## 1. Simulateur
- Décidé : camions en processus SimPy, clients rejoués par le moteur de la couche 2 (voir `DECISIONS.md`).
- Fait : script `30_simulateur.py` (SimPy 4.1.2, environnement `.venv312`). Une horloge unique en secondes pour toute la saison, un processus par camion, conservation du parc vérifiée à chaque arrêt. Environ 45 s pour une saison.
  - Contrôle, 2025, règle simple, 15 camions de nuit : 19,5351 clients perdus par station et par jour contre 19,5356 dans la couche 2. L'écart vient de l'heure des arrêts, arrondie à la seconde ici et tronquée dans le script 26 : avec le même arrondi, les deux moteurs donnent le même résultat sur les 195 333 stations-jours et les mêmes 46 101 arrêts.
  - Script 26 : chargement et règles de chargement des camions extraits en fonctions communes ; résultats inchangés (0 ligne différente).

## 2. Deuxième tournée
- Décidé : comparaison à budget égal, à 20 et à 30 équipes (voir `DECISIONS.md`). Repère, 2025, règle simple : 16,69 clients perdus par station et par jour avec 20 équipes de nuit, 13,32 avec 30.
- Décidé : départs à 9 h, 12 h, 15 h et 18 h, tournée de 6 h (voir `DECISIONS.md`). Avec 4 partages d'équipes et 2 cas « tout la nuit » : 18 scénarios.
- Décidé : vitesse de jour par heure et par jour de la semaine, d'après TomTom 2025 (voir `DECISIONS.md`). Moyenne du camion : 18 km/h de 9 h à 15 h, 16 de 12 h à 18 h, 17 de 15 h à 21 h, 20 de 18 h à minuit.
- Décidé : plan de jour avec l'état réel au départ et les prévisions de minuit, visant le milieu de la tournée (voir `DECISIONS.md`).
- Fait : script `31_deuxieme_tournee.py` (tables `simulation_deux_tournees` et `arrets_deux_tournees`, environ 8 min). Clients perdus par station et par jour, 2025 depuis le 25 avril, règle simple :

  | Équipes | Tout la nuit | 9 h | 12 h | 15 h | 18 h |
  |---|---|---|---|---|---|
  | 15 + 5 | 16,69 | 16,61 | **16,28** | 16,76 | 16,98 |
  | 10 + 10 | 16,69 | 16,69 | 16,46 | 17,39 | 17,77 |
  | 25 + 5 | 13,32 | 12,45 | 12,15 | 12,54 | 12,82 |
  | 20 + 10 | 13,32 | 12,38 | **12,05** | 12,48 | 12,90 |

  - Midi gagne dans les quatre partages. Gain face à toutes les équipes la nuit : 0,41 (0,31 à 0,53), soit 2,5 %, avec 20 équipes ; 1,28 (1,14 à 1,45), soit 9,6 %, avec 30 équipes.
  - 20 + 10 fait un peu mieux que 25 + 5 : 0,10 (0,03 à 0,17).
  - De 20 à 30 équipes, un client sauvé de plus coûte environ 1,98 $ si les 10 équipes travaillent le jour, contre 2,73 $ la nuit (900 $ par équipe).
  - Pas d'affinage autour de midi : une parabole passant par 9 h, 12 h et 15 h a son minimum vers 11 h 45, avec un gain négligeable.
- Fait : script `32_verifications_jour.py` (table `verifications_jour`), à midi :
  - vitesse fixe de 17 km/h : pertes presque identiques (−0,2 et −0,3 %) ;
  - arrêts de jour de 5 minutes : gain face à la nuit réduit à 0,17 (0,08 à 0,27) avec 20 équipes et 1,08 (0,97 à 1,22) avec 30 ;
  - vrais trajets de midi à minuit dans le plan de jour : pertes +0,7 % avec 15 + 5, −1,8 % avec 20 + 10. Prévisions refaites à midi abandonnées (voir `DECISIONS.md`).
- Constat à garder : avec 15 + 5, le plan promet 0,81 client sauvé par station et par jour, et la tournée en sauve 3,26 de plus que 15 équipes de nuit seules. Le plan ne compte que les pertes de 15 h à minuit. L'écart vient sans doute surtout des heures de midi à 15 h et des jours suivants, mais sa répartition n'est pas mesurée. Un plan qui compterait ces gains pourrait choisir de meilleurs arrêts.

## 3. Mesure unique sur 2026 : protocole
Écrit avant la mesure et commité avant de la lancer. Script `33_mesure_jour.py`, essayé sur 2025 (mêmes résultats que les scripts 31 et 32).

- **Configuration :** 20 équipes la nuit et 10 à midi, règle simple, 11 000 vélos. Aucun réglage ne change après la mesure.
- **Comparaison principale :** 30 équipes la nuit. Clients perdus par station et par jour, du 25 avril au 31 octobre 2026, intervalle à 95 % par blocs de 7 jours.
- **Confirmé** si l'intervalle du gain est entièrement au-dessus de 0. Attendu d'après 2025 : 9,6 % de pertes en moins (8,9 à 10,2). S'il contient 0, ou si le gain est négatif, on conclut que l'avantage de midi n'est pas confirmé.
- **Mesures secondaires,** annoncées d'avance : coût par client sauvé de 20 à 30 équipes, à midi et la nuit (2025 : 1,98 $ et 2,73 $) ; même configuration avec des arrêts de jour de 5 minutes.
- **Ce que 2026 a déjà montré :** les résultats de la nuit seule, avec 20 et 30 camions (couche 2, 15,58 et 11,94). Ils servent de contrôle. Aucune tournée de jour n'a été simulée sur 2026.
- **Limites connues :** trafic de 2025 (TomTom) ; pas d'imprévus au hasard ; une équipe coûte 900 $ le jour comme la nuit.
- **Une seule fois :** la table `mesure_deux_tournees` ne peut pas être remplacée par le script.

## 4. À décider ensuite
- Imprévus (arrêts plus longs, retards au hasard), comme test de solidité sur 2025.
