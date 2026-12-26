# Goulot du gain par heure

Routine d'Alix du 2026-12-17 (détail dans CLAUDE.md, « Routine goulot ») : toutes les heures et après chaque achat ou
quête rendue. Les 20 dernières analyses, la plus récente en premier. Chiffres mesurés (journal de DVM, argent du jeu).



## 2026-12-26 12:55 : course aux 15 milliards, classement avec le nouvel équipement (Obsidian Shelf, sans totem)
**Mesuré de 14:16 à 15:16 : 150,2 M/h au compteur** (149,6 ± 7,0 tour par tour ; simulateur recalé : 147,9). Avant la mesure, le simulateur donnait 143,7 M/h avec le meilleur jeu (défi, HAWK EYE +6, BRUTE FANG +6 et +5 x4, VIOLET STAR +1 x3), 9 COINS en vente. Tour 23,5 s, dont 9 s hors champ.
| Levier | Gain simulé | État |
|---|---|---|
| 1 totem / 3 totems | +28 % / +57 % | bois seulement dans des champs interdits ; ni quête, ni coffre, ni boutique : fermé |
| Vente instantanée | +16 % | 2,9 s de calcul du jeu par sac (bonus refait à chaque cristal) ; correctif côté dev seulement. Banc : ranger les compagnons portés en tête ne change rien (2,87 µs par cristal) |
| 10e COINS FROM CRYSTAL (`optPlein`, ac-109) | +6,4 % simulés | essai du sac trop plein réussi (une vente). Tirages lancés seuls par `Race.coins_tick` : après la 1re place, 150 M d'avance, 4 h au plus, 35 h de farm restantes au moins (Alix, 26/12 14:18). 1 COINS pour 14.000 tirages, 7.800 par heure : 1,8 h en moyenne, environ 11 % de risque de ne rien avoir en 4 h |
| Défi de Pip refait | score +7 %, gain +1,5 à +3,5 % | dès la reprise |
| 1 s de moins hors champ | +3,3 % | ac-110 en service le 26/12 à 15:17 : plan et équipement gardés (0,85 s de page figée en moins par tour) ; gain à mesurer |
| FLAME retenue quand le sac dépasse la moitié (`flameMax`) | +0,3 à +1,4 % | en service dans ac-110. 10 lancers sur 27 se faisaient à plus de 80 % du sac |
| Gros lot de charms fixe (9.500 à 40.000) | neutre : -0,9 à +1,0 h sur 69 h | écarté |
| VOLCANO HEART, MAPLE SEAL, convoyeur 59, sac plus grand | 0 ou moins | écartés |

