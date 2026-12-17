# Plan de la couche 2 : optimisation du rééquilibrage

Point de départ : les prévisions horaires de départs et d'arrivées du modèle final de Montréal (couche 1, `Data/modeles/lightgbm_final_*.txt`).
Chaque décision se prend une à la fois (options, compromis, recommandation), puis va dans `DECISIONS.md`.

Question : à partir des prévisions de demain, où déplacer les vélos cette nuit, et avec quelles tournées de camions, pour réduire le nombre de stations vides (impossible de partir) ou pleines (impossible de rendre un vélo) ?

Décidé : rééquilibrage de nuit, écrit comme un outil réutilisable « état actuel des stations + prévisions des heures à venir → cibles + tournées ». La couche 3 pourra l'appeler aussi à midi sur l'état simulé (voir `DECISIONS.md`).

## 1. Données de station
- Capacité de chaque station : archives GBFS `station_information` dans `Data/gbfs/` (9 archives, sept. 2024 à déc. 2026), à rattacher aux `station_id`. La capacité change dans le temps (ex. Drummond / de Maisonneuve : 19, 27, puis 23 places).
  - Archives : 870 à 1 114 stations l'été, 240 à 326 l'hiver (réseau d'hiver). Capacité moyenne 22 à 25 places. Quelques capacités à 0 (1 à 6 par archive) : traitées comme inconnues.
  - L'identifiant GBFS n'est pas fiable dans le temps : l'identifiant 1 désigne Métro Champ-de-Mars en 2024, puis Drummond / de Maisonneuve en 2025, ailleurs. Rattachement par nom exact via `correspondance_stations` : 99 à 100 % des stations de chaque archive.
  - Stations actives en 2026 : 1 253 ; 1 205 ont une capacité dans une archive de la saison 2026 (27 avril, 8 juin, 6 nov.), 1 220 dans une archive quelconque. Les 33 sans capacité font 0,6 % des départs de 2026 (dont Cloutier / Bernard, Clark / Rachel (sud)).
  - Stabilité sur les 3 archives de 2026 (928 stations présentes dans les trois) : 773 capacités constantes, 77 qui varient de 1 à 4 places, 78 de 5 places ou plus.
- Décidé : capacité de l'archive la plus proche dans le temps (voir `DECISIONS.md`). Fait : script `20_capacites.py`, tables `capacites_gbfs` et `capacite_station_jour` (une ligne par jour actif de chaque station, unicité vérifiée).
  - Aucune archive n'a deux noms rattachés à la même station : pas de capacités additionnées.
  - Capacité estimée (médiane du réseau, 21 places) : 8,4 % des station-jours en 2023, 2,0 % en 2024, 0,5 % en 2025 et 2026 (33 stations en 2026, 0,6 % des départs). Écart médian à l'archive utilisée : 25 jours en 2026, 406 en 2023 (aucune archive avant sept. 2024). Sherbrooke : 25 stations, médiane 19 places, aucune estimée.
  - Les archives d'hiver donnent la même capacité que l'été voisin pour 95 % des stations ; seuls 5 station-jours de la saison 2026 prennent leur capacité dans une archive d'hiver.
  - Anomalie : valeurs passagères très basses. Calixa-Lavallé / Rachel a 28 à 30 places dans 7 archives, mais 6 en mars et 12 en avril 2026, alors qu'elle a eu jusqu'à 62 départs en une heure en 2026 ; Cartier / Marie-Anne 27 places partout sauf 5 en avril 2026 ; Boileau / Lacordaire 2 en nov. 2025 contre 23. Probablement des stations en installation ou en travaux au moment de l'archive. 15 valeurs sur 6 892 sont sous la moitié de la médiane de leur station (stations vues dans au moins 3 archives). Dans la saison 2026 (15 avril-31 oct.) : 172 station-jours, 4 stations, 0,12 % des départs. Les valeurs hautes (McGill College / de Maisonneuve 61 contre 23, Metcalfe / Ste-Catherine 45 contre 19) se répètent dans les deux dernières archives : probablement de vrais agrandissements.
  - Décidé : les capacités sous la moitié de la médiane de leur station (vue dans au moins 3 archives) sont traitées comme inconnues, colonne `passagere` dans `capacites_gbfs` (voir `DECISIONS.md`). Fait : 15 valeurs écartées, comme prévu. Capacité minimale de 2026 : 10 places (3 avant). Vérifié : Calixa-Lavallé / Rachel a 29 puis 30 places toute l'année 2026, Cartier / Marie-Anne 27.
- Distances entre stations.
- Limite : aucun inventaire observé (nombre de vélos présents), seulement les trajets. L'état de départ de chaque nuit devra être reconstruit ou simulé.

## 2. Inventaires cibles
Pour chaque station, le nombre de vélos à avoir au matin pour tenir la journée, à partir des départs et arrivées prévus heure par heure, de la capacité et de l'incertitude de la prévision.

## 3. Tournées
OR-Tools : camions de capacité limitée, fenêtre de nuit, prise des vélos en surplus et dépôt là où il en manque.

## 4. Mesure
Sur des jours de test : nombre attendu de stations vides ou pleines et kilomètres parcourus, avec et sans rééquilibrage. La simulation complète des politiques reste pour la couche 3.

## Constats de départ (exploratoires)
- Amplitude d'une journée = écart entre le plus haut et le plus bas du solde cumulé (arrivées − départs) heure par heure. Si elle dépasse la capacité, aucun inventaire de départ n'évite une station vide ou pleine ce jour-là.
- Jours de semaine de juin à août 2026, capacités de l'archive du 8 juin 2026 rattachées par nom exact (1 061 stations sur 1 075), 66 388 journées-stations : 24,3 % ont une amplitude supérieure à la capacité avec la nuit seule, 16,7 % avec une tournée à midi en plus. Capacité médiane 21 places, amplitude médiane 14 vélos.
- Anomalie : certaines stations ont des amplitudes réelles de 70 à 137 vélos pour 19 à 41 places (Laurier / St-Denis, Complexe Desjardins, Métro Sherbrooke). C'est impossible sans intervention : BIXI rééquilibre déjà pendant la journée à ces stations (camions ou valets). Les trajets observés contiennent donc les effets d'un rééquilibrage qu'on ne voit pas. Limite à reprendre dans le rapport.
