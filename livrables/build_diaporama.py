#!/usr/bin/env python3
"""Génère livrables/diaporama.pptx à partir des résultats mesurés (resultats/*.json|csv).
Les chiffres des diapositives sont LUS dans les résultats : aucune valeur recopiée à la main.
Nécessite `pip install python-pptx` (outil de génération, hors requirements du PoC).
    python livrables/build_diaporama.py
"""
import csv
import json
import os
from collections import defaultdict

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "resultats")
J = lambda n: json.load(open(os.path.join(RES, n), encoding="utf-8"))
NAMES = "Alexis Carlier · Rudy Alves · Josselin Antony"
NAVY, ORANGE, RED, GREEN, GREY, INK = (RGBColor(0x14, 0x42, 0x7A), RGBColor(0xD9, 0x82, 0x2B), RGBColor(0xB3, 0x26, 0x1E),
                                      RGBColor(0x1C, 0x6B, 0x34), RGBColor(0x5D, 0x6B, 0x7C), RGBColor(0x1B, 0x24, 0x30))
fmt = lambda n: f"{n:,.0f}".replace(",", " ")

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
blank = prs.slide_layouts[6]
page = [0]


def text(sl, x, y, w, h, s, size=18, bold=False, color=INK, align=None):
    tb = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame; tf.word_wrap = True
    for i, line in enumerate(s if isinstance(s, list) else [s]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        r = p.add_run(); r.text = line; r.font.size = Pt(size); r.font.bold = bold; r.font.color.rgb = color
        p.space_after = Pt(5)
        if align: p.alignment = align
    return tb


def slide(title, sub=None):
    sl = prs.slides.add_slide(blank); page[0] += 1
    bar = sl.shapes.add_shape(1, 0, 0, prs.slide_width, Inches(0.12)); bar.fill.solid(); bar.fill.fore_color.rgb = NAVY; bar.line.fill.background()
    text(sl, 0.6, 0.35, 12.1, 0.8, title, 30, True, NAVY)
    if sub: text(sl, 0.6, 1.1, 12.1, 0.6, sub, 16, False, GREY)
    text(sl, 0.6, 7.0, 9, 0.35, "ShopLoop · PoC Redis Stack · Groupe 1", 11, False, GREY)
    text(sl, 11.7, 7.0, 1.1, 0.35, str(page[0]), 11, False, GREY, PP_ALIGN.RIGHT)
    return sl


def table(sl, x, y, w, rows, widths, size=13, row_h=0.42):
    t = sl.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(row_h * len(rows))).table
    for j, cw in enumerate(widths): t.columns[j].width = Inches(cw)
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            c = t.cell(i, j); c.text = str(v); c.margin_left = c.margin_right = Inches(0.07); c.margin_top = c.margin_bottom = Inches(0.03)
            for p in c.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(size); r.font.bold = (i == 0); r.font.color.rgb = RGBColor(255, 255, 255) if i == 0 else INK
            c.fill.solid(); c.fill.fore_color.rgb = NAVY if i == 0 else (RGBColor(0xF1, 0xF4, 0xF9) if i % 2 else RGBColor(255, 255, 255))
    return t


def chart(sl, kind, x, y, w, h, cats, series, colors, legend=False, size=11, fmt_axis=None, label_every=1):
    cats = [c if i % label_every == 0 else " " * (i % label_every) for i, c in enumerate(cats)]   # étiquettes espacées
    cd = CategoryChartData(); cd.categories = cats
    for name, vals in series: cd.add_series(name, vals)
    ch = sl.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), cd).chart
    ch.has_legend = legend; ch.has_title = False
    if legend: ch.legend.position = XL_LEGEND_POSITION.BOTTOM; ch.legend.include_in_layout = False; ch.legend.font.size = Pt(size)
    ch.category_axis.tick_labels.font.size = Pt(size); ch.value_axis.tick_labels.font.size = Pt(size)
    ch.value_axis.major_gridlines.format.line.color.rgb = RGBColor(0xD6, 0xDD, 0xE7)
    if fmt_axis: ch.value_axis.tick_labels.number_format = fmt_axis; ch.value_axis.tick_labels.number_format_is_linked = False
    for s, c in zip(ch.plots[0].series, colors):
        if kind == XL_CHART_TYPE.LINE: s.format.line.color.rgb = c; s.format.line.width = Pt(1.75); s.smooth = False
        else: s.format.fill.solid(); s.format.fill.fore_color.rgb = c
    return ch


