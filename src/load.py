#!/usr/bin/env python3
"""B. Chargement reproductible dans Redis Stack (paniers + séries temporelles).

Rejouable : supprime d'abord UNIQUEMENT les clés du PoC (préfixes de common.KEY_PREFIXES),
puis recharge tout. Écrit resultats/rapport_qualite.json (défauts traités, avec compteurs).

    python load.py            # jeu complet
    python load.py --sample 5000   # sous-ensemble (premières lignes) pour valider le modèle
"""
import argparse
import json
import os
import time
from collections import Counter

import common as C
import scripts_lua as L


def purge(r):
    n = 0
    for p in C.KEY_PREFIXES:
        batch = []
        for k in r.scan_iter(match=p + "*", count=1000):
            batch.append(k)
            if len(batch) >= 1000:
                n += r.unlink(*batch); batch = []
        if batch:
            n += r.unlink(*batch)
    return n


# ---------------------------------------------------------------- paniers (R1)
def load_carts(r, events, ttl):
    """Rejoue les événements triés à travers les MÊMES scripts Lua que la production.

    - add_to_cart    -> CART_ADD    (HINCRBY + EXPIRE ttl)
    - remove_from_cart -> CART_REMOVE (jamais de quantité <= 0 ; -1 si rien à retirer)
    - purchase       -> DEL du panier (le sujet : « vidé après purchase »)
    - page_view, search -> CART_TOUCH (renouvelle le TTL : toute activité retarde l'expiration)
    Produit absent du catalogue : add/remove ignorés et comptés ; un purchase vide quand même
    le panier (l'achat a bien eu lieu, seule la référence produit est invalide).
    """
    stats = Counter()
    add = r.register_script(L.CART_ADD)
    rem = r.register_script(L.CART_REMOVE)
    touch = r.register_script(L.CART_TOUCH)
    pipe = r.pipeline(transaction=False)
    kinds = []
    for e in events:
        key = "cart:" + e["session_id"]
        t = e["event_type"]
        if t == "add_to_cart":
            if e["orphan"]:
                stats["add_ignore_produit_hors_catalogue"] += 1; continue
            add(keys=[key], args=[e["product_id"], ttl], client=pipe); kinds.append("add")
        elif t == "remove_from_cart":
            if e["orphan"]:
                stats["remove_ignore_produit_hors_catalogue"] += 1; continue
            rem(keys=[key], args=[e["product_id"], ttl], client=pipe); kinds.append("remove")
        elif t == "purchase":
            pipe.delete(key); kinds.append("purchase")
        else:
            touch(keys=[key], args=[ttl], client=pipe); kinds.append("touch")
        if len(kinds) >= 2000:
            _flush(pipe, kinds, stats)
    _flush(pipe, kinds, stats)
    return stats


def _flush(pipe, kinds, stats):
    res = pipe.execute()
    for k, v in zip(kinds, res):
        stats["evt_" + k] += 1
        if k == "remove" and v == -1:
            stats["remove_sans_add_prealable_ignore"] += 1
    kinds.clear()


# ---------------------------------------------------------------- commandes (T1)
def load_orders(r, orders):
    """Une commande = un échantillon (valeur = montant) dans `ca:orders`.

    DUPLICATE_POLICY SUM : 78 commandes partagent la même seconde -> sans cette règle,
    la 2e serait rejetée (politique BLOCK par défaut) et le CA serait faux.
    Les règles de compaction sont créées AVANT l'ingestion (elles ne rétro-agissent pas),
    et les échantillons sont envoyés triés par date.
    Sont exclues du CA : cancelled et returned (argent non encaissé / remboursé).
    pending et shipped sont comptées (commande passée, non annulée).
    """
    lab = ["site", "shoploop"]
    r.execute_command("TS.CREATE", "ca:orders", "DUPLICATE_POLICY", "SUM", "LABELS", *lab, "metric", "ca_eur", "level", "raw")
    r.execute_command("TS.CREATE", "orders:count", "DUPLICATE_POLICY", "SUM", "LABELS", *lab, "metric", "nb_commandes", "level", "raw")
    r.execute_command("TS.CREATE", "ca:hour", "DUPLICATE_POLICY", "LAST", "LABELS", *lab, "metric", "ca_eur", "level", "1h")
    r.execute_command("TS.CREATE", "orders:count:hour", "DUPLICATE_POLICY", "LAST", "LABELS", *lab, "metric", "nb_commandes", "level", "1h")
    r.execute_command("TS.CREATERULE", "ca:orders", "ca:hour", "AGGREGATION", "SUM", C.HOUR_MS)
    r.execute_command("TS.CREATERULE", "orders:count", "orders:count:hour", "AGGREGATION", "SUM", C.HOUR_MS)
    kept, excl = 0, Counter()
    pipe = r.pipeline(transaction=False)
    n = 0
    for o in orders:
        if o["status"] in C.STATUS_EXCLUDED_FROM_REVENUE:
            excl[o["status"]] += 1
            continue
        pipe.execute_command("TS.ADD", "ca:orders", o["ts_ms"], o["total"])
        pipe.execute_command("TS.ADD", "orders:count", o["ts_ms"], 1)
        kept += 1; n += 1
        if n >= 1000:
            pipe.execute(); n = 0
    pipe.execute()
    return kept, excl


