# Bilan de la couche 3 : une deuxième tournée en journée

Résumé factuel des résultats, pour servir de base au rapport. Le détail est dans `docs/plan_couche3.md`, les choix et leurs raisons dans `DECISIONS.md`, le code dans `scripts/30` à `scripts/35`.

## La question
Avec le même nombre d'équipes, vaut-il mieux tout faire la nuit, ou en garder une partie pour la journée ? Et à quelle heure ?

## La réponse en une phrase
Avec 30 équipes, en mettre 10 à midi au lieu de la nuit réduit les clients perdus de 5,0 % sur Montréal 2026 (intervalle à 95 % : 4,3 à 5,8 %), un résultat mesuré une seule fois et deux fois plus petit qu'en 2025 (9,6 %). Le résultat tient avec des tournées OR-Tools : 7,2 % en 2026 et 10,9 % en 2025.

Ce gain a deux conditions :
- **les arrêts de jour restent courts :** moins d'environ 7 minutes, sans compter le chargement ;
- **les retours refusés comptent :** midi évite des stations pleines, mais laisse plus de stations vides que la nuit.

Ces conditions disent quand midi bat la nuit, pas quand il vaut son prix. À 900 $ par équipe et 2 $ par départ sauvé, il faut en plus qu'un retour vaille environ 87 % d'un départ, avec des arrêts de 3 minutes (2026, OR-Tools, script 40).

## La méthode
1. **Simulateur.** Les camions sont des processus SimPy sur une horloge unique ; les vrais trajets sont rejoués par le moteur de la couche 2. Pour les mêmes tournées de nuit, il redonne les résultats de la couche 2.
2. **Tournée de jour.** Au départ, on lit l'état des stations et on utilise les prévisions faites à minuit. On vise l'état utile au milieu de la tournée. Même durée que la nuit (6 h), même règle simple, camions ralentis selon le trafic de chaque heure et de chaque jour (TomTom, Montréal 2025).
3. **Comparaison à budget égal,** à 20 et à 30 équipes. Heure et partage choisis sur 2025, protocole commité avant la mesure sur 2026.

## Le choix sur 2025
Clients perdus par station et par jour, selon l'heure de départ de la tournée de jour :

| Équipes (nuit + jour) | Tout la nuit | 9 h | 12 h | 15 h | 18 h |
|---|---|---|---|---|---|
| 15 + 5 | 16,69 | 16,61 | 16,28 | 16,76 | 16,98 |
| 10 + 10 | 16,69 | 16,69 | 16,46 | 17,39 | 17,77 |
| 25 + 5 | 13,32 | 12,45 | 12,15 | 12,54 | 12,82 |
| **20 + 10** | 13,32 | 12,38 | **12,05** | 12,48 | 12,90 |

- Midi est la meilleure heure dans les quatre partages.
- Le jour rapporte surtout quand la nuit a déjà assez d'équipes : 2,5 % de pertes en moins avec 20 équipes, 9,6 % avec 30.

## Montréal : mesure unique sur 2026
Du 25 avril au 31 octobre (190 jours), clients perdus par station et par jour :

| Équipes | Départs refusés | Retours refusés | Total | Coût par client sauvé de plus |
|---|---|---|---|---|
| 20 la nuit | 10,26 | 5,32 | 15,58 | |
| 30 la nuit | 6,94 | 5,00 | 11,94 | 2,33 $ |
| **20 la nuit + 10 à midi** | 7,80 | 3,55 | **11,34** | **2,00 $** |

- **Gain face à 30 la nuit :** 0,60 client par station et par jour (0,50 à 0,72), environ 640 clients par jour.
- **Ce que midi change vraiment** (analyse faite après la mesure) : 1,46 retour refusé de moins, mais 0,86 départ refusé de plus. Même sens en 2025 (2,00 de moins, 0,73 de plus). Midi n'est meilleur que si un retour refusé compte au moins environ 0,6 fois un départ refusé. Le projet les compte à égalité.
- **Rentabilité :** à 900 $ par équipe et 2 $ par client sauvé, midi est juste au seuil. En comptant seulement les départs, un départ sauvé de plus coûte 3,44 $ à midi et 2,55 $ la nuit : aucun des deux ne se paie par ses seuls revenus. Ces chiffres valent pour la règle simple ; ceux avec OR-Tools sont plus bas.