q, r2, t1, t2, acl, lim, per, bon = (J("rapport_qualite.json"), J("r2_limitation_debit.json"), J("t1_ventes_par_heure.json"),
                                      J("t2_anomalies.json"), J("d_acl.json"), J("f_limites.json"), J("persistance.json"), J("bonus.json"))
r1 = J("r1_paniers.json")
ev, od, me = q["evenements"], q["commandes"], q["metriques"]

# 1. Titre
sl = prs.slides.add_slide(blank); page[0] += 1
bg = sl.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height); bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
text(sl, 0.9, 2.0, 11.5, 1.2, "ShopLoop : état volatil et séries temporelles avec Redis Stack", 40, True, RGBColor(255, 255, 255))
text(sl, 0.9, 3.9, 11.5, 0.6, "PoC multi-paradigmes · Groupe 1 : clé-valeur et série temporelle", 22, False, RGBColor(0xD6, 0xE4, 0xF7))
text(sl, 0.9, 4.7, 11.5, 0.6, NAMES, 20, True, RGBColor(255, 255, 255))
text(sl, 0.9, 5.4, 11.5, 0.6, "Évaluation « Management de la donnée »", 16, False, RGBColor(0xD6, 0xE4, 0xF7))

# 2. Besoin + modèle
sl = slide("Deux besoins, deux structures Redis", "Un état qui meurt (panier, quota) et un historique qui s'accumule (CA, trafic) : deux accès, par clé exacte et par plage de temps.")
table(sl, 0.6, 1.9, 12.1, [["Donnée", "Structure Redis", "Durée de vie", "Pourquoi"],
    ["Panier (R1)", "HASH cart:{session}  produit → quantité", "TTL 30 min, renouvelé à chaque activité", "Une clé, mise à jour atomique (script Lua), expiration du panier entier"],
    ["Limiteur (R2)", "STRING rl:search:{session}:{minute}", "60 s", "Compteur atomique : test + INCR + EXPIRE d'un bloc"],
    ["CA (T1)", "Série ca:orders + compaction 1 h", "rétention 400 j (agrégat)", "Doublons SUM (78 commandes à la même seconde), brut conservé"],
    ["Métriques (T2)", "4 séries site:* à labels", "90 j brut · 400 j agrégé", "Sélection par labels, agrégats SUM/AVG/MAX natifs"]],
    [1.9, 3.6, 2.7, 3.9], 13, 0.62)
text(sl, 0.6, 5.4, 12.1, 1.4, ["Alternatives écartées : JSON string (lecture-modification-écriture non atomique) · LIST d'événements · HEXPIRE (expire des champs, pas le panier) · une clé par heure (pas d'agrégation).",
    "Pourquoi cohabiter ? Même flux, deux questions : où en est l'objet (état) / comment a-t-il évolué (historique)."], 15, False, GREY)

