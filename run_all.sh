#!/usr/bin/env bash
# Rejoue TOUT le PoC de bout en bout (≈ 1 minute). Prérequis : docker compose up -d (à la racine du dépôt) et data/ rempli
# Usage : ./run_all.sh [--persistance]   (--persistance : ajoute le test de redémarrage, ~1 min de plus)
set -euo pipefail
cd "$(dirname "$0")/src"
if [[ -x ../.venv/bin/python ]]; then PY="${PYTHON:-../.venv/bin/python}"; else PY="${PYTHON:-python3}"; fi
run() { echo; echo "=== $* ==="; "$PY" -W ignore "$@"; }

run load.py                 # B  chargement + rapport qualité
run r1_paniers.py           # C  R1
run r2_rate_limit.py        # C  R2
run t1_ventes.py            # C  T1
run t2_anomalies.py         # C  T2
run verify.py               #    contre-vérification indépendante (15 contrôles)
run acl_demo.py             # D  règle d'accès : ACL réelles
run limites_demo.py         # F  exemple chiffré
run bonus.py                #    cache + rétention
run memoire.py              #    empreinte mémoire (MEMORY USAGE)
if [[ "${1:-}" == "--persistance" ]]; then run persistence_demo.py; run t1_ventes.py; run verify.py; run docker_stop_cause.py; fi
echo; echo "Résultats dans ../resultats/"
