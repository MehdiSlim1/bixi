# Combien d'équipes pour rééquilibrer BIXI, et quand ?

## L'essentiel

BIXI compte près de 1 100 stations, mais les vélos ne restent pas là où on en a besoin. Les clients les prennent à une station et les laissent à une autre, où la demande du lendemain est parfois faible. Si personne ne les déplace, des stations se vident, d'autres se remplissent, et des clients repartent sans vélo ou ne trouvent pas de place. Combien d'équipes faut-il envoyer, et à quel moment ?

**Ma recommandation : d'abord 20 équipes la nuit. Ensuite, 10 à midi, mais seulement si les arrêts sont courts et si éviter les stations pleines compte pour BIXI.**

Elle vient d'une simulation qui rejoue les vrais trajets du 25 avril au 31 octobre 2026 :

| Équipes | Clients perdus par jour | Baisse par rapport à aucune équipe |
|---|---|---|
| Aucune | 29 262 | |
| **20 la nuit** | **15 235** | **47,9 %** |
| 30 la nuit | 11 338 | 61,3 % |
| 20 la nuit + 10 à midi | 10 527 | 64,0 % |

Une équipe, c'est un camion de 40 vélos pendant 6 heures. Un « client perdu » est un départ refusé, parce que la station est vide, ou un retour refusé, parce qu'elle est pleine. Dans ce second cas, le client doit rendre son vélo à une autre station : il est dérangé plutôt que perdu.

Ces chiffres comparent des scénarios entre eux. Ils ne mesurent pas un gain par rapport à BIXI, dont les vraies tournées ne sont pas publiques.

## 1. Vingt équipes la nuit valent leur prix

Il faut ajouter une équipe tant qu'elle vaut plus qu'elle ne coûte. J'estime le prix d'une équipe à 900 $ par jour, et je donne une valeur de 2 $ à chaque client sauvé, soit le revenu moyen par trajet de BIXI en 2024.

**Valeur quotidienne de chaque équipe ajoutée**

