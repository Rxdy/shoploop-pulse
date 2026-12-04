#!/usr/bin/env python3
"""F. Limite du paradigme : la recommandation collaborative (besoin du groupe graphe, N3).

Question : « pour l'utilisateur U, 5 produits qu'il n'a pas achetés, achetés par des
utilisateurs qui ont des achats en commun avec lui » = parcours à 2 sauts
utilisateur -> produits -> autres acheteurs -> leurs produits.

En clé-valeur, on précalcule deux index inversés (SET `basket:{user}` et SET `buyers:{produit}`)
puis le client enchaîne les lectures. Ce script N'ÉCRIT PAS dans Redis (ces clés contiendraient
des user_id, que le PoC s'interdit de stocker) : il simule les structures en mémoire et COMPTE
les lectures de SET qu'exigerait Redis, sur les vraies données nettoyées.
    python limites_demo.py
"""
import json
import os
import statistics
from collections import Counter, defaultdict

import common as C


def main():
    users = {u["user_id"] for u in C.read_csv("users.csv")}
    orders, _ = C.clean_orders(C.read_csv("orders.csv"), C.read_csv("order_items.csv"), users)
    ok = {o["order_id"] for o in orders if o["status"] not in C.STATUS_EXCLUDED_FROM_REVENUE}
    owner = {o["order_id"]: r["user_id"] for r in C.read_csv("orders.csv") for o in [r] if r["order_id"] in ok}
    catalog = {p["product_id"] for p in C.read_json("products.json")}
    basket, buyers = defaultdict(set), defaultdict(set)
    for it in C.read_csv("order_items.csv"):
        u = owner.get(it["order_id"])
        if u and it["product_id"] in catalog and int(it["quantity"]) > 0:
            basket[u].add(it["product_id"]); buyers[it["product_id"]].add(u)

    def reco(u):
        reads = 1                                   # SMEMBERS basket:u
        mine = basket[u]
        co = Counter()
        peers = set()
        for p in mine:
            reads += 1                              # SMEMBERS buyers:p
            peers |= buyers[p] - {u}
        for v in peers:
            reads += 1                              # SMEMBERS basket:v
            for p in basket[v] - mine:
                co[p] += 1
        return co.most_common(5), reads, len(peers)

    stats = []
    for u in basket:
        top, reads, peers = reco(u)
        stats.append((u, len(basket[u]), peers, reads, len(top)))
    reads = sorted(s[3] for s in stats)
    ex = min((s for s in stats if s[1] == 3 and s[3] > 40), key=lambda s: s[0])   # exemple lisible, déterministe
    top, rd, peers = reco(ex[0])
    out = {"utilisateurs_avec_achats": len(basket),
           "lectures_de_SET_par_recommandation": {"mediane": statistics.median(reads), "p90": reads[int(len(reads) * .9)], "max": reads[-1]},
           "exemple": {"user_id": ex[0], "produits_achetes": ex[1], "utilisateurs_pairs": peers, "lectures_de_SET": rd,
                       "top5_recommandes": top},
           "index_a_maintenir_cles": len(basket) + len(buyers),
           "requete_equivalente_cypher_non_executee_par_ce_groupe":
               "MATCH (u:User {id:$u})-[:BOUGHT]->(:Product)<-[:BOUGHT]-(v:User)-[:BOUGHT]->(r:Product) "
               "WHERE NOT (u)-[:BOUGHT]->(r) RETURN r.id, count(DISTINCT v) AS score ORDER BY score DESC LIMIT 5"}
    with open(os.path.join(C.RESULTS, "f_limites.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
