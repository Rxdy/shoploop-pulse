# ShopLoop Pulse — PoC Redis Stack (clé-valeur + série temporelle)

Dépôt : https://github.com/Rxdy/shoploop-pulse (public).

Évaluation « Management de la donnée » · **Groupe 1** · Alexis Carlier, Rudy Alves, Josselin Antony.
Cas fil rouge : ShopLoop (e-commerce). Paradigme : Redis Stack (RedisTimeSeries, RedisJSON).

| Livrable demandé | Où |
|---|---|
| Code + README de lancement | `src/`, ce fichier, `run_all.sh` |
| Document de 2 pages (A, D, E, F) | `livrables/rapport.pdf` (+ dossier détaillé : `livrables/dossier_technique.pdf`) |
| Colonne de la matrice comparative (G) | `docs/limites_et_matrice.md` (et diapositive 12) |
| Oral de 10 minutes : diaporama | `livrables/diaporama.pptx` et `diaporama.pdf` ; notes et questions probables : `docs/oral.md` |
| Démonstration (interface web) | `app/` : `python app/server.py` |

## 1. Lancer (≈ 1 minute)
```bash
# 0. Placer les fichiers du sujet dans data/ (voir data/README.md : ils ne sont pas versionnés)
docker compose up -d --build                           # Redis Stack (127.0.0.1:6379, RedisInsight :8001) + interface de démonstration http://127.0.0.1:8080 (conteneur eval-web)
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run_all.sh                                           # chargement, R1, R2, T1, T2, vérification, ACL, limites, bonus
./run_all.sh --persistance                             # + test de redémarrage (≈ 1 min, redémarre le conteneur eval-redis)
.venv/bin/python app/server.py                         # (au choix, sans Docker) la même interface en local : http://127.0.0.1:8080
```
Python 3.11+ ; **bibliothèque standard + `redis` uniquement**. Variables : `REDIS_HOST`, `REDIS_PORT`, `EVAL_DATA`, `CART_TTL_S`, `RATE_LIMIT_N`.
Les fichiers de `data/` ne sont **jamais modifiés**. Les paniers expirent 30 min après le chargement (c'est le sujet) : relancer `src/load.py` avant la démonstration.
Le `docker-compose.yml` de ce dépôt dérive de celui du sujet ; différence assumée : ports publiés sur `127.0.0.1` seulement.

## 2. Organisation du dépôt
```
README.md · requirements.txt · docker-compose.yml · run_all.sh
src/         code du PoC (common.py règles de nettoyage · scripts_lua.py · load.py · r1/r2/t1/t2 · verify.py · acl_demo.py · persistence_demo.py · docker_stop_cause.py · limites_demo.py · bonus.py)
app/         interface web de démonstration (server.py + static/index.html)
data/        jeu de données du sujet (non versionné, voir data/README.md)
resultats/   sorties mesurées de chaque script (JSON/CSV), source de tous les chiffres des documents
docs/        dictionnaire_donnees.md · gouvernance.md (RACI, règle d'accès, DMBOK) · limites_et_matrice.md · oral.md
livrables/   rapport.pdf (+ source HTML) · diaporama.pptx (+ build_diaporama.py qui lit resultats/)
```
| Script (`src/`) | Rôle | Lettre du sujet |
|---|---|---|
| `common.py` · `scripts_lua.py` | connexion, **toutes** les règles de nettoyage · scripts atomiques (panier, limiteurs) | A, B |
| `load.py` | chargement reproductible, purge des seules clés du PoC, `rapport_qualite.json` | B |
| `r1_paniers.py` · `r2_rate_limit.py` · `t1_ventes.py` · `t2_anomalies.py` | requêtes imposées | C |
| `verify.py` | recalcul **indépendant** en Python pur, 15 contrôles PASS/FAIL | C |
| `acl_demo.py` · `persistence_demo.py` · `docker_stop_cause.py` | règle d'accès (ACL réelles) · survie à l'arrêt · cause prouvée de la perte au `docker stop` | D, E |
| `limites_demo.py` · `bonus.py` · `memoire.py` | exemple chiffré de la limite · cache + rétention | F, bonus |

## 3. Résultats des requêtes imposées (valeurs mesurées, `resultats/`)
| Requête | Résultat |
|---|---|
| **R1** paniers | **6 198 paniers non vides** en fin de rejeu (9 100 unités, max 8 par panier), TTL ≈ 1 763 s juste après chargement. Démonstration d'expiration : TTL 5 s → 2×add + remove, `page_view` fait repartir le TTL, 6 s sans activité → `EXISTS` = 0 (même code Lua qu'en production, TTL réglable `--ttl`) |
| **R2** limite de débit | **N = 5**/min/session (max observé 3). Rejeu du jeu : 19 330 recherches, 0 refus. Rafale de 7 : 5 acceptées, **2 refusées**, puis acceptée après la fenêtre. Sensibilité : N=1 → 623 refus (3,2 %), N=2 → 9 (0,05 %), N≥3 → 0 |
| **T1** CA par heure | 5 135 heures (1ᵉʳ mars → 30 sept.), dont 1 952 sans commande (CA = 0) ; **7 038 commandes, 3 671 079,99 €** ; moyenne glissante 24 h dans `ca:hour:ma24` ; top : 12/09 18 h = 60 656,63 € et 19 h = 51 717,53 € (vente flash) |
| **T2** anomalies | **Trafic exceptionnel : 2026-09-12 18:00 → 19:59** (591 req/min en moyenne contre ≈ 82 ; erreurs 6,4/min ; latence 261 ms). **Incident : 2026-09-19 14:10 → 14:49** (latence moy. 2 958 ms ; ≈ 5 req/min ; erreurs 3,4/min). Seuils justifiés dans `t2_anomalies.py` |
| **Bonus** | cache JSON : lecture ≈ 150 µs ; **×35** plus rapide qu'un fichier relu à chaque lecture (5,4 ms) mais **×0,05** face à un SQLite indexé en mémoire (8 µs ; les durées varient de quelques % d'une exécution à l'autre) : le gain dépend de la lenteur de la source. Rétention 90 j brut / 400 j agrégé appliquée (`TS.ALTER`), rien supprimé |

