# Plan de nettoyage des trajets

Point de départ : la table `trajets_bruts` de `bixi.duckdb` (52,6 M de trajets), qu'on ne modifie jamais.
Chaque décision ouverte se prend une à la fois (options, compromis, recommandation), puis va dans `DECISIONS.md`.

## Colonne `anomalie`
Les trajets douteux ne sont pas retirés, ils sont marqués (seules les copies exactes sont retirées, étape 4). La table `trajets` a une colonne `anomalie` : `NULL` si le trajet est propre, sinon un seul motif. Quand un trajet en a plusieurs, on garde le premier dans cet ordre :
1. `sans_depart` : pas de station de départ (ni nom, ni coordonnées), étape 5
2. `sans_fin` : ni heure de fin, ni station d'arrivée
3. `fin_sans_station` : une heure de fin, mais pas de station d'arrivée
4. `station_technique` : départ ou arrivée à l'une des 14 stations techniques, étape 5
5. `moins_1min_meme_station` : moins d'une minute, retour à la station de départ, étape 3
6. `plus_24h` : plus de 24 h

Ce qui compte, motif par motif (synthèse des décisions de `DECISIONS.md`) :

| Motif | Départ compté | Arrivée comptée | Durée utilisée |
|---|---|---|---|
| `NULL` (propre) | oui | oui | oui |
| `sans_depart` | non | non | non |
| `sans_fin` | oui | non | non |
| `fin_sans_station` | oui | non | non |
| `station_technique` | non | non | non |
| `moins_1min_meme_station` | non | non | non |
| `plus_24h` | oui | oui | non |

Les départs et les arrivées ne se calculent donc pas sur le même ensemble de trajets. C'est voulu, et à dire dans le rapport.

