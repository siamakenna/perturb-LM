"""Synthetic, well-level ranking exercise. No project data or fitted assets."""
import argparse
import itertools
import json
import re
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import sklearn
from sklearn.linear_model import Ridge
from sklearn.metrics import average_precision_score
from sklearn.metrics.pairwise import cosine_similarity

SITE = Path(__file__).resolve().parents[2] / "site"
LABELS = "ABCDABEFGHIJ" "ABCDEFAGKLMB" "ABCDQREGFHIB"
VERSIONS = {"numpy": np.__version__, "sklearn": sklearn.__version__}
METHODS = {"cosine": None, "ridge1": 1.0, "ridge100": 100.0}
TOL = 1e-10


def vectors(bias):
    rng = np.random.default_rng(261225)
    # Independently sampled training pairs. No gallery rows enter the fit.
    train = rng.normal(size=(48, 6)) * [2, 1, 1, .7, .5, .25]
    transform = .45 * np.eye(6) + .8 * np.roll(np.eye(6), 1, axis=1)
    response = train @ transform + rng.normal(0, .15, size=train.shape)
    codes = rng.normal(size=(26, 6))
    source = codes[[ord(c) - 65 for c in LABELS]]
    positions = rng.normal(size=(12, 6))[np.arange(36) % 12]
    queries = source[:12] + rng.normal(0, .22, (12, 6)) + bias * positions[:12]
    gallery = source @ transform + rng.normal(0, .35, (36, 6)) + bias * positions
    return train, response, queries, gallery


def numpy_ap(truth, scores):
    # At a tie each positive receives precision at the whole threshold.
    return float(np.mean([truth[scores >= s].mean() for s in scores[truth]]))


def evaluate(q, plate, well, bias, method):
    train, response, queries, gallery = vectors(bias)
    x = queries[q]
    alpha = METHODS[method]
    if alpha is None:
        u = v = x
    else:
        gram = train.T @ train + alpha * np.eye(6)
        u = x @ np.linalg.solve(gram, train.T @ response)
        v = Ridge(alpha=alpha, fit_intercept=False, solver="svd").fit(
            train, response
        ).predict(x[None, :])[0]
    ids = np.arange(36)
    keep = ids != q
    if plate:
        keep &= ids >= 12
    if well:
        keep &= ids % 12 != q
    ids = ids[keep]
    g = gallery[keep]
    a = (g @ u) / (np.linalg.norm(g, axis=1) * np.linalg.norm(u))
    b = cosine_similarity(v[None, :], g)[0]
    truth = np.array([LABELS[i] == LABELS[q] for i in ids])
    ap1 = numpy_ap(truth, a) if truth.any() else None
    ap2 = float(average_precision_score(truth, b)) if truth.any() else None
    gap = float(np.max(np.abs(a - b)))
    order = np.argsort(-a, kind="stable")
    if (not np.isfinite(gap) or gap > TOL or
            not np.array_equal(order, np.argsort(-b, kind="stable")) or
            (ap1 is not None and abs(ap1 - ap2) > TOL)):
        raise ArithmeticError("Score, ranking or AP mismatch")
    return dict(numpy_ap=ap1, sklearn_ap=ap2, max_gap=gap, query_vector=u.tolist(),
                rows=[[int(ids[i]), float(a[i]), float(b[i]), bool(truth[i])] for i in order])


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"))


def page(mode, data=None):
    html = (SITE / "index.html").read_text(encoding="utf-8")
    boot = encode(dict(mode=mode, versions=VERSIONS, labels=LABELS, cases=data))
    return html.replace("<!--LAB-->", "<script>window.labData=" + boot + ";</script>")


def build():
    dest = Path.cwd() / "plate-pages"
    if dest.exists():
        raise FileExistsError("Select a new output directory")
    cases = {}
    for args in itertools.product(range(12), range(2), range(2), range(3), METHODS):
        cases["-".join(map(str, args))] = evaluate(*args)
    html = page("offline", cases)
    # Inline only the two project scripts and stylesheet for file:// use.
    for name in ["explorer.js", "lab.js"]:
        tag = f'<script src="./{name}" defer></script>'
        if html.count(tag) != 1:
            raise ValueError(tag)
        html = html.replace(tag, "").replace(
            "</body>", "<script>" + (SITE / name).read_text(encoding="utf-8") + "</script></body>"
        )
    css = '<link rel="stylesheet" href="./styles.css" />'
    if html.count(css) != 1:
        raise ValueError(css)
    html = html.replace(css, "<style>" + (SITE / "styles.css").read_text() + "</style>")
    dest.mkdir(exist_ok=False)
    for name in (".nojekyll", "404.html", "styles.css", "robots.txt", "sitemap.xml",
                 "lab.js", "explorer.js", "pilot.html"):
        shutil.copyfile(SITE / name, dest / name)
    with (dest / "index.html").open("x", encoding="utf-8") as output:
        output.write(html)
    print(len(cases), "synthetic cases verified", VERSIONS)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        match = re.fullmatch(r"/run/(\d|1[01])-([01])-([01])-([012])-(cosine|ridge1|ridge100)", self.path)
        if match:
            q, plate, well, bias, method = match.groups()
            content = encode(evaluate(int(q), int(plate), int(well), int(bias), method))
            mime = "application/json"
        elif self.path in ("/", "/index.html"):
            content, mime = page("live"), "text/html"
        elif self.path == "/pilot.html":
            content = (SITE / "pilot.html").read_text(encoding="utf-8")
            mime = "text/html"
        elif self.path == "/explorer.js":
            content = (SITE / "explorer.js").read_text(encoding="utf-8")
            mime = "text/javascript"
        elif self.path == "/lab.js":
            content = (SITE / "lab.js").read_text(encoding="utf-8")
            mime = "text/javascript"
        elif self.path == "/styles.css":
            content = (SITE / "styles.css").read_text(encoding="utf-8")
            mime = "text/css"
        else:
            self.send_error(404)
            return
        raw = content.encode()
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--build", action="store_true", help="Create ./plate-pages")
    group.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    if args.serve:
        with ThreadingHTTPServer(("127.0.0.1", 8765), Handler) as server:
            print("Open http://127.0.0.1:8765/   Ctrl+C to stop", flush=True)
            server.serve_forever()
    else:
        build()
