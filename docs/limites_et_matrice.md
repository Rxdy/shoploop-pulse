# Limites (F), matrice comparative (G) et cohabitation clé-valeur / série temporelle

## F. Un besoin que Redis gère mal : la recommandation collaborative
**Besoin ShopLoop** : « pour un client donné, 5 produits qu'il n'a pas achetés, achetés par des clients qui ont des achats en commun avec lui » (requête N3 du groupe graphe). C'est un parcours à **2 sauts** : client → ses produits → autres acheteurs de ces produits → leurs produits.

**Ce que fait Redis** : il répond à une question dont la clé est connue d'avance. Il faut donc précalculer deux index inversés (un SET `basket:{client}` et un SET `buyers:{produit}`), puis enchaîner les lectures côté client.

**Mesure sur le jeu (`limites_demo.py` → `resultats/f_limites.json`)**, commandes valides (hors annulées/retournées), 1 885 clients avec achats :
- **3 001 clés d'index** à maintenir (1 885 + 1 116), à mettre à jour à chaque commande ;
- une recommandation exige **285 lectures de SET en médiane**, 636 au 90ᵉ centile, **1 693 au maximum** ;
- exemple : le client `U00003` a acheté 3 produits ; ils ont **319 autres acheteurs** ; calculer ses 5 recommandations coûte **323 lectures de SET** puis un décompte côté client. Résultat : `P0071` (94 acheteurs communs), `P0445` (80), `P0594` (65), `P1058` (64), `P1092` (60).

**Nuance honnête** : ce n'est pas impossible. Avec les mêmes index, `ZUNIONSTORE` sur les 319 paniers puis `ZREVRANGE` fait le travail côté serveur en quelques commandes (non testé ici) ; mais cela écrit une clé temporaire, suppose le modèle choisi *avant* la question, et chaque nouvelle question (3 sauts, plus court chemin entre deux clients — le bonus N) demande un nouveau modèle.

**Ce qu'un graphe fait mieux** (Neo4j, non exécuté par notre groupe) : les relations `ACHETE` sont stockées comme adjacences, sans index à maintenir, et la question s'écrit en un motif :
`MATCH (u:User {id:$u})-[:BOUGHT]->(:Product)<-[:BOUGHT]-(v:User)-[:BOUGHT]->(r:Product) WHERE NOT (u)-[:BOUGHT]->(r) RETURN r.id, count(DISTINCT v) AS score ORDER BY score DESC LIMIT 5`.

Autres limites rencontrées pendant le PoC (toutes mesurées) :
- **Persistance faible par défaut** : RDB seul, `docker stop/restart` sans sauvegarde finale, perte des écritures récentes (cf. DMBOK, stockage).
- **ACL par clé contournée** par les commandes à labels `TS.MRANGE`/`TS.QUERYINDEX` (cf. `gouvernance.md`).
- **Pas de fenêtre glissante native** dans RedisTimeSeries : la moyenne 24 h est calculée côté client.
- **Une seule fenêtre fixe** : à cheval sur deux minutes, 10 requêtes passent au lieu de 5 (`r2_rate_limit.py`).

---

## G. Colonne « Clé-valeur et série temporelle » de la matrice comparative
(à recopier dans le tableau partagé)

