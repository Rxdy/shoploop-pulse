"""Briques communes du PoC groupe 1 (Redis Stack) : connexion, chemins, nettoyage.

Python standard + redis-py uniquement (pas de pandas : inutile ici).
Toutes les règles de nettoyage sont ICI, au même endroit, pour que le chargement
(load.py), les requêtes et la vérification (verify.py) appliquent exactement les mêmes.
"""
import csv
import json
import os
from collections import Counter
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))          # .../src
ROOT = os.path.dirname(HERE)                               # racine du dépôt
DATA = os.environ.get("EVAL_DATA", os.path.join(ROOT, "data"))
RESULTS = os.path.join(ROOT, "resultats")

REDIS_HOST = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))

# --- paramètres métier (justifiés dans README / rapport) ---------------------
CART_TTL_S = int(os.environ.get("CART_TTL_S", "1800"))   # 30 min d'inactivité (sujet R1)
RATE_LIMIT_N = int(os.environ.get("RATE_LIMIT_N", "5"))  # N recherches / minute / session (R2) : max observé 3 + marge
RATE_WINDOW_S = 60
HOUR_MS = 3_600_000

# Statuts de commande qui ne comptent PAS dans le chiffre d'affaires (T1).
STATUS_EXCLUDED_FROM_REVENUE = {"cancelled", "returned"}

# Préfixes de clés appartenant au PoC : load.py ne supprime QUE ceux-là.
KEY_PREFIXES = ("cart:", "rl:", "ca:", "orders:", "site:", "cache:", "meta:")


def connect(**kw):
    import redis
    return redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True, protocol=2, **kw)


def read_csv(name):
    with open(os.path.join(DATA, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def read_json(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def to_ms(dt):
    """datetime naïf (heure du fichier, supposée UTC) -> millisecondes epoch."""
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def hour_bucket_ms(ts_ms):
    return ts_ms - ts_ms % HOUR_MS


# --- événements (events.csv) -------------------------------------------------
def clean_events(rows, catalog_ids):
    """Nettoie les événements. Retourne (événements triés, compteurs de défauts).

    - doublons : on ne retire QUE les event_id déjà vus (copies exactes, 100 cas).
      On ne dédoublonne SURTOUT PAS sur le contenu : 235 `purchase` identiques à ids
      consécutifs sont des quantités (1 événement par unité achetée), pas des doublons.
    - ordre : le fichier n'est pas trié par ts -> tri (ts, event_id), stable.
    - références orphelines : product_id absent du catalogue -> l'événement est conservé
      mais marqué `orphan` ; il est ignoré par les paniers (R1) et compté.
    """
    stats = Counter()
    seen, out = set(), []
    for r in rows:
        if r["event_id"] in seen:
            stats["event_id_en_double_supprime"] += 1
            continue
        seen.add(r["event_id"])
        r = dict(r)
        r["orphan"] = bool(r["product_id"]) and r["product_id"] not in catalog_ids
        if r["orphan"]:
            stats["product_id_hors_catalogue"] += 1
        out.append(r)
    inversions = sum(1 for a, b in zip(out, out[1:]) if a["ts"] > b["ts"])
    stats["inversions_ts_avant_tri"] = inversions
    out.sort(key=lambda r: (r["ts"], r["event_id"]))
    return out, stats


def parse_event_ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")


# --- commandes (orders.csv / order_items.csv) --------------------------------
def parse_order_date(s):
    """Deux formats coexistent : ISO `2026-06-04 20:56:57` et `31/08/2026 21:54`.
    Jour d'abord pour le second (preuve : 253 valeurs avec 1er champ > 12, 0 avec 2e > 12)."""
    if "/" in s:
        return datetime.strptime(s, "%d/%m/%Y %H:%M")
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")


def clean_orders(orders, items, user_ids):
    """Retourne (commandes propres, compteurs). Chaque commande porte des drapeaux.

    - doublons exacts (30) supprimés ;
    - date normalisée ; statut en minuscules (casse mixte : 229 lignes) ;
    - total_amount CONSERVÉ tel quel (valeur de l'en-tête de commande) mais drapeau
      `flag_total_incoherent` si |total - somme(quantité × prix)| > 0,02 € (153 cas) ;
    - drapeau `flag_user_inconnu` (75 cas) : sans effet sur le CA, utile au groupe graphe.
    """
    stats = Counter()
    lines = {}
    neg = set()
    for it in items:
        q = int(it["quantity"])
        lines[it["order_id"]] = lines.get(it["order_id"], 0.0) + q * float(it["unit_price"])
        if q < 0:
            neg.add(it["order_id"])
    seen, out = set(), []
    for o in orders:
        if o["order_id"] in seen:
            stats["commande_doublon_supprimee"] += 1
            continue
        seen.add(o["order_id"])
        status_raw = o["status"]
        status = status_raw.strip().lower()
        if status != status_raw:
            stats["statut_normalise_casse"] += 1
        dt = parse_order_date(o["order_date"])
        if "/" in o["order_date"]:
            stats["date_format_jj_mm_aaaa_converti"] += 1
        total = float(o["total_amount"])
        incoh = abs(total - lines.get(o["order_id"], 0.0)) > 0.02
        if incoh:
            stats["total_incoherent_avec_lignes_conserve_avec_drapeau"] += 1
        unknown = o["user_id"] not in user_ids
        if unknown:
            stats["user_inconnu_conserve_avec_drapeau"] += 1
        if o["order_id"] in neg:
            stats["commande_avec_quantite_negative_drapeau"] += 1
        out.append({
            "order_id": o["order_id"], "ts_ms": to_ms(dt), "status": status, "total": total,
            "total_lignes": round(lines.get(o["order_id"], 0.0), 2), "flag_total_incoherent": incoh, "flag_user_inconnu": unknown,
            "flag_qte_negative": o["order_id"] in neg,
        })
    out.sort(key=lambda r: (r["ts_ms"], r["order_id"]))
    return out, stats


# --- métriques (site_metrics.csv) --------------------------------------------
LATENCY_SENTINELS = (-1.0, 99999.0)


def clean_metrics(rows):
    """Retourne (échantillons, compteurs). Une valeur sentinelle de latence devient None
    (l'échantillon `avg_latency_ms` n'est pas écrit) ; les autres métriques de la minute
    restent valides. Les minutes absentes (60) ne sont pas comblées : un trou reste un trou."""
    stats = Counter()
    out = []
    for r in rows:
        dt = datetime.strptime(r["ts"], "%Y-%m-%d %H:%M:%S")
        lat = float(r["avg_latency_ms"])
        if lat in LATENCY_SENTINELS:
            stats["latence_sentinelle_ecartee"] += 1
            lat = None
        out.append({"ts_ms": to_ms(dt), "requests": int(r["requests"]), "latency": lat,
                    "errors": int(r["error_count"]), "sessions": int(r["active_sessions"])})
    out.sort(key=lambda r: r["ts_ms"])
    if out:
        expected = (out[-1]["ts_ms"] - out[0]["ts_ms"]) // 60_000 + 1
        stats["minutes_manquantes_non_comblees"] = expected - len(out)
    return out, stats
