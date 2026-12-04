#!/usr/bin/env python3
"""T1. Chiffre d'affaires par heure (série temporelle) puis moyenne glissante sur 24 h.

Dans Redis :
  - ca:orders  : 1 échantillon par commande (montant), DUPLICATE_POLICY SUM
  - ca:hour    : compaction SUM 1 h alimentée par Redis à l'ingestion (règle de compaction)
  - ca:hour:ma24 : moyenne glissante, écrite par ce script (Redis n'a pas de fenêtre glissante)

Définitions (précises, car le sujet ne les donne pas) :
  - CA d'une heure h = somme de total_amount des commandes datées de [h, h+1h[, hors statuts
    cancelled et returned. Heures sans commande = 0 (agrégation EMPTY), pas « absentes ».
  - Moyenne glissante 24 h en h = moyenne des 24 CA horaires h-23..h (fenêtre incluse,
    heures vides comptées 0). Émise à partir de la 24e heure de la série (fenêtre complète).
  - Fuseau : les fichiers n'en portent pas ; convention = UTC (donc aucun saut d'heure d'été).
"""
import csv
import json
import os
from datetime import datetime, timezone

import common as C


def hour_iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:00")


def main():
    r = C.connect()
    # 1. CA horaire calculé par Redis, heures vides comprises
    rows = r.execute_command("TS.RANGE", "ca:orders", "-", "+", "AGGREGATION", "SUM", C.HOUR_MS, "EMPTY")
    hours = [(int(t), float(v)) for t, v in rows]
    cnt = {int(t): int(float(v)) for t, v in
           r.execute_command("TS.RANGE", "orders:count", "-", "+", "AGGREGATION", "SUM", C.HOUR_MS, "EMPTY")}
    # 2. Contrôle croisé avec la série compactée par la règle (LATEST = inclut le dernier bucket ouvert)
    comp = {int(t): float(v) for t, v in r.execute_command("TS.RANGE", "ca:hour", "-", "+", "LATEST")}
    mismatch = [t for t, v in hours if v and abs(comp.get(t, 0.0) - v) > 0.005]
    # 3. Moyenne glissante 24 h (client) puis écriture dans ca:hour:ma24
    r.delete("ca:hour:ma24")
    r.execute_command("TS.CREATE", "ca:hour:ma24", "LABELS", "site", "shoploop", "metric", "ca_eur_ma24", "level", "1h")
    ma = []
    vals = [v for _, v in hours]
    for i in range(23, len(hours)):
        m = sum(vals[i - 23:i + 1]) / 24
        ma.append((hours[i][0], m))
    args = []
    for t, m in ma:
        args += ["ca:hour:ma24", t, round(m, 6)]
    for i in range(0, len(args), 3000):
        r.execute_command("TS.MADD", *args[i:i + 3000])

    os.makedirs(C.RESULTS, exist_ok=True)
    mad = dict(ma)
    with open(os.path.join(C.RESULTS, "t1_ca_par_heure.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["heure_utc", "ca_eur", "nb_commandes", "moyenne_glissante_24h_eur"])
        for t, v in hours:
            w.writerow([hour_iso(t), round(v, 2), cnt.get(t, 0), round(mad[t], 2) if t in mad else ""])

    # 4. Sensibilité à la définition du CA (valeur « total_amount » vs somme des lignes)
    users = {u["user_id"] for u in C.read_csv("users.csv")}
    orders, st = C.clean_orders(C.read_csv("orders.csv"), C.read_csv("order_items.csv"), users)
    valid = [o for o in orders if o["status"] not in C.STATUS_EXCLUDED_FROM_REVENUE]
    ca_total = sum(o["total"] for o in valid)
    ca_lines = sum(o["total_lignes"] for o in valid)
    ca_all = sum(o["total"] for o in orders)
    ca_statut = {}
    for o in orders:
        a = ca_statut.setdefault(o["status"], {"commandes": 0, "ca_eur": 0.0})
        a["commandes"] += 1; a["ca_eur"] = round(a["ca_eur"] + o["total"], 2)

    best = sorted(hours, key=lambda x: -x[1])[:5]
    out = {
        "heures_dans_la_serie": len(hours),
        "heures_sans_commande": sum(1 for _, v in hours if v == 0),
        "premiere_heure": hour_iso(hours[0][0]), "derniere_heure": hour_iso(hours[-1][0]),
        "ca_total_eur_dans_redis": round(sum(vals), 2),
        "nb_commandes_dans_redis": sum(cnt.values()),
        "controle_compaction_vs_agregation": {"buckets_non_vides_comparés": sum(1 for _, v in hours if v),
                                               "ecarts": len(mismatch)},
        "top5_heures": [{"heure_utc": hour_iso(t), "ca_eur": round(v, 2), "ma24": round(mad.get(t, 0), 2)} for t, v in best],
        "exemple_moyenne_glissante": [{"heure_utc": hour_iso(t), "ma24_eur": round(m, 2)} for t, m in ma[:3]],
        "premiere_ma24_emise_a": hour_iso(ma[0][0]),
        "sensibilite_definition_du_CA": {
            "CA_hors_annulees_et_retournees_total_amount": round(ca_total, 2),
            "CA_meme_perimetre_somme_des_lignes": round(ca_lines, 2),
            "ecart_eur": round(ca_total - ca_lines, 2),
            "CA_toutes_commandes_uniques_total_amount": round(ca_all, 2),
            "CA_par_statut": ca_statut,
            "CA_delivered_seul": ca_statut["delivered"]["ca_eur"],
            "ecart_retenu_vs_delivered_seul_pct": round(100 * (ca_total / ca_statut["delivered"]["ca_eur"] - 1), 1),
            "ecart_toutes_vs_retenu_pct": round(100 * (ca_all / ca_total - 1), 1)},
    }
    with open(os.path.join(C.RESULTS, "t1_ventes_par_heure.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