| Critère | Clé-valeur et série temporelle (Redis Stack) |
|---|---|
| **Modèle de données** | Clés → valeurs typées (STRING, HASH, SET, ZSET, JSON) et séries (horodatage ms, valeur décimale) avec labels. Pas de schéma, pas de jointure : on accède par la clé exacte ou par plage de temps. |
| **Cas d'usage idéal** | État éphémère à très faible latence : paniers, sessions, quotas, caches ; métriques horodatées agrégées (CA par heure, latence, erreurs). |
| **Points forts** | Latence en microsecondes (lecture d'une fiche en cache ≈ 150 µs mesurés, client Python local) ; expiration native par clé (`EXPIRE`) ; opérations atomiques via scripts Lua ; séries avec compaction automatique et rétention natives et très compactes (`site:requests` ≈ 1,7 octet/échantillon) ; 3,3 Mo pour tout notre jeu. |
| **Limites** | Pas de requête ad hoc ni de relations (recommandation collaborative = 285 lectures de SET en médiane) ; tout en RAM ; persistance par snapshot : écritures récentes perdues à l'arrêt brutal ; sécurité fine fragile (`TS.MRANGE` contourne les ACL par clé) ; pas de moyenne glissante native. |
| **Cohérence et transactions** | Exécution mono-thread : chaque commande et chaque script Lua est atomique (aucun entrelacement). `MULTI/EXEC` n'a pas de retour arrière. Durabilité : RDB (perte possible de minutes) ou AOF `everysec` (≈ 1 s) ; réplication asynchrone. Pas d'ACID complet. |
| **Passage à l'échelle** | Vertical (RAM) puis horizontal par Redis Cluster (16 384 slots, partitionnement par clé ; les opérations multi-clés exigent le même slot, d'où le `{session}` comme étiquette de clé) ; réplicas pour la lecture. Coût = mémoire. Non testé au-delà de 147 k événements. |
| **Requête typique** | `TS.RANGE ca:orders - + AGGREGATION sum 3600000 EMPTY` (CA par heure, heures vides à 0) ; `EVALSHA cart_add cart:S000001 P0884 1800` (ajout atomique + TTL). |
| **Difficulté de prise en main** | Faible pour les clés/HASH/TTL (commandes courtes) ; moyenne pour TimeSeries (politique de doublons obligatoire quand deux points partagent une seconde, règle de compaction à créer *avant* l'ingestion, `LATEST` pour le dernier bucket, `EMPTY` pour les heures vides) ; élevée pour exploiter proprement persistance et ACL (pièges rencontrés : sauvegarde absente à l'arrêt Docker, ACL perdues au redémarrage, contournement `MRANGE`). |

---

## Pourquoi clé-valeur et série temporelle cohabitent dans une même architecture (attente propre au groupe 1)
**Ils répondent à deux questions complémentaires sur le même flux d'événements.** La clé-valeur dit *où en est* un objet maintenant (panier, quota : état courant, durée de vie courte, écrasé en permanence) ; la série temporelle dit *comment cela a évolué* (CA par heure, latence : historique, durée de vie longue, jamais réécrit). Les mêmes événements alimentent les deux : un `add_to_cart` modifie l'état du panier, un achat entre dans la série de CA.

**Arguments pour cohabiter** (ce que nous avons observé) :
1. Une seule technologie à installer, sécuriser, superviser et sauvegarder ; mêmes outils (`redis-cli`, RedisInsight, ACL) pour les deux.
2. Les deux se complètent dans l'analyse : la vente flash du 12/09 apparaît dans les métriques (requêtes ×7, T2) **et** dans le CA (60 657 € à 18 h contre ≈ 10 000 € pour les meilleures heures ordinaires, T1) ; la limite de débit R2 se règle avec ce que T2 montre du trafic.
3. Coût mémoire marginal : paniers ≈ 0,47 Mo, séries ≈ 0,69 Mo.

**Arguments contre** (ce qui impose de séparer en production) :
1. **Cycles de vie opposés** : paniers 30 min, compteurs 60 s, séries 90–400 jours. Une seule politique de persistance sert mal les deux : les séries exigent AOF, les paniers non.
2. **Une seule mémoire** : un pic de paniers (vente flash : 168 sessions actives contre 12 en médiane) peut évincer des séries si `maxmemory` est atteint.
3. **Sécurité** : un même serveur sert un usage applicatif (écriture rapide) et un usage analytique (lecture) → il faut des comptes séparés, et nous avons vu que le filtrage par clé fuit sur les commandes à labels.

**Conclusion** : cohabitation justifiée pour un PoC et de petits volumes (une instance, séparation par préfixes et par ACL) ; en production, **deux instances** (ou deux bases) : paniers/compteurs sans persistance, séries avec AOF et sauvegarde.