# ---------------------------------------------------------------- métriques (T2)
METRIC_SERIES = {  # clé -> (champ, agrégat horaire)
    "site:requests": ("requests", "SUM"),
    "site:latency_ms": ("latency", "AVG"),
    "site:errors": ("errors", "SUM"),
    "site:sessions": ("sessions", "MAX"),
}


def load_metrics(r, samples):
    for key, (field, agg) in METRIC_SERIES.items():
        metric = key.split(":")[1]
        r.execute_command("TS.CREATE", key, "DUPLICATE_POLICY", "BLOCK", "LABELS",
                          "site", "shoploop", "metric", metric, "level", "raw")
        r.execute_command("TS.CREATE", key + ":1h", "LABELS",
                          "site", "shoploop", "metric", metric, "level", "1h", "agg", agg.lower())
        r.execute_command("TS.CREATERULE", key, key + ":1h", "AGGREGATION", agg, C.HOUR_MS)
    for field_key, (field, _) in METRIC_SERIES.items():
        args, n = [], 0
        for s in samples:
            if s[field] is None:     # latence sentinelle : l'échantillon n'est pas écrit
                continue
            args += [field_key, s["ts_ms"], s[field]]
            n += 1
            if n >= 2000:
                r.execute_command("TS.MADD", *args); args, n = [], 0
        if args:
            r.execute_command("TS.MADD", *args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0, help="ne charger que les N premières lignes de chaque fichier")
    a = ap.parse_args()
    t0 = time.time()
    r = C.connect()
    r.ping()
    os.makedirs(C.RESULTS, exist_ok=True)
    report = {"purge_cles_supprimees": purge(r), "parametres": {"cart_ttl_s": C.CART_TTL_S, "sample": a.sample}}

    cut = (lambda x: x[:a.sample]) if a.sample else (lambda x: x)
    catalog = {p["product_id"] for p in C.read_json("products.json")}
    users = {u["user_id"] for u in C.read_csv("users.csv")}      # lu pour un drapeau, JAMAIS écrit dans Redis

    raw_events = cut(C.read_csv("events.csv"))
    events, ev_stats = C.clean_events(raw_events, catalog)
    cart_stats = load_carts(r, events, C.CART_TTL_S)
    report["evenements"] = {"lignes_lues": len(raw_events), "lignes_apres_nettoyage": len(events),
                            **ev_stats, **cart_stats, "paniers_non_vides_en_base": sum(1 for _ in r.scan_iter("cart:*", count=2000))}

    raw_orders = cut(C.read_csv("orders.csv"))
    orders, o_stats = C.clean_orders(raw_orders, C.read_csv("order_items.csv"), users)
    kept, excl = load_orders(r, orders)
    report["commandes"] = {"lignes_lues": len(raw_orders), "commandes_uniques": len(orders),
                           "commandes_dans_le_CA": kept, "exclues_du_CA_par_statut": dict(excl), **o_stats}

    raw_metrics = cut(C.read_csv("site_metrics.csv"))
    samples, m_stats = C.clean_metrics(raw_metrics)
    load_metrics(r, samples)
    report["metriques"] = {"lignes_lues": len(raw_metrics), **m_stats}

    r.hset("meta:load", mapping={"loaded_at_epoch": int(time.time()), "cart_ttl_s": C.CART_TTL_S,
                                  "source": "eval_data_etudiants/data", "sample": a.sample})
    report["duree_s"] = round(time.time() - t0, 1)
    with open(os.path.join(C.RESULTS, "rapport_qualite.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
