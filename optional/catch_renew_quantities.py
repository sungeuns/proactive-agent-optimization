"""Offline audit of exact quantity vs. a guest cart and optional isolated reproduction."""

import hashlib
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path

from .woo import runtime

ROOT = runtime.ROOT
HERE = Path(__file__).resolve().parent
OUT = ROOT / "results/measured/catch-renew-quantities.json"
PLAN = ROOT / "research/catch-renew-quantities-plan.ko.md"
PLAN_PIN = "c77cf7529a839c2d4b8a81f1fa37d3d01fa0c97a25fe6188a8b0279fad0f4c22"
RAW_PIN = "44f6b30d1d166004c9dd15a701eb9a674df0c973fefd8ce5565e8204043d4217"
PIN = "9596711b7e9baa8f9aa00812cfba98c8754e98752dd1a63d03e76721ed41b7d9"
LEVELS = {
    "no": [4, 3, 2, 1, 0],
    "yes": [4, 2, 1, 0],
    "notify": [4, 2, 1, 0],
    "single": [4, 1, 0],
}
STATES = [
    (f, m, q) for f in ("", "no_amount") for m, levels in LEVELS.items() for q in levels
]


def need(ok):
    if not ok:
        raise ValueError("Inconsistent quantity record")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(data):
    return (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode()


def sources():
    need(sha(PLAN.read_bytes()) == PLAN_PIN)
    files = [
        PLAN,
        HERE / "catch_renew_quantities.php",
        HERE / "catch_renew_quantities_live.py",
        HERE / "catch_renew_quantities_run.sh",
        HERE / "woo" / "bootstrap.php",
        HERE / "woo" / "patch.php",
        Path(runtime.__file__),
    ]
    return {
        str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in files
    } | runtime.PACKAGES


class Form(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.found = False
        self.bounds = None
        self.feed(body)
        self.close()
        need(self.found == (self.bounds is not None))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and "cart" in a.get("class", "").split():
            need(not self.found)
            self.found = True
        if tag == "input" and a.get("name") == "quantity":
            need(self.found and self.bounds is None)
            self.bounds = [
                int(a["min"]),
                int(a["max"]) if "max" in a else None,
                int(a.get("step", 1)),
            ]

    def allowed(self, q):
        if self.bounds is None:
            return False
        lo, hi, step = self.bounds
        return lo <= q and (hi is None or q <= hi) and (q - lo) % step == 0


def available(api):
    return api["is_purchasable"] and api["is_in_stock"]


def within(api, n):
    lim = api["add_to_cart"]
    return (
        available(api)
        and lim["minimum"] <= n <= lim["maximum"]
        and n % lim["multiple_of"] == 0
    )


def predict(view, cached, prior, q):
    """The guest reader has no access to stock metadata or the resulting cart."""
    form = Form(view["html"])
    api = view["api"]
    label = view["offers"][0]["availability"].split("/")[-1]
    low = api["low_stock_remaining"]
    n = prior + q
    return {
        "offer": label == "InStock",
        "form": form.found,
        "html_increment": form.allowed(q),
        "html_total": form.allowed(n),
        "api_stock": available(api),
        "api_low": available(api)
        and not api["is_on_backorder"]
        and (not api["sold_individually"] or n == 1)
        and (low is None or n <= low),
        "api_increment": within(api, q),
        "api_total": within(api, n),
        "api_cached": within(cached, n),
    }


def check_item(data, stock):
    need(data["status"] == 201 and data["lines"] == 1 and data["currency"] == "KRW")
    n = data["quantity"]
    need(
        type(n) is int and 1 <= n <= 4 and data["count"] == n and data["sku"] == "QTY-1"
    )
    need(
        data["price"] == "30000"
        and data["line"] == data["items_total"] == str(n * 30000)
    )
    need(
        data["wait"] is stock["backorder"][n - 1]
        and data["allow"] is (stock["mode"] != "no")
    )
    return n


def adjudicate(cart, stock):
    empty = cart["empty"]
    need(
        empty
        == {
            "status": 200,
            "errors": 0,
            "count": 0,
            "lines": 0,
            "items_total": "0",
            "currency": "KRW",
        }
    )
    seed = cart["seed"]
    if cart["prior"]:
        need(check_item(seed, stock) == 1 and not seed["errors"])
    else:
        need(seed is None)
    result = cart["result"]
    if result["status"] != 201:
        need(
            result["status"] in (400, 409)
            and set(result) == {"status", "error"}
            and result["error"]
            in (
                "readonly_quantity",
                "woocommerce_rest_product_partially_out_of_stock",
                "woocommerce_rest_product_out_of_stock",
            )
        )
        return "refused"
    n = check_item(result, stock)
    if result["errors"]:
        return "invalid"
    if n != cart["prior"] + cart["q"]:
        return "changed"
    return "waiting" if result["wait"] else "exact"


def matrix(rows):
    result = {"n": len(rows), "observed": dict(Counter(r["outcome"] for r in rows))}
    for target, success in (
        ("quantity", ("exact", "waiting")),
        ("without_wait", ("exact",)),
    ):
        result[target] = {}
        for name in rows[0]["predictions"]:
            counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
            for r in rows:
                yes = r["predictions"][name]
                correct = yes == (r["outcome"] in success)
                counts[("t" if correct else "f") + ("p" if yes else "n")] += 1
            result[target][name] = counts
    return result


def checked_states(raw):
    v = raw["versions"]
    need(
        v["woocommerce"] == v["db_schema"] == "11.4.1"
        and v["wordpress"] == "7.2"
        and v["timezone"] == "Asia/Seoul"
    )
    last = 0
    for i, ((display, mode, stock), r) in enumerate(
        zip(STATES, raw["rows"], strict=True)
    ):
        need(
            r["config"] == {"index": i, "count": stock, "mode": mode, "format": display}
        )
        need(last <= r["start"] < r["end"])
        last = r["end"]
        a = r["before"]
        need(a == r["after"] and a["reserved"] == a["held"] == a["orders"] == 0)
        back = mode in ("yes", "notify")
        need(a["meta"] == a["stock"] == stock and a["mode"] == (mode if back else "no"))
        need(
            a["single"] is (mode == "single")
            and a["format"] == display
            and a["low"] == 2
        )
        need(a["backorder"] == [back and n > stock for n in range(1, 5)])
        need(
            a["status"]
            == ("instock" if stock else "onbackorder" if back else "outofstock")
        )
        need(
            r["api_status"] == 200
            and r["api_price"] == "30000"
            and r["api"]["sku"] == "QTY-1"
        )
        need(len(r["offers"]) == 1 and int(r["offers"][0]["price"]) == 30000)
        if stock == 4:
            cached = r["api"]
        expected = [
            (p, q) for p in (0, 1) if p == 0 or stock or back for q in (1, 2, 3)
        ]
        for (p, q), c in zip(expected, r["carts"], strict=True):
            need((p, q) == (c["prior"], c["q"]))
            predictions = predict(
                {k: r[k] for k in ("html", "api", "offers")}, cached, p, q
            )
            yield {
                "index": i,
                "q": q,
                "prior": p,
                "outcome": adjudicate(c, a),
                "predictions": predictions,
            }


def cautious(api, n):
    """Exploratory, fixture-specific reading of English stock text, independent of cart response."""
    if not within(api, n) or api["is_on_backorder"]:
        return "no"
    low = api["low_stock_remaining"]
    explicit = re.match(r"^(\d+) in stock(?: |$)", api["stock_availability"]["text"])
    if explicit:
        low = int(explicit.group(1))
    if low is not None:
        return "yes" if n <= low else "no"
    return "yes" if n == 1 else "unknown"


def ambiguity(raw, rows, cart):
    # Only the generated HTML control id is masked. 'wait' comes from the private product object.
    buckets = defaultdict(list)
    for row in rows:
        i, q, p = row["index"], row["q"], row["prior"]
        state = raw["rows"][i]
        html = re.sub(r'quantity_[a-f0-9]{13}(?=")', "quantity_ID", state["html"])
        key = [p, q, html, state["api"], state["offers"], state["api_price"]]
        if cart:
            c = state["carts"][3 * p + q - 1]
            key.extend(
                [
                    {k: v for k, v in a.items() if k != "wait"} if a else None
                    for a in (c["seed"], c["result"])
                ]
            )
        buckets[encode(key)].append([i, p, q, row["outcome"]])
    clash = [v for v in buckets.values() if len({r[-1] for r in v}) > 1]
    return {"groups": len(buckets), "conflicts": clash, "cases": sum(map(len, clash))}


def explore(raw, rows):
    labels = []
    badges = Counter()
    for d in rows:
        state = raw["rows"][d["index"]]
        p, q = d["prior"], d["q"]
        label = cautious(state["api"], p + q)
        labels.append([label, d["outcome"] == "exact"])
        if d["outcome"] == "waiting":
            badges[
                "shown"
                if state["carts"][3 * p + q - 1]["result"]["badge"]
                else "absent"
            ] += 1
    return {
        "public": ambiguity(raw, rows, False),
        "cart": ambiguity(raw, rows, True),
        "waiting_badge": dict(badges),
        "cautious": {
            k: [labels.count([k, True]), labels.count([k, False])]
            for k in ("yes", "no", "unknown")
        },
    }


def analyze(raw):
    rows = list(checked_states(raw))
    groups = {
        "all": rows,
        "empty": [r for r in rows if not r["prior"]],
        "seeded": [r for r in rows if r["prior"]],
        "reduced": [r for r in rows if STATES[r["index"]][2] < 4],
        "shown": [r for r in rows if not STATES[r["index"]][0]],
        "hidden": [r for r in rows if STATES[r["index"]][0]],
    }
    need(len(rows) == 180 and len(groups["empty"]) == 96)
    groups.update({f"plus{q}": [r for r in rows if r["q"] == q] for q in (1, 2, 3)})
    return {
        "summary": {k: matrix(g) for k, g in groups.items()},
        "decisions": rows,
        "explore": explore(raw, rows),
    }


def package(raw):
    return {
        "sources": sources(),
        "raw_sha256": sha(encode(raw)),
        "raw": raw,
        **analyze(raw),
    }


def audit(doc):
    need(doc["raw_sha256"] == RAW_PIN == sha(encode(doc["raw"])))
    need(doc == package(doc["raw"]))
    return doc["summary"]["all"]


def read():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return json.loads(data)


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        live = subprocess.check_output(
            ["sh", HERE / "catch_renew_quantities_run.sh"], cwd=ROOT
        )
        print(json.dumps(package(json.loads(live)), separators=(",", ":")))
    elif len(sys.argv) == 1:
        print(audit(read()))
    else:
        raise SystemExit(
            "Usage: python3 -B -m optional.catch_renew_quantities [--live]"
        )