## 4. Décisions de modélisation (détail et alternatives : `rapport.pdf`, section A)
- Panier = **HASH** + TTL glissant par script Lua (atomique) ; achat = `DEL`. Limiteur = compteur par minute (fenêtre fixe) ; fenêtre glissante (ZSET) implémentée pour comparer.
- CA = **série brute** (`ca:orders`, doublons **SUM**) + **compaction 1 h créée avant l'ingestion** ; moyenne 24 h côté client, heures vides à 0.
- Métriques = 4 séries à labels ; sentinelles non écrites, trous non comblés.
- Convention de temps : **UTC** pour tous les fichiers sans fuseau (aucun décalage d'heure d'été).

## 5. Défauts de données et traitement (B ; chiffres dans `resultats/rapport_qualite.json`)
| Fichier | Défaut | Compteur | Traitement |
|---|---|---|---|
| events | `event_id` en double (copie exacte) | 100 | supprimé |
| events | `purchase` identiques à ids consécutifs | 235 | **conservés** : un événement par unité achetée (add ×2 → purchase ×2) |
| events | ordre chronologique non respecté | 51 | tri (`ts`, `event_id`) |
| events | produit absent du catalogue (`P9xxx`) | 502 | add (45) / remove (13) ignorés et comptés ; purchase (11) vide quand même le panier ; page_view (433) = activité |
| events | `remove_from_cart` sans add | 5 | sans effet, compté |
| orders | doublons exacts | 30 | supprimés (8 000 uniques) |
| orders | date `jj/mm/aaaa hh:mm` | 422 | convertie (jour d'abord, prouvé) |
| orders | statut en casse mixte | 228 | minuscules |
| orders | `total_amount` ≠ somme des lignes | 153 | **conservé avec drapeau** (`total_amount` fait foi, écart 0,16 % du CA) |
| orders | client absent de `users.csv` | 74 | conservé avec drapeau |
| orders | quantités négatives (lignes) | 11 | drapeau, sans effet sur T1 |
| metrics | latences −1 / 99999 | 12 | échantillon de latence non écrit |
| metrics | minutes manquantes | 60 | non comblées (aucune dans une anomalie) |

Arbitrage CA : exclusion de `cancelled` (632) et `returned` (330) ; `pending` et `shipped` comptés (commande passée, non annulée). Le sujet ne définit pas le CA et le groupe n'a pas de data owner : **hypothèse de travail, sensibilité mesurée** (`resultats/t1_ventes_par_heure.json`, `CA_par_statut`) : « livrées seules » = 3 336 046,07 € (le périmètre retenu est **+10,0 %**) ; toutes commandes = 4 161 899,22 € (**+13,4 % par rapport au périmètre retenu**).

## 6. Écarts et limites assumés (voir aussi DMBOK)
- Le compte `default` reste ouvert (sans mot de passe) : `load.py` l'utilise ; le port 6379 est publié sans TLS ; les ACL sont perdues au redémarrage (pas d'`aclfile`).
- `docker stop/restart` ne sauvegarde pas les écritures récentes (mesuré) : cause **établie par expérience** (`src/docker_stop_cause.py`, `resultats/docker_stop_cause.json`) : le script d'entrée `sh` sort dès SIGTERM, `dumb-init` (PID 1) sort, le conteneur est tué avant que Redis ait fini son arrêt ; un SIGTERM envoyé à `redis-server` seul sauvegarde (« Saving the final RDB snapshot »). Remède : `SHUTDOWN SAVE` avant `docker stop`, ou AOF.
- Les événements (septembre) et les commandes ne sont pas reliables (aucun `order_id` dans les événements).
- Non testés : Redis Cluster, Redis Streams, `ZUNIONSTORE` pour la recommandation, AOF `everysec`, montée en charge ; Neo4j/Cypher non exécutés par notre groupe.

