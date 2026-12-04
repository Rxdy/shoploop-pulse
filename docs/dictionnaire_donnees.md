# Dictionnaire de données — base Redis du groupe 1 (rôle : data steward)

Périmètre : tout ce qui existe dans Redis après `load.py`. Source des chiffres : `resultats/rapport_qualite.json`.
Convention de temps : les fichiers sources n'ont pas de fuseau ; **toutes les heures sont lues comme UTC** (aucun passage à l'heure d'été ne décale les buckets).

## 1. Clés Redis (ce que la base contient)

| Clé (motif) | Type | Contenu / sens | Origine | Durée de vie | Donnée personnelle ? |
|---|---|---|---|---|---|
| `cart:{session_id}` | HASH | champ = `product_id`, valeur = quantité entière ≥ 1. Panier courant d'une session. Un panier vide n'existe pas (Redis supprime le hash vide). | `events.csv` (`add_to_cart` +1, `remove_from_cart` −1, `purchase` vide le panier) | TTL **1 800 s**, renouvelé à chaque événement de la session (clé `touch`) | Non (identifiant de session technique ; aucun `user_id`) |
| `rl:search:{session_id}:{minute}` | STRING (compteur) | nombre de recherches de la session dans la fenêtre d'une minute (borne N = 5) | calculé à la volée par `r2_rate_limit.py` ; préfixe `rl:replay:` pour le rejeu du jeu | TTL 60 s | Non |
| `ca:orders` | TimeSeries | 1 échantillon par commande : valeur = `total_amount` (EUR). Labels `site, metric=ca_eur, level=raw`. Politique de doublons **SUM**. | `orders.csv` (hors `cancelled`, `returned`) | pas d'expiration (rétention à fixer par le data owner) | Non (aucun identifiant client) |
| `orders:count` | TimeSeries | 1 échantillon = 1 commande (valeur 1), politique **SUM** | idem | idem | Non |
| `ca:hour`, `orders:count:hour` | TimeSeries | CA et nombre de commandes par heure UTC, remplis par **règle de compaction** SUM (1 h) | dérivé de `ca:orders` / `orders:count` | idem | Non |
| `ca:hour:ma24` | TimeSeries | moyenne glissante 24 h du CA horaire (heures vides = 0), émise à partir de la 24ᵉ heure | calculée par `t1_ventes.py` | idem | Non |
| `site:requests`, `site:latency_ms`, `site:errors`, `site:sessions` | TimeSeries | requêtes/min, latence moyenne (ms), erreurs/min, sessions actives. Labels `site, metric, level=raw`. | `site_metrics.csv` | rétention **90 j** (appliquée par `bonus.py`) | Non |
| `site:*:1h` | TimeSeries | agrégat horaire : `requests` SUM, `latency_ms` AVG, `errors` SUM, `sessions` MAX | règles de compaction | rétention **400 j** | Non |
| `cache:product:{product_id}` | JSON | fiche produit (bonus) | `products.json` via lecture « cache-aside » | TTL 300 s | Non |
| `meta:load` | HASH | `loaded_at_epoch`, `cart_ttl_s`, `source`, `sample` : traçabilité du dernier chargement | `load.py` | permanent | Non |

Aucune autre clé ne doit exister : `verify.py` le contrôle (tous les préfixes dans `common.KEY_PREFIXES`).

## 2. Champs sources utilisés et règles de qualité appliquées

