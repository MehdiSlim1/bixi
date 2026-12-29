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
  - Script `05_base_simple.py`, table `resultats_modeles`. Décidé : deux bases (voir `DECISIONS.md`). Base naïve, validation 2025, départs : WAPE 84,0 % (MAE 1,92 vélo par heure) ; stations connues 74,8 %, stations nouvelles 172,5 %. Arrivées presque identiques.
  - Faiblesse : la base ignore la saison. En hiver elle prévoit 5 à 9 fois la demande réelle (WAPE de 390 à 834 %), en été elle la sous-estime d'environ 30 % (WAPE 54 %), car 2025 est plus forte que 2023-2024.
  - Base saisonnière (station × mois × jour × heure), validation 2025, départs : WAPE 72,6 % (MAE 1,66) ; stations connues 62,0 %, nouvelles 175,0 %. C'est la barre à battre.
  - Plancher estimé (bruit d'un comptage de Poisson, stations connues) : environ 38 %. Même un modèle parfait garderait une forte erreur à l'échelle d'une station et d'une heure.
- Décidé : LightGBM, objectif Poisson, un modèle global (départs, arrivées), comparé aux deux bases sur 2025.
- Décidé : prévision la veille (à minuit, les 24 heures du lendemain), sans information postérieure.
- Décidé : quatre groupes de variables (calendrier, météo, station, historique récent), voir `DECISIONS.md`.
- Fait : table `variables_modele` (script 07) et premier modèle `lightgbm_v1` (script 08), validation 2025.

| Départs, validation 2025 | LightGBM | Base saisonnière | Base naïve |
|---|---|---|---|
| Toutes les stations | 51,4 % | 72,6 % | 84,0 % |
| Stations connues | 50,6 % | 62,0 % | 74,8 % |
| Stations nouvelles | 59,0 % | 175,0 % | 172,5 % |

Arrivées : 50,6 % (saisonnière 72,1 %). Par mois, l'erreur va de 46 % (septembre) à 103 % (février). Le modèle prévoit 9 à 12 % de moins que la réalité en mai, juin, novembre, janvier et février. La moyenne des 7 derniers jours à la même heure porte 70 % du gain du modèle.

Apport de chaque groupe (script 09, départs, validation 2025) : on retire un groupe, on réentraîne, on mesure la hausse de l'erreur.

| Groupe retiré | WAPE toutes | Hausse | Hausse, stations nouvelles |
|---|---|---|---|
| Historique récent | 57,8 % | +6,4 points | +14,3 points |
| Calendrier | 56,4 % | +5,1 points | +5,0 points |
| Météo | 54,1 % | +2,7 points | +2,1 points |
| Station | 52,6 % | +1,2 point | +1,3 point |

Les modèles réduits s'arrêtent plus tôt (222 à 505 arbres contre 1 744). Contrôle : le modèle complet coupé au même nombre d'arbres fait 52,8 % (222), 52,1 % (360) et 51,9 % (500) ; l'ordre des groupes ne change pas, mais l'apport du groupe station tombe à environ 0,7 point. Les 70 % de gain de la moyenne sur 7 jours n'en font pas une variable irremplaçable : sans tout l'historique, l'erreur ne monte que de 6,4 points, le calendrier et la station prennent le relais.

Courbe d'apprentissage (script 10, départs, validation 2025) : appris sur 2024 seule, le modèle fait 51,4 % (MAE 1,177), autant qu'appris sur 2023-2024 (51,4 %, MAE 1,175). Stations connues 50,7 % contre 50,6 % ; nouvelles 58,6 % contre 59,0 %. La deuxième année n'apporte rien : une année plus ancienne (2022) a peu de chances d'aider.

Sensibilité du bouche-trou (script 11, départs, validation 2025) :

| Bouche-trou | Heures d'apprentissage | WAPE sur ses heures | WAPE sur les heures communes | Prévu / réel |
|---|---|---|---|---|
| 3 jours | 9 607 514 | 51,2 % | 51,2 % | 0,975 |
| 7 jours (retenu) | 9 627 457 | 51,4 % | 51,3 % | 0,967 |
| 14 jours | 9 643 201 | 51,2 % | 51,1 % | 0,977 |

Les heures communes sont les 6 101 275 heures de 2025 de la règle à 3 jours. Écarts de 0,2 point au plus : le choix de 7 jours ne change pas les conclusions.

Test final unique sur 2026 (script 12) : appris sur 2023-2025, 1 744 et 2 303 arbres, 2026 jusqu'au 31 octobre (5 950 101 heures, 222 stations nouvelles). Vérifié avant le lancement par un essai à blanc sur 2025, qui redonne exactement les bases du script 05.

| WAPE, test 2026 | LightGBM | Base saisonnière | Base naïve |
|---|---|---|---|
| Départs, toutes les stations | 52,5 % | 69,8 % | 76,0 % |
| Départs, stations connues | 52,1 % | 63,2 % | 70,8 % |
| Départs, stations nouvelles | 57,2 % | 153,9 % | 142,5 % |
| Arrivées, toutes les stations | 51,9 % | 69,4 % | 76,1 % |

MAE des départs : 1,16 vélo par station et par heure (base saisonnière 1,54). Le résultat tient : 52,5 % en test contre 51,4 % en validation ; l'écart à la base saisonnière passe de 21,2 à 17,3 points, en partie parce que la base est meilleure en 2026 (69,8 % contre 72,6 %). Par mois : de 48 % (septembre) à 98 % (janvier). Le modèle prévoit 0 à 7 % de trop selon le mois, alors qu'il prévoyait trop peu en 2025 : la demande de 2026 a stagné ou baissé par rapport à 2025 de juin à octobre (rapport de 0,90 à 1,00), après une hausse de 10 à 18 % de 2024 à 2025.

## 4. Test de transfert vers Sherbrooke (méthode fixée avant de regarder les données de Sherbrooke)

Question : un modèle appris sur Montréal sait-il prévoir un réseau qu'il n'a jamais vu ? Départs seulement (les arrivées se comportent de la même façon à Montréal).

- **Modèle B (transférable)** : appris sur Montréal 2023-2025, mêmes réglages et 1 744 arbres, sans latitude, longitude ni arrondissement (ils décrivent un lieu de Montréal). Ajout de la **position relative** : distance de la station au centre de son propre réseau (moyenne des positions des stations), divisée par la distance médiane des stations de ce réseau à ce centre. Décidé : centre et échelle calculés une fois, sur toutes les stations du réseau dans `stations` (voir `DECISIONS.md`).
- **Modèle B pondéré** : le même, chaque station de Montréal pondérée selon sa ressemblance avec Sherbrooke. Description de chaque station : départs moyens par heure, part d'heures sans départ, part des départs de 7 h à 9 h, part de 16 h à 19 h, position relative, voisins à 500 m (Montréal sur 2023-2025, Sherbrooke sur 2025 seulement). Décidé : Montréal décrite sur les mêmes dates que Sherbrooke 2025, du 4 juillet au 16 novembre, et seulement les stations d'au moins 7 jours actifs sur ces dates (voir `DECISIONS.md`). Une régression logistique devine « Montréal ou Sherbrooke » ; poids d'une station de Montréal = p / (1 − p), plafonné au 99e centile puis ramené à une moyenne de 1.
- **Comparaisons** sur Sherbrooke 2026 (heures `evenement` écartées), WAPE et MAE : base naïve et base saisonnière apprises sur Sherbrooke 2025 ; **modèle local**, mêmes variables que B, appris sur Sherbrooke 2025 (nombre d'arbres choisi par arrêt automatique sur septembre-octobre 2025, puis réappris sur toute l'année 2025). Décidé : réglages choisis sur cette même validation entre ceux de Montréal et la taille d'arbre par défaut de LightGBM (voir `DECISIONS.md`).
- **Diagnostic des écarts** : description moyenne des stations dans chaque ville, précision (AUC) de la régression logistique.
- Tous les résultats sont publiés, quels qu'ils soient. Rien n'est réglé après avoir vu Sherbrooke 2026.
- Décidé : les scripts des modèles stockent seulement leurs prévisions de Sherbrooke 2026 (table `previsions_transfert`) ; un dernier script mesure tout en une fois (voir `DECISIONS.md`).
- Décidé : mesure principale = WAPE par station et par jour (et MAE à la même échelle) ; complément = déviance de Poisson horaire ; WAPE horaire publié avec la prévision « zéro partout » comme repère. Le WAPE horaire ne convient pas à Sherbrooke : 85,6 % des heures sans départ, et il classe « zéro partout » devant une prévision parfaite de la moyenne (voir `DECISIONS.md`). Même mesure calculée sur Montréal 2026 pour le modèle final et le modèle B.
- Décidé : règle de lecture fixée avant la mesure : écarts modèle B − modèle local et B pondéré − B, avec intervalle à 95 % par tirage des stations (2 000 tirages) ; écart net si l'intervalle ne contient pas 0. Essai à blanc sur Montréal 2026 avant de mesurer Sherbrooke (voir `DECISIONS.md`).
- Fait : modèle B, script `15_modele_transferable.py` (23 variables, 1 744 arbres, appris sur 15 764 419 heures de Montréal 2023-2025, 34 min). Prévisions de Sherbrooke 2026 dans `previsions_transfert` (119 040 heures, 25 stations), non mesurées. Contrôles : aucune prévision vide ni négative ; moyenne prévue 0,266 départ par heure, contre 0,257 réellement en 2025.
  - Coût du retrait de la position absolue, Montréal 2026 (départs) : WAPE 52,8 % contre 52,5 % pour le modèle final (+0,4 point avant arrondi ; MAE 1,164 contre 1,156). Stations connues +0,3 point, nouvelles +0,6 point. Latitude, longitude et arrondissement apportaient très peu une fois l'historique récent connu : le modèle B garde presque toute la précision à Montréal.
  - Part du gain : moyenne des départs des 7 derniers jours à la même heure 65,3 %, arrivées 11,2 % ; position relative 0,6 %, voisins à 500 m 0,3 %. Le modèle repose sur l'historique récent de la station, ce qui se transporte d'une ville à l'autre ; à Sherbrooke, cet historique manque la première semaine après la réouverture du 15 avril.
- Fait : modèle B pondéré, script `16_modele_pondere.py` (mêmes variables, réglages et arbres que B, 25 min). Prévisions de Sherbrooke 2026 dans `previsions_transfert`, non mesurées ; poids dans `poids_transfert`.
  - Régression logistique : AUC 0,988 (validation croisée en 5 plis), les deux villes se séparent presque parfaitement. Coefficients (variables standardisées, positif = plutôt Sherbrooke) : position relative −2,91, part d'heures sans départ +2,80, voisins à 500 m −1,28, départs moyens −0,93, part 7 h-9 h −0,81, part 16 h-19 h −0,72.
  - Poids : 1 329 stations de Montréal décrites, 57 au poids 1 (43 sans activité sur les dates, 14 sous 7 jours) ; 14 plafonnées au 99e centile ; taille effective 155 stations ; les 10 % les plus lourdes portent 75,7 % du poids.
  - Équilibre après pondération (moyennes des stations, 4 juillet-16 novembre) : départs par heure 0,46 (Montréal 2,55, Sherbrooke 0,26) ; heures sans départ 76,8 % (44,6 %, 83,5 %) ; part 7 h-9 h 7,5 % (9,5 %, 7,4 %) ; voisins à 500 m 1,7 (7,9, 1,0) ; mais position relative 1,60 (1,27, 1,09) : elle s'éloigne de Sherbrooke. Les petites stations de Montréal sont en périphérie, celles de Sherbrooke près du centre de leur réseau ; aucune station de Montréal ne ressemble à Sherbrooke sur tous les plans.
  - Contrôles : aucune prévision vide ni négative ; moyenne prévue 0,334 départ par heure (modèle B : 0,266 ; réel 2025 : 0,257). La part du gain de la moyenne des 7 derniers jours baisse (52,0 % contre 65,3 %), celle de l'heure du jour et de la position relative monte (6,5 % et 2,8 %).
- Fait : modèle local et bases de Sherbrooke, script `17_modele_local_et_bases.py` (3 s). Appris sur Sherbrooke 2025 (80 520 heures) ; prévisions de Sherbrooke 2026 dans `previsions_transfert`, non mesurées. Les cinq méthodes ont maintenant leurs 119 040 prévisions.
  - Bases : 45 672 heures de 2026 sur 119 040 (38 %) tombent dans un mois jamais vu et reprennent la base naïve. 2 stations nouvelles en 2026, prévues avec la moyenne du réseau.
  - Choix des réglages, validation septembre-octobre 2025, WAPE par station et par jour : taille d'arbre par défaut 50,7 % (234 arbres), réglages de Montréal 51,5 % (204 arbres) ; retenu : taille par défaut. Au WAPE horaire, l'ordre était inverse (158,2 % contre 158,5 %) : le changement de mesure a changé le choix.
  - Moyennes prévues (départs par station et par heure) : base naïve 0,266, base saisonnière 0,285, modèle local 0,170, modèle B 0,266, modèle B pondéré 0,334. Le modèle local a appris la baisse de la fin de saison 2025 (0,40 en juillet, 0,06 en novembre).
  - Part du gain du modèle local : moyenne des 7 derniers jours 34,6 %, heure du jour 16,0 %, total des arrivées de la veille 8,1 %.
- Fait : mesure unique, script `18_mesure_transfert.py` (254 s, lancé une fois), tables `resultats_transfert` et `comparaisons_transfert`.
  - Essai à blanc réussi : zéro partout 100,0000 % ; WAPE horaires de Montréal 2026 redonnés à 4 décimales (modèle final 52,4774 %, modèle B 52,8300 %, base saisonnière 69,8019 %).
  - Montréal 2026, WAPE par station et par jour : modèle final 18,6 %, modèle B 18,8 %, base saisonnière 40,3 %.
  - Sherbrooke 2026, WAPE par station et par jour (toute la saison / mois non vus / mois vus) : modèle local 52,1 % / 57,0 % / 49,0 % ; modèle B 80,0 / 83,3 / 77,9 ; base naïve 82,9 / 86,1 / 80,9 ; base saisonnière 89,8 / 88,5 / 90,6 ; zéro partout 100 ; modèle B pondéré 116,5 / 108,5 / 121,6.
  - Déviance de Poisson horaire, toute la saison : local 0,603, B 0,652, B pondéré 0,737, base naïve 0,967, base saisonnière 1,719, zéro 6,836. Même classement, sauf le B pondéré qui passe devant les bases. WAPE horaire : zéro partout 100 % devant toutes les méthodes (155 % à 215 %), comme prévu par la décision de mesure.
  - Règle de lecture : (1) Montréal n'apporte rien, il dégrade : modèle B − local = +28,0 points (intervalle 18,2 à 40,8), net sur les trois périodes (+26,4 mois non vus, +29,0 mois vus). (2) La pondération dégrade encore : B pondéré − B = +36,4 points (23,7 à 52,5), net sur les trois périodes.
  - Prévu / réel, toute la saison : local 1,007 ; B 1,571 ; B pondéré 1,973. B surestime de 45 à 80 % selon le mois, d'avril à octobre, alors qu'il voit le même historique récent que le modèle local. L'écart vient d'abord du niveau : à historique égal, Montréal a appris à prévoir plus de départs. La pondération, qui rapproche l'apprentissage des stations de Sherbrooke, aggrave ce biais au lieu de le réduire.
  - Anomalie : la demande de Sherbrooke a baissé de 2025 à 2026 sur les mêmes mois (départs par station et par heure : juillet 0,403 → 0,226, août 0,315 → 0,183, septembre 0,265 → 0,183, octobre 0,152 → 0,100), soit environ −35 à −45 %, avec 25 stations les deux années. Le modèle local la suit grâce à l'historique récent (prévu / réel 0,98 à 1,05). Cause non expliquée.
  - Analyse après coup de cette baisse (pas une mesure de modèle) : lancement du service le 4 juillet 2025, 25 stations et 255 vélos, inchangés en 2026 (communiqués de BIXI). Rapport Sherbrooke / Montréal des départs par station et par heure, Montréal servant de témoin de la saison : 0,154 la semaine du lancement, 0,13 en juillet, 0,09 à 0,10 en août-septembre 2025, alors que Montréal reste stable en juillet-août (3,0 à 3,3). Cohérent avec un effet de nouveauté qui s'estompe en 6 à 8 semaines. En 2026, le rapport reste stable autour de 0,06 à 0,08 toute la saison, sans pic d'ouverture le 15 avril. Décomposition pour juillet (−44 %) : Montréal baisse aussi de 2025 à 2026 (−9 % en juillet, −16 % en octobre) ; le reste vient de la nouveauté. Même après la nouveauté, Sherbrooke reste plus bas en 2026 (rapport de septembre 0,087 → 0,066, octobre 0,065 → 0,051, soit environ −23 %) : cause non établie. Sans identifiant d'usager, on ne peut pas distinguer les curieux des usagers réguliers.
  - Diagnostic du biais du modèle B, script `19_diagnostic_transfert.py` (après coup, aucun modèle réappris), table `diagnostic_transfert`. Heures classées selon les départs à la même heure sur les 7 jours précédents ; 15 avril-31 octobre. Départs réels moyens dans l'heure qui suit :

    | Départs sur 7 jours | Montréal 2023-2025 | Montréal 2026 | Sherbrooke 2025 | Sherbrooke 2026 | Modèle B (Sher. 2026) | Modèle local (Sher. 2026) |
    |---|---|---|---|---|---|---|
    | 0 | 0,115 | 0,093 | 0,110 | 0,072 | 0,136 | 0,090 |
    | 1 | 0,246 | 0,224 | 0,204 | 0,167 | 0,284 | 0,160 |
    | 3 | 0,512 | 0,493 | 0,372 | 0,313 | 0,459 | 0,297 |
    | 7 à 14 | 1,600 | 1,595 | 0,811 | 0,674 | 0,948 | 0,602 |
    | 15 et plus | 5,812 | 5,720 | 1,394 | 1,102 | 1,608 | 0,882 |

  - Explication démontrée : à historique égal, une station de Montréal fait 1,5 à 2,4 fois plus de départs ensuite qu'une station de Sherbrooke 2026 (dès 3 départs sur 7 jours). À Montréal, un historique élevé annonce une demande qui se répète (7 à 14 départs sur 7 jours, soit 1 à 2 par jour à cette heure : 1,6 départ ensuite) ; à Sherbrooke, il retombe (0,67). La relation est la même à Montréal en 2026 qu'en 2023-2025 : ce n'est pas l'année, c'est la ville. Le modèle B applique la relation de Montréal : il prévoit 1,3 à 1,9 fois le réel dans chaque classe, et le modèle local 0,8 à 1,25 fois.
  - 58 % du surplus du modèle B vient des heures avec 0 ou 1 départ sur les 7 jours précédents (54 % et 18 % des heures de Sherbrooke 2026) : il prévoit 0,136 départ là où il y en a 0,072. La pondération ne pouvait pas corriger cela : elle change le poids des stations de Montréal, pas la relation entre historique et demande, qui reste plus haute à Montréal même pour les stations peu actives.
  - Sherbrooke 2025 se situe entre Montréal et Sherbrooke 2026, cohérent avec l'effet de nouveauté.
  - Conséquence pour le modèle local : son apprentissage contient les semaines de nouveauté de juillet 2025. Il s'en sort parce qu'il s'appuie surtout sur l'historique des 7 derniers jours, qui suit le niveau du moment. Pour le modèle B, la baisse n'explique pas l'échec : il voit le même historique.
- Décidé : météo de la station SHERBROOKE (7028123), voir `DECISIONS.md`. Elle ne donne que températures et précipitations totales : partage pluie / neige selon la température moyenne (≥ 0 °C : pluie), vérifié d'abord sur Montréal ; neige au sol de LENNOXVILLE (7024280). Fichiers 2025-2026 dans `Data/meteo/sherbrooke/` (sous-dossier : le script 06 lit tous les `Data/meteo/meteo_quotidienne_*.csv`). Sur les jours d'activité du réseau, températures manquantes 4 jours sur 136 (2025) et 6 sur 200 (2026), précipitations 1 jour sur 136 ; température moyenne sous 0 °C 5 jours (2025) et 3 jours (2026).
  - Fait : script `13_meteo_sherbrooke.py`, table `meteo_jour_sherbrooke` (mêmes colonnes et types que `meteo_jour`, du 1er janv. 2025 au 16 déc. 2026, 715 jours). Vérification de la règle sur Montréal-Trudeau (1 404 jours complets, 623 jours de précipitations) : bon type 97,1 % des jours de pluie seule et 93,0 % des jours de neige seule ; 47 jours mixtes, dont 17 classés pluie. Pluie, d'avril à novembre : erreur moyenne 0,07 mm par jour, total prévu / réel 0,997 ; toute l'année 0,13 mm, 0,974. Neige : total prévu / réel 1,115 (1,161 d'avril à novembre, sur très peu de neige).
  - Rapport neige / eau à Montréal : médiane 1,00, quartiles 1,00 à 1,02 (105 jours de neige seule d'au moins 1 mm). Trop régulier pour une mesure : Environnement Canada semble calculer l'équivalent en eau de la neige à 1 mm par cm. La vérification confirme donc que la règle reproduit la convention des données de Montréal (celle que le modèle a apprise), pas la densité réelle de la neige.
  - Saison du réseau à Sherbrooke : pluie 253 mm sur 53 jours (2025), 582 mm sur 100 jours (2026 ; Montréal 623 mm sur la même période). Neige : 6 jours en novembre 2025 et 1 jour le 20 avril 2026 (0,8 cm). Jours comblés : 4 (2025), 6 (2026).
  - Écart entre stations à signaler : le 12 nov. 2025, SHERBROOKE donne 1,6 cm de neige, alors que la neige au sol de LENNOXVILLE passe de 3 à 12 cm. Les deux stations sont à 12,9 km ; sans effet notable, un seul jour en fin de saison.
- Décidé : le réseau de Sherbrooke roule du 4 juillet au 16 novembre 2025, puis du 15 avril au 31 octobre 2026 ; les bases et le modèle local appris sur 2025 n'ont jamais vu avril, mai ni juin. Évaluation sur toute la saison 2026 (chiffre principal), publiée aussi en deux périodes : mois vus (4 juillet-31 octobre) et mois non vus (15 avril-3 juillet). Base saisonnière de Sherbrooke : une case sans historique reprend la base naïve au lieu de 0 (voir `DECISIONS.md`).
- Fait : script `14_variables_transfert.py`, table `variables_transfert` (21 914 403 lignes, comme `variables_modele`), avec `position_relative` et la météo de Sherbrooke.
  - Anomalie corrigée dans cette table : le script 07 joint `meteo_jour` par date sans regarder le réseau, les lignes de Sherbrooke de `variables_modele` avaient la météo de Montréal (le 6 juillet 2025 : 3,6 mm de pluie au lieu de 24,3 mm). Sans effet sur les résultats déjà publiés, les modèles de Montréal écartent Sherbrooke. Contrôles : météo de Montréal inchangée ; 199 560 lignes de Sherbrooke, météo complète et identique à `meteo_jour_sherbrooke`.
  - Position relative : échelle de 4 478 m à Montréal (1 608 stations ; 10 % sous 0,38, 10 % au-dessus de 2,71, maximum 6,2) et de 1 443 m à Sherbrooke (29 stations ; de 0,2 à 2,0). Médiane sur les lignes (station × heure) : de 0,88 (2023) à 0,98 (2026) à Montréal, 0,95 à Sherbrooke.
  - Point de vigilance : le réseau de Sherbrooke rouvre le 15 avril 2026 après cinq mois fermé ; sa première semaine n'a pas d'historique complet. Montréal n'a connu une telle ouverture qu'une fois (12 avril 2023, début des données). L'effet tombe dans la période « mois non vus », publiée à part.

## Limites à reprendre dans le rapport
- Demande censurée : une station vide ne montre pas les usagers qui renoncent (voir le plan de nettoyage).
- Jours perdus en début et en fin de saison, trous de 8 à 60 jours exclus.

## À faire plus tard
- Décidé : météo quotidienne d'Environnement Canada (Montréal-Trudeau) dans `Data/meteo/`. Valeurs manquantes : température absente 3 à 22 jours par an ; neige au sol renseignée seulement 94 à 138 jours par an (décidé : comblées avec les jours voisins, script `06_meteo.py`, table `meteo_jour`, colonne `meteo_comblee` : 42 jours sur 1 299). Décembre 2026 : +3,0 °C en moyenne et 1 cm de neige au 15 déc.
- Météo : les hivers diffèrent beaucoup d'une année à l'autre (février : 14,9 départs par station et par jour en 2024, 7,6 en 2025) et d'un jour à l'autre (décembre 2025 : de 7 190 à 2 109 départs en 10 jours). Le mois ne suffit pas.
- Calendrier d'événements comme variable du modèle (amélioration possible, à partir de la colonne `evenement`).
- Test de sensibilité du seuil du bouche-trou (3, 7 et 14 jours) une fois le modèle prêt.
- Transfert vers Sherbrooke : données de quartier (population, universités, pôles de transport, relief) comme descriptions de station, si le transfert le justifie.
