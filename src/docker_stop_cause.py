#!/usr/bin/env python3
"""Pourquoi `docker stop` ne sauvegarde-t-il pas Redis Stack ? (cause établie par expérience)

Conteneur JETABLE `tmp-rs-cause` (image redis/redis-stack, sans volume partagé) : n'affecte pas `eval-redis`.
Arborescence constatée : dumb-init (PID 1) -> /bin/sh /entrypoint.sh -> redis-server (+ RedisInsight).
  A. `docker stop` (SIGTERM au PID 1 -> au script sh) : Redis journalise « Received SIGTERM scheduling
     shutdown » mais jamais « Saving the final RDB snapshot » ; l'écriture récente est perdue.
  B. SIGTERM envoyé à redis-server seul : « Saving the final RDB snapshot », « DB saved on disk » ; rien perdu.
Cause : le script sh termine dès SIGTERM, dumb-init (PID 1) sort, le noyau tue alors tout le conteneur avant
que Redis ait fini son arrêt (l'arrêt est planifié, exécuté au tick suivant). Remède : arrêter par
`SHUTDOWN SAVE` (ou `docker exec … redis-cli shutdown save`) avant `docker stop`, ou AOF.
    python docker_stop_cause.py        # ~20 s ; écrit ../resultats/docker_stop_cause.json
"""
import json
import os
import subprocess
import time

import common as C

NAME = "tmp-rs-cause"


def sh(*cmd, check=True):
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def attendre():
    for _ in range(60):
        if sh("docker", "exec", NAME, "redis-cli", "ping", check=False).stdout.strip() == "PONG":
            return
        time.sleep(1)
    raise SystemExit("conteneur jetable non prêt")


def up():
    sh("docker", "rm", "-f", NAME, check=False)
    sh("docker", "run", "-d", "--name", NAME, "redis/redis-stack:latest")
    attendre()


def marker():
    return sh("docker", "exec", NAME, "redis-cli", "get", "marqueur").stdout.strip()


def journal():
    p = sh("docker", "logs", NAME, check=False)
    return [l for l in (p.stdout + p.stderr).splitlines()
            if any(k in l for k in ("SIGTERM", "Saving the final", "DB saved", "User requested shutdown"))]


def main():
    out = {}
    try:
        up()
        out["arborescence"] = [l.strip() for l in sh(
            "docker", "exec", NAME, "sh", "-c",
            "ps -eo pid,ppid,args | grep -E 'dumb-init|entrypoint|redis-server' | grep -v grep | cut -c1-80").stdout.splitlines()]
        sh("docker", "exec", NAME, "redis-cli", "set", "marqueur", "1")
        t = time.time(); sh("docker", "stop", NAME); duree = time.time() - t
        sh("docker", "start", NAME); attendre()
        out["A_docker_stop"] = {"duree_arret_s": round(duree, 2), "journal": journal(), "marqueur_apres_redemarrage": marker() or None}

        sh("docker", "rm", "-f", NAME); up()
        sh("docker", "exec", NAME, "redis-cli", "set", "marqueur", "1")
        sh("docker", "exec", NAME, "sh", "-c", "kill -TERM $(pidof redis-server)")
        time.sleep(3)
        j = journal()
        sh("docker", "start", NAME); attendre()
        out["B_sigterm_a_redis_seul"] = {"journal": j, "marqueur_apres_redemarrage": marker() or None}
    finally:
        sh("docker", "rm", "-f", NAME, check=False)
    with open(os.path.join(C.RESULTS, "docker_stop_cause.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