![Chaque équipe vaut de 1 262 à 1 495 $ jusqu'à la 20e. De la 21e à la 30e, elle vaut 779 $ la nuit et 942 $ à midi, pour un prix de 900 $.](images/equipes_valeur.png)

Jusqu'à la 20e, chaque équipe vaut nettement plus que son prix. Les 10 suivantes, si elles travaillent aussi la nuit, ne le valent plus : les arrêts les plus utiles sont déjà faits.

**Pourquoi des équipes, plutôt que de meilleures prévisions ou plus de vélos ?** Parce que c'est le temps des camions qui limite le système. En partant de 15 équipes, sur la saison 2025 :

| Changement testé | Effet sur les clients perdus |
|---|---|
| Doubler les équipes | −31,8 % |
| Ajouter 20 % de places dans les stations | −7,4 % |
| Prévoir la demande sans aucune erreur | −1,4 % |
| Passer de 11 000 à 12 600 vélos | +4,0 % |

**Mon modèle de prévision aide donc peu les tournées.** Si on les planifie avec la simple moyenne des 7 derniers jours, 2026 donne presque le même résultat : le modèle évite 0,5 % des clients perdus avec 15 équipes, 1,4 % avec 20 et 2,7 % avec 30. Il compte un peu plus quand les camions limitent moins. Pour décider où envoyer 15 ou 20 équipes, cette moyenne suffit presque. Ce tableau et ce test utilisent des tournées simples, sans OR-Tools.

**La limite de ce calcul :** les 2 $ par client ne sont pas tous de l'argent encaissé. Un retour sauvé évite un désagrément, pas une perte de revenu. Si BIXI ne lui donne aucune valeur, 20 équipes ne couvrent pas leur prix. Le rééquilibrage se défend donc comme un service aux clients, pas par ses seuls revenus.

## 2. Au-delà, midi vaut mieux que la nuit, à deux conditions

Même si chaque station est bien préparée au petit matin, la demande de la matinée envoie des vélos partout. L'après-midi, ils ne sont plus forcément là où il en faut. En 2025, même avec une nuit parfaite, 82 % des clients encore perdus l'étaient après midi. Une équipe de nuit n'y peut rien ; une équipe de midi, oui.

À budget égal, 20 équipes la nuit et 10 à midi perdent **5,0 % de clients de moins** que 30 équipes la nuit (intervalle à 95 % : 4,3 à 5,8 %). C'est la mesure officielle, faite avec des tournées simples. Refait avec les tournées optimisées du tableau ci-dessus, le test donne 7,2 % (6,1 à 8,3 %). En 2025, le gain était plus grand : 9,6 % et 10,9 %.

Le gain vient des stations pleines, surtout au centre-ville. En échange, un peu plus de stations restent vides ailleurs.

**Clients sauvés par jour quand 10 équipes passent de la nuit à midi, dans les six arrondissements où l'effet est le plus grand**

![Ville-Marie gagne 1 583 clients par jour, Le Sud-Ouest 425 et Mercier–Hochelaga-Maisonneuve 155. Villeray en perd 215, Le Plateau 311 et Rosemont 472.](images/midi_quartiers.png)

Midi ne bat donc la nuit qu'à deux conditions :

1. **Les arrêts sont courts :** moins d'environ 7 minutes, sans compter le chargement des vélos. J'ai supposé 3 minutes.
2. **Les stations pleines comptent :** éviter un retour refusé doit valoir au moins 65 % d'un départ refusé.

Chaque seuil suppose que l'autre condition est pleinement remplie.

**Battre la nuit ne suffit pas : il faut aussi valoir son prix.** Avec des arrêts de 3 minutes et un retour qui compte autant qu'un départ, une équipe de midi vaut 942 $, pour un prix de 900 $. La marge est mince :

- si un retour vaut moins d'environ 87 % d'un départ, elle passe sous 900 $ ; à 65 %, elle ne vaut plus que 831 $, comme une équipe de nuit de plus ;
- si l'arrêt dure 5 minutes au lieu de 3, elle perd environ 50 $ (mesuré avec les tournées simples), et passe aussi sous 900 $.

C'est une seconde étape à tester, pas une évidence.

## 3. Ce qu'on peut croire, et ce qu'on ne sait pas

**Les prévisions tiennent sur une année nouvelle.** Le modèle a appris sur 2023 à 2025, puis je l'ai testé une seule fois sur 2026. Par station et par jour, il se trompe de 18,6 %. Pour comparer, j'ai deux prévisions simples :

| Prévision | Erreur par station et par jour, 2026 |
|---|---|
| **Modèle** | **18,6 %** |
| Moyenne des 7 derniers jours, à la même heure | 23,0 % |
| Moyenne des années passées, pour le même mois, le même jour de la semaine et la même heure | 40,3 % |

La deuxième est la plus juste pour juger le modèle, car elle voit comme lui la demande récente. Je l'ai ajoutée après le test, sans rien changer au modèle. Il fait mieux que les deux tous les mois.

**Erreur par station et par jour, d'avril à octobre 2026**

![D'avril à octobre, l'erreur du modèle va de 17 à 25 % selon le mois, celle de la moyenne des années passées de 36 à 59 %.](images/erreur_mois.png)

De janvier à mars, quand les trajets sont rares, l'erreur du modèle est de 28 à 33 %.

Une heure précise reste difficile à prévoir : 52,5 % d'erreur, soit 1,16 vélo en moyenne. Le hasard seul laisserait environ 38 % d'erreur à un modèle parfait.

**Pourquoi un seul test ?** Ajuster le modèle après avoir vu 2026 rendrait le résultat trop flatteur. J'ai suivi la même règle pour les équipes : réglages choisis sur 2025, puis une mesure officielle sur 2026. Il y a deux exceptions : une exploration de l'été 2026 a appuyé le choix de commencer par la nuit, et le test de midi avec les tournées optimisées est venu après la mesure officielle.

**Ce que je ne sais pas :**

- **Ce que BIXI fait déjà.** Les données publiques montrent les trajets, pas les camions. J'ai supposé 11 000 vélos en circulation, le prix d'une équipe et la durée d'un arrêt.
- **La demande cachée.** Un client qui renonce devant une station vide n'apparaît pas dans les données.
- **L'effet d'une météo mal annoncée.** Les tests utilisent la météo réelle. Avec une météo annoncée, l'erreur serait plus forte. En donnant au modèle la météo de la veille, un cas volontairement pessimiste, elle passe de 18,6 à 26,0 % par jour.

## Ce que BIXI devrait faire

Trois chiffres que BIXI connaît ou peut mesurer suffisent pour décider : le prix d'une équipe, la durée d'un arrêt en journée et l'importance d'une station pleine pour ses clients.

| Ce que BIXI constate | Ce que je recommande |
|---|---|
| Une équipe coûte entre 940 et 1 390 $ environ | S'arrêter à 20 équipes la nuit |
| Elle coûte moins de 940 $, et les arrêts de jour durent environ 3 minutes | Ajouter 10 équipes à midi |
| Elle coûte entre 780 et 940 $, mais les arrêts de jour dépassent 7 minutes | S'arrêter aussi à 20 équipes la nuit |
| Elle coûte moins de 780 $, mais les arrêts de jour dépassent 7 minutes | Ajouter les 10 équipes la nuit |

Entre 3 et 7 minutes, midi bat encore la nuit, mais le seuil de 940 $ baisse d'environ 25 $ par minute.

**Cette grille suppose qu'un retour sauvé vaut autant qu'un départ sauvé, soit 2 $.** S'il vaut moins, les seuils changent : à 65 %, les 10 équipes suivantes ne valent plus qu'environ 830 $ chacune, la nuit comme à midi. Le [tableau de bord](../dashboard/) refait le calcul avec les montants de BIXI.

**Premier pas :** un essai à midi, limité à Ville-Marie, où l'effet est le plus grand. Il faudrait y mesurer la durée des arrêts et les stations pleines, et surveiller les stations vides à Rosemont et au Plateau.

**Ensuite :** mesurer la demande cachée. Un bouton « je n'ai pas trouvé de vélo ici » dans l'application donnerait un premier indice de ce que les trajets ne montrent pas.

## Annexe A. La méthode

1. **Les données.** 52,6 millions de trajets BIXI de 2023 à 2026, la capacité des stations et la météo.
2. **La prévision.** Un modèle LightGBM prévoit à minuit les départs et les arrivées de chaque station, pour chaque heure de la journée qui commence.
3. **Les tournées.** Ces prévisions donnent le nombre de vélos à viser dans chaque station. OR-Tools construit ensuite les trajets des camions ; une règle plus simple sert de comparaison.
4. **La simulation.** Les vrais trajets sont rejoués jour après jour, avec les camions simulés dans SimPy. On compte les départs et les retours refusés.

Le projet a été réalisé avec Claude Code ; les décisions principales et la méthode de travail sont les miennes. Le détail est dans les bilans des couches [1](bilan_couche1.md), [2](bilan_couche2.md) et [3](bilan_couche3.md), et chaque choix est expliqué dans [DECISIONS.md](../DECISIONS.md).

## Annexe B. Le modèle fonctionne-t-il ailleurs ?

Pas à Sherbrooke, le seul autre réseau testé : 25 stations, lancées en juillet 2025. Par station et par jour, le modèle appris à Montréal s'y trompe de 80,0 %. Un modèle appris sur la seule première saison de Sherbrooke se trompe de 52,1 %.

La raison : à Montréal, une station chargée une semaine le reste la suivante ; à Sherbrooke, la demande retombe. Pour ce réseau, une demi-saison de données locales valait mieux que trois ans de données de Montréal.

## Annexe C. La démarche en une page (DMAIC)

| Étape | Question | Ce que j'ai fait | Résultat |
|---|---|---|---|
| **Définir** | Quel est le problème ? | Choisir une mesure unique : les clients perdus, soit les départs et les retours refusés | Sans équipe, 29 262 clients perdus par jour en 2026 |
| **Mesurer** | Que sait-on de la demande ? | Nettoyer 52,6 millions de trajets, puis prévoir la demande par station et par heure | 18,6 % d'erreur par station et par jour, contre 23,0 % pour la moyenne des 7 derniers jours |
| **Analyser** | Qu'est-ce qui limite le système ? | Desserrer une contrainte à la fois | D'abord le temps des camions ; une fois la nuit bien faite, la journée |
| **Améliorer** | Que changer ? | Simuler le nombre d'équipes et leur horaire, choisis sur 2025 et mesurés sur 2026 | 20 équipes la nuit, puis 10 à midi sous conditions |
| **Contrôler** | Comment vérifier que ça tient ? | À faire par BIXI : rien n'a encore été testé sur le terrain | Suivre la durée des arrêts, les stations vides et pleines par arrondissement, et l'erreur de prévision chaque mois |
