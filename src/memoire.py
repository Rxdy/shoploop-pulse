#!/usr/bin/env python3
"""Empreinte mémoire de ce que contient Redis (MEMORY USAGE / TS.INFO) -> ../resultats/memoire.json.
Source des chiffres « 3,3 Mo », « ≈ 76 octets par panier », « octets par échantillon » des documents.
    python memoire.py
"""
import json
import os

import common as C

r = C.connect()
carts = [k for k in r.scan_iter("cart:*", count=2000)]
cart_bytes = [r.memory_usage(k) or 0 for k in carts]
series = {}
for k in r.scan_iter("*", count=2000):
    if r.type(k) == "TSDB-TYPE":
        info = dict(zip(*[iter(r.execute_command("TS.INFO", k))] * 2))
        series[k] = {"octets": int(info["memoryUsage"]), "echantillons": int(info["totalSamples"]),
                     "octets_par_echantillon": round(int(info["memoryUsage"]) / max(int(info["totalSamples"]), 1), 2)}
tot_paniers, tot_series = sum(cart_bytes), sum(v["octets"] for v in series.values())
out = {"paniers": {"nombre": len(carts), "octets_total": tot_paniers, "octets_moyen": round(tot_paniers / max(len(carts), 1), 1), "Mo": round(tot_paniers / 1e6, 2)},
       "series": {"octets_total": tot_series, "Mo": round(tot_series / 1e6, 2), "detail": series},
       "total_Mo_paniers_plus_series": round((tot_paniers + tot_series) / 1e6, 2),
       "used_memory_Mo_INFO": round(r.info("memory")["used_memory"] / 1e6, 2)}
with open(os.path.join(C.RESULTS, "memoire.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print(json.dumps({k: v for k, v in out.items() if k != "series"}, ensure_ascii=False), {k: v["octets_par_echantillon"] for k, v in out["series"]["detail"].items() if "site:" in k and ":1h" not in k})
print("séries Mo:", out["series"]["Mo"])