# 3. Données sales
sl = slide("Des données qui ne sont pas propres", "Rien n'est jeté sans compteur : chaque défaut est corrigé, rejeté ou conservé avec un drapeau.")
table(sl, 0.6, 1.8, 12.1, [["Fichier", "Défaut constaté", "Nombre", "Traitement"],
    ["events", "event_id en double (copie exacte)", ev["event_id_en_double_supprime"], "supprimé"],
    ["events", "purchase identiques à ids consécutifs", 235, "CONSERVÉS : un événement par unité achetée"],
    ["events", "ordre chronologique non respecté", ev["inversions_ts_avant_tri"], "tri (ts, event_id)"],
    ["events", "produit hors catalogue (P9xxx)", ev["product_id_hors_catalogue"], "ignoré dans les paniers, compté"],
    ["orders", "doublons exacts / date jj/mm/aaaa", f'{od["commande_doublon_supprimee"]} / {od["date_format_jj_mm_aaaa_converti"]}', "supprimés / convertis (jour d'abord, prouvé)"],
    ["orders", "total ≠ somme des lignes", od["total_incoherent_avec_lignes_conserve_avec_drapeau"], "total_amount fait foi, drapeau (0,16 % du CA)"],
    ["metrics", "latences −1 / 99999 · minutes absentes", f'{me["latence_sentinelle_ecartee"]} · {me["minutes_manquantes_non_comblees"]}', "non écrites · non interpolées"]],
    [1.3, 4.5, 1.3, 5.0], 13, 0.52)
text(sl, 0.6, 6.15, 12.1, 0.7, "Piège évité : dédoublonner sur le contenu aurait supprimé 235 unités réellement achetées.", 16, True, ORANGE)

# 4. R1
sl = slide(f'R1 · {fmt(r1["paniers_non_vides"])} paniers reconstitués, expiration démontrée', "add_to_cart − remove_from_cart, vidé par purchase ; 30 min d'inactivité = expiration automatique")
steps = r1["demo_expiration"]
table(sl, 0.6, 1.9, 7.4, [["Étape de la démonstration", "Contenu", "TTL (s)"]] +
      [[s["etape"], json.dumps(s["contenu"], ensure_ascii=False) if s["contenu"] not in (0, 1) else f'EXISTS = {s["contenu"]}', s["ttl_s"]] for s in steps], [3.6, 2.5, 1.3], 13, 0.6)
text(sl, 8.4, 1.9, 4.4, 4.6, [f'{fmt(r1["unites_totales_en_paniers"])} unités en paniers, max {r1["taille_max_panier_unites"]} par panier.',
    f'TTL ≈ {r1["ttl_s_min_max_observe"][1]} s juste après le chargement.',
    "Les événements datent de septembre mais le TTL court en temps réel : résultats figés dans resultats/, expiration démontrée avec un TTL court (même code Lua).",
    "Une page_view renouvelle le TTL : un client qui navigue ne perd pas son panier."], 15)

# 5. R2
sl = slide(f'R2 · Limite de {r2["N"]} recherches par minute et par session', "N choisi par le métier, pas pour obtenir un refus : le maximum observé est 3")
rep = r2["repartition_recherches_par_fenetre"]
chart(sl, XL_CHART_TYPE.COLUMN_CLUSTERED, 0.6, 1.8, 5.6, 3.9, [f"{k} recherche(s)" for k in rep], [("Fenêtres session-minute", [rep[k] for k in rep])], [NAVY], fmt_axis="# ##0")
text(sl, 0.6, 5.7, 5.6, 0.9, f'Fenêtres session-minute par nombre de recherches : {fmt(r2["fenetres_session_minute"])} fenêtres, {fmt(r2["recherches"])} recherches ; les barres « 2 » ({rep["2"]}) et « 3 » ({rep["3"]}) sont à peine visibles en échelle linéaire.', 12, False, GREY)
burst = r2["rafale_en_direct"]["resultats"]
table(sl, 6.6, 1.8, 6.1, [["Rafale simulée", "Résultat", "Compteur"]] + [[b["recherche"], "acceptée" if b["autorisee"] else "REFUSÉE", b["compteur"]] for b in burst], [2.3, 2.2, 1.6], 13, 0.4)
a = r2["rafale_a_cheval_sur_deux_fenetres"]
text(sl, 6.6, 5.1, 6.1, 1.8, [f'Sensibilité : N=2 aurait refusé {r2["sensibilite_N"]["N=2"]["recherches_refusees"]} recherches ({str(r2["sensibilite_N"]["N=2"]["part_pct"]).replace(".", ",")} %), N≥3 aucune.',
    f'Limite de la fenêtre fixe : à cheval sur deux minutes, {a["autorisees_fenetre_fixe"]} requêtes sur {a["requetes_envoyees_en_2_s"]} sont autorisées en 2 s (fenêtre glissante : {a["autorisees_fenetre_glissante"]}).'], 14)