## Étapes
1. **Heures** : convertir début et fin en heure de Montréal. La durée se calcule à partir des millisecondes (`ENDTIMEMS - STARTTIMEMS`), pas des heures locales (changement d'heure).
2. **Trajets incomplets** : sans heure de fin ou sans station d'arrivée (environ 0,5 %).
   - Décidé : on les garde dans `trajets`, marqués `sans_fin` ou `fin_sans_station` dans `anomalie`.
   - Une vue `trajets_incomplets` (`anomalie IN ('sans_fin', 'fin_sans_station')`) sert à les étudier : répartition par année, station, heure et durée.
   - Les stations manquantes ne sont pas devinées. Ce qu'on apprend va dans « hypothèses et limites ».
   - Attention : les arrivées se comptent sans ces deux motifs. Sinon, une fausse station NULL apparaît dans les arrivées.
3. **Durées aberrantes** :
   - Aucune durée négative ou nulle dans les données (vérifié).
   - Trajets de moins d'une minute qui reviennent à leur station de départ (environ 743 000) : décidé, marqués `moins_1min_meme_station` et exclus de la demande. 77 % sont suivis d'un nouveau départ de la même station dans les 2 min (échanges de vélo), contre 23 % par hasard.
   - À noter dans les limites : quand le vélo est défectueux et qu'aucun autre n'est disponible, l'usager va ailleurs ou renonce. Cette demande réelle n'est pas comptée à la station. C'est un cas de la demande censurée (voir plus bas).
   - Piste pour les couches 2 et 3 : le taux d'échange par station signale probablement des vélos défectueux.
   - Trajets de plus de 24 h (environ 15 600) : décidé, marqués `plus_24h` sans être retirés.
   - À noter dans les limites : la queue des longues durées grossit chaque année (plus de 6 h : 12 300 en 2023, 17 800 en 2026), sans explication pour l'instant.
4. **Doublons exacts** : décidé, on retire les copies et on garde une ligne par groupe (147 copies, 109 groupes).
   - Les heures sont à la milliseconde (0,1 % de secondes rondes) : un doublon exact est une copie, pas un trajet de groupe.
   - À noter pour l'étude des trajets incomplets : 108 groupes sur 109 sont sans fin, et 96 tombent sur deux soirées (27 mai 2025 de 17 h 19 à 20 h 36, 11 mai 2023 de 18 h 19 à 23 h 07, dont 9 groupes au CÉGEP du Vieux-Montréal). Hypothèse : incidents du système. À vérifier : ces soirées ont-elles plus de trajets sans fin qu'une soirée normale ?
   - Quasi-doublons (même station et même milliseconde de départ, fins différentes) : 8 paires en 2024, négligeables, on n'y touche pas.
5. **Stations** : créer une table `stations`, ses coordonnées et son arrondissement. 2 041 noms différents pour environ un millier de stations réelles.
   - **Types de lieux (site de BIXI)** :
     - Station normale : publique, avec points d'ancrage. Demande.
     - Station dépôt : station très achalandée où des valets ajoutent ou retirent des vélos. Permanentes en semaine (Métro Peel, Square Victoria, Square Viger) ou événementielles. Demande. Dans les données, elles gardent leur nom normal, sauf certains dépôts d'événement (`Jardin Botanique Dépôt Fierté`).
     - Carrefour BIXI : point public avec des mécaniciens, à côté d'une station (7 carrefours saisonniers). Demande. Dans les données, ils portent le nom de la station voisine (`Calixa-Lavallée / Rachel` pour La Fontaine, `de la Commune / McGill` pour les Éclusiers…).
     - Atelier, entrepôt et test : lieux internes, pas de la demande.
   - Décidé : les stations techniques sont une liste explicite de 15 noms (14, puis `8043` ajoutée le 16 déc.) (voir `DECISIONS.md`), motif `station_technique` sur tout le trajet.
   - `BIXI K5` est une vraie station publique (flux GBFS officiel). `K5 Test Station` est la même station avant son renommage : elle s'arrête le 11 mars 2024, le jour où `BIXI K5` commence, aux mêmes coordonnées, et ses trajets vont vers 66 stations publiques. À rattacher à `BIXI K5`. Petite anomalie : 38 trajets de 2024 de `BIXI K5` sont classés dans le Plateau avec les mêmes coordonnées.
   - Décidé : regrouper les noms d'une même station en croisant texte, lieu et temps, vérifiés par les archives de la carte officielle (voir `DECISIONS.md`). Livrable : une table `correspondance_stations` (nom → station), relue à la main pour les cas douteux.
     - Cas vus : renommages (`Métro Beaubien (…)` → `de Châteaubriand / Beaubien`, `K5 Test Station` → `BIXI K5`), noms inversés (`Milton / University`), fautes (`Ste-Cathrine / Drummond`, `Calixa-Lavallé`), espaces (`Duluth  / St-Denis`), suffixes temporaires (`…_SWAP ECO 5`). 157 noms ont été actifs moins de 15 jours (75 000 passages).
     - Stations jumelles à garder séparées : `de Maisonneuve / Mansfield` (sud, sud-est, nord), `Marquette / du Mont-Royal` et `(sud)`. Près des lieux très fréquentés, BIXI met plusieurs stations de part et d'autre d'une intersection.
     - Cas limite pour la relecture : `Marquette / Rachel` → `Émile-Duployé / Rachel` (26 m, 4 jours d'écart), probablement la même station déplacée d'un coin de rue.
     - Archives de la carte (archive.org) : 870 stations en sept. 2024, 953 en mai 2025, 1 075 en juin 2026. Les noms correspondent exactement à ceux des trajets ; 1 410 des 2 040 noms y figurent. Pas d'archive pour 2023.
     - Piège : l'identifiant de BIXI suit l'équipement, pas le lieu (`Atwater / Greene` → `Bourget / Notre-Dame` sous le même identifiant).
     - Piège des fusions en chaîne : A = B et B = C donnent A = B = C, même si A et C sont deux stations. Le script 02 refuse toute fusion qui réunirait deux noms présents dans la même version de la carte, ou une paire gardée séparée. Les fusions sûres passent en premier, puis les relais les plus courts. Exemple corrigé : les six noms `Calixa-Lavallée / Rachel` forment deux stations (la principale et l'« ouest », ex-« Rachel 2 »), et non une seule.
     - Règles de tri (voir `DECISIONS.md`) et 9 archives de la carte : 2 025 noms → 1 637 stations, 55 questions à relire dans `docs/stations_a_relire.csv` (54 relais longs, 1 cas avec quelques jours ensemble).
   - Décidé : une colonne `reseau` (`montreal` / `sherbrooke`), d'après la position de la station. 29 stations de Sherbrooke (41 549 départs, 2025 et 2026) : réseau séparé, gardé pour un test de transfert à la fin de la couche 1. Les 3 trajets entre les deux villes sont affichés par le bilan du script 03.
   - Anomalie : `Smith / Peel` a les coordonnées (-1, -1) en 2023 (96 700 trajets). Le nom et l'arrondissement sont bons, et la médiane du script 02 n'est pas faussée. Les coordonnées des trajets viendront de la table des stations, pas des lignes brutes.
   - Décidé : chaque station regroupée prend le nom le plus récent, la médiane des positions de sa dernière année et l'arrondissement de cette année (table `stations`). 58 stations ont bougé de plus de 20 m sans changer de nom (jusqu'à 134 m). La précision des coordonnées change selon l'année (6 décimales en 2023, 14 ensuite).
   - Décidé : les 5 248 trajets sans station de départ sont marqués `sans_depart` et exclus de la demande (départ et arrivée). Probablement des opérations du personnel (semaine, heures de travail, fin de saison 2023), puis un problème corrigé. Leurs arrivées se concentrent dans le Sud-Ouest (`Bourgeoys / Favard`, `Métro Charlevoix`) : à noter dans les limites.
   - Piste pour la couche 2 : les valets des stations dépôt font déjà du rééquilibrage manuel aux stations les plus chargées. Leurs mouvements de vélos ne sont pas dans les trajets.
   - Le flux GBFS (`gbfs.velobixi.com`) ne montre que le réseau du moment (262 stations l'hiver) et ne distingue ni dépôt ni atelier. Il sert à confirmer qu'une station est publique, pas de source principale.

## Limite générale : la demande censurée
Les trajets mesurent la demande **satisfaite**, pas la demande **réelle**. Quand une station est vide (ou n'a que des vélos défectueux), les usagers qui renoncent n'apparaissent nulle part. Les vélos défectueux en sont un petit cas ; les stations vides aux heures de pointe en sont le cas principal. À traiter dans la couche 1 (au moins à signaler, peut-être à corriger) et dans « hypothèses et limites ».

## Livrables
- Table `trajets` (propre) et table `stations` dans `bixi.duckdb`.
- Deux scripts numérotés dans `scripts/`, parce que la relecture manuelle s'intercale entre les deux :
  - `02_correspondance_stations.py` : propose les fusions de noms, applique la relecture (`docs/stations_a_relire.csv`, versionné) et crée la table `correspondance_stations`. Il se relance en quelques secondes.
  - `03_nettoyer_trajets.py` : crée la table `trajets` avec les colonnes `anomalie` et `reseau`, et la station regroupée.
- Archives de la carte dans `Data/gbfs/` (non versionnées, source notée dans le script 02).
- Bilan avant/après par année : combien de trajets retirés, et pour quelle raison. Il servira dans la section « hypothèses et limites » du rapport.

## Ensuite
Couche 1 : départs et arrivées par station et par heure.