## 7. Journal d'usage de l'IA générative (exigé par le sujet, § 9)
Outil : Claude Code (modèle Sonnet pour l'exécution, un second modèle Opus consulté pour relire le plan). Les requêtes principales et ce que nous en avons décidé :

| # | Requête adressée | Réponse / décision que nous en avons tirée |
|---|---|---|
| 1 | « Prends connaissance des documents du dossier » (sujet PDF, archive de données) | Résumé du sujet ; nous avons choisi de travailler sur **le groupe 1** |
| 2 | « On est le sujet 1, pour chaque point à remplir il faut être très précis » | Profilage des données **avant** de modéliser (doublons, formats, sentinelles, anomalies) ; une vérification par chiffre ; plan complet A–G |
| 3 | Relecture du plan par un second modèle (8 remarques) | **Retenues** : série `orders:count` séparée (un COUNT de compaction compterait les points, pas les commandes) ; lecture `LATEST` du dernier bucket ; TTL en temps réel ⇒ résultats figés + démonstration à TTL court ; N justifié par le métier, pas par la démo ; `user_id` = donnée personnelle ⇒ non stocké ; arbitrages écrits (`total_amount`, `pending`, `shipped`) |
| 4 | idem | **Écartée après mesure** : l'IA a affirmé qu'un `docker restart` sauvegarde les données ; nous avons mesuré le contraire (marqueur perdu, aucune ligne « Saving the final RDB snapshot ») → nous avons testé `SHUTDOWN SAVE` (conserve) et `docker kill` |
| 5 | (contrôle de notre part) | `TS.MRANGE` contournait les ACL par clé : trouvé en testant, pas en lisant la documentation → commande retirée du compte `analyste` |
| 6 | (contrôle de notre part) | Notre premier constat « commandes de mars à août » était faux (tri alphabétique de `31/08/…`) ; corrigé : mars → septembre, ce qui a révélé que la vente flash est aussi visible dans le CA |
| 7 | « Vérifie les points à confirmer » (CA par statut ; cause du `docker stop`) | CA : le sujet ne le définit pas, **hypothèse conservée avec sensibilité chiffrée** (+10,0 % vs livrées seules) ; cause du `docker stop` : **prouvée par expérience** (`docker_stop_cause.py`), la mention « supposée » est retirée |
| 8 | Rédaction du PDF, du dictionnaire, du RACI | Relus et chiffres recoupés avec `resultats/` ; chaque membre doit pouvoir expliquer chaque chiffre |

**Règle d'équipe** : tout chiffre d'un document est reproductible par un script de ce dossier ; ce que nous n'avons pas testé est écrit « non testé ».

## 8. Sources
- Redis : documentation des commandes `EXPIRE`, `HINCRBY`, scripts Lua (`EVAL`), `ACL SETUSER` / `ACL LOG`, persistance (RDB, AOF, `SHUTDOWN SAVE`) — redis.io/docs. Comportements ensuite **confirmés par expérience** (`resultats/`).
- RedisTimeSeries : `TS.CREATE` (`DUPLICATE_POLICY`, `RETENTION`), `TS.CREATERULE` (compaction), `TS.RANGE` (`AGGREGATION … EMPTY`, `LATEST`, `FILTER_BY_VALUE`), `TS.MRANGE` — redis.io/docs/latest/develop/data-types/timeseries.
- DAMA International, *DAMA-DMBOK, Data Management Body of Knowledge, 2ᵉ éd.* (les 11 domaines de connaissance).
- RGPD, art. 4 (définition de la donnée à caractère personnel, pseudonymisation) et art. 5 (minimisation, limitation de la conservation).
- Sujet et jeu de données : `Sujet_Evaluation_Management_Donnee.pdf`, `eval_data_etudiants/`.