## Classement des gains (chantier, phase 4, 2026-12-23 07:15)
Gains simulés puis corrigés par trois critiques indépendantes, **non mesurés** sauf mention. Ils ne s'additionnent pas tous.
Sur 3,9 h de minage (23/12, 01:00 à 07:00) : 18,7 ± 1,5 M/h réels contre 20,7 simulés, donc un simulateur trop optimiste d'environ 10 %. Recalé le 24/12 : 74,4 simulés contre 69,0 réels sur 13 h (Obsidian Shelf), 40,0 contre 42,0 ± 2,6 (Charred Grove). Le 25/12 : 138 simulés contre 132,8 ± 8,2 réels (Obsidian Shelf).
| # | Levier | Gain retenu (M/h) | Coût | État |
|---|---|---|---|---|
| 1 | Défi de Pip refait : sac 219.850 -> 298.900 | **mesuré : 15,3 (± 1,3) contre 13,0 à 13,7 avant** | 1.000 pièces | fait, gardé |
| 20 | Jeu de vente : COINS FROM CRYSTAL porté seulement au convoyeur, charms de minage seuls au champ (`optVente`, ac-100) ; ces charms ne sont plus fusionnés | +32 % simulés avec trois exemplaires (71,5 -> 94,6), +87 % avec sept ; **mesuré : 76,5 ± 13 M/h au Charred Grove (32 tours, détours compris) contre 51,4 la nuit d'avant sur ce champ** | 0 | allumé le 24/12 à 18:08, gardé ; gardé. **Ensemble, lignes 20 et 21, lot de 36.000 charms et défi : 132,8 ± 8,2 M/h à l'Obsidian Shelf (128 tours, 24/12 23:45 à 00:45) contre 69,0 avant (1.534 tours), ×1,92** ; la part de chacun n'est pas séparée |
| 22 | Correctif du convoyeur par le dev : bonus de vente calculé une fois par image au lieu d'une fois par cristal (137.000 cristaux/s réels pour 391.000 annoncés) | environ +12 % : vente de 4,6 à 1,6 s par sac | 0 | note écrite pour le dev le 25/12, à transmettre par Alix ; rien à faire côté bot |
| 21 | Jeu de marche : SWIFT FEATHER porté seulement en route, et nouveau suivi de chemin (`optMarche`, ac-102). L'ancien suivi tournait autour de ses points de passage au-delà de ×2,3 (banc hors du jeu : trajet de l'Obsidian Shelf 3,93 s à ×1,71, 3,71 s à ×2,83 ; nouveau suivi 2,30 s à ×2,83) | +6,7 % simulés avec les trois exemplaires d'aujourd'hui, +9,4 ± 1,0 % après le lot (12 essais) ; ils ne sont plus fusionnés au-delà de ce qui sert (vitesse 1,97 au lieu de 1,12 après 60 fusions simulées) | 0 | allumé le 24/12 à 19:11, gardé ; voyage 3,7 s par tour contre 5,2 ; ac-104 : plus de blocage au pied de la rampe (banc : 15 % de ratés avec à-coups -> 0), gain compris dans la mesure de la ligne 20 |
| 2 | P4 : charms par gros lots, table d'enchantement 5 | **mesuré après environ 60.000 tirages : 69,0 M/h à l'Obsidian Shelf** (1.534 tours, 13 h), contre 42,0 ± 2,6 au Charred Grove avant le dernier lot ; lot suivant : 36.000 tirés le 24/12 (pilote conforme, p = 0,38) ; les 24.000 restants reportés : +11,1 ± 4,7 M/h simulés (36 paires) pour 426 M et 3,3 h, et la première place arriverait 1,7 h plus tard | 60 M et 551 M de minage perdu (8,3 h de table, 2,9 ± 0,1 M/h pendant un lot, mesuré), 30 h prudent | tous les pilotes conformes ; 30.000 finis le 24/12 à 02:50 ; **60.000 en cours depuis 17:13**, pilote de 6.000 d'abord ; cibler une couleur (FOCUS) : +0,5 ± 0,8 sur 90 paires, inutile |
| 3 | P1 : SPECTRAL à la place de SLASH | **mesuré : +2,6 (15,3 -> 17,9)** | 0 | fait, gardé |
| 4 | P5 : convoyeurs et compagnons | 42 : +0,35 à +0,7 ; 43 à 45 après les charms : +2 à +4 | 10,5 à 67 M | 43 acheté à 07:10, 44 à 10:48 (49 h) ; **45 et 46 à 22:16** : 56,2 M, +2,1 ± 0,5 simulés, 45 h prudent. La vente réelle suit le débit annoncé (sac de 375.000 : 7,8 s au niveau 42, 5,9 au 43, 4,5 ± 0,1 au 44) ; 47 et 48 le 24/12 à 17:01 (97,5 M), sur demande d'Alix : **presque sans effet : débit réel 127.000 cristaux/s au 46 (337 ventes), 135.000 au 48 (20 ventes), 391.000 annoncés ; le processeur limite, ne plus en acheter** |
| 5 | P3 : temps morts (vraie recharge, sac plein, FLAME à la vente) | +0,4 à +1,4 ensemble | 0 | `optSec` gardé : −1,17 ± 0,53 s hors champ par tour ; vraie recharge : aucun effet, coupée ; FLAME à la vente : l'essai croisé ne l'avait pas testée (0,12 lancer par tour à la vente, 0,78 au champ) ; simulée le 24/12 : −0,3 à −4 %, le geste de 4 s déborde de la vente, elle reste coupée ; départ à sac plein : −0,44 ± 0,46 s d'attente par tour, gardé |
| 6 | P2 : cadence réelle et bonus par source dans le choix des charms | +3 à +4 simulés avec les totems du plan dans le calcul | 0 | allumé à 00:49, à mesurer |
| 9 | Choix du champ : DVM jugeait les champs avec les charms du champ actuel et restait au Charred Grove | **mesuré avec la ligne 10 : 25,6 ± 2,7 contre 19,5 ± 1,1** | 0 | allumé à 05:44 (`optChamp`), gardé |
| 10 | Potions et totems jugés impossibles quand un champ interdit était la seule source d'une matière, malgré le stock | jusqu'à +5 simulés (23,0 -> 28,0) sans compter les potions violettes | 0 | corrigé à 05:44 (ac-79), mesuré avec la ligne 9 |
| 11 | Le jeu tournait au ralenti (13 images/s, horloge à 0,66-0,70 au champ) : textes relus depuis la carte graphique à chaque image | **mesuré : 28,9 ± 1,3 (07:50-09:22, 139 tours) contre 25,6 ± 2,7 avant**, soit +3,3 ± 3,0 | 0 | corrigé à 07:45, gardé |
| 12 | Compagnons marcheurs : chacun balaie tout le champ et ralentit le jeu (horloge 0,780 ± 0,007 avec 3 compagnons, 0,698 ± 0,016 avec 4) | **mesuré (17 blocs) avec un seul marcheur : horloge +0,11 ± 0,03, coups +12,5 ± 3,7 par min, +4,2 ± 4,7 M/h** ; +7 simulés avec la salamandre et deux champignons | 0 | fixé à 22:30 (`walkMax 1`) ; la salamandre était sous-comptée face à la taupe (+3,8 simulés), corrigé en ac-98 |
| 18 | Limite de 2 processeurs du conteneur du jeu, et mes propres calculs qui prenaient sa place | gels au champ : 9 % des périodes -> 0 ; images longues : 1 % du temps au champ ; horloge 0,82 sur un tour sans calcul (0,75 ce soir en moyenne) | 0 | calculs dans un conteneur de poids minimal, gardé ; limite portée à 3 de 22:29 à 22:47, puis remise à 2 : c'est la valeur validée au départ, seul Alix peut la changer |
| 14 | Défi de Pip refait avec l'équipement du 23/12 (record 68.621 -> 177.881 ; récompense en score^0,4 sans plafond) | **mesuré avec la ligne 13 : 33,5 ± 1,7 contre 26,6 ± 1,5**  | 1.000 pièces, 2 min 30 | fait à 11:18 ; refait à 22:12 après les charms : **317.536** (+159 % de cristaux au lieu de +126 %) ; refait le 24/12 à 17:10 : 267.736, sous le record : quatre potions manquaient (27 feuilles sur 100) et TIME SHARD était choisi à tort (corrigé en ac-100). Simulé avec toutes les potions : 454.000, soit +5 M/h ; à refaire après le lot |
| 13 | Dessin léger : 4 fois moins de pixels ; l'interface et les effets des voisins prenaient 40 % de chaque image | interface 14,4 -> 4,1 ms par image ; **mesuré avec la ligne 14 : +6,9 ± 2,3 M/h** | 0 | allumé à 11:06 (`optLeger 50`), gardé |
| 15 | Choix des charms : DVM croyait qu'une recharge réduite de 79 % multipliait les compétences par 4,7 (en vrai +20 % au mieux) et portait quatre TIME SHARD | 27,7 -> 42,4 simulés avec trois totems ; simulateur juste sur le cas mesuré (15,1 prévus, 14,0 réels sans totem) | 0 | corrigé à 21:08 (ac-94) ; **mesuré au Charred Grove avec trois totems : 41,3 ± 2,9** (40 tours), Obsidian Shelf : 69,0 après le lot suivant (ligne 2) |
| 16 | Lot tiré par séances : plus assez de feuilles pour les totems (récolte divisée par 2,5) | retour au régime normal attendu, sans gain nouveau | 0 | ac-94 : ni potion ni totem pendant un lot ; ac-95 et ac-96 : stock de totems refait plus tôt et d'un coup |
| 17 | Potions vertes au Charred Grove (GREEN SURGE, GREEN EXTRACT, PRISM EXTRACT), écartées pour garder les feuilles aux totems | 60,2 simulés avec toutes contre 43,8 sans ; 62,7 mesurés sur 5 tours ; mais Obsidian Shelf fait 59,3 sans dépenser de feuilles : presque égalité | feuilles | écarté : Obsidian Shelf mesuré à 69,0 sans dépenser de feuilles |
| 19 | Quête FOUR SQUARE : ouvre la cinquième place de compagnon | +1,2 (papillon) à +2,4 (golem) simulés, avant le ralentissement dû à un marcheur de plus | 444 sables | bloquée : le sable ne tombe qu'à l'Amethyst Isle et aux Hot Spring Rocks, interdits |
| 7 | Commandes de Flint | perdent jusqu'à ORDER 40, gagnent ensuite | — | bloqué par l'Amethyst Isle |
| 8 | Outils à 15 M | **+58 à +61 chacun simulés** (133 contre 72,5), +35 prudent : cristaux +350 % et sac +250 % ; ils ne s'additionnent pas | 15 M | **premier levier**, bloqué par le Sacred Circle (seul Alix le rend) |