## Est-ce que ça tient avec de meilleures tournées ?
Test ajouté après la mesure, avec une règle de lecture écrite avant de le lancer : la recommandation tient si midi gagne nettement les deux années. Toutes les tournées, de nuit et de midi, sont construites avec OR-Tools, sans changer la configuration. Clients perdus par station et par jour :

| | 30 la nuit | 20 la nuit + 10 à midi | Gain de midi (intervalle à 95 %) | Baisse |
|---|---|---|---|---|
| 2025 | 12,27 | **10,93** | 1,34 (1,18 à 1,54) | 10,9 % |
| 2026 | 10,68 | **9,91** | 0,76 (0,66 à 0,89) | 7,2 % |

- **La règle est remplie :** midi gagne les deux années, et chaque mois. En 2026, cela fait environ 810 clients par jour.
- **Le défaut de midi reste :** en 2026, 2,19 retours refusés de moins, mais 1,43 départ refusé de plus. Un retour refusé doit compter au moins 0,65 fois un départ refusé (0,56 en 2025).
- **Coût par client sauvé de plus, 2026 :** 1,91 $ à midi et 2,31 $ la nuit. En comptant seulement les départs, 2,88 $ à midi et 1,94 $ la nuit : la nuit devient alors le meilleur choix.
- **Bien planifier compte plus que l'heure :** avec 30 équipes la nuit, passer de la règle simple à OR-Tools fait baisser les pertes de 11,94 à 10,68 en 2026, plus que le passage à midi seul (11,34). Les deux ensemble donnent 9,91.

## Est-ce que ça résiste aux imprévus ?
Analyse faite après la mesure, avec la règle simple : durées au hasard, 5 % d'équipes absentes, arrêts de jour de plus en plus longs. Baisse des clients perdus face à 30 équipes la nuit :

| Partie fixe d'un arrêt de jour | 2025 | 2026 |
|---|---|---|
| 3 min, sans imprévus | 9,8 % | 5,0 % |
| 3 min | 7,8 % | 3,7 % |
| 8 min | 3,5 % | −0,7 % (pire) |
| 13 min | 0,1 % | −4,1 % (pire) |

- Les imprévus seuls ne renversent pas le résultat.
- La durée des arrêts, oui : l'avantage disparaît vers 13 minutes en 2025 et 7 minutes en 2026. On retient 7. BIXI peut comparer avec ses vrais temps d'arrêt.

## Ce qu'on peut recommander
1. **D'abord la nuit.** Avec 20 équipes ou moins, déplacer des équipes en journée rapporte peu.
2. **Au-delà de 20 équipes, mettre les suivantes à midi,** si les deux conditions du début sont remplies.
3. **Ne pas conclure que BIXI devrait payer 30 équipes :** à 2 $ par client, c'est la limite.

## Limites
- **Point de comparaison :** les vrais camions de BIXI ne sont pas dans la simulation. Ces gains ne sont pas mesurés par rapport à BIXI. Les trajets des clients récompensés pour rééquilibrer (programme AMI BIXI) y sont.
- **OR-Tools testé sur un seul point :** la configuration retenue. L'heure et le partage ont été choisis avec la règle simple, et la limite de 7 minutes par arrêt n'a pas été recalculée avec OR-Tools.
- **D'une année à l'autre :** l'intervalle de 2025 (8,9 à 10,2 %) n'annonçait pas les 5,0 % de 2026. Il ne couvre que la variation d'un jour à l'autre. La demande plus faible et notre parc fixe de 11 000 vélos expliquent une partie de l'écart. Le reste n'est pas expliqué ; les initiatives de BIXI sont une cause plausible, non mesurable ici.
- **Plan de jour :** il ne compte que les pertes de 15 h à minuit, soit environ un quart du gain obtenu (0,81 client promis contre 3,26 sauvés, 15 + 5 équipes, 2025). Mieux compter ce gain pourrait améliorer le choix des arrêts.
- **Prévisions refaites à midi :** abandonnées. Avec les vrais trajets de l'après-midi, les pertes baissent au mieux de 1,8 %.
- **Hypothèses sans source BIXI :** coût d'une équipe (900 $, le même jour et nuit), durée des arrêts, ampleur des imprévus.

## Ce que reçoivent le tableau de bord et le rapport
- Tables : `simulation_deux_tournees` (2025, 18 scénarios), `mesure_deux_tournees` (2026), `imprevus` et `simulation_midi_ortools` (2025 et 2026).
- Un message : savoir où placer les vélos la nuit fait l'essentiel (couche 2) ; une fois la nuit bien servie, une tournée à midi vaut mieux que des équipes de nuit de plus, sous conditions.
