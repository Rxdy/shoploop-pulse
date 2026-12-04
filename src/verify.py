#!/usr/bin/env python3
"""Vérification indépendante : recalcule en Python pur ce que Redis doit contenir et compare.

Les contrôles réimplémentent la logique SANS passer par les scripts Lua ni par les séries
Redis : un défaut dans le chargement ou dans un script Lua ferait donc échouer ici.
Doit être lancé dans les 30 min qui suivent load.py (sinon les paniers ont expiré : normal).

Sortie : une ligne PASS/FAIL par contrôle ; code retour 1 si un contrôle échoue.
"""
import calendar
import csv
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime

import common as C

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS" if ok else "FAIL"), name, detail)


def raw(name):
    with open(os.path.join(C.DATA, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    r = C.connect()
    catalog = {p["product_id"] for p in json.load(open(os.path.join(C.DATA, "products.json"), encoding="utf-8"))}

    # 1. Paniers : rejeu dict pur (une 2e implémentation, sans Lua)
    seen, ev = set(), []
    for e in raw("events.csv"):
        if e["event_id"] not in seen:
            seen.add(e["event_id"]); ev.append(e)
    ev.sort(key=lambda e: (e["ts"], e["event_id"]))
    carts = defaultdict(dict)
    for e in ev:
        s, p, t = e["session_id"], e["product_id"], e["event_type"]
        if t == "purchase":
            carts.pop(s, None)
        elif p in catalog and t == "add_to_cart":
            carts[s][p] = carts[s].get(p, 0) + 1
        elif p in catalog and t == "remove_from_cart" and carts[s].get(p, 0) > 0:
            carts[s][p] -= 1
            if carts[s][p] == 0:
                del carts[s][p]
    expected = {s: c for s, c in carts.items() if c}
    redis_keys = list(r.scan_iter("cart:*", count=2000))
    got = {}
    pipe = r.pipeline(transaction=False)
    for k in redis_keys:
        pipe.hgetall(k)
    for k, h in zip(redis_keys, pipe.execute()):
        got[k.removeprefix("cart:")] = {p: int(q) for p, q in h.items()}
    meta = r.hgetall("meta:load")
    expired = meta and (r.time()[0] - int(meta["loaded_at_epoch"])) > C.CART_TTL_S
    if expired:
        print("SKIP paniers : plus de", C.CART_TTL_S, "s depuis le chargement, expiration normale (relancer load.py)")
    else:
        check("R1 paniers identiques (clés et quantités)", got == expected,
              f"redis={len(got)} attendu={len(expected)}")
        check("R1 aucune quantité <= 0", all(q > 0 for c in got.values() for q in c.values()))
        ttls = [r.ttl(k) for k in redis_keys[:200]]
        check("R1 chaque panier a un TTL <= 1800 s", all(0 < t <= C.CART_TTL_S for t in ttls))

    # 2. T1 : CA horaire recalculé depuis le CSV brut
    users_ok = None
    by_id = {}
    for o in raw("orders.csv"):
        by_id.setdefault(o["order_id"], o)
    hourly, nb, total = defaultdict(float), 0, 0.0
    for o in by_id.values():
        if o["status"].strip().lower() in C.STATUS_EXCLUDED_FROM_REVENUE:
            continue
        d = o["order_date"]
        dt = datetime.strptime(d, "%d/%m/%Y %H:%M") if "/" in d else datetime.strptime(d, "%Y-%m-%d %H:%M:%S")
        h = calendar.timegm(dt.timetuple()) * 1000 // C.HOUR_MS * C.HOUR_MS
        hourly[h] += float(o["total_amount"]); nb += 1; total += float(o["total_amount"])
    rows = r.execute_command("TS.RANGE", "ca:orders", "-", "+", "AGGREGATION", "SUM", C.HOUR_MS)
    got_h = {int(t): float(v) for t, v in rows}
    bad = [h for h in set(hourly) | set(got_h) if abs(hourly.get(h, 0) - got_h.get(h, 0)) > 0.005]
    check("T1 CA par heure identique à Python pur", not bad, f"{len(got_h)} heures, {len(bad)} écarts")
    check("T1 nombre de commandes", sum(float(v) for _, v in r.execute_command(
        "TS.RANGE", "orders:count", "-", "+")) == nb, f"{nb} commandes uniques non annulées/retournées")
    check("T1 CA total", abs(sum(got_h.values()) - total) < 0.01, f"{total:.2f} €")
    comp = {int(t): float(v) for t, v in r.execute_command("TS.RANGE", "ca:hour", "-", "+", "LATEST")}
    check("T1 compaction Redis (ca:hour) = agrégation à la demande",
          all(abs(comp.get(h, 0) - v) < 0.005 for h, v in got_h.items()))
    ma = r.execute_command("TS.RANGE", "ca:hour:ma24", "-", "+") if r.exists("ca:hour:ma24") else []
    if not ma:
        print("SKIP moyenne glissante : ca:hour:ma24 absente (lancer t1_ventes.py)")
    hs = sorted(hourly)
    if ma:
        t_last, v_last = int(ma[-1][0]), float(ma[-1][1])
        exp = sum(hourly.get(t_last - i * C.HOUR_MS, 0.0) for i in range(24)) / 24
        check("T1 dernière moyenne glissante 24 h", abs(exp - v_last) < 0.01, f"{v_last:.2f} €")

    # 3. Métriques
    mrows = raw("site_metrics.csv")
    for key, col, bad_vals in (("site:requests", "requests", ()), ("site:errors", "error_count", ()),
                               ("site:latency_ms", "avg_latency_ms", ("-1", "99999"))):
        exp_vals = [float(m[col]) for m in mrows if m[col] not in bad_vals]
        got_vals = [float(v) for _, v in r.execute_command("TS.RANGE", key, "-", "+")]
        check(f"T2 {key} : nombre et somme", len(exp_vals) == len(got_vals) and abs(sum(exp_vals) - sum(got_vals)) < 0.01,
              f"{len(got_vals)} échantillons")

    # 4. Anomalies détectées = plages attendues (relevées à la main dans le CSV)
    t2 = json.load(open(os.path.join(C.RESULTS, "t2_anomalies.json"), encoding="utf-8"))
    flash = t2["trafic_exceptionnel"]
    panne = t2["incident_technique"]
    check("T2 une seule vente flash 12/09 18:00-19:59",
          len(flash) == 1 and flash[0]["debut_utc"] == "2026-09-12 18:00" and flash[0]["fin_utc"] == "2026-09-12 19:59")
    check("T2 une seule panne 19/09 14:10-14:49",
          len(panne) == 1 and panne[0]["debut_utc"] == "2026-09-19 14:10" and panne[0]["fin_utc"] == "2026-09-19 14:49")

    # 5. Données personnelles : aucune dans Redis
    email, phone, user_id = re.compile(r"[\w.+-]+@[\w-]+\.\w+"), re.compile(r"\+\d[\d ]{8,}"), re.compile(r"\bU\d{5}\b")
    allowed = C.KEY_PREFIXES
    keys = list(r.scan_iter("*", count=2000))
    check("PII toutes les clés ont un préfixe du PoC", all(k.startswith(allowed) for k in keys),
          f"{len(keys)} clés ; hors-préfixe : {[k for k in keys if not k.startswith(allowed)][:3]}")
    hits = 0
    for k in keys:
        if k.startswith("cart:"):
            blob = k + " " + " ".join(f"{a} {b}" for a, b in r.hgetall(k).items())
        elif r.type(k) == "string":
            blob = k + " " + str(r.get(k))
        elif r.type(k) == "hash":
            blob = k + " " + str(r.hgetall(k))
        else:
            blob = k
        hits += bool(email.search(blob) or phone.search(blob) or user_id.search(blob))
    check("PII aucun e-mail, téléphone ni user_id dans les clés et valeurs scannées", hits == 0, f"{hits} clé(s) en cause")

    ok = all(results)
    print("\nRÉSULTAT :", "tout est conforme" if ok else "ÉCHEC", f"({sum(results)}/{len(results)} contrôles)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
