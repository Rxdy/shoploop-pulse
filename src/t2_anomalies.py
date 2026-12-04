#!/usr/bin/env python3
"""T2. Détecter (a) la période de trafic exceptionnel (vente flash) et (b) l'incident technique (panne).

Deux signatures différentes, donc deux règles, volontairement simples et explicables :

  (a) TRAFIC EXCEPTIONNEL : requests > max(3 × médiane des requests de la même heure du jour,
      PLANCHER_REQ) pendant >= DUREE_MIN minutes consécutives.
      La médiane par heure du jour (et non une moyenne ou un seuil global) est robuste à
      l'anomalie elle-même et respecte le rythme jour/nuit (médiane 1/min à 3 h, 92/min à 20 h).
      Le plancher évite qu'une nuit à 1 requête/min déclenche pour 3 requêtes.

  (b) INCIDENT : avg_latency_ms > SEUIL_LATENCE (calculé côté Redis par
      TS.RANGE ... FILTER_BY_VALUE) pendant >= DUREE_MIN minutes consécutives.
      Seuil 1 000 ms : hors anomalies la latence ne dépasse jamais 192 ms (p99 ≈ 171 ms) et,
      pendant la vente flash, 341 ms (moyenne 261 ms) : la règle (b) ne confond pas la charge
      avec une panne (latence moyenne 2 958 ms pendant l'incident).
      Inversement, une panne FAIT CHUTER le trafic (≈5 req/min) : (a) ne la capte pas.

Continuité : un échantillon manquant (60 minutes absentes du fichier) ne coupe pas une plage
si l'écart reste <= 2 min ; il n'est jamais interpolé.

    python t2_anomalies.py
"""
import json
import os
import statistics
from collections import defaultdict
from datetime import datetime, timezone

import common as C

FACTEUR_MEDIANE = 3
PLANCHER_REQ = 30
SEUIL_LATENCE_MS = 1000
DUREE_MIN = 5
ECART_MAX_MS = 2 * 60_000


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M")


def runs(points):
    """points = [(ts_ms, ...)] triés -> liste de plages [(i0, i1)] continues (écart <= 2 min)."""
    out, start = [], 0
    for i in range(1, len(points) + 1):
        if i == len(points) or points[i][0] - points[i - 1][0] > ECART_MAX_MS:
            out.append((start, i - 1)); start = i
    return out


def window_stats(r, t0, t1):
    """Contexte d'une plage via TS.MRANGE + FILTER sur les labels (une seule requête, 4 métriques)."""
    res = r.execute_command("TS.MRANGE", t0, t1, "FILTER", "metric=(requests,latency_ms,errors,sessions)", "level=raw")
    stats = {}
    for key, _labels, samples in res:
        vals = [float(v) for _, v in samples]
        stats[key.removeprefix("site:")] = {"moyenne": round(statistics.mean(vals), 1), "max": max(vals), "n": len(vals)}
    return stats


def main():
    r = C.connect()
    out = {"regles": {"facteur_mediane": FACTEUR_MEDIANE, "plancher_req": PLANCHER_REQ,
                      "seuil_latence_ms": SEUIL_LATENCE_MS, "duree_min_minutes": DUREE_MIN}}

    # ---- (a) trafic exceptionnel ------------------------------------------------
    req = [(int(t), float(v)) for t, v in r.execute_command("TS.RANGE", "site:requests", "-", "+")]
    by_hod = defaultdict(list)
    for t, v in req:
        by_hod[datetime.fromtimestamp(t / 1000, timezone.utc).hour].append(v)
    med = {h: statistics.median(v) for h, v in by_hod.items()}
    hot = [(t, v) for t, v in req
           if v > max(FACTEUR_MEDIANE * med[datetime.fromtimestamp(t / 1000, timezone.utc).hour], PLANCHER_REQ)]
    found_a = []
    for i0, i1 in runs(hot) if hot else []:
        if i1 - i0 + 1 >= DUREE_MIN:
            t0, t1 = hot[i0][0], hot[i1][0]
            found_a.append({"debut_utc": iso(t0), "fin_utc": iso(t1), "minutes_en_alerte": i1 - i0 + 1,
                            "contexte": window_stats(r, t0, t1)})
    out["mediane_requests_par_heure_du_jour"] = {f"{h:02d}h": med[h] for h in sorted(med)}
    out["trafic_exceptionnel"] = found_a

    # ---- (b) incident : filtre de valeur calculé PAR REDIS ---------------------------
    lat = [(int(t), float(v)) for t, v in r.execute_command(
        "TS.RANGE", "site:latency_ms", "-", "+", "FILTER_BY_VALUE", SEUIL_LATENCE_MS, 1e9)]
    found_b = []
    for i0, i1 in runs(lat) if lat else []:
        if i1 - i0 + 1 >= DUREE_MIN:
            t0, t1 = lat[i0][0], lat[i1][0]
            found_b.append({"debut_utc": iso(t0), "fin_utc": iso(t1), "minutes_en_alerte": i1 - i0 + 1,
                            "contexte": window_stats(r, t0, t1)})
    out["incident_technique"] = found_b

    # ---- justification des seuils par les données hors anomalies -------------------
    def outside(series):
        spans = [(0, 0)]
        w = [(a["debut_utc"], a["fin_utc"]) for a in found_a + found_b]
        return [v for t, v in series if not any(a <= iso(t) <= b for a, b in w)]
    lat_all = [(int(t), float(v)) for t, v in r.execute_command("TS.RANGE", "site:latency_ms", "-", "+")]
    lo = sorted(outside(lat_all))
    out["latence_hors_anomalies"] = {"p50": lo[len(lo) // 2], "p99": lo[int(len(lo) * 0.99)], "max": lo[-1]}
    base_h = [v for t, v in req if datetime.fromtimestamp(t / 1000, timezone.utc).hour in (18, 19)
              and not any(a["debut_utc"] <= iso(t) <= a["fin_utc"] for a in found_a)]
    out["requests_18h_19h_hors_vente_flash_moyenne"] = round(statistics.mean(base_h), 1)

    # ---- trous et sentinelles (rappel des défauts traités au chargement) ---------------
    n = r.execute_command("TS.INFO", "site:requests")
    info = dict(zip(n[::2], n[1::2]))
    out["echantillons_requests_en_base"] = int(info["totalSamples"])
    with open(os.path.join(C.RESULTS, "t2_anomalies.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
