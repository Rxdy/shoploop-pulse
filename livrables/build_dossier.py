#!/usr/bin/env python3
"""Génère livrables/dossier_technique.html puis .pdf (weasyprint) : dossier détaillé, complément du rapport de 2 pages.
Les graphiques sont calculés ici à partir de resultats/ (aucun chiffre de graphique n'est saisi à la main).
    python livrables/build_dossier.py
"""
import csv
import json
import os
import subprocess
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "resultats")
OUT = os.path.join(ROOT, "livrables")
NAVY, BRAND, MUT, LINE = "#16314f", "#b4232a", "#5b6675", "#d5dbe4"


def J(n):
    with open(os.path.join(RES, n), encoding="utf-8") as f:
        return json.load(f)


def fmt(x, d=0):
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


# --- graphique 1 : CA par jour ------------------------------------------------
def chart_ca_jour():
    day = defaultdict(float)
    with open(os.path.join(RES, "t1_ca_par_heure.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            day[r["heure_utc"][:10]] += float(r["ca_eur"])
    days = sorted(day)
    W, H, L, B, T = 700, 190, 44, 26, 10
    mx = max(day.values())
    step = 20000 if mx > 60000 else 5000
    top = (int(mx / step) + 1) * step
    bw = (W - L - 6) / len(days)
    s = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" font-family="Inter,sans-serif" font-size="9">']
    for v in range(0, top + 1, step):
        y = H - B - (H - B - T) * v / top
        s.append(f'<line x1="{L}" x2="{W}" y1="{y:.1f}" y2="{y:.1f}" stroke="{LINE}" stroke-width=".6"/>'
                 f'<text x="{L-4}" y="{y+3:.1f}" text-anchor="end" fill="{MUT}">{fmt(v)}</text>')
    for i, d in enumerate(days):
        h = (H - B - T) * day[d] / top
        col = BRAND if d == "2026-09-12" else NAVY
        s.append(f'<rect x="{L+i*bw:.2f}" y="{H-B-h:.2f}" width="{max(bw-.6,.6):.2f}" height="{h:.2f}" fill="{col}"/>')
    for i, d in enumerate(days):
        if d.endswith("-01"):
            s.append(f'<text x="{L+i*bw:.1f}" y="{H-10}" fill="{MUT}">{d[5:7]}/{d[:4]}</text>')
    i = days.index("2026-09-12")
    s.append(f'<text x="{L+i*bw-6:.1f}" y="{T+9:.1f}" text-anchor="end" fill="{BRAND}" font-weight="700">'
             f'12/09 : vente flash, {fmt(day["2026-09-12"])} €</text></svg>')
    return "".join(s)


# --- graphique 2 : médiane de requêtes par heure du jour ------------------------
def chart_mediane():
    med = J("t2_anomalies.json")["mediane_requests_par_heure_du_jour"]
    W, H, L, B, T = 340, 150, 30, 22, 10
    mx = 100
    bw = (W - L) / 24
    s = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" font-family="Inter,sans-serif" font-size="8.5">']
    for v in (0, 25, 50, 75, 100):
        y = H - B - (H - B - T) * v / mx
        s.append(f'<line x1="{L}" x2="{W}" y1="{y:.1f}" y2="{y:.1f}" stroke="{LINE}" stroke-width=".6"/>'
                 f'<text x="{L-3}" y="{y+3:.1f}" text-anchor="end" fill="{MUT}">{v}</text>')
    for k, v in med.items():
        i = int(k[:2]); h = (H - B - T) * v / mx
        s.append(f'<rect x="{L+i*bw+1:.1f}" y="{H-B-h:.1f}" width="{bw-2:.1f}" height="{h:.1f}" fill="{NAVY}"/>')
        if i % 3 == 0:
            s.append(f'<text x="{L+i*bw+bw/2:.1f}" y="{H-8}" text-anchor="middle" fill="{MUT}">{i:02d}h</text>')
    s.append("</svg>")
    return "".join(s)


# --- graphique 3 : sensibilité de N (R2) ---------------------------------------------
def chart_n():
    sens = J("r2_limitation_debit.json")["sensibilite_N"]
    W, H = 340, 110
    s = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" font-family="Inter,sans-serif" font-size="9">']
    mx = max(max(v["recherches_refusees"] for v in sens.values()), 1)
    for i, (k, v) in enumerate(sens.items()):
        n = v["recherches_refusees"]; w = 190 * n / mx
        y = 8 + i * 25
        s.append(f'<text x="30" y="{y+13}" text-anchor="end" fill="{NAVY}" font-weight="700">{k}</text>'
                 f'<rect x="36" y="{y}" width="{max(w,1.5):.1f}" height="17" fill="{BRAND if k=="N=5" else NAVY}"/>'
                 f'<text x="{40+max(w,1.5):.1f}" y="{y+13}" fill="{MUT}">{n} refus ({str(v["part_pct"]).replace(".", ",")} %)</text>')
    s.append("</svg>")
    return "".join(s)


ARCHI = f"""<svg viewBox="0 0 700 215" xmlns="http://www.w3.org/2000/svg" font-family="Inter,sans-serif" font-size="9.5">
<defs><marker id="ar" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0,0 L7,3.5 L0,7 z" fill="{MUT}"/></marker></defs>
<rect x="4" y="12" width="150" height="190" rx="6" fill="#f4f6f9" stroke="{LINE}"/>
<text x="79" y="30" text-anchor="middle" font-weight="700" fill="{NAVY}">Sources (fichiers CSV)</text>
<rect x="16" y="42" width="126" height="40" rx="4" fill="#fff" stroke="{NAVY}"/><text x="79" y="60" text-anchor="middle">events.csv</text><text x="79" y="73" text-anchor="middle" fill="{MUT}" font-size="8.5">147 023 événements</text>
<rect x="16" y="92" width="126" height="40" rx="4" fill="#fff" stroke="{NAVY}"/><text x="79" y="110" text-anchor="middle">orders.csv + items</text><text x="79" y="123" text-anchor="middle" fill="{MUT}" font-size="8.5">8 000 commandes</text>
<rect x="16" y="142" width="126" height="40" rx="4" fill="#fff" stroke="{NAVY}"/><text x="79" y="160" text-anchor="middle">site_metrics.csv</text><text x="79" y="173" text-anchor="middle" fill="{MUT}" font-size="8.5">43 140 minutes</text>
<rect x="190" y="12" width="120" height="190" rx="6" fill="#fff" stroke="{BRAND}" stroke-width="1.4"/>
<text x="250" y="30" text-anchor="middle" font-weight="700" fill="{BRAND}">load.py</text>
<text x="250" y="52" text-anchor="middle">nettoyage</text><text x="250" y="66" text-anchor="middle" fill="{MUT}" font-size="8.5">doublons, ordre, dates,</text><text x="250" y="78" text-anchor="middle" fill="{MUT}" font-size="8.5">statuts, orphelins</text>
<text x="250" y="102" text-anchor="middle">règles de compaction</text><text x="250" y="114" text-anchor="middle" fill="{MUT}" font-size="8.5">créées avant l'ingestion</text>
<text x="250" y="138" text-anchor="middle">scripts Lua</text><text x="250" y="150" text-anchor="middle" fill="{MUT}" font-size="8.5">panier, limiteur (atomiques)</text>
<text x="250" y="176" text-anchor="middle">rapport_qualite.json</text><text x="250" y="188" text-anchor="middle" fill="{MUT}" font-size="8.5">tout défaut est compté</text>
<rect x="346" y="12" width="210" height="190" rx="6" fill="#f4f6f9" stroke="{NAVY}" stroke-width="1.4"/>
<text x="451" y="30" text-anchor="middle" font-weight="700" fill="{NAVY}">Redis Stack 7.4</text>
<rect x="358" y="42" width="186" height="66" rx="4" fill="#fff" stroke="{LINE}"/><text x="451" y="58" text-anchor="middle" font-weight="700">État (clé-valeur)</text>
<text x="451" y="74" text-anchor="middle" font-size="8.5">cart:{{session}}  HASH · TTL 30 min</text><text x="451" y="87" text-anchor="middle" font-size="8.5">rl:search:{{session}}:{{minute}}  STRING · TTL 60 s</text><text x="451" y="100" text-anchor="middle" font-size="8.5">cache:product:{{id}}  JSON · TTL 5 min</text>
<rect x="358" y="118" width="186" height="76" rx="4" fill="#fff" stroke="{LINE}"/><text x="451" y="134" text-anchor="middle" font-weight="700">Historique (TimeSeries)</text>
<text x="451" y="150" text-anchor="middle" font-size="8.5">ca:orders · orders:count  → compaction 1 h</text><text x="451" y="163" text-anchor="middle" font-size="8.5">ca:hour:ma24 (moyenne 24 h)</text><text x="451" y="176" text-anchor="middle" font-size="8.5">site:requests · latency_ms · errors · sessions</text><text x="451" y="188" text-anchor="middle" font-size="8.5">rétention 90 j brut / 400 j agrégé</text>
<rect x="592" y="42" width="102" height="52" rx="6" fill="#fff" stroke="{NAVY}"/><text x="643" y="62" text-anchor="middle" font-weight="700">Interface web</text><text x="643" y="76" text-anchor="middle" font-size="8.5">conteneur eval-web</text><text x="643" y="88" text-anchor="middle" font-size="8.5">:8080</text>
<rect x="592" y="118" width="102" height="52" rx="6" fill="#fff" stroke="{NAVY}"/><text x="643" y="138" text-anchor="middle" font-weight="700">Comptes ACL</text><text x="643" y="152" text-anchor="middle" font-size="8.5">app_paniers · analyste</text><text x="643" y="164" text-anchor="middle" font-size="8.5">jamais default</text>
<path d="M154 107 H188" stroke="{MUT}" stroke-width="1.3" marker-end="url(#ar)"/><path d="M310 107 H344" stroke="{MUT}" stroke-width="1.3" marker-end="url(#ar)"/>
<path d="M556 68 H590" stroke="{MUT}" stroke-width="1.3" marker-end="url(#ar)"/><path d="M556 144 H590" stroke="{MUT}" stroke-width="1.3" marker-end="url(#ar)"/>
</svg>"""


def main():
    tpl = open(os.path.join(OUT, "dossier_technique.template.html"), encoding="utf-8").read()
    html = (tpl.replace("{{CHART_CA}}", chart_ca_jour()).replace("{{CHART_MED}}", chart_mediane())
            .replace("{{CHART_N}}", chart_n()).replace("{{ARCHI}}", ARCHI))
    with open(os.path.join(OUT, "dossier_technique.html"), "w", encoding="utf-8") as f:
        f.write(html)
    subprocess.run(["weasyprint", os.path.join(OUT, "dossier_technique.html"), os.path.join(OUT, "dossier_technique.pdf")],
                   check=True, capture_output=True)
    print("écrit livrables/dossier_technique.pdf")


if __name__ == "__main__":
    main()
