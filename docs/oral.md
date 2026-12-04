# Oral — 10 minutes (6 min de démonstration + 4 min de questions)

Chaque membre doit pouvoir répondre à tout. Répartition conseillée de la parole : **ingénieur** = 1 à 3, **steward** = 4, **gouvernance** = 5 et 6.
Préparer avant de passer : `./run_all.sh` (≈ 1 min) puis relancer `python src/load.py` ; l'interface web (`python app/server.py`, http://127.0.0.1:8080) peut remplacer les commandes : onglets Paniers, Débit, Ventes, Anomalies, Qualité & accès. Diaporama : `livrables/diaporama.pptx`.
Avant de passer **juste avant** de monter (les paniers expirent 30 min après le chargement). Terminal + RedisInsight (http://localhost:8001) ouverts.

## Déroulé de la démonstration (6 min)
| Min | Qui | Quoi | Commande / écran | Phrase à dire |
|---|---|---|---|---|
| 0:00 | gouvernance | Le besoin et le choix | rapport.pdf, section A | « Deux besoins : un état qui meurt (panier, quota) et un historique (CA, trafic). Redis les sert par clé exacte et par plage de temps. » |
| 0:45 | ingénieur | Chargement et défauts | `python src/load.py` → `rapport_qualite.json` | « 100 doublons d'`event_id` supprimés, mais **235 `purchase` identiques conservés** : c'est une quantité, pas un doublon. » |
| 1:45 | ingénieur | R1 : panier + expiration | `python src/r1_paniers.py --ttl 5` (ou onglet Paniers) | « 6 198 paniers. Je montre l'expiration avec un TTL de 5 s : même code Lua qu'en production ; avec 1 800 s on attendrait 30 min. » |
| 2:45 | ingénieur | R2 : un cas accepté, un refusé | `python src/r2_rate_limit.py` | « N = 5 car le maximum humain observé est 3 ; la rafale de 7 en laisse passer 5. » |
| 3:30 | ingénieur | T1 : CA par heure | `python src/t1_ventes.py` ; RedisInsight : série `ca:hour` | « 7 038 commandes, 3,67 M€ ; les deux heures du 12/09 dominent. » |
| 4:15 | steward | T2 : vente flash et panne | `python src/t2_anomalies.py` | « 12/09 18:00–19:59 : trafic ×7, latence ×2 (261 ms, loin du seuil de 1 000 ms) → vente flash. 19/09 14:10–14:49 : trafic qui s'effondre, latence ×22 → panne. Deux règles, deux signatures. » |
| 5:00 | steward | La preuve | `python src/verify.py` | « 15 contrôles recalculés **sans Redis** : tous PASS. » |
| 5:30 | gouvernance | Sécurité | `python src/acl_demo.py` (ou `resultats/d_acl.json`) | « Aucun e-mail ni téléphone dans Redis. Et j'ai trouvé que `TS.MRANGE` contourne les ACL par clé. » |

## Questions probables et réponses courtes
**Modélisation**
- *Pourquoi un HASH et pas du JSON ?* Accès par une clé, quantités modifiées atomiquement (`HINCRBY`), expiration du panier entier ; le JSON obligerait à lire-modifier-écrire.
- *Pourquoi le TTL est-il renouvelé par un `page_view` ?* « Inactivité » = aucune activité de la session ; sinon un client qui navigue 40 minutes perdrait son panier. Les sessions durent ≤ 43 min, l'écart max entre événements est 120 s.
- *Pourquoi un script Lua ?* `INCR` puis `EXPIRE` en deux appels peuvent laisser un compteur sans expiration (fuite) et deux clients peuvent dépasser la limite ; un script s'exécute d'un bloc.
- *Pourquoi une règle de compaction et une série brute ?* Le brut garde la possibilité de refaire d'autres agrégations ; la compaction donne l'heure sans recalcul. Elle doit être créée **avant** l'ingestion (elle ne rétro-agit pas).
- *Pourquoi `DUPLICATE_POLICY SUM` ?* 78 commandes partagent la même seconde ; sans SUM, la deuxième serait rejetée et le CA faux.
- *Pourquoi un `orders:count` séparé ?* Un `COUNT` de compaction compte des **points**, pas des commandes (les points d'une même seconde fusionnent).

**Données**
- *Pourquoi `total_amount` fait foi ?* C'est le montant de l'en-tête de commande ; 153 commandes divergent de la somme des lignes, dans les deux sens (73/80) : bruit, pas biais. Écart total mesuré : 5 743 € sur 3,67 M€ (0,16 %).
- *Pourquoi exclure `cancelled` et `returned` ?* L'argent n'est pas conservé. `pending`/`shipped` comptent : commande passée. Le sujet ne définit pas le CA : hypothèse, sensibilité mesurée (livrées seules : −9,1 % ; toutes commandes : +13,4 %).
- *Comment savez-vous que `31/08/2026` est jour/mois ?* 253 valeurs ont un premier champ > 12, aucune un deuxième > 12.
- *Pourquoi ne pas interpoler les 60 minutes manquantes ?* Inventer une mesure fausserait la détection ; aucune n'est dans une plage d'anomalie.
- *Pourquoi médiane par heure pour T2 ?* Le trafic suit le rythme jour/nuit (médiane 1/min à 3 h, 93/min à 20 h) ; une moyenne serait tirée par l'anomalie elle-même.

**Gouvernance et sécurité**
- *Qui fixe les durées ?* Le data owner (A), parce que 30 min traduit un besoin métier ; l'architecte les traduit en TTL/rétention ; le DPO est consulté.
- *Pourquoi aucune donnée personnelle dans Redis ?* Aucun usage n'en a besoin (minimisation, RGPD art. 5). `user_id` aussi : un pseudonyme reste une donnée personnelle.
- *Qu'est-ce qui reste faible ?* `default` sans mot de passe, 6379 sans TLS, ACL perdues au redémarrage ; nous l'avons mesuré et listé avec l'action.
- *Qu'est-ce qui doit survivre à un redémarrage ?* Les séries (historique) ; les paniers/compteurs/cache peuvent expirer. Mesuré : `docker stop` ne sauvegarde pas (cause prouvée : le script d'entrée sort sur SIGTERM et le conteneur est tué avant l'arrêt de Redis) ; `SHUTDOWN SAVE` oui.

**Limites et comparaison**
- *Ce que Redis fait mal ?* La recommandation collaborative : 285 lectures de SET en médiane (jusqu'à 1 693), 3 001 index à maintenir ; un graphe l'écrit en un motif. Honnêtement : faisable avec `ZUNIONSTORE`, non testé.
- *Pourquoi KV et série temporelle dans le même outil ?* Même flux, deux questions (état / historique), une seule technologie à opérer ; mais cycles de vie opposés → en production, deux instances.
- *Le bonus cache aide-t-il ?* ×35 contre un fichier relu à chaque fois, **×0,05 contre un SQLite indexé en mémoire** : le gain dépend de la source.
- *Qu'avez-vous demandé à l'IA, qu'avez-vous refusé ?* README § 7 : l'IA a dit qu'un `docker restart` sauvegarde ; nous avons mesuré que non.
