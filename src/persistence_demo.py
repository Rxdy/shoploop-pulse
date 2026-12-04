#!/usr/bin/env python3
"""Stockage et opérations : qu'est-ce qui survit à un redémarrage de Redis ?

Réponse à la question guide du sujet (« quelles données peut-on laisser expirer sans risque,
lesquelles doivent survivre à un redémarrage ? ») par l'expérience, sur le conteneur `eval-redis`.

Configuration constatée (CONFIG GET) : RDB `save 3600 1 300 100 60 10000`, AOF désactivé
(appendonly no), volume Docker sur /data, aucun aclfile. Résultats mesurés (cf. persistance.json) :
  A. `docker restart` (SIGTERM) : AUCUNE sauvegarde finale. Constat : 0,3 s pour arrêter, pas de
     ligne « Saving the final RDB snapshot » dans `docker logs`, écritures postérieures au dernier
     snapshot perdues. Cause prouvée par docker_stop_cause.py : le script d'entrée /bin/sh quitte sur SIGTERM et
     le conteneur disparaît avant que Redis ait terminé sa sauvegarde.
  B. arrêt applicatif `SHUTDOWN SAVE` puis `docker start` : snapshot final écrit, rien perdu.
  C. `docker kill` (SIGKILL) : seules les écritures POSTÉRIEURES au dernier snapshot sont perdues.
  D. ACL : créées par ACL SETUSER, absentes du RDB (aucun aclfile) -> perdues dans A, B et C.
Le point de départ est déterministe : BGSAVE explicite après le chargement, puis un marqueur écrit APRÈS.

Ce script RECHARGE d'abord les données (load.py) pour que les paniers (TTL 30 min) existent.
    python persistence_demo.py
"""
import json
import os
import subprocess
import sys
import time

import common as C
import acl_demo

CONTAINER = "eval-redis"


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


def wait_ready():
    for _ in range(60):
        try:
            C.connect().ping(); return
        except Exception:
            time.sleep(1)
    raise SystemExit("Redis ne redémarre pas")


def snapshot(r):
    carts = sum(1 for _ in r.scan_iter("cart:*", count=2000))
    info = {k: v for k, v in zip(*[iter(r.execute_command("TS.INFO", "ca:orders"))] * 2)}
    users = sorted(u.split()[1] for u in r.execute_command("ACL", "LIST"))
    return {"cles_total": r.dbsize(), "paniers": carts, "ca_orders_echantillons": int(info["totalSamples"]),
            "marqueurs": sorted(r.scan_iter("meta:marqueur:*")), "comptes_ACL": users}


def _shutdown_save(r):
    try:
        r.shutdown(save=True)
    except Exception:
        pass            # le serveur coupe la connexion en s'arrêtant : normal
    time.sleep(1)


def bgsave_and_wait(r):
    before = r.lastsave()
    r.bgsave()
    for _ in range(60):
        if r.lastsave() != before:
            return
        time.sleep(0.5)


def main():
    subprocess.run([sys.executable, "-W", "ignore", os.path.join(C.HERE, "load.py")], check=True, capture_output=True)
    r = C.connect()
    acl_demo.apply(r)
    cfg = {"save": r.config_get("save")["save"], "appendonly": r.config_get("appendonly")["appendonly"],
           "aclfile": r.config_get("aclfile")["aclfile"]}
    out = {"configuration": cfg}

    def scenario(nom, stop):
        """Snapshot -> marqueur postérieur -> arrêt -> redémarrage -> constat."""
        nonlocal r
        acl_demo.apply(r)
        bgsave_and_wait(r)
        r.set(f"meta:marqueur:{nom}_apres_snapshot", "1")
        avant = snapshot(r)
        stop(r)
        sh("docker", "start", CONTAINER); wait_ready()
        r = C.connect()
        apres = snapshot(r)
        out[nom] = {"avant_arret": avant, "apres_redemarrage": apres,
                    "marqueur_ecrit_apres_snapshot_survit": f"meta:marqueur:{nom}_apres_snapshot" in apres["marqueurs"],
                    "donnees_chargees_survivent": apres["paniers"] == avant["paniers"] and
                                                  apres["ca_orders_echantillons"] == avant["ca_orders_echantillons"],
                    "comptes_ACL_survivent": "analyste" in apres["comptes_ACL"]}

    scenario("A_docker_restart_SIGTERM", lambda r_: sh("docker", "stop", CONTAINER))
    scenario("B_SHUTDOWN_SAVE", lambda r_: _shutdown_save(r_))
    scenario("C_docker_kill_SIGKILL", lambda r_: sh("docker", "kill", CONTAINER))

    for k in list(r.scan_iter("meta:marqueur:*")):
        r.delete(k)
    acl_demo.apply(r)                          # laisse l'environnement dans un état exploitable
    with open(os.path.join(C.RESULTS, "persistance.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