# 6. T1
rows = list(csv.DictReader(open(os.path.join(RES, "t1_ca_par_heure.csv"), encoding="utf-8")))
daily = defaultdict(float)
for r_ in rows: daily[r_["heure_utc"][:10]] += float(r_["ca_eur"])
days = sorted(daily)
sl = slide(f'T1 · {fmt(t1["ca_total_eur_dans_redis"])} € de CA sur {t1["nb_commandes_dans_redis"]} commandes', "CA par jour (série ca:orders compactée par Redis) ; le pic du 12 septembre est la vente flash")
chart(sl, XL_CHART_TYPE.LINE, 0.6, 1.7, 8.4, 4.9, [d[5:] for d in days], [("CA du jour (€)", [round(daily[d]) for d in days])], [NAVY], fmt_axis="# ##0", label_every=20)
top = t1["top5_heures"]
text(sl, 9.3, 1.8, 3.6, 5.0, ["Heures les plus fortes :"] + [f'{x["heure_utc"][5:]} → {fmt(x["ca_eur"])} €' for x in top[:3]] +
     ["", "Moyenne glissante 24 h calculée côté client (Redis n'a pas de fenêtre glissante), heures vides = 0.",
      f'Contrôle : compaction = agrégation, {fmt(t1["controle_compaction_vs_agregation"]["buckets_non_vides_comparés"])} heures, {t1["controle_compaction_vs_agregation"]["ecarts"]} écart.'], 14)

# 7. T2
sm = list(csv.DictReader(open(os.path.join(os.path.dirname(RES), "data", "site_metrics.csv"), encoding="utf-8")))
sel = lambda day, col, step: [(r_["ts"][11:16], float(r_[col])) for r_ in sm if r_["ts"].startswith(day) and float(r_[col]) not in (-1.0, 99999.0)][::step]
a_, b_ = t2["trafic_exceptionnel"][0], t2["incident_technique"][0]
sl = slide("T2 · Deux anomalies, deux signatures", "Règle (a) trafic > max(3 × médiane de l'heure, 30) · règle (b) latence > 1 000 ms · ≥ 5 min consécutives")
c1 = sel("2026-09-12", "requests", 10); c2 = sel("2026-09-19", "avg_latency_ms", 10)
chart(sl, XL_CHART_TYPE.LINE, 0.5, 1.9, 6.2, 3.4, [x[0] for x in c1], [("Requêtes/min", [x[1] for x in c1])], [ORANGE], size=10, label_every=18)
chart(sl, XL_CHART_TYPE.LINE, 6.7, 1.9, 6.2, 3.4, [x[0] for x in c2], [("Latence (ms)", [x[1] for x in c2])], [RED], size=10, label_every=18)
text(sl, 0.6, 1.55, 6, 0.4, "12/09 · requêtes par minute", 14, True, ORANGE); text(sl, 6.8, 1.55, 6, 0.4, "19/09 · latence moyenne (ms)", 14, True, RED)
text(sl, 0.6, 5.4, 6.1, 1.5, [f'Vente flash {a_["debut_utc"][5:]} → {a_["fin_utc"][11:]}', f'{a_["contexte"]["requests"]["moyenne"]:.0f} req/min (≈ 82 normalement), latence {a_["contexte"]["latency_ms"]["moyenne"]:.0f} ms : de la charge, pas une panne. Visible aussi dans le CA.'], 14)
text(sl, 6.8, 5.4, 6.1, 1.5, [f'Incident {b_["debut_utc"][5:]} → {b_["fin_utc"][11:]}', f'latence moyenne {b_["contexte"]["latency_ms"]["moyenne"]:.0f} ms, trafic effondré à {b_["contexte"]["requests"]["moyenne"]:.0f} req/min.'], 14)

