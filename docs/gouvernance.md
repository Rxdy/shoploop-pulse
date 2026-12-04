# Gouvernance, sécurité, DMBOK — groupe 1 (rôle : responsable gouvernance et restitution)

## D1. Matrice RACI
R = réalise · A = approuve (un seul par ligne) · C = consulté · I = informé.
Rôles dans ShopLoop (le PoC n'a pas de vrais titulaires : ce sont les rôles que l'organisation cible devrait nommer).

| Activité | Data owner (direction e-commerce) | Data steward | Data engineer | Data architect | Resp. conformité (DPO) |
|---|---|---|---|---|---|
| Définir la donnée (sens, format, règles) | **A** | R | C | C | C |
| Produire ou charger la donnée | I | C | R | **A** | I |
| Contrôler sa qualité | **A** | R | C | I | I |
| Donner l'accès | **A** | C | R | C | C |
| Fixer expiration et rétention | **A** | I | C | R | C |

Lecture et justification, ligne par ligne :
- **Définir** : le propriétaire métier tranche le sens (« le CA exclut les commandes annulées et retournées ») ; le steward le rédige dans le dictionnaire ; le DPO est consulté parce que la définition fixe quelles données personnelles existent.
- **Produire/charger** : l'architecte est responsable du *schéma de flux* (source → Redis, un seul sens) donc approbateur ; l'ingénieur écrit et exécute `load.py`.
- **Qualité** : le steward exécute les contrôles (`verify.py`, rapport de qualité) ; le propriétaire approuve car il arbitre les cas ambigus (153 commandes dont le total ≠ somme des lignes).
- **Accès** : l'ingénieur crée les ACL, mais c'est le propriétaire qui autorise ; le DPO est consulté pour tout ce qui touche aux données personnelles.
- **Expiration et rétention** (angle « gouvernance » imposé au groupe 1) : **le data owner fixe les durées** parce qu'elles traduisent un besoin métier (30 min d'inactivité = durée de vie d'une intention d'achat) ; l'architecte traduit en paramètres (TTL, `RETENTION`, persistance) ; le DPO est consulté car une durée de conservation est aussi une obligation légale.

