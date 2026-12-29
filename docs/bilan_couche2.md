# Bilan de la couche 2 : rééquilibrage de nuit

Résumé factuel des résultats, pour servir de base au rapport. Le détail est dans `docs/plan_couche2.md`, les choix et leurs raisons dans `DECISIONS.md`, le code dans `scripts/20` à `scripts/29`.

## La question
À partir des prévisions de demain, quels vélos déplacer cette nuit, et avec quelles tournées de camions, pour que moins de clients trouvent une station vide (départ refusé) ou pleine (retour refusé) ?

## La réponse en une phrase
Avec 15 camions, les tournées planifiées à minuit évitent 36 % des clients perdus par rapport à aucune tournée sur Montréal 2026 (intervalle à 95 % : 34 à 38 %), un résultat mesuré une seule fois et proche de celui de 2025 (35 %).

## La méthode
1. **Cibles.** Pour chaque station et chaque jour, une courbe donne les clients perdus attendus selon le nombre de vélos à 5 h, à partir des prévisions de la couche 1.
2. **Tournées.** À minuit, avec les seules informations connues à ce moment, on choisit les arrêts qui évitent le plus de clients perdus, puis les trajets des camions : avec une règle simple (meilleur gain par minute) ou avec OR-Tools.
3. **Simulation.** Les vrais trajets sont rejoués nuit après nuit, avec un parc fixe de 11 000 vélos. Un départ d'une station vide est perdu ; un vélo refusé va à la station libre la plus proche.

Camions : 40 vélos, de minuit à 6 h, 3 minutes par arrêt et 1 minute par vélo, 25 km/h. Réglages choisis sur 2025, protocole écrit avant la mesure sur 2026.

## Montréal : mesure finale unique sur 2026
Du 25 avril au 31 octobre (190 jours), clients perdus par station et par jour :

| Camions | Règle simple | OR-Tools | Baisse avec OR-Tools |
|---|---|---|---|
| Aucun | 27,56 | 27,56 | |
| 5 | 24,77 | 24,58 | 10,8 % |
| 10 | 21,53 | 21,15 | 23,2 % |
| **15** | **18,38** | **17,63** | **36,0 %** |
| 20 | 15,58 | 14,35 | 47,9 % |
| 30 | 11,94 | 10,68 | 61,3 % |
| Sans limite (replacement parfait) | 9,46 | 9,46 | 65,7 % |

- L'essentiel du gain vient de savoir où déplacer les vélos : la règle simple atteint déjà 33,3 % à 15 camions. OR-Tools perd 4,1 % de clients de moins qu'elle, fait mieux 99 % des jours et roule 17 % de moins (394 km par nuit contre 474).
- Le résultat tient quand on change les hypothèses (2025, règle simple, 15 camions) : baisse de 31 à 33 % avec 10 000 ou 12 600 vélos, et de 35 % en comptant double un retour refusé.

## Combien de camions ?
Un camion coûte environ 900 $ par nuit avec deux personnes, ou 500 $ avec une seule. Ce sont des estimations : BIXI ne publie pas ce coût.

- À 900 $, chaque client sauvé en plus coûte de 1,20 à 1,43 $ jusqu'à 20 camions, puis 2,31 $ de 20 à 30 (2026, OR-Tools).
- Si un client sauvé vaut 2 $, le revenu moyen par trajet de BIXI en 2024, environ 20 camions se justifient. À 500 $ par camion, 30 se justifient.
- En comptant seulement les départs, il faudrait 2,09 $ par départ pour justifier les camions à 900 $. Le rééquilibrage se défend donc comme un service, pas clairement par ses seuls revenus.

## Qu'est-ce qui limite le système ?
On desserre une seule contrainte à la fois (2025, règle simple), et on mesure la baisse des clients perdus :

| Contrainte desserrée | Depuis 15 camions | Depuis le replacement parfait |
|---|---|---|
| 30 camions | 31,8 % | |
| Replacement parfait à midi | | 33,1 % |
| 20 % de places en plus | 7,4 % | 30,2 % |
| Prévision parfaite | 1,4 % | 8,9 % |
| 12 600 vélos | −4,0 % (pire) | −2,3 % (pire) |

- Avec 15 camions, le goulot est le temps des camions. Améliorer la prévision ou ajouter des vélos n'aiderait presque pas, ou nuirait.
- **Le modèle de la couche 1 aide peu les tournées** (scripts 40 et 41, ajoutés après les mesures). Avec la règle simple, on remplace seulement ses prévisions par la moyenne des 7 derniers jours à la même heure. Clients perdus par station et par jour :

| Camions | 2025, modèle | 2025, moyenne 7 jours | 2026, modèle | 2026, moyenne 7 jours | Baisse grâce au modèle, 2025 / 2026 |
|---|---|---|---|---|---|
| 15 | 19,54 | 19,58 | 18,38 | 18,47 | 0,2 % / 0,5 % |
| 20 | 16,69 | 16,85 | 15,58 | 15,80 | 0,9 % / 1,4 % |
| 30 | 13,32 | 13,60 | 11,94 | 12,28 | 2,0 % / 2,7 % |

- Une fois les camions réglés, le goulot est la journée : 82 % des pertes restantes arrivent après midi, avec un sommet de 17 h à 23 h, et 67 % des retours refusés sont à Ville-Marie.

## Limites
- **Point de comparaison :** « aucune tournée » n'est pas la situation actuelle de BIXI. Les trajets rejoués ont été rendus possibles par son vrai rééquilibrage. Les 36 % ne sont pas un gain par rapport à BIXI.
- **Demande :** on rejoue les trajets observés. Les clients qui ont renoncé n'y sont pas.
- **Inventaires :** aucun n'est observé. L'état des stations est simulé et le parc de 11 000 vélos est une hypothèse, gardée en 2026 malgré 8 % de stations ouvertes en plus.
- **Camions :** moyens en partie supposés, pas de trajet depuis un dépôt, ponts ignorés dans les distances.
- **Intervalles :** ils couvrent la variation d'un jour à l'autre, pas les hypothèses.
- **2026 :** aucun réglage n'y a été choisi, mais une mesure exploratoire de l'été 2026 avait appuyé le choix de commencer par la nuit.
- **Vélos électriques :** le type de vélo n'est pas dans les données. Avec lui, on pourrait placer d'abord les électriques, qui rapportent plus.

## Piste à débattre : mesurer la demande perdue
Idée de Mehdi : un bouton dans l'application, « je n'ai pas trouvé de vélo ici » (et « pas de place pour le rendre »).

- **Pourquoi :** les trajets ne montrent que les clients servis. Une station souvent vide paraît donc peu demandée, reçoit moins de vélos et reste vide. Le signalement donnerait un indice de la demande que les données ouvertes ne contiennent pas.
- **Limites :** peu de clients cliqueront, et pas au hasard. Le nombre de signalements ne se lit pas comme une demande ; il faudrait le calibrer, par exemple sur les stations restées pleines de vélos. Les ouvertures de l'application près d'une station vide seraient un signal complémentaire, sans effort du client.
- **Non mesuré ici :** le faible gain d'une prévision parfaite (1,4 % avec 15 camions) porte sur les trajets observés. Il ne dit rien de la valeur de cette demande cachée.

## Ce que reçoit la couche 3
Un planificateur de tournées et un simulateur du réseau, à appeler à n'importe quelle heure, et une question précise : à quelle heure faire une deuxième tournée, et combien de clients sauverait-elle avec de vrais camions ? Le replacement parfait à midi donne un repère de 33 %, sans limite de camions.
