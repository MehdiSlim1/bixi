# Bilan de la couche 1 : prévision de la demande par station et par heure

Résumé factuel des résultats, pour servir de base au rapport. Le détail est dans `docs/plan_couche1.md`, les choix et leurs raisons dans `DECISIONS.md`, le code dans `scripts/04` à `scripts/19`.

## La question
Combien de vélos partiront de chaque station, et combien y arriveront, à chaque heure de demain ? La prévision est faite à minuit, pour les 24 heures qui commencent, avec les seules informations connues à ce moment, sauf une : la météo du jour est la météo observée, pas une prévision météo (voir les limites).

## La réponse en une phrase
Un modèle LightGBM fait mieux que toutes les bases simples sur Montréal 2026 (WAPE horaire, somme des écarts divisée par le total réel : 52,5 %, contre 58,6 % pour la moyenne des 7 derniers jours et 69,8 % pour la base saisonnière), mais ce qu'il a appris à Montréal ne se transfère pas à Sherbrooke : là, un modèle appris sur la seule saison locale fait nettement mieux.

## Montréal : test final unique sur 2026
Appris sur 2023-2025, testé une seule fois sur 2026 (jusqu'au 31 octobre, 5 950 101 heures). Heures d'événements exceptionnels (81 heures de station, 0,04 % des départs) écartées.

| WAPE horaire, départs | LightGBM | Base saisonnière | Base naïve |
|---|---|---|---|
| Toutes les stations | 52,5 % | 69,8 % | 76,0 % |
| Stations connues | 52,1 % | 63,2 % | 70,8 % |
| 222 stations nouvelles de 2026 | 57,2 % | 153,9 % | 142,5 % |

- **Une base plus exigeante, ajoutée après le test (script 40) :** la moyenne des 7 derniers jours à la même heure. Les deux bases du tableau s'arrêtent à fin 2025, alors que le modèle voit la demande récente. Celle-ci la voit aussi : 58,6 % d'erreur par heure et 23,0 % par jour, contre 52,5 % et 18,6 % pour le modèle. Le modèle reste meilleur tous les mois, mais son vrai apport est d'environ 6 points par heure et 4 par jour.
- Arrivées : 51,9 % (base saisonnière 69,4 %).
- MAE : 1,16 vélo par station et par heure. Additionné sur la journée, le WAPE tombe à 18,6 % (base saisonnière 40,3 %).
- Le résultat tient : 51,4 % en validation 2025, 52,5 % en test 2026.
- Un plancher existe : si les départs suivent une loi de Poisson, le hasard laisserait environ 38 à 40 % d'erreur par heure même à un modèle parfait, et environ 9 % par jour (script 40).
- Sur les stations nouvelles, les bases du tableau se trompent de plus de 140 % et le modèle de 57 %. Cet écart vient surtout des bases, qui n'ont aucun historique pour elles.

## Ce qui porte le modèle
On retire chaque groupe de variables à son tour et on mesure la hausse de l'erreur (validation 2025) : historique récent +6,4 points, calendrier +5,1, météo +2,7, station +1,2. La moyenne des départs des 7 derniers jours à la même heure porte 70 % du gain du modèle, mais elle n'est pas irremplaçable : sans elle, le calendrier et la station prennent le relais. Une deuxième année d'apprentissage n'apporte rien (2024 seule : 51,4 %, comme 2023-2024).

## Sherbrooke : le modèle se transfère-t-il ?
Sherbrooke : 25 stations, lancées le 4 juillet 2025. Méthode, mesure et règle de lecture fixées et commitées avant de regarder Sherbrooke 2026 ; mesure lancée une seule fois. À Sherbrooke, 86 % des heures n'ont aucun départ : le WAPE horaire y classe « prévoir zéro partout » devant une prévision parfaite de la moyenne. La mesure principale est donc le WAPE par station et par jour.

| Sherbrooke 2026, WAPE par station et par jour | Toute la saison |
|---|---|
| Modèle local (appris sur Sherbrooke 2025 seule) | 52,1 % |
| Modèle B (appris sur Montréal, sans coordonnées) | 80,0 % |
| Base naïve | 82,9 % |
| Base saisonnière | 89,8 % |
| Modèle B pondéré (stations de Montréal semblables à Sherbrooke favorisées) | 116,5 % |

- Montréal dégrade la prévision : +28 points pour le modèle B par rapport au modèle local (intervalle à 95 % par tirage des stations : 18 à 41 points). L'écart est net sur les mois vus et non vus de 2025.
- La pondération dégrade encore : +36 points (24 à 53).
- Pourquoi : à historique récent égal, une station de Montréal fait 1,5 à 2,4 fois plus de départs ensuite qu'une station de Sherbrooke. À Montréal, une heure chargée la semaine passée le reste ; à Sherbrooke, elle retombe. Le modèle B applique la relation de Montréal et surestime Sherbrooke de 57 % sur la saison (de 45 à 80 % selon le mois). La pondération change le poids des stations, pas cette relation.
- Effet de nouveauté : la première semaine, Sherbrooke faisait 0,154 fois la demande d'une station de Montréal, puis 0,09 à 0,10 après 6 à 8 semaines. En 2026, la demande reste environ 23 % sous la fin de 2025, pour une cause non établie.

## Limites
- Météo observée : le modèle reçoit la vraie météo du jour prévu. Avec la météo de la veille à la place, un cas pessimiste, l'erreur par jour passe de 18,6 à 26,0 % (script 40), plus que la moyenne des 7 derniers jours. Avec une vraie prévision météo, l'erreur serait sans doute entre 18,6 et 26,0 %.
- Demande censurée : une station vide ne montre pas les usagers qui renoncent. Le modèle prévoit les trajets observés, pas la demande réelle.
- Jours perdus en début et en fin de saison ; trous de 8 à 60 jours exclus.
- Le transfert n'a été testé que sur un réseau, de 25 stations. Un réseau plus grand ou plus ancien pourrait se comporter autrement ; une correction du transfert ne pourrait se mesurer honnêtement que sur un réseau jamais regardé.
- Pas d'identifiant d'usager : impossible de distinguer les curieux des usagers réguliers.

## Ce que reçoit la couche 2
Le modèle final de Montréal (`Data/modeles/lightgbm_final_departs.txt` et `..._arrivees.txt`) donne, la veille, les départs et les arrivées de chaque station pour chaque heure du lendemain : de quoi calculer le solde net attendu de chaque station et planifier le rééquilibrage.