### `events.csv` — 147 023 lignes (`event_id, ts, session_id, user_id, event_type, product_id, query, device`)
| Champ | Sens | Utilisé ? | Défaut constaté → traitement |
|---|---|---|---|
| `event_id` | identifiant d'événement | oui (dédoublonnage) | **100 doublons exacts** (même id, copie intégrale) → copie supprimée. Les 235 `purchase` identiques à ids consécutifs ne sont **pas** des doublons : un événement par *unité* achetée (add ×2 → purchase ×2 à la même seconde) → conservés |
| `ts` | horodatage UTC ISO (`…Z`) | oui | fichier non trié : **51 inversions** après dédoublonnage → tri par (`ts`, `event_id`) |
| `session_id` | session de navigation | oui (clé du panier) | — (jamais vide) |
| `user_id` | client, vide = anonyme (55 415 lignes) | **non** | pseudonyme = donnée personnelle (RGPD) : volontairement **jamais écrit dans Redis** |
| `event_type` | `page_view, search, add_to_cart, remove_from_cart, purchase` | oui | — |
| `product_id` | produit concerné | oui | **502 événements** référencent un produit absent du catalogue (`P9000`–`P9997`, catalogue = `P0001`–`P1225`) : 45 `add` et 13 `remove` ignorés et comptés ; 11 `purchase` vident quand même le panier ; 433 `page_view` comptent comme activité |
| `query` | texte de recherche | oui (comptage seulement) | 199 requêtes contiennent des majuscules (casse mixte) ; sans effet : R2 compte les recherches, pas leur texte |
| `device` | `mobile, desktop, tablet` | non | — |
| *(comportement)* | `remove_from_cart` sans `add` préalable | oui | **5** cas (après exclusion des 13 orphelins) → sans effet, comptés |

### `orders.csv` (8 030 lignes) et `order_items.csv`
| Champ | Défaut constaté → traitement |
|---|---|
| `order_id` | **30 lignes en double exact** → 8 000 commandes uniques |
| `order_date` | **2 formats** : ISO `2026-06-04 20:56:57` et `31/08/2026 21:54` (422 lignes après dédoublonnage). Jour d'abord prouvé : 253 valeurs ont un 1ᵉʳ champ > 12, aucune un 2ᵉ > 12 → converti. Période réelle **1ᵉʳ mars → 30 septembre 2026** (piège : un tri alphabétique donne « 31/08 » comme maximum) |
| `status` | casse mixte (`DELIVERED`, `CANCELLED`…, 228 lignes) → minuscules. Valeurs : delivered, shipped, pending, cancelled, returned |
| `total_amount` | **153 commandes** où le montant ≠ somme (quantité × prix) des lignes, dans les deux sens (73 au-dessus, 80 en dessous, écarts de ±20 %) → **`total_amount` fait foi** (montant de l'en-tête de commande), drapeau conservé ; l'écart sur le CA mesuré est de 5 743,31 € sur 3,67 M€ (0,16 %) |
| `user_id` | 74 commandes avec un client absent de `users.csv` → conservées avec drapeau (sans effet sur le CA) |
| `quantity` (items) | 11 lignes négatives (6 × −1, 3 × −3, 2 × −2) → drapeau, sans effet (T1 n'utilise pas les lignes) |
| `product_id` (items) | 38 lignes hors catalogue → sans effet sur T1 |

Règle métier (hypothèse de travail : pas de data owner dans le groupe, sensibilité mesurée : « livrées seules » 3 336 046,07 € = retenu −9,1 % ; toutes commandes 4 161 899,22 € = +13,4 %) : le **CA** exclut `cancelled` (632) et `returned` (330) ; il inclut `pending` et `shipped` (commande passée, non annulée). Résultat : 7 038 commandes, 3 671 079,99 €.

### `site_metrics.csv` — 43 140 lignes (`ts, requests, avg_latency_ms, error_count, active_sessions`)
| Défaut | Traitement |
|---|---|
| **60 minutes absentes** sur 43 200 | non interpolées : un trou reste un trou (aucune plage d'anomalie n'en contient) |
| **12 latences sentinelles** (−1 ×6, 99999 ×6) | l'échantillon de latence n'est pas écrit ; les 3 autres mesures de la minute sont gardées |
| 1 433 minutes à 0 requête | valeur réelle (nuit) : conservées |

## 3. Qui est responsable de quoi
Voir `docs/gouvernance.md` (RACI). Le data steward tient ce dictionnaire et les règles de la section 2 ; toute nouvelle règle de nettoyage s'ajoute dans `common.py` **et** ici.
