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

### Résultat (mesuré une fois, après le commit `b07b3cc`)
190 jours, 1 062 stations par jour. Clients perdus par station et par jour :

| Équipes | 2026 | 2025 |
|---|---|---|
| 20 la nuit | 15,58 | 16,69 |
| 30 la nuit | 11,94 | 13,32 |
| 20 la nuit + 10 à midi | **11,34** | 12,05 |
| 20 la nuit + 10 à midi, arrêts de jour de 5 minutes | 11,59 | 12,24 |

- **Confirmé** face à 30 équipes la nuit : 0,60 client de moins (0,50 à 0,72), soit 5,0 % (4,3 à 5,8), environ 640 clients par jour.
- **Mais environ deux fois moins qu'attendu** (9,6 % sur 2025, intervalle 8,9 à 10,2). L'intervalle de 2025 décrit la variation d'un jour à l'autre dans une saison, pas celle d'une année à l'autre. Les 10 dernières équipes de nuit ont été plus utiles en 2026 (3,64 clients de moins, contre 3,37) et celles de midi moins (4,24 contre 4,64) ; la cause n'est pas établie.
- Avec des arrêts de jour de 5 minutes : 2,9 % (2,2 à 3,7). Le gain reste, mais il dépend de la facilité de stationnement.
- Coût d'un client sauvé de plus, de 20 à 30 équipes : 2,00 $ à midi (2,12 $ avec des arrêts de 5 minutes), 2,33 $ la nuit. À 2 $ par client, midi est juste au seuil.
- Contrôle : la nuit seule redonne exactement les chiffres de la couche 2.
- Départs et retours séparés (regardé après la mesure) : face à 30 la nuit, midi a 1,46 retour refusé de moins (1,33 à 1,61) mais 0,86 départ refusé de plus (0,76 à 0,96). En 2025 : 2,00 de moins et 0,73 de plus. Midi reste meilleur si un retour refusé vaut au moins 0,6 départ refusé (0,86 / 1,46).

### Pourquoi un gain plus petit qu'en 2025 ? (analyse après coup, ne change pas la mesure)
- Stations ajoutées : non. Sur les stations présentes les deux années, l'écart est le même (8,9 % contre 5,0 %).
- Grèves de la STM en 2025 (juin, septembre, novembre, d'après le rapport annuel de BIXI) : pas la cause principale. L'écart existe aussi en juillet (9,7 % contre 4,3 %) et en août (9,0 % contre 4,6 %).
- Demande plus faible en 2026 (61 départs par station et par jour contre 67) : petite partie. À demande égale, l'écart reste (75 à 90 départs : 9,8 % contre 5,7 %).
- Notre parc fixe de 11 000 vélos pour plus de stations : une partie. 2025 rejoué avec autant de vélos par station qu'en 2026 (10 140) donne 8,3 % au lieu de 9,6 %.
- Initiatives de BIXI : plausible, non mesurable avec nos données. Programme de récompenses AMI BIXI élargi en 2026 et nouveaux carrefours. Les trajets faits pour ces récompenses sont dans les données : une partie du rééquilibrage de jour est donc déjà faite dans la simulation. Les camions de BIXI, eux, n'y sont pas.
- Le reste de l'écart n'est pas expliqué.

## 4. Imprévus (analyse faite après la mesure)
Script `34_imprevus.py`, table `imprevus`, environ 9 min par année. Méthode dans `DECISIONS.md`. Mis au point sur 2025, relancé sans changement sur 2026. 5 tirages au hasard avec des arrêts de jour de 3 minutes, 3 tirages pour les autres durées.

Contrôle sans imprévus, 2025 : 13,32 (30 la nuit) et 12,01 (20 + 10), contre 13,32 et 12,05 au script 33. L'écart vient du moment où un camion se vide en fin de tournée.

Gain de 20 la nuit + 10 à midi face à 30 la nuit, en clients perdus par station et par jour (intervalle à 95 %) :

| Partie fixe d'un arrêt de jour | 2025 | 2026 |
|---|---|---|
| 3 min, sans imprévus | 9,8 % | 5,0 % (script 33) |
| 3 min | 1,09 (0,97 à 1,24), 7,8 % | 0,47 (0,38 à 0,58), 3,7 % |
| 8 min | 0,49 (0,37 à 0,61), 3,5 % | −0,08 (−0,17 à 0,00), −0,7 % |
| 13 min | 0,01 (−0,10 à 0,11), 0,1 % | −0,53 (−0,60 à −0,45), −4,1 % |
| 18 min | −0,33 (−0,45 à −0,24), −2,4 % | −0,85 (−0,93 à −0,78), −6,7 % |

- **Midi résiste aux imprévus,** s'ils sont les mêmes jour et nuit : il reste meilleur les deux années.
- **Point de bascule :** environ 13 minutes fixes par arrêt de jour en 2025, 7 en 2026 (interpolation entre 3 et 8 minutes). On retient 7. À cette durée s'ajoute une minute par vélo ; les arrêts de nuit restent à 3 minutes.
- Les imprévus coûtent aussi à la nuit seule : 12,69 clients perdus en 2026 au lieu de 11,94 avec 30 équipes.
- Limites : ampleur des imprévus supposée ; un camion qui finit chargé se vide sans temps compté, jour et nuit ; absences indépendantes entre équipes.

## 5. Midi avec OR-Tools
- Script `35_midi_ortools.py`, table `simulation_midi_ortools`. Règle de lecture dans `DECISIONS.md`, écrite avant de lancer.
- Contrôle avec la règle simple, 2025 : 13,32 et 12,04, contre 13,32 et 12,05 au script 33.
- Contrôle avec la règle simple, 2026 : 11,94 et 11,35, contre 11,94 et 11,34 au script 33.
- Résultat 2025, clients perdus par station et par jour, OR-Tools partout : 12,27 avec 30 équipes la nuit (4,68 départs + 7,59 retours) ; 10,93 avec 20 la nuit + 10 à midi (6,39 + 4,54). Gain de 1,34 (IC 95 % : 1,18 à 1,54), soit 10,9 %, contre 9,6 % avec la règle simple. Midi fait mieux chaque mois, de 22 % fin avril à 8 % en octobre. Comme avec la règle simple, il évite des retours refusés mais ajoute des départs refusés.
- Durées 2025 : les tournées de midi finissent après 340 min en moyenne et 363 au plus.
- Résultat 2026, même script sans changement : 10,68 avec 30 équipes la nuit (4,93 + 5,75) ; 9,91 avec 20 la nuit + 10 à midi (6,36 + 3,56). Gain de 0,76 (IC 95 % : 0,66 à 0,89), soit 7,2 %, contre 5,0 % avec la règle simple. Midi fait mieux chaque mois. Fin des tournées de midi : 337 min en moyenne, 362 au plus.
- Coût par client sauvé de plus face à 20 la nuit (14,35), 2026 : 1,91 $ à midi, 2,31 $ la nuit. Par départ sauvé : 2,88 $ et 1,94 $.
- Règle de lecture remplie : la recommandation de midi tient aussi avec OR-Tools.

## 6. Ensuite
- Bilan fait : `docs/bilan_couche3.md`.
