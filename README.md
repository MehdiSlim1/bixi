# BIXI : combien d'équipes pour rééquilibrer les vélos, et quand ?

À Montréal, des stations BIXI se vident pendant que d'autres se remplissent. Ce projet prévoit la demande de chaque station, planifie des tournées de camions et simule leur effet sur une saison entière.

**Ma recommandation : d'abord 20 équipes la nuit. Ensuite, 10 à midi, mais seulement si les arrêts sont courts et si éviter les stations pleines compte pour BIXI.**

Dans la simulation de la saison 2026, 20 équipes la nuit réduisent de 47,9 % les clients perdus par rapport à aucune équipe. Les vraies tournées de BIXI ne sont pas publiques : ce chiffre n'est donc pas un gain par rapport à BIXI.

Le prix d'une équipe, 900 $, est mon estimation. Les 2 $ par client sauvé comptent aussi les retours évités, qui ne rapportent pas d'argent : sans eux, 20 équipes ne couvrent pas leur prix.

**[Lire le rapport](docs/rapport.md)**

**Le problème, un matin de semaine de 7 h à 10 h :** les stations orange se vident, les bleues se remplissent.

![Page « Quelles stations se vident ou se remplissent, et à quelle heure ? » : le matin, les stations du Plateau et de Rosemont se vident, celles de Ville-Marie se remplissent.](docs/images/tableau_demande.png)

**Valeur quotidienne de chaque équipe ajoutée**, à 2 $ par client sauvé

![Chaque équipe vaut de 1 262 à 1 495 $ jusqu'à la 20e. De la 21e à la 30e, elle vaut 779 $ la nuit et 942 $ à midi, pour un prix estimé à 900 $.](docs/images/equipes_valeur.png)

## Les étapes

| Étape | Question | Résultat | Outils |
|---|---|---|---|
| Nettoyage | Peut-on se fier aux données ? | 52,6 millions de trajets, de 2023 à 2026, avec des stations suivies malgré leurs changements de nom | DuckDB, SQL |
| [Prévision](docs/bilan_couche1.md) | Combien de vélos partiront et arriveront demain ? | 18,6 % d'erreur par station et par jour, contre 23,0 % pour la moyenne des 7 derniers jours et 40,3 % pour celle des années passées | LightGBM |
| [Tournées de nuit](docs/bilan_couche2.md) | Quels vélos déplacer, avec quels trajets ? | 47,9 % de clients perdus en moins avec 20 équipes | OR-Tools |
| [Simulation du jour](docs/bilan_couche3.md) | Vaut-il mieux garder des équipes pour la journée ? | Avec 30 équipes, en garder 10 pour midi réduit les clients perdus de 5,0 % par rapport à 30 la nuit (mesure officielle, tournées simples), et de 7,2 % avec les tournées OR-Tools, testées ensuite | SimPy |
| [Tableau de bord](dashboard/) | Que change le prix d'une équipe ? | Quatre pages, avec des réglages à modifier soi-même | Power BI |

Un « client perdu » trouve une station vide au départ, ou pleine au retour.

## Le tableau de bord

La première page est en haut de ce document. Voici les trois autres.

**Faut-il garder des équipes pour midi ?** Les clients perdus selon le nombre d'équipes, et les arrondissements qui y gagnent ou y perdent.

![Page « Faut-il garder des équipes pour midi ? » : 29 262 clients perdus par jour sans équipe, 11 338 avec 30 équipes la nuit, 10 527 avec 20 la nuit et 10 à midi.](docs/images/tableau_equipes.png)

**Combien d'équipes valent leur prix ?** Trois réglages permettent de changer le prix d'une équipe et la valeur d'un client sauvé.

![Page « Combien d'équipes valent leur prix ? » : à 900 $ par équipe et 2 $ par client, 20 équipes la nuit et 10 à midi ont la plus forte valeur nette, de peu devant 20 la nuit.](docs/images/tableau_cout.png)

**Peut-on s'y fier ?** Les prévisions face à la réalité, les intervalles et les limites.

![Page « Peut-on s'y fier ? » : 18,6 % d'erreur par station et par jour pour le modèle, contre 40,3 % pour la moyenne des années passées.](docs/images/tableau_confiance.png)

## Comment les résultats ont été vérifiés

- **Une année gardée à part.** Le modèle et les équipes ont été réglés sans 2026, puis mesurés une seule fois sur cette année-là. Les exceptions sont expliquées dans le [rapport](docs/rapport.md#3-ce-quon-peut-croire-et-ce-quon-ne-sait-pas).
- **Des essais pour faire échouer la recommandation.** Avec des arrêts trop longs, midi devient pire que la nuit : c'est pourquoi la recommandation a des conditions.
- **Un test ailleurs, qui a échoué.** Le modèle de Montréal ne fonctionne pas à Sherbrooke, et le rapport explique pourquoi.
- **Chaque choix est noté** dans [DECISIONS.md](DECISIONS.md), avec sa raison et les options écartées.

## Ouvrir le tableau de bord

Le fichier `dashboard/bixi_dashboard.pbip` s'ouvre avec Power BI Desktop. Les données ne sont pas dans le dépôt : il faut d'abord les produire (section suivante), puis changer le paramètre `DossierDonnees` pour qu'il pointe vers votre dossier `Data\powerbi\`.

## Relancer le projet

Le projet a été développé sous Windows. Les données et la base sont trop lourdes pour le dépôt.

1. **Télécharger les données :**
   - les trajets, sur la page des [données ouvertes de BIXI](https://bixi.com/fr/donnees-ouvertes/) : un CSV par année, dans `Data/data/` (`2023.csv` à `2026.csv`) ;
   - la météo quotidienne d'[Environnement Canada](https://climate.weather.gc.ca/), dans `Data/meteo/` ;
   - la capacité des stations, dans `Data/gbfs/` : des copies du [flux public de BIXI](https://gbfs.velobixi.com/gbfs/en/station_information.json) à neuf dates, dont les anciennes viennent d'archive.org.
2. **Installer les deux environnements.** OR-Tools demande Python 3.12 ; le reste utilise Python 3.15.

   ```powershell
   py -3.15 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   py -3.12 -m venv .venv312
   .venv312\Scripts\python -m pip install -r requirements-tournees.txt
   ```

3. **Lancer les scripts depuis la racine, dans l'ordre de leur numéro.** Les scripts 26, 27, 29 à 35 et 41 utilisent `.venv312`, les autres `.venv`. Les commandes exactes, avec leurs options, sont en tête de chaque script. Certains calculs durent plusieurs heures.

| Scripts | Contenu |
|---|---|
| 01 à 03 | Nettoyage |
| 04 à 19 | Prévision et test à Sherbrooke |
| 20 à 29 | Tournées de nuit, coûts et goulot |
| 30 à 35 | Tournée de jour et imprévus |
| 36 à 39 | Données du tableau de bord et graphiques du rapport |
| 40 et 41 | Vérifications finales : prévision simple récente, météo, seuils de midi, utilité du modèle pour les tournées |

## À propos

Projet de Mehdi Slim ([LinkedIn](https://www.linkedin.com/in/mehdi-slim/)), réalisé avec Claude Code. Les décisions principales et la méthode de travail sont les miennes. Les données viennent de BIXI Montréal et d'Environnement Canada ; ce projet n'est pas affilié à BIXI.
