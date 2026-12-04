#!/usr/bin/env python3
"""D. Règle d'accès et protection : ACL Redis réelles + démonstration (preuve vérifiable).

Principes :
  1. Minimisation : aucune donnée personnelle du jeu (e-mail, téléphone, adresse, date de
     naissance, user_id) n'est chargée dans Redis ; verify.py le contrôle par scan.
  2. Moindre privilège : deux comptes applicatifs au lieu du compte `default` (ouvert, sans mot
     de passe, toutes commandes) :
       - app_paniers : lit/écrit UNIQUEMENT cart:* et rl:*, commandes listées, rien d'autre ;
       - analyste    : LECTURE SEULE des séries (ca:*, orders:*, site:*) par clé explicite
                       (TS.RANGE, TS.GET, TS.INFO) ; aucun accès aux paniers, ni FLUSH, ni KEYS,
                       ni écriture. TS.MRANGE / TS.MGET / TS.QUERYINDEX sont VOLONTAIREMENT retirées :
                       elles sélectionnent par labels et contournent les motifs de clés (constat
                       mesuré ci-dessous, section `essai_de_contournement`).
  3. Traçabilité : les refus sont consignés par Redis (ACL LOG).

Écart assumé : les ACL créées par ACL SETUSER sont en mémoire ; sans `aclfile`, un redémarrage
les perd (démontré par persistence_demo.py). Ce script est idempotent et sert de source de
vérité pour les rejouer : `python acl_demo.py --apply`. Le compte `default` reste ouvert dans ce
TP (load.py l'utilise) : en production il faudrait `ACL SETUSER default off` + un compte `chargeur`.
Les mots de passe ci-dessous sont des valeurs de TP.
"""
import argparse
import json
import os

import redis

import common as C

PASSWORDS = {"app_paniers": os.environ.get("APP_PASSWORD", "app-tp-eval2027"),
             "analyste": os.environ.get("ANALYSTE_PASSWORD", "analyste-tp-eval2027")}

USERS = {
    "app_paniers": ["on", ">" + PASSWORDS["app_paniers"], "resetkeys", "~cart:*", "~rl:*", "-@all",
                    "+hincrby", "+hget", "+hgetall", "+hdel", "+hset", "+expire", "+ttl", "+exists", "+del",
                    "+get", "+incr", "+zadd", "+zcard", "+zremrangebyscore", "+pexpire",
                    "+evalsha", "+eval", "+script|load", "+ping", "+acl|whoami"],
    "analyste": ["on", ">" + PASSWORDS["analyste"], "resetkeys", "~ca:*", "~orders:*", "~site:*", "-@all",
                 "+ts.range", "+ts.revrange", "+ts.get", "+ts.info", "+ping", "+acl|whoami"],
}


def apply(admin):
    for name, rules in USERS.items():
        admin.execute_command("ACL", "SETUSER", name, "reset", *rules)


def attempt(client, label, *cmd):
    try:
        res = client.execute_command(*cmd)
        shown = str(res)[:60]
        return {"compte": label, "commande": " ".join(map(str, cmd)), "resultat": "OK", "extrait": shown}
    except redis.exceptions.ResponseError as e:
        return {"compte": label, "commande": " ".join(map(str, cmd)), "resultat": "REFUSÉ", "extrait": str(e)[:90]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="(ré)appliquer seulement les ACL, sans démonstration")
    a = ap.parse_args()
    admin = C.connect()
    apply(admin)
    if a.apply:
        print("ACL appliquées :", [u.split()[1] for u in admin.execute_command("ACL", "LIST")]); return

    admin.execute_command("ACL", "LOG", "RESET")
    an = C.connect(username="analyste", password=PASSWORDS["analyste"])
    ap_ = C.connect(username="app_paniers", password=PASSWORDS["app_paniers"])
    out = [
        attempt(an, "analyste", "ACL", "WHOAMI"),
        attempt(an, "analyste", "TS.RANGE", "ca:hour", "-", "+", "COUNT", 2),
        attempt(an, "analyste", "TS.GET", "ca:hour"),
        attempt(an, "analyste", "HGETALL", "cart:S000001"),
        attempt(an, "analyste", "TS.ADD", "ca:hour", "*", 1),
        attempt(an, "analyste", "KEYS", "*"),
        attempt(an, "analyste", "FLUSHALL"),
        attempt(ap_, "app_paniers", "ACL", "WHOAMI"),
        attempt(ap_, "app_paniers", "HGETALL", "cart:S000001"),
        attempt(ap_, "app_paniers", "TS.RANGE", "ca:hour", "-", "+"),
        attempt(ap_, "app_paniers", "CONFIG", "GET", "save"),
    ]
    pairs = lambda e: dict(zip(e[::2], e[1::2]))      # RESP2 : listes à plat clé/valeur
    # Essai de contournement : un compte « naïf » avec TS.MRANGE voit une série hors de ses motifs de clés
    admin.execute_command("TS.CREATE", "meta:serie_secrete", "LABELS", "site", "shoploop", "level", "raw", "metric", "secret")
    admin.execute_command("TS.ADD", "meta:serie_secrete", 1, 42)
    admin.execute_command("ACL", "SETUSER", "analyste_naif", "reset", "on", ">naif-tp", "~ca:*", "~orders:*", "~site:*",
                          "-@all", "+ts.range", "+ts.mrange", "+ts.queryindex")
    naif = C.connect(username="analyste_naif", password="naif-tp")
    leak = naif.execute_command("TS.MRANGE", "-", "+", "FILTER", "site=shoploop", "level=raw")
    contourne = {"cles_vues_par_MRANGE": [x[0] for x in leak],
                 "serie_hors_motifs_visible": any(x[0] == "meta:serie_secrete" and x[2] for x in leak)}
    try:
        naif.execute_command("TS.RANGE", "meta:serie_secrete", "-", "+"); contourne["ts_range_direct"] = "OK (inattendu)"
    except redis.exceptions.ResponseError as e:
        contourne["ts_range_direct"] = "REFUSÉ : " + str(e)
    try:
        an.execute_command("TS.MRANGE", "-", "+", "FILTER", "site=shoploop"); contourne["compte_analyste_final_mrange"] = "OK (inattendu)"
    except redis.exceptions.ResponseError:
        contourne["compte_analyste_final_mrange"] = "REFUSÉ (commande retirée)"
    admin.execute_command("ACL", "DELUSER", "analyste_naif")
    admin.delete("meta:serie_secrete")

    log = [{"compte": pairs(e)["username"], "commande": pairs(e)["object"],
            "contexte": pairs(e)["reason"] + "/" + pairs(e)["context"]} for e in admin.execute_command("ACL", "LOG")]
    res = {"demonstration": out, "essai_de_contournement": contourne, "journal_ACL_LOG_refus": len(log), "exemples_journal": log[:3],
           "compte_default": pairs(admin.execute_command("ACL", "GETUSER", "default"))["flags"],
           "aclfile": admin.config_get("aclfile")}
    os.makedirs(C.RESULTS, exist_ok=True)
    with open(os.path.join(C.RESULTS, "d_acl.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
