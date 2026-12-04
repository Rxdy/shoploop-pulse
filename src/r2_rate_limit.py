#!/usr/bin/env python3
"""R2. Limiter chaque session à N recherches par minute (N = common.RATE_LIMIT_N, défaut 5).

Choix de N, par le métier et non pour obtenir un refus : sur les 18 707 couples
(session, minute) contenant au moins une recherche, le maximum observé est 3 (1 : 18 084,
2 : 614, 3 : 9). Un humain qui affine sa requête reste donc sous 5 ; une rafale (script,
scraper) le dépasse tout de suite. Les refus sont montrés sur une rafale simulée, et la
sensibilité de N est mesurée sur le vrai jeu (N=1,2,3,5).

Algorithme : fenêtre fixe (clé par minute, script Lua atomique). Défaut connu : à cheval sur
deux minutes, on peut passer jusqu'à 2N requêtes en quelques secondes. Alternative implémentée
et comparée : fenêtre glissante (ZSET) — exacte, mais O(N) en mémoire par session.

    python r2_rate_limit.py [--window 3]
"""
import argparse
import json
import os
import time
from collections import Counter

import common as C
import scripts_lua as L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=3, help="durée de fenêtre de la démo en direct (s) ; 60 en production")
    a = ap.parse_args()
    r = C.connect()
    fixed = r.register_script(L.RATE_LIMIT)
    sliding = r.register_script(L.RATE_LIMIT_SLIDING)
    out = {"N": C.RATE_LIMIT_N}

    # 1. Sensibilité de N sur le jeu réel (temps d'ÉVÉNEMENT, pas l'horloge : clé = minute du ts)
    catalog = {p["product_id"] for p in C.read_json("products.json")}
    events, _ = C.clean_events(C.read_csv("events.csv"), catalog)
    searches = [e for e in events if e["event_type"] == "search"]
    per_window = Counter((e["session_id"], e["ts"][:16]) for e in searches)
    out["recherches"] = len(searches)
    out["fenetres_session_minute"] = len(per_window)
    out["repartition_recherches_par_fenetre"] = dict(sorted(Counter(per_window.values()).items()))
    out["sensibilite_N"] = {}
    for n in (1, 2, 3, 5):
        refused = sum(max(0, c - n) for c in per_window.values())
        out["sensibilite_N"][f"N={n}"] = {"recherches_refusees": refused,
                                           "part_pct": round(100 * refused / len(searches), 3)}

    # Rejeu réel à travers Redis avec N courant (clés jetables rl:replay:*, TTL 60 s)
    pipe = r.pipeline(transaction=False)
    for e in searches:
        fixed(keys=[f"rl:replay:{e['session_id']}:{e['ts'][:16]}"], args=[C.RATE_LIMIT_N, C.RATE_WINDOW_S], client=pipe)
    res = pipe.execute()
    out["rejeu_dataset_avec_N_courant"] = {"autorisees": sum(x[0] for x in res), "refusees": sum(1 - x[0] for x in res)}

    # 2. Démonstration en direct : rafale de N+2 recherches de la même session
    sid = "S-DEMO"
    def key():
        return f"rl:search:{sid}:{int(time.time() // a.window)}"
    for k in r.scan_iter("rl:search:S-DEMO*"):
        r.delete(k)
    burst = []
    # on se cale en début de fenêtre pour que la rafale tienne dans UNE fenêtre
    time.sleep(a.window - (time.time() % a.window) + 0.05)
    for i in range(C.RATE_LIMIT_N + 2):
        ok, n = fixed(keys=[key()], args=[C.RATE_LIMIT_N, a.window])
        burst.append({"recherche": i + 1, "autorisee": bool(ok), "compteur": n})
    out["rafale_en_direct"] = {"fenetre_s": a.window, "resultats": burst, "ttl_cle_s": r.ttl(key())}
    time.sleep(a.window + 0.2)
    ok, n = fixed(keys=[key()], args=[C.RATE_LIMIT_N, a.window])
    out["apres_fenetre"] = {"autorisee": bool(ok), "compteur": n}

    # 3. Limite de la fenêtre fixe : N requêtes juste avant la frontière + N juste après
    #    (temps simulé : on fixe `now` dans la clé et dans le script glissant)
    base = 1_000_000_000          # minute 16 666 666, ms arbitraires
    edge = (base // 60_000 + 1) * 60_000
    fx, sl = [], []
    for i in range(C.RATE_LIMIT_N):                     # juste avant la frontière
        fx.append(fixed(keys=[f"rl:edge:{(edge - 1000) // 60_000}"], args=[C.RATE_LIMIT_N, 60])[0])
        sl.append(sliding(keys=["rl:edge:sliding"], args=[C.RATE_LIMIT_N, 60_000, edge - 1000 + i]) [0])
    for i in range(C.RATE_LIMIT_N):                     # juste après (2 s plus tard)
        fx.append(fixed(keys=[f"rl:edge:{(edge + 1000) // 60_000}"], args=[C.RATE_LIMIT_N, 60])[0])
        sl.append(sliding(keys=["rl:edge:sliding"], args=[C.RATE_LIMIT_N, 60_000, edge + 1000 + i])[0])
    r.delete("rl:edge:sliding", f"rl:edge:{(edge - 1000) // 60_000}", f"rl:edge:{(edge + 1000) // 60_000}")
    out["rafale_a_cheval_sur_deux_fenetres"] = {
        "requetes_envoyees_en_2_s": 2 * C.RATE_LIMIT_N,
        "autorisees_fenetre_fixe": sum(fx), "autorisees_fenetre_glissante": sum(sl)}

    with open(os.path.join(C.RESULTS, "r2_limitation_debit.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
