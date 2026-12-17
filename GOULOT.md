# Goulot du gain par heure

Routine d'Alix du 2026-12-17 (détail dans CLAUDE.md, « Routine goulot ») : toutes les heures et après chaque achat ou
quête rendue. Les 20 dernières analyses, la plus récente en premier. Chiffres mesurés (journal de DVM, argent du jeu).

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
