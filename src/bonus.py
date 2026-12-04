#!/usr/bin/env python3
"""Bonus. (1) Cache de fiches produits avec expiration + gain de latence mesuré ;
(2) politique de rétention des séries temporelles.

(1) Cache-aside : lire `cache:product:{id}` (RedisJSON) ; sinon lire la « source de vérité »,
    écrire en cache avec TTL. Le jeu de données n'a PAS de base source : on en simule deux,
    pour ne pas truquer la comparaison :
      - fichier : products.json relu et parcouru à chaque lecture (pas de base, pas d'index) ;
      - sqlite  : base en mémoire indexée sur product_id (stdlib), appel in-process.
    Lecture honnête : le gain dépend ENTIÈREMENT de la lenteur de la source. Contre un SQLite
    local indexé, Redis (appel réseau) n'apporte pas de gain ; il en apporte contre une source
    lente ou distante (ici : le fichier). Mesures en microsecondes, médiane et p95.

(2) Rétention : RETENTION d'une série TimeSeries = durée (ms) gardée AVANT LE DERNIER ÉCHANTILLON
    de la série (pas avant l'horloge). Démonstration sur une série jetable, puis application de
    la politique proposée aux séries du PoC (séries brutes 90 j, séries 1 h 400 j).

    python bonus.py
"""
import json
import os
import random
import sqlite3
import statistics
import time

import common as C

N_READS = 2000
CACHE_TTL_S = 300
RAW_RETENTION_MS = 90 * 24 * C.HOUR_MS
HOURLY_RETENTION_MS = 400 * 24 * C.HOUR_MS


def pct(v, p):
    v = sorted(v); return v[min(len(v) - 1, int(len(v) * p))]


def timed(fn, ids):
    t = []
    for i in ids:
        s = time.perf_counter(); fn(i); t.append((time.perf_counter() - s) * 1e6)
    return {"mediane_us": round(statistics.median(t), 1), "p95_us": round(pct(t, 0.95), 1)}


def main():
    r = C.connect()
    path = os.path.join(C.DATA, "products.json")
    ids = [p["product_id"] for p in C.read_json("products.json")]
    random.seed(7)
    sample = [random.choice(ids) for _ in range(N_READS)]

    def src_file(pid):
        with open(path, encoding="utf-8") as f:
            for p in json.load(f):
                if p["product_id"] == pid:
                    return p

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE p (product_id TEXT PRIMARY KEY, doc TEXT)")
    db.executemany("INSERT INTO p VALUES (?, ?)", [(p["product_id"], json.dumps(p)) for p in C.read_json("products.json")])

    def src_sqlite(pid):
        return json.loads(db.execute("SELECT doc FROM p WHERE product_id=?", (pid,)).fetchone()[0])

    def cached(src):
        def get(pid):
            key = f"cache:product:{pid}"
            doc = r.execute_command("JSON.GET", key)
            if doc is not None:
                return json.loads(doc)
            doc = src(pid)
            r.execute_command("JSON.SET", key, "$", json.dumps(doc))
            r.expire(key, CACHE_TTL_S)
            return doc
        return get

    out = {"lectures": N_READS, "ttl_cache_s": CACHE_TTL_S, "unite": "microsecondes (µs) par lecture"}
    for name, src in (("source_fichier_json", src_file), ("source_sqlite_indexee_en_memoire", src_sqlite)):
        for k in list(r.scan_iter("cache:product:*")):
            r.delete(k)
        n = 200 if name == "source_fichier_json" else N_READS       # relire 0,5 Mo à chaque lecture est lent
        direct = timed(src, sample[:n])
        get = cached(src)
        miss = timed(get, ids[:200])                                  # premier passage : 200 échecs de cache
        for pid in ids[200:]:                                         # chauffe du reste du catalogue (hors mesure)
            get(pid)
        hit = timed(get, sample[:n])                                  # catalogue entier en cache : 100 % de succès
        hits = sum(1 for pid in sample[:n] if r.exists(f"cache:product:{pid}"))
        out[name] = {"sans_cache": direct, "avec_cache_echec_froid": miss, "avec_cache_succes": hit,
                     "facteur_median_sans_cache_sur_avec_cache (>1 = le cache aide)": round(direct["mediane_us"] / hit["mediane_us"], 3),
                     "taux_presence_en_cache_apres": round(hits / n, 3)}
    # expiration du cache
    r.execute_command("JSON.SET", "cache:product:P0001", "$", '{"demo":1}'); r.expire("cache:product:P0001", 2)
    time.sleep(3)
    out["expiration_cache"] = {"existe_apres_3s_avec_TTL_2s": bool(r.exists("cache:product:P0001"))}
    for k in list(r.scan_iter("cache:product:*")):
        r.delete(k)

    # (2) rétention
    r.delete("cache:retention_demo")
    r.execute_command("TS.CREATE", "cache:retention_demo", "RETENTION", 3_600_000)
    r.execute_command("TS.ADD", "cache:retention_demo", 0, 1)
    r.execute_command("TS.ADD", "cache:retention_demo", 7_200_000, 2)          # +2 h : le point t=0 sort de la fenêtre d'1 h
    kept = r.execute_command("TS.RANGE", "cache:retention_demo", "-", "+")
    out["retention_demo"] = {"retention_ms": 3_600_000, "echantillons_ecrits": 2, "echantillons_restants": len(kept),
                             "explication": "la fenêtre se mesure depuis le DERNIER échantillon, pas depuis l'horloge"}
    r.delete("cache:retention_demo")
    before = {k: int(dict(zip(*[iter(r.execute_command("TS.INFO", k))] * 2))["totalSamples"])
              for k in ("site:requests", "site:requests:1h", "ca:orders")}
    for k in ("site:requests", "site:latency_ms", "site:errors", "site:sessions"):
        r.execute_command("TS.ALTER", k, "RETENTION", RAW_RETENTION_MS)
        r.execute_command("TS.ALTER", k + ":1h", "RETENTION", HOURLY_RETENTION_MS)
    after = {k: int(dict(zip(*[iter(r.execute_command("TS.INFO", k))] * 2))["totalSamples"]) for k in before}
    out["politique_retention_appliquee"] = {"series_brutes_site_jours": 90, "series_1h_jours": 400,
                                            "echantillons_avant": before, "echantillons_apres": after,
                                            "rien_supprime_car_donnees_sur_30_jours": before == after}
    os.makedirs(C.RESULTS, exist_ok=True)
    with open(os.path.join(C.RESULTS, "bonus.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