Contrôle de cohérence : 1 seul **A** par ligne (5 lignes, 5 A) ; chaque rôle a au moins un R ou A, sauf le DPO, volontairement uniquement C/I (il conseille et contrôle, il n'exécute pas : indépendance).

## D2. Règle d'accès et de protection des données personnelles
Données concernées dans le jeu (`users.csv`) : **e-mail, téléphone, adresse, date de naissance** ; par extension `user_id` (pseudonyme, donc encore personnel au sens du RGPD).

**Règle** :
1. *Finalité* : les usages de Redis (paniers, limitation de débit, ventes, métriques) n'ont besoin d'aucune de ces données. → **Elles ne sont pas chargées dans Redis**, `user_id` compris (minimisation).
2. *Où elles vivent* : uniquement dans la source de vérité (base relationnelle cible ; `users.csv` dans le PoC). Tout accès à ces champs passe par le data owner (autorisation) avec avis du DPO, et est journalisé.
3. *Dans Redis* : accès par comptes nominatifs au moindre privilège, jamais par `default`.
   - `app_paniers` : seulement `cart:*` et `rl:*`, 20 commandes listées ;
   - `analyste` : lecture seule des séries `ca:*`, `orders:*`, `site:*` par clé explicite (`TS.RANGE/GET/INFO`) ; aucun accès aux paniers ; ni écriture, ni `KEYS`, ni `FLUSHALL`.
4. *Traçabilité* : les refus sont consignés (`ACL LOG`).

**Mesure technique dans le PoC (preuves rejouables)**
- `verify.py` : scanne toutes les clés et valeurs de Redis, cherche e-mail, téléphone et `user_id` → **0 occurrence** ; test négatif réalisé (un e-mail injecté fait échouer le contrôle).
- `acl_demo.py` → `resultats/d_acl.json` : `analyste` lit `TS.RANGE ca:hour` ✔ ; `HGETALL cart:S000001` ✘ NOPERM ; `TS.ADD` ✘ ; `KEYS *` ✘ ; `FLUSHALL` ✘ ; `app_paniers` lit un panier ✔, lit une série ✘ ; `ACL LOG` : 10 entrées, dont 2 de bruit (`client|setinfo`, poignée de main du client redis-py).
- **Constat de sécurité mesuré** : avec `+ts.mrange` (ou `+ts.queryindex`), un compte limité à `~ca:* ~orders:* ~site:*` **voit une série hors de ses motifs de clés** (`meta:serie_secrete`), alors que `TS.RANGE` direct sur cette clé est refusé. Ces commandes sélectionnent par *labels* et contournent le filtrage par clés. Ce contournement ne laisse **aucune entrée** dans `ACL LOG` (seul le refus direct y figure) : on ne pourrait pas le détecter après coup. → commandes retirées du compte `analyste`.
- **Écarts assumés (non couverts)** : (i) le compte `default` reste ouvert sans mot de passe avec toutes les commandes — `load.py` l'utilise ; (ii) le port 6379 est publié par `docker-compose.yml` sans TLS ; le conteneur démarre avec `--protected-mode no` ; (iii) les ACL créées par `ACL SETUSER` sont perdues à chaque redémarrage (`aclfile` vide) : démontré par `persistence_demo.py` → `acl_demo.py --apply` les recrée.

## E. Positionnement par rapport au DAMA-DMBOK (v2)
Niveaux : **couvert** = élément concret en place et vérifiable ; **partiel** = en place mais incomplet ou non vérifié ; **non couvert** = absent.

| Domaine du DMBOK | Couverture | Preuve tirée du PoC | Action pour combler l'écart |
|---|---|---|---|
| **Gouvernance des données** (commun) | Partiel | RACI 5 rôles × 5 activités, un A par ligne (D1). Décisions chiffrées et attribuées : TTL panier 1 800 s (sujet), limite N = 5 (max observé 3 recherches/min sur 18 707 fenêtres), rétention des séries `site:*` 90 j brut / 400 j agrégé (`bonus.py` → `TS.ALTER`, rien supprimé car 30 j de données) ; `ca:*` : aucune rétention fixée (214 j de données : à décider par le data owner). **Qui fixe expiration et rétention : le data owner (A), l'architecte propose (R)** | Aucun titulaire réel nommé, durées non validées par le DPO : faire valider TTL et rétention par le propriétaire et le DPO, les inscrire dans le dictionnaire (colonne « durée de vie »), revue annuelle |
| **Sécurité des données** (commun : e-mail, téléphone, adresse, date de naissance) | Partiel | 0 donnée personnelle dans Redis (`verify.py`, test négatif fait) ; 2 comptes ACL moindre privilège, refus consignés dans `ACL LOG` ; contournement `TS.MRANGE` mesuré et fermé, et **invisible dans `ACL LOG`** (D2) | `default` ouvert, 6379 publié sans TLS, ACL perdues au redémarrage : `ACL SETUSER default off` + compte chargeur dédié, `aclfile` monté dans le volume, publier sur `127.0.0.1`, activer TLS |
| **Métadonnées** (commun) | Partiel | `docs/dictionnaire_donnees.md` : 10 familles de clés (type, sens, origine, durée de vie, caractère personnel), 3 fichiers sources champ par champ, règles de nettoyage chiffrées. Métadonnées *dans* Redis : labels des séries (`site, metric, level, agg`) et `meta:load` (date, TTL, taille de l'échantillon) | Le dictionnaire est un fichier, sans lien automatique avec la base ni lignage : générer la liste des clés depuis `common.py`, stocker une version du schéma dans `meta:load` |
| **Stockage et opérations** (propre) | Partiel | Expiration prouvée : `r1_paniers.py` (TTL 5 s → `EXISTS` = 0 ; une `page_view` renouvelle le TTL). Rétention : démo `RETENTION 1 h` (la fenêtre se mesure **depuis le dernier échantillon**). **Persistance mesurée** (`persistence_demo.py`) : RDB seul, AOF off ; `docker stop/restart` ne déclenche **aucune sauvegarde finale** (écritures postérieures au dernier snapshot perdues) ; `SHUTDOWN SAVE` conserve tout ; `docker kill` perd ce qui suit le dernier snapshot | Ce qui doit survivre : les **séries** (historique) ; peuvent expirer : paniers (30 min), compteurs (60 s), cache (5 min). → AOF `everysec` (perte ≤ 1 s) pour les séries, instance séparée sans persistance pour paniers et compteurs, arrêt par `SHUTDOWN SAVE`, copie du RDB + test de restauration (non fait) |
| **Intégration et interopérabilité** (propre : ingestion de flux d'événements) | Partiel | Ingestion rejouable (`load.py`, 4 s pour 147 023 événements) avec les défauts d'un vrai flux : 100 doublons d'`event_id` retirés, 51 inversions d'ordre remises dans l'ordre, 502 références produit orphelines isolées et comptées ; **mêmes scripts Lua** pour le rejeu et pour la production ; `verify.py` recalcule indépendamment (15 contrôles) | Lot CSV, pas un flux temps réel ; les 502 rejets sont comptés mais pas conservés : consommer via Redis Streams (groupe de consommateurs, non testé ici) + file de quarantaine pour les rejets |
| **Architecture des données** (propre : place de Redis, cycle de vie) | Partiel | Redis = couche d'état et d'agrégats **à côté** d'une source de vérité (flux à sens unique source → Redis, reconstruisible en 4 s). Cycle de vie par type : cache 5 min → panier 30 min → compteurs 60 s → séries brutes 90 j → agrégats 400 j. Empreinte mesurée : 1,2 Mo au total ; panier ≈ 76 o ; `site:requests` ≈ 1,7 o/échantillon contre ≈ 7,3 o pour `latency_ms` (valeurs décimales moins compressibles) | Pas de plan de montée en charge chiffré ni de `maxmemory`/politique d'éviction définis : mesurer à 10× le volume, fixer `maxmemory` + `noeviction` pour les séries |

Question guide du sujet — « Quelles données de ShopLoop peut-on laisser expirer sans risque, et lesquelles doivent survivre à un redémarrage ? » :
| Donnée | Peut expirer ? | Pourquoi | Survie au redémarrage |
|---|---|---|---|
| Compteurs de débit (60 s) | Oui, sans risque | n'ont de sens que dans la minute | inutile |
| Cache de fiches (5 min) | Oui, sans risque | reconstructible depuis la source | inutile |
| Paniers (30 min) | Oui, avec un coût commercial | un panier perdu = une intention d'achat perdue, pas une perte comptable | souhaitable, pas critique |
| Séries CA et métriques | **Non** | historique : base des décisions et des audits ; le brut n'est pas recalculable depuis Redis seul | **obligatoire** (AOF + sauvegarde) |