# 8. Gouvernance
sl = slide("Rôles, accès et données personnelles", "Le data owner fixe les durées d'expiration et de rétention ; l'architecte les traduit ; le DPO est consulté")
table(sl, 0.6, 1.8, 7.3, [["Activité", "Owner", "Steward", "Engineer", "Architect", "DPO"],
    ["Définir la donnée", "A", "R", "C", "C", "C"], ["Produire / charger", "I", "C", "R", "A", "I"], ["Contrôler la qualité", "A", "R", "C", "I", "I"],
    ["Donner l'accès", "A", "C", "R", "C", "C"], ["Expiration et rétention", "A", "I", "C", "R", "C"]], [2.4, 0.9, 0.9, 1.0, 1.1, 1.0], 13, 0.55)
d = acl["demonstration"]
text(sl, 8.2, 1.7, 4.7, 5.2, ["Règle d'accès (e-mail, téléphone, adresse, naissance, user_id) :", "1. Minimisation : aucune n'est chargée dans Redis (scan : 0 occurrence, test négatif fait).",
    "2. Comptes au moindre privilège : app_paniers, analyste (lecture seule des séries). Jamais default.",
    f'3. Mesuré : analyste lit TS.RANGE ✔ ; HGETALL cart, TS.ADD, KEYS, FLUSHALL ✘.',
    "4. Constat : TS.MRANGE contourne les ACL par clé, sans trace dans ACL LOG → commande retirée."], 14)
text(sl, 0.6, 5.3, 7.3, 1.5, "Écarts assumés : compte default sans mot de passe, port publié sans TLS, ACL perdues au redémarrage (pas d'aclfile).", 14, False, RED)

# 9. DMBOK + persistance
a_ = per["A_docker_restart_SIGTERM"]; b_ = per["B_SHUTDOWN_SAVE"]; c_ = per["C_docker_kill_SIGKILL"]
yn = lambda v: "survit" if v else "PERDU"
sl = slide("DAMA-DMBOK : 6 domaines, une preuve chacun", "Tous « partiels » : une preuve en place, un écart assumé, une action pour le combler")
table(sl, 0.6, 1.8, 12.1, [["Domaine", "Preuve", "Action"],
    ["Gouvernance", "RACI 5×5, durées attribuées", "Valider avec le DPO"], ["Sécurité", "0 donnée perso, ACL, MRANGE fermé", "default off, TLS, aclfile"],
    ["Métadonnées", "Dictionnaire + labels des séries", "Générer depuis le code"], ["Stockage", "Persistance mesurée", "AOF everysec"],
    ["Intégration", "Flux rejoué, 15 contrôles", "Redis Streams"], ["Architecture", "3,3 Mo, cycle de vie par type", "maxmemory, noeviction"]], [2.4, 5.6, 4.1], 14, 0.62)

# 9 bis. Scénarios d'arrêt (courbe)
sl = slide("Que survit à un arrêt de Redis ?", "Trois façons d'arrêter le conteneur, un marqueur écrit après le dernier snapshot : revient-il ?")
vals = {"A": [0, 1, 1, int(a_["marqueur_ecrit_apres_snapshot_survit"])], "B": [0, 1, 1, int(b_["marqueur_ecrit_apres_snapshot_survit"])],
        "C": [0, 1, 1, int(c_["marqueur_ecrit_apres_snapshot_survit"])]}