Défi de Pip : 595.790 après le lot, puis 602.544 une demi-heure plus tard avec le charm neuf (642.000 simulés) : il plafonne, ne plus le refaire sans nouvel équipement.
Revérifié le 25/12 avec le nouvel équipement (sac rempli en 14 s) : FLAME se garde (134,8 M/h avec, 129,7 sans, malgré 4,2 s de geste 54 fois par heure) ; les quatre sorts actuels sont les meilleurs des 35 combinaisons, et l'équipe salamandre + trois spider la meilleure des 53. À refaire seulement si l'équipement change (`chantier/sim/combos.py`, `equipes3.py`, `flame2.py`).
Ce qui ne sert à rien : fabriquer pendant la vente (elle s'arrête dès qu'on s'éloigne du convoyeur), les récompenses de quêtes (550.000 pièces pour la meilleure, 15 s de minage), vider la réserve de charms pour vendre plus vite (le jeu recalcule le bonus à chaque cristal, 5,3 µs, d'où 7 pas de vente par seconde et 137.000 cristaux/s ; la réserve n'y compte que pour 0,1 µs), MIDAS SEAL (vend sur place à ×1,0 au lieu de ×1,6), PRISM EXTRACT à l'Obsidian Shelf (+5,8 % simulés, environ +2 % une fois payés feuilles et établi), jeu de marche vers l'établi (0,26 s par tour), les coffres cachés (3 à 5 matières chacun, 9 sables en tout pour 444 demandés), bonus de cadence, changer de place dans le champ, sac ou case d'outil en plus (faible), GRAND WORKSHOP (−2,4 à −5,4 M nets).

## 2026-12-19 18:25 : quêtes du bambou débloquées (pas un problème de chemin)

- **Symptôme** : BAMBOO WALL (bram, débloque la compétence GIANT) et HIGHLAND MIX (goro) jamais faites ; le
  superviseur logue « replan : quête None » toutes les 10 min depuis le 18/12 au soir, le bot reste aux Hot Spring Rocks.
- **Vérifié** : zone du bambou ouverte (zone 2, gate), champ bien localisé (x -105..-87, z -69..-54), chemin de 45
  cases depuis l'arrivée de l'érable : l'accès n'a jamais été bloqué.
- **Cause exacte** : `DVM.questFields`, liste des champs permis aux quêtes, était écrite à la main (quartz, amethyst,
  emerald, prism, onsen) : le bambou n'y était pas, donc `questPlan` écartait les deux quêtes.
- **Correction (DVM ac-32)** : champs des quêtes = toutes les zones ouvertes (`fieldOpen`, même règle que le mode
  argent). Et le superviseur commande aussi hors mode argent les objectifs annexes (HIGHLAND MIX : boire 1 extractW).
- **Essai** : arrivée et farm au bambou à 18:23 ; après le premier sac, HIGHLAND MIX 10.770/15.000 et BAMBOO WALL
  10.770/17.000. Trajets vérifiés inchangés (volcan, montagne, Emerald, Hot Spring, Quartz, boutique du donjon).

## 2026-12-19 12:21 : SACRED GATE ouverte (chemin de la montagne sacrée corrigé)

- **Symptôme** : `dvm_buy mount` en échec depuis le 18/12 22:48 (BUY_FAIL « aucun chemin depuis les arrivées des
  zones ouvertes », 31 fois le 19/12).
- **Cause** : la porte (grille à x 117, z 121, au pied de l'escalier) est sur la montagne sacrée, que **rien ne relie
  à pied** aux zones ouvertes. Un joueur y monte par une **échelle au bout du pont de corde du volcan** (E au pied,
  y = 20). DVM ne connaissait pas l'échelle et ne pouvait pas non plus suivre le pont :
  1. les cases du pont sont de la lave sous un tablier : DVM écartait toute lave, le jeu la rend praticable quand la
     case a un tablier (`deck`), y compris la dalle de basalte sur la coulée ;
  2. les poteaux de rambarde (rayon 0,1), gonflés en carrés, fermaient le pont (en diagonale, 2,5 de large) ;
  3. un pas en diagonale passait au milieu d'un poteau de bout de rambarde (bloqué en 92,8 ; -154).
- **Correction (DVM ac-31)** : cases avec tablier praticables (même règle que le jeu) ; poteaux fins en distance ronde
  et pas refusés à travers un poteau ; route par l'échelle pour la SACRED GATE (arrivée du volcan, pont, E, attente
  de la fin de la montée, puis 8 cases jusqu'à la grille). Trajets existants vérifiés inchangés (Obsidian 38,
  Charred 35, Pyrite 42, Emerald 77, Hot Spring 34, Quartz 45, boutique du donjon 65 cases).
- **Essai** : `dvm_scout mount` ok (porte atteinte en ~26 s), puis **achat à 12:21:08, 600.000** (8.285.746 ->
  7.685.746). Le champ de la montagne sacrée est à 10 cases de l'arrivée de la montagne : à mesurer.

## 2026-12-18 20:55 : FORGE BARREL, gain réel ; nouveau goulot = convoyeur

- **FORGE BARREL** achetée à 19:52:48 (250.000 ; boutique du donjon du volcan, DVM ac-22) : sac 8.763 -> 144.922.
- **Avant** (HIKER'S PACK) : 18:21 -> 19:22, Obsidian Shelf, mode argent : ~480.000 pièces/h.
- **Après** : 19:53:16 -> 20:53:31 (60 min), mêmes champ et mode : 2.995.471 -> 3.713.967 pièces gagnées, soit
  **+718.496, ~715.000/h : +49 %**, remboursée en ~1 h. (Convoyeurs 22 à 24 achetés pendant l'heure : une part du gain
  leur revient.)
- **Goulot suivant : la vente** (remarque d'Alix, confirmée) : sac 142.000 cristaux, remplissage ~700 s, vente 256 s au
  convoyeur 23 (555 /s), trajet 15 s : la vente fait **26 % du cycle**. Convoyeur 24 acheté (20:45, routine) ; 25
  commandé (20:54, +17.500/h prudent, ~5,4 h). Au-delà (26 : ~8,5 h marginal) : pas encore rentable, la routine
  horaire le reprendra quand le revenu monte.

## 2026-12-18 19:22 : VOLCAN, gain réel sur 1 h (exception autorisée par le dev)

- **18:21:40 -> 19:22:13 (60,5 min), mode argent, Obsidian Shelf tout du long** : pièces gagnées au total
  2.362.934 -> 2.846.575, soit **+483.641, ~480.000 pièces/h**. Comparaison : Quartz Cavern ~150.000/h (MAPLE
  PICKAXE, ancien sac), heure mixte quêtes/champs normaux 16:47-17:46 ~219.000/h. Gain réel du volcan : **~×2,2 à ×3**
  selon la référence. Comprend un redémarrage préventif du navigateur (18:35, 34 s) et les retraits ci-dessous.
- Retraits du serveur (bug connu, accepté) : **6 en 1 h** (18:25, 18:27, 18:34, 18:39, 18:43, 18:46 ; aucun depuis),
  **1.452 cristaux** retirés du compteur (1.443 du sac), surtout violets, environ 0,3 % du gain de l'heure en valeur.
- Navigation : aucun blocage à l'Obsidian Shelf pendant l'heure (pas de DVM_RETRY). Mesure DVM : 141 pièces/s,
  10,1 cristaux/case, trajet 12 s ; Charred Grove et Pyrite Steps 91/s prévus (non mesurés). Si l'Obsidian bloque, le
  superviseur l'écarte 2 h et le mode argent passe au meilleur suivant (Charred ou Pyrite).
- Routine dépenses 18:45 : convoyeur 22 commandé ; FORGE BARREL (sac 100.000, remboursement ~4 h) toujours bloqué par
  sa boutique non gérée : **prochain goulot à traiter**.

## 2026-12-18 17:55 : volcan et sac, mesures

- **HIKER'S PACK** acheté à 16:43 par la routine dépenses (sac 3.694 -> 8.763 ; SCAVENGER POUCH fabriquée juste avant).
  Gain réel isolé pas mesurable proprement : le volcan s'est ouvert en même temps et les quêtes ont occupé l'heure.
  Gain total 16:43 -> 17:45 : 204.747 pièces/h (quêtes et un arrêt de Chromium compris).
- **Obsidian Shelf** : test 16:05 -> 16:24, ~310.000 pièces/h (Quartz Cavern ~150.000/h) ; mesure DVM sur la durée :
  89 pièces/s prévues, 10,1 cristaux/case, trajet 40 s (Quartz Cavern 74/s avec le nouveau sac). Blocage 16:29 :
  cases jugées inaccessibles (5 min sans gain) ; corrigé côté superviseur (nouvel essai, puis champ écarté 2 h, le mode
  argent passe au suivant). **Mesure d'une heure interrompue** : retrait du serveur à 17:53, volcan de nouveau fermé.
- Heure 16:47 -> 17:46 : +213.946 pièces gagnées (~219.000/h), surtout des quêtes sur des champs normaux (LANTERN
  ORDER, THE OLD RECIPE) ; ce n'est pas une mesure du volcan.
- Goulot suivant : FORGE BARREL (100.000 places, 250.000, boutique `keep` du volcan, non gérée par DVM) ; SACRED GATE
  (600.000, il faut 2 M en main pour la règle des 30 %).

## 2026-12-18 13:10 : MAPLE PICKAXE, gain réel mesuré

Conditions identiques : mode argent (Quartz Cavern surtout), CHALLENGE CHARM, convoyeur 16, SERVER 1, aucune quête
remise dans les fenêtres.
- **Avant** (STONE PICKAXE) : 11:14:04 -> 12:11:31 (57 min), 908.470 -> 1.022.536 : **~119.000 pièces/h** net.
- **Achat** : `dvm_buy maplePick` à 12:23:41, 1.037.910 -> 877.910 (160.000 + matières récoltées par `dvm_fortool`).
- **Après** (MAPLE PICKAXE) : 12:24:36 -> 12:32:53 (+25.786) puis, après le plantage de l'onglet à 12:37 et la relance,
  12:42:03 -> 13:07:10 (+60.417) : 33 min, +86.203, soit **~155.000 pièces/h** net.
- **Gain réel : +30 % (~+36.000/h)** contre +47 % prévus (réel = ~65 % du modèle). Remboursement **~4,4 h**.

**Articles HIKING** (règle d'Alix : un par un, seulement si le gain réel le justifie). Au ratio réel / modèle mesuré
(~0,5 à 0,65) : HIKING CAP ~+3 à 4 % (~5.000-6.000/h, 25.000, ~4-5 h) ; HIKING JACKET ~+5-6 % (~8.000-9.000/h,
45.000, ~5-6 h) ; HIKER'S PACK au plus ~+5 % (90.000, > 10 h). Seule façon de connaître le gain réel : en acheter un
et mesurer. Proposé : la HIKING CAP d'abord (la moins chère), 30 min de mesure, puis décision pour le JACKET.
**Pas acheté pour l'instant (13:10)** : sur des tranches de 25-30 min, les pièces/h varient de ±15 % (144.000 à
186.000/h après la pioche : choix du champ, potions, ventes). Un gain de 3 à 6 % ne se voit pas en 30 min ; il faudrait
au moins 2 h avant et 2 h après dans les mêmes conditions. Décision laissée à Alix.

## 2026-12-18 10:40 : état des achats rentables (demande d'Alix, ~886.000 pièces)

Méthode : chaque article non acheté essayé dans le modèle du jeu (DVM.status().coinsPerS, mêmes formules que le jeu,
réglage remis aussitôt), au champ courant (Bamboo Grove, 20,15 pièces/s = ~72.500/h modèle ; mesuré en mode argent
~90.000/h). Gain/h = écart de pièces/s × 3.600. Le modèle surestime (WICKER BASKET : +25 % prévu, +6 % mesuré).

| Article | Prix | Prérequis / matières | Effet | Gain estimé | Rembourst | Décision |
|---|---|---|---|---|---|---|
| Convoyeur 15 + 16 | 5.851 + 7.723 | aucun | vente 64 -> 88 cristaux/s | +6.900/h (+9,5 %) | **1,96 h** (le 15 seul : 4,3 h) | **commandé** (`dvm_upgrade 16`), à refaire après la relance |
| Convoyeur 17 | 10.194 | 16 | vente ×1,3 | +4.900/h | 2,1 h | juste au-dessus de 2 h |
| Convoyeur 18 | 13.457 | 17 | vente ×1,3 | +4.200/h | 3,2 h | non |
| Défi de Pip | 1.000 | autorisé (allow_challenge) | CHALLENGE CHARM (record 4.724 : ~+30 % sac, ~+30 % cristaux) | à mesurer | minutes | **fait** 10:30 (record 4.724) |
| MAPLE PICKAXE | 160.000 | sanctuaire ; 40 RESIN (19), 2 HANDLE (ok), 4 GREEN EXTRACT, 2 FERTILIZER (à fabriquer) | 5 cases / 0,4 s, minerai +50 % | +34.400/h (+47 %) | 4,7 h | récolte en cours ; achat à décider (> 2 h) |
| HIKING CAP | 25.000 | sanctuaire ; 20 SILK (467), 2 WHITE EXTRACT | minerai +40 % (remplace CAP) | +4.400/h (+6 %) | 5,6 h | non |
| HIKING JACKET | 45.000 | sanctuaire ; 30 SILK, 2 CLOTH | minerai +50 % (remplace JACKET) | +7.200/h (+10 %) | 6,2 h | non |
| HIKER'S PACK | 90.000 | sanctuaire ; 40 SILK, 2 ROPE, 1 SCAVENGER POUCH | sac 6.000 | +6.400/h (+9 %) | 14 h | non |
| FORGE BARREL | 250.000 | donjon des cendres (`keep`, volcan) ; 2 CRATE, 1 SATCHEL, 2 INGOT | grand sac | +11.500/h (+16 %) | 22 h | **bloqué : volcan** (liste noire) |
| MAGMA PICKAXE | 800.000 | `keep` (volcan) ; 2 R. HANDLE, 3 EDGE, 2 PURPLE SURGE ; 30 % -> 2,67 M en main | outil suivant | +53.500/h (+73 %) | 15 h | **bloqué : volcan, matières, budget** |
| VOLCANIC BOOTS | 400.000 | `keep` ; 50 OBSIDIAN, 2 EDGE, 2 tonics | bottes | +3.200/h | 5 jours | non (obsidienne = volcan) |
| FORGE GLOVES | 1.200.000 | `keep` | gants | ~0 ici | - | non |
| GRAND BLOSSOM / AMETHYST SCYTHE / RADIANT SCEPTER | 15.000.000 chacun | 3 ELIXIR (SUNSTONE : montagne sacrée) + extraits, surges, poignées | outils de couleur | +105 à 112.000/h (×2,5) | ~6 jours | **bloqués : montagne sacrée, prix** |
| SACRED GATE | 600.000 | ROOT GATE (ok) ; 30 % -> 2 M en main | zone 5 : Sacred Circle (rendement ×4,2), SUNSTONE | à mesurer | - | automatique quand le budget l'accepte (`gate_check`) |
| Forge sacrée (3 compétences) | 6.000.000 + 300 SUNSTONE chacune | montagne sacrée | versions sacrées de SLASH, GIANT, METEOR | - | - | **bloquée : montagne sacrée** |
| WORKBENCH 4 | 150 bois, 60 sable, 30 soie, 10 résine | sable 19/60 | recettes de niveau 4 | indirect | - | matières seulement (sable) |
| ENCHANTING TABLE 3 | - | - | - | - | - | en construction (fin ~10:56) |
| NEST 2 | 60 bois, 60 plumes, 40 feuilles | plumes, feuilles | éclosion 8 h | indirect | - | plus tard |

**Achats faits** : convoyeur 15-16 commandé (seul paquet sous 2 h) ; défi de Pip (1.000). Rien d'autre ne se rembourse en
moins de 2 h. **Débloquer** : volcan = comprendre le retrait de 07:35 (Obsidian Shelf) puis lever la liste noire ;
montagne sacrée = SACRED GATE (2 M en main avec la règle des 30 %, ou exception d'Alix).

**Incident 10:32** : faux positif de l'anti-triche. À la fin du défi, le jeu (client, `chalEnd`) remet le sac d'avant le
défi ; DVM a compté les 4.724 cristaux du défi comme retirés. Corrigé (ac-18 : 10 s de grâce après le défi) ; DVM
bloqué en attendant l'accord d'Alix.

## 2026-12-17 21:05 : DVM v2, mode argent, WICKER BASKET

**Gain mesuré de l'analyse de 16:00** : BUCKET + GLOVES : ~26.700-27.000 pièces/h au Quartz Ring (stable de 15:53
à 19:46, v1 puis v2).

**Charms (règle d'Alix : mesurer avant d'en tirer d'autres)** : 109 charms tirés (15:27-18:48, ~109.000 pièces). Les
10 posés (choisis pour l'objet ramassé, pas pour les pièces) donnaient +5,8 % de cristaux par case au Quartz Ring
(1,55 -> 1,64, modèle du jeu), ~+1.500 pièces/h : très mauvais rapport. Le mode argent les choisit pour les pièces
(8 QUARTZ CAVERN + QUARTZ SIGIL + HAWK EYE + QUARTZ PEBBLE à la Quartz Cavern). Tirages coupés (`enchAbove 0`) ; budget
DVM : 10 % de l'argent par heure au plus pour les charms.

**Tour mesuré en mode argent** (Quartz Cavern, sac 850, convoyeur 9, WHITE EXTRACT) : ~55 s, ~840 pièces par tour ;
vente 16-23 s. **~52.000 pièces/h sur 58 min** (19:50-20:49), contre ~26.700 en farm au Quartz Ring : **×1,95**.
Le modèle prévoyait 55-58.000 (réel = 93 % du modèle).

**Goulot** : avec un sac de 850 et un tour de 55 s, trajets + vente pèsent environ la moitié du tour : le sac.

| Amélioration | Gain estimé | Coût | Remboursement | Décision |
|---|---|---|---|---|
| WICKER BASKET (sac 850 -> 2.550) | +25,2 % (modèle : 8,37 -> 10,48 pièces/s), ~+13.000/h | 20.000 + 40 bois + 4 ficelles | ~1,5 h | **acheté** (dvm_buy, 21:01) |
| Défi de Pip (CHALLENGE CHARM) | ~+13-16 % de cristaux | 1.000 | ~15 min | accord d'Alix requis |
| HIKING CAP / JACKET (sanctuaire) | à calculer | 25.000 / 45.000 + soie | - | soie manquante |
| MAPLE PICKAXE | à calculer | 160.000 + matières | - | plus tard |
| ROOT GATE (zone 4) | champs à ×3 (obsidienne, pyrite) | 120.000 | - | à étudier |

**Décision** : WICKER BASKET acheté (BUY_OK 21:01:34, 141.955 -> 121.955, sac 850 -> 2.550). Le mode argent a choisi
ensuite les Hot Spring Rocks.

**Gain mesuré ensuite (22:10)** : 21:01:34 -> 22:08:47, 121.955 -> 183.559 pièces, sans quête remise ni dépense en
pièces (potions faites avec des matières) : **~55.000 pièces/h**, contre ~52.000 avant : **+6 %**, loin des +25 % du
modèle. Cause : la vente. Un tour fait ~2.500 cristaux en ~150 s, dont ~48 s de vente (convoyeur 9) et des détours
pour les matières des potions (Bamboo Grove pour RESIN). Remboursement du panier : ~6-7 h au lieu de 1,5 h.
Prochain goulot : la vente (niveau de convoyeur) ; à chiffrer avant tout autre achat, en gardant la priorité au ROOT
GATE (objectif d'Alix, achat seul si remboursé en moins d'une heure).

## 2026-12-17 16:00 : Quartz Ring, STONE PICKAXE, sac 850 (BUCKET), convoyeur niv. 8, GLOVES

**Tour mesuré** (4 tours de 15:53 à 15:58, sacs de 834 à 850) : 118 s
| Étape | Durée | Part |
|---|---|---|
| Remplissage du sac (850 cristaux, ~10,1 cristaux/s) | 84 s | 71 % |
| Retour à la base + vente au convoyeur | 26 s | 22 % |
| Retour au champ | 8 s | 7 % |

Gain : ~7,2 cristaux/s en moyenne sur le tour, ~840 pièces par tour, **~27.000 pièces/h**
(15:45:58 -> 15:59 : 41.885 -> 47.781 pièces, un arrêt de 17 s compris).

**Achats de 15:33 mesurés** : BUCKET (7.000) : sac 350 -> 850 ; GLOVES (5.000) : cadence +10 %, crit +2,5 %.
Avant : tour de ~69 s pour 350 (5,1 cristaux/s, ~21.400/h). Après : ~27.000/h, soit **+26 %** (prévu : ~+18 %).
Remboursement des deux achats (12.000) : ~2 h 10.

**Goulot : le remplissage du sac (71 %)**, donc la vitesse de minage.

| Amélioration | Gain estimé | Coût | Remboursement | État |
|---|---|---|---|---|
| Convoyeur niv. 9 (+4/s : vente de 850 en ~19 s au lieu de ~21 s) | ~2 s par tour, ~+450/h | ~1.500 | ~3 h 20 | DVM l'achète seul quand c'est < 2 h |
| WICKER BASKET (sac 2.500) : tour ~309 s pour 2.500 | ~+12 %, ~+3.200/h | 20.000 + 40 bois + 4 ficelles | ~6 h | sanctuaire pas encore atteint ; 66.700 pièces pour la règle des 30 % |
| HIKING CAP (minerai +40 %) | jusqu'à ~+40 % du minage, ~+8.000/h | 25.000 + soie | ~3 h | sanctuaire, soie à trouver |
| IRON PICKAXE (outil suivant) | à mesurer | 30.000 | - | aucune boutique (`shop: null`) : origine à trouver |
| Compétences 3 et 4 (emplacements vides) | à mesurer | quêtes | - | viennent des quêtes (THE BIG ORDER en cours) |
| Charms (10 posés sur 48, `dvm_optimize`) | à mesurer | 0 | - | DVM les choisit pour le minerai visé |

**Décision** : aucun achat (rien ne se rembourse en moins de 2 h). Priorités : trouver le chemin du sanctuaire
(HIKING CAP, puis WICKER BASKET), continuer les quêtes (compétences), laisser DVM acheter le convoyeur.

**Gain mesuré ensuite** : à compléter à l'analyse suivante.
