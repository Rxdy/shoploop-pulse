#!/usr/bin/env python3
"""Front de démonstration du PoC : serveur HTTP minimal (bibliothèque standard) + page unique.

    python app/server.py            # puis ouvrir http://127.0.0.1:8080
Le serveur n'écoute que sur 127.0.0.1. Il lit Redis (données chargées par src/load.py) et ne
fait d'écriture que sur des clés de démonstration (`cart:demo:*`, `rl:search:demo:*`) : il ne
touche jamais aux paniers ni aux séries du jeu.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import common as C            # noqa: E402
import scripts_lua as L       # noqa: E402

R = C.connect()
ADD, REM, TOUCH = (R.register_script(x) for x in (L.CART_ADD, L.CART_REMOVE, L.CART_TOUCH))
FIXED = R.register_script(L.RATE_LIMIT)
STATIC = os.path.join(ROOT, "app", "static")


def res_file(name):
    with open(os.path.join(C.RESULTS, name), encoding="utf-8") as f:
        return json.load(f)


def day_range(day):
    t0 = C.to_ms(datetime.strptime(day, "%Y-%m-%d"))
    return t0, t0 + 24 * C.HOUR_MS - 1


def series(key, t0, t1, agg=None):
    cmd = ["TS.RANGE", key, t0, t1]
    if agg:
        cmd += ["AGGREGATION", "SUM", agg, "EMPTY"]
    return [[int(t), float(v)] for t, v in R.execute_command(*cmd)]


def api(path, q, body):
    if path == "/api/status":
        meta = R.hgetall("meta:load")
        age = int(time.time()) - int(meta["loaded_at_epoch"]) if meta else None
        return {"redis": R.ping(), "cles": R.dbsize(), "paniers_du_jeu": sum(1 for _ in R.scan_iter("cart:S*", count=2000)),
                "charge_il_y_a_s": age, "ttl_panier_s": C.CART_TTL_S, "N_recherches_par_minute": C.RATE_LIMIT_N,
                "n_commandes_ca": int(sum(v for _, v in series("orders:count", 0, 4_000_000_000_000)))}
    if path == "/api/carts/sample":
        out = []
        for k in R.scan_iter("cart:S*", count=2000):
            out.append(k.removeprefix("cart:"))
            if len(out) >= 12:
                break
        return {"sessions": sorted(out)}
    if path == "/api/cart":
        k = "cart:" + q["s"][0]
        return {"session": q["s"][0], "lignes": R.hgetall(k), "ttl_s": R.ttl(k)}
    if path == "/api/demo/cart":                       # panier de démonstration, TTL court réglable
        sid, act, p = body["session"][:40], body["action"], body.get("product", "P0001")[:10]
        ttl = max(2, min(int(body.get("ttl", 30)), 1800))
        k = f"cart:demo:{sid}"
        if act == "add":
            ADD(keys=[k], args=[p, ttl])
        elif act == "remove":
            REM(keys=[k], args=[p, ttl])
        elif act == "touch":
            TOUCH(keys=[k], args=[ttl])
        elif act == "purchase":
            R.delete(k)
        return {"cle": k, "lignes": R.hgetall(k), "ttl_s": R.ttl(k)}
    if path == "/api/demo/search":                      # limiteur : N par fenêtre, démo à fenêtre réglable
        sid = body["session"][:40]
        win = max(5, min(int(body.get("window", 60)), 60))
        k = f"rl:search:demo:{sid}:{int(time.time() // win)}"
        ok, n = FIXED(keys=[k], args=[C.RATE_LIMIT_N, win])
        return {"autorisee": bool(ok), "compteur": n, "limite": C.RATE_LIMIT_N, "ttl_s": R.ttl(k)}
    if path == "/api/ca/daily":
        return {"points": series("ca:orders", 0, 4_000_000_000_000, 86_400_000)}
    if path == "/api/ca/hours":
        t0, t1 = day_range(q["day"][0])
        t0 -= 3 * C.HOUR_MS * 0                          # journée seule
        h = series("ca:orders", t0, t1, C.HOUR_MS)
        ma = {int(t): float(v) for t, v in R.execute_command("TS.RANGE", "ca:hour:ma24", t0, t1)} if R.exists("ca:hour:ma24") else {}
        return {"points": [[t, v, ma.get(t)] for t, v in h]}
    if path == "/api/metrics":
        t0, t1 = day_range(q["day"][0])
        return {k: series("site:" + k, t0, t1) for k in ("requests", "latency_ms", "errors", "sessions")}
    if path == "/api/anomalies":
        return res_file("t2_anomalies.json")
    if path == "/api/quality":
        return res_file("rapport_qualite.json")
    if path == "/api/acl":
        return res_file("d_acl.json")
    if path == "/api/r2":
        return res_file("r2_limitation_debit.json")
    return None


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, data, ctype="application/json; charset=utf-8"):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self, body):
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            try:
                out = api(u.path, parse_qs(u.query), body)
            except Exception as e:                       # message lisible dans l'interface
                return self._send(500, {"erreur": f"{type(e).__name__}: {e}"})
            return self._send(404 if out is None else 200, out if out is not None else {"erreur": "inconnu"})
        name = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
        f = os.path.normpath(os.path.join(STATIC, name))
        if not f.startswith(STATIC) or not os.path.isfile(f):
            return self._send(404, b"introuvable", "text/plain")
        with open(f, "rb") as fh:
            self._send(200, fh.read(), "text/html; charset=utf-8" if f.endswith(".html") else "application/octet-stream")

    def do_GET(self):
        self._handle({})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        self._handle(json.loads(self.rfile.read(n) or b"{}"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    host = os.environ.get("HOST", "127.0.0.1")     # 0.0.0.0 dans le conteneur (le port n'est publié que sur 127.0.0.1)
    print(f"Démo : http://127.0.0.1:{port}  (Ctrl+C pour arrêter)")
    ThreadingHTTPServer((host, port), H).serve_forever()