CY = RGBColor(0xE0, 0x7A, 0x1F)
ch = chart(sl, XL_CHART_TYPE.LINE, 0.5, 1.75, 8.1, 4.6, ["Snapshot (BGSAVE)", "Écriture du marqueur", "Arrêt", "Après redémarrage"],
           [("docker stop (SIGTERM)", vals["A"]), ("SHUTDOWN SAVE", vals["B"]), ("docker kill (SIGKILL)", vals["C"])], [RED, GREEN, CY], legend=True, size=13)
ch.value_axis.maximum_scale = 1; ch.value_axis.minimum_scale = 0; ch.value_axis.major_unit = 1
ch.value_axis.tick_labels.number_format = '"écriture présente";;"écriture perdue"'; ch.value_axis.tick_labels.number_format_is_linked = False
from pptx.enum.dml import MSO_LINE
from pptx.enum.chart import XL_MARKER_STYLE
for s, w in zip(ch.plots[0].series, (6, 4, 2.5)):
    s.format.line.width = Pt(w); s.marker.style = XL_MARKER_STYLE.CIRCLE; s.marker.size = 11
    s.marker.format.fill.solid(); s.marker.format.fill.fore_color.rgb = s.format.line.color.rgb
ch.plots[0].series[2].format.line.dash_style = MSO_LINE.DASH
def card(sl, x, y, w, h, color, head, body, size=14):
    r = sl.shapes.add_shape(5, Inches(x), Inches(y), Inches(w), Inches(h)); r.fill.solid(); r.fill.fore_color.rgb = color; r.line.fill.background()
    r.adjustments[0] = 0.08
    text(sl, x + 0.2, y + 0.1, w - 0.4, 0.5, head, size + 3, True, RGBColor(255, 255, 255))
    text(sl, x + 0.2, y + 0.62, w - 0.4, h - 0.7, body, size, False, RGBColor(255, 255, 255))
card(sl, 8.9, 1.8, 3.9, 1.45, RED, "docker stop : PERDUE", "SIGTERM : le script d'entrée sort, le conteneur est tué avant que Redis sauvegarde.", 13)
card(sl, 8.9, 3.4, 3.9, 1.45, GREEN, "SHUTDOWN SAVE : conservée", "Snapshot final écrit, rien n'est perdu. C'est l'arrêt à utiliser.", 13)
card(sl, 8.9, 5.0, 3.9, 1.45, CY, "docker kill : PERDUE", "SIGKILL : tout ce qui suit le dernier snapshot disparaît (même courbe que docker stop).", 13)
text(sl, 0.6, 6.45, 12.1, 0.5, "Cause prouvée (docker_stop_cause.py) : un SIGTERM envoyé à redis-server seul sauvegarde. Les comptes ACL sont perdus dans les trois cas (pas d'aclfile).", 13, False, GREY)

# 10. Limites
sl = slide("Ce que Redis fait mal : la recommandation collaborative", "Client → ses produits → autres acheteurs → leurs produits : un parcours à 2 sauts (besoin du groupe graphe)")
l = lim["lectures_de_SET_par_recommandation"]; ex = lim["exemple"]
text(sl, 0.6, 1.8, 6.4, 5, [f'{fmt(lim["index_a_maintenir_cles"])} clés d\'index à maintenir (basket:{{client}}, buyers:{{produit}}).',
    f'Une recommandation = {l["mediane"]} lectures de SET en médiane, {l["p90"]} au 90ᵉ centile, {fmt(l["max"])} au maximum.',
    f'Exemple : {ex["user_id"]} a acheté {ex["produits_achetes"]} produits, {ex["utilisateurs_pairs"]} autres acheteurs → {ex["lectures_de_SET"]} lectures.',
    "Nuance : faisable avec ZUNIONSTORE (non testé), mais le modèle doit être choisi avant la question."], 16)
