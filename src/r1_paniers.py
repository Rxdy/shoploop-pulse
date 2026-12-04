#!/usr/bin/env python3
"""R1. Paniers courants par session, expiration automatique après 30 min d'inactivité.

« Panier courant » = état du panier à la FIN du rejeu des événements de septembre
(add_to_cart - remove_from_cart, vidé par purchase). Les événements datent de septembre 2026
mais le TTL Redis court en temps réel : après le chargement, tous les paniers expirent 30 min
plus tard. Les résultats sont donc FIGÉS dans resultats/r1_paniers.json ; l'expiration est
démontrée en direct avec un TTL court (--ttl, défaut 5 s) qui emprunte le même code Lua.

    python r1_paniers.py [--ttl 5]
"""
import argparse
import json
import os
import time

import common as C
import scripts_lua as L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ttl", type=int, default=5, help="TTL de la démonstration d'expiration (s)")
    a = ap.parse_args()
    r = C.connect()
    out = {}

    # 1. Résultat : paniers courants (lecture seule, sur ce que load.py a produit)
    keys = sorted(r.scan_iter("cart:*", count=2000))
    out["paniers_non_vides"] = len(keys)
    if keys:
        pipe = r.pipeline(transaction=False)
        for k in keys:
            pipe.hgetall(k); pipe.ttl(k)
        res = pipe.execute()
        carts = {k: {"lignes": dict(res[2 * i]), "ttl_s": res[2 * i + 1]} for i, k in enumerate(keys)}
        units = [sum(int(q) for q in c["lignes"].values()) for c in carts.values()]
        out["unites_totales_en_paniers"] = sum(units)
        out["taille_max_panier_unites"] = max(units)
        out["ttl_s_min_max_observe"] = [min(c["ttl_s"] for c in carts.values()), max(c["ttl_s"] for c in carts.values())]
        # exemples : le premier panier et le plus gros
        big = max(carts, key=lambda k: sum(int(q) for q in carts[k]["lignes"].values()))
        out["exemple_premier_panier"] = {keys[0]: carts[keys[0]]}
        out["exemple_plus_gros_panier"] = {big: carts[big]}
        with open(os.path.join(C.RESULTS, "r1_paniers_complet.json"), "w", encoding="utf-8") as f:
            json.dump({k.removeprefix("cart:"): v["lignes"] for k, v in carts.items()}, f, ensure_ascii=False)

    # 2. Démonstration d'expiration : mêmes scripts Lua, TTL court, clé jetable `cart:demo`
    add = r.register_script(L.CART_ADD)
    rem = r.register_script(L.CART_REMOVE)
    touch = r.register_script(L.CART_TOUCH)
    k = "cart:demo-expiration"
    r.delete(k)
    demo = []
    add(keys=[k], args=["P0001", a.ttl]); add(keys=[k], args=["P0001", a.ttl]); add(keys=[k], args=["P0002", a.ttl])
    demo.append(("après 2×add P0001 + 1×add P0002", r.hgetall(k), r.ttl(k)))
    rem(keys=[k], args=["P0001", a.ttl])
    demo.append(("après remove P0001 (quantité 2→1)", r.hgetall(k), r.ttl(k)))
    time.sleep(min(2, a.ttl - 2) if a.ttl > 3 else 1)
    ttl_before = r.ttl(k)
    touch(keys=[k], args=[a.ttl])   # une page_view de la même session
    demo.append((f"activité (page_view) : TTL passe de {ttl_before} à", r.hgetall(k), r.ttl(k)))
    time.sleep(a.ttl + 1)           # inactivité complète
    demo.append((f"{a.ttl + 1} s sans activité : EXISTS =", r.exists(k), r.ttl(k)))
    out["demo_expiration"] = [{"etape": e, "contenu": c, "ttl_s": t} for e, c, t in demo]
    out["demo_ttl_s"] = a.ttl

    with open(os.path.join(C.RESULTS, "r1_paniers.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