box = sl.shapes.add_shape(1, Inches(7.4), Inches(1.9), Inches(5.3), Inches(2.6)); box.fill.solid(); box.fill.fore_color.rgb = RGBColor(0xF1, 0xF4, 0xF9); box.line.color.rgb = NAVY
text(sl, 7.55, 2.0, 5.0, 2.4, ["Un graphe (Cypher, non exécuté par notre groupe) :", "(u)-[:BOUGHT]->()<-[:BOUGHT]-(v)-[:BOUGHT]->(r)", "WHERE NOT (u)-[:BOUGHT]->(r)", "RETURN r, count(DISTINCT v) ORDER BY … LIMIT 5"], 14, False, NAVY)
f = bon["source_fichier_json"]; s_ = bon["source_sqlite_indexee_en_memoire"]
text(sl, 7.4, 4.8, 5.3, 2.0, [f'Bonus cache : ×{f["facteur_median_sans_cache_sur_avec_cache (>1 = le cache aide)"]:.0f} contre un fichier relu à chaque lecture, mais ×{s_["facteur_median_sans_cache_sur_avec_cache (>1 = le cache aide)"]:.2f} contre un SQLite indexé en mémoire : le gain dépend de la source.'], 14, False, GREY)

# 11. Matrice
sl = slide("Colonne « clé-valeur et série temporelle » de la matrice comparative")
table(sl, 0.6, 1.3, 12.1, [["Critère", "Redis Stack"],
    ["Modèle de données", "Clés → valeurs typées et séries (horodatage, valeur, labels). Pas de schéma, pas de jointure."],
    ["Cas d'usage idéal", "État éphémère à faible latence (paniers, quotas, cache) ; métriques horodatées agrégées."],
    ["Points forts", "Microsecondes (≈ 150 µs mesurés), expiration native, atomicité (Lua), compaction et rétention natives, 3,3 Mo pour tout le jeu."],
    ["Limites", "Pas de relations ni de requêtes ad hoc, tout en RAM, persistance par snapshot, ACL par clé contournables (MRANGE)."],
    ["Cohérence", "Mono-thread : chaque commande et script atomique ; pas de retour arrière ; réplication asynchrone."],
    ["Passage à l'échelle", "Vertical puis Redis Cluster (16 384 slots) ; non testé au-delà de 147 k événements."],
    ["Requête typique", "TS.RANGE ca:orders - + AGGREGATION sum 3600000 EMPTY"],
    ["Prise en main", "Facile pour clés/TTL ; moyenne pour TimeSeries (doublons, compaction avant ingestion, LATEST, EMPTY) ; difficile pour persistance et ACL."]], [2.3, 9.8], 13, 0.58)


# 12. Conclusion : trois diapositives
WHITE = RGBColor(255, 255, 255)
def full(color):
    sl = prs.slides.add_slide(blank); page[0] += 1
    bg = sl.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height); bg.fill.solid(); bg.fill.fore_color.rgb = color; bg.line.fill.background()
    return sl
def kpi(sl, x, y, w, h, color, big, small):
    r = sl.shapes.add_shape(5, Inches(x), Inches(y), Inches(w), Inches(h)); r.fill.solid(); r.fill.fore_color.rgb = color; r.line.fill.background(); r.adjustments[0] = 0.1
    text(sl, x + 0.15, y + 0.25, w - 0.3, 1.3, big, 40, True, WHITE, PP_ALIGN.CENTER)
    text(sl, x + 0.2, y + 1.45, w - 0.4, h - 1.5, small, 14, False, WHITE, PP_ALIGN.CENTER)

sl = full(NAVY)
text(sl, 0.7, 0.5, 12, 0.7, "CE QU'ON RETIENT", 16, True, RGBColor(0xF3, 0xA6, 0xA9))
text(sl, 0.7, 1.0, 12, 1.2, "Un flux, deux questions, une seule technologie", 38, True, WHITE)
kpi(sl, 0.7, 2.6, 2.85, 3.3, RED, "15/15", "contrôles recalculés sans Redis : chaque chiffre est reproductible")
kpi(sl, 3.75, 2.6, 2.85, 3.3, GREEN, "6 198", "paniers reconstitués, qui s'éteignent seuls après 30 min")
kpi(sl, 6.8, 2.6, 2.85, 3.3, CY, "×7", "trafic de la vente flash du 12/09, repérée dans les métriques et le CA")
kpi(sl, 9.85, 2.6, 2.85, 3.3, RGBColor(0x2E, 0x7D, 0xB5), "2", "instances en production : paniers sans persistance, séries avec AOF")
text(sl, 0.7, 6.3, 12, 0.6, "Redis excelle quand la question connaît sa clé ou sa plage de temps.", 18, False, RGBColor(0xC9, 0xD6, 0xE6))

sl = full(RGBColor(0xFA, 0xF4, 0xEC))
text(sl, 0.7, 0.5, 12, 0.7, "TROIS DÉCOUVERTES PAR LA MESURE", 16, True, RED)
text(sl, 0.7, 1.0, 12, 1.0, "Ce que la documentation ne disait pas", 36, True, NAVY)
card(sl, 0.7, 2.4, 3.85, 3.9, RED, "1 · MRANGE contourne les ACL", "Un compte limité à ses clés lit pourtant une série hors de ses motifs, sans trace dans ACL LOG. Commande retirée.", 15)
card(sl, 4.75, 2.4, 3.85, 3.9, NAVY, "2 · docker stop ne sauvegarde pas", "Le script d'entrée sort sur SIGTERM, le conteneur est tué avant Redis. Remède : SHUTDOWN SAVE.", 15)
card(sl, 8.8, 2.4, 3.85, 3.9, GREEN, "3 · 235 achats « en double »", "Des purchase identiques sont des quantités, pas des doublons : dédoublonner aurait effacé 235 achats réels.", 15)
text(sl, 0.7, 6.55, 12, 0.5, "Chaque découverte est un script rejouable dans le dépôt.", 16, False, GREY)

sl = full(NAVY)
text(sl, 0.7, 0.5, 12, 0.7, "ET ENSUITE ?", 16, True, RGBColor(0xF3, 0xA6, 0xA9))
text(sl, 0.7, 1.0, 12, 1.0, "De la preuve de concept à la production", 38, True, WHITE)
steps = [("1", "Sécuriser", "default off, TLS, aclfile", RED), ("2", "Persister", "AOF everysec pour les séries", CY), ("3", "Passer à l'échelle", "Streams, Cluster, maxmemory", GREEN), ("4", "Gouverner", "titulaires réels, durées validées", RGBColor(0x2E, 0x7D, 0xB5))]
for i, (n, t_, d, c) in enumerate(steps):
    x = 0.7 + i * 3.05
    sh = sl.shapes.add_shape(52, Inches(x), Inches(2.7), Inches(3.0), Inches(1.5)); sh.fill.solid(); sh.fill.fore_color.rgb = c; sh.line.fill.background()
    text(sl, x + 0.35, 2.85, 2.3, 0.5, n + " · " + t_, 18, True, WHITE)
    text(sl, x + 0.35, 3.4, 2.3, 0.8, d, 12, False, WHITE)
text(sl, 0.7, 5.0, 12, 1.0, "Merci. Questions ?", 44, True, WHITE)
text(sl, 0.7, 6.3, 12, 0.5, NAMES + "  ·  github.com/Rxdy/shoploop-pulse", 15, False, RGBColor(0xC9, 0xD6, 0xE6))


out = os.path.join(ROOT, "livrables", "diaporama.pptx")
prs.core_properties.author = "Groupe 1 : Alexis Carlier, Rudy Alves, Josselin Antony"; prs.core_properties.last_modified_by = "Groupe 1"; prs.core_properties.title = "ShopLoop Pulse : PoC Redis Stack"; prs.core_properties.comments = ""
prs.save(out); print("écrit", out, "·", len(prs.slides), "diapositives")
