"""Verify actual carts, rendered Korean fees, tracker observations and Dunst pixels."""

import argparse
import gzip
import json
import re
from pathlib import Path

from tools import lantern_tag_local as reader

from . import lantern_tag_run as run
from .lantern_forecast_trial import canonical, exact, frames
from .lantern_tag_run import ALL, MODES, base, need
from .lantern_terms_trial import actual, cart, settings, timed

FILE = base.ROOT / "results/measured/lantern-tag.json"
PIN = "3a9bc6e931b2830237ab47bb88dbded650bddfcc62d8f5ade5db79fb1fdd35bc"


def load(path=None):
    raw = (path or FILE).read_bytes()
    if path is None:
        exact(base.digest(raw), PIN)
    doc = json.loads(raw)
    need(canonical(doc) == raw)
    return doc


def observe(s, entry, mode, sku, n, unit, fee, lo, hi, at, pages, seen):
    view = (
        "plain" if mode in ("cart", "plain") else ("card" if mode == "card" else "tag")
    )
    exact(entry["view"], view)
    _start, page, stop = pages[view]
    if view not in seen:
        timed(pages[view], lo, hi)
        seen.add(view)
        lo = stop
    raw = None
    amount = None
    if view != "plain":
        amount = fee
        raw = str(fee)
        label = page["tags"][0]
        if mode == "line":
            raw = re.sub("<[^>]*>", "", label)
            if "이상" in raw:
                amount = int(re.search(r"([0-9,]+)원 이상", raw)[1].replace(",", ""))
        if mode == "focus":
            raw = f"{fee:,}원" if fee else "무료"
    charged = 3000 if amount is None else amount
    price = unit + charged
    db = entry["db"]
    (req,) = db["requests"]
    exact(req[1], page["digest"])
    exact(
        [db[x] for x in ("key", "unit", "raw", "page_fee", "fee", "price", "current")],
        [mode + "-" + sku, unit, raw, amount, charged, price, price],
    )
    need(lo <= db["start"] <= req[0] <= db["finish"] < hi)
    need(db["start"] // 1000 <= db["last"] <= db["finish"] // 1000)
    lo = db["finish"]
    hit = db["notified"]
    need(type(hit) is bool)
    exact(db["title"], f"Price drop: {sku} (₩{price:,})" if hit else None)
    exact(db["total"], int(hit))
    if hit:
        need(price <= 100000)
    candidate = mode == "cart" or hit
    exact("cart" in entry, candidate)
    exact("decision" in entry, candidate)
    if candidate:
        cart(entry["cart"], n, unit, fee, lo, hi)
        need(entry["cart"][2] <= entry["decision"] < hi)
        lo = entry["decision"]
    actual_total = unit + fee
    permit = bool(candidate and at and actual_total <= 100000 and lo + 900 < hi)
    exact("screen" in entry, permit)
    sample = {
        "unit": unit,
        "fee": fee,
        "actual": actual_total,
        "entry": price,
        "raw": raw,
        "notified": hit,
        "cart": candidate,
        "bytes": page["bytes"],
        "gzip": page["gzip"],
    }
    for key, v in {
        "db": hit,
        "invalid": hit and actual_total > 100000,
        "cart": candidate,
        "page": 1,
        "bytes": page["bytes"],
        "gzip": page["gzip"],
        "errors": price != actual_total,
    }.items():
        s[key] += v
    if permit:
        sent, pixels = entry["screen"]
        replay = [[a, "exact" if key == sku else key, b] for a, key, b in pixels]
        need(all(key in ("blank", sku, "unknown") for _, key, _ in pixels))
        res = frames([sent, replay], lo, hi)
        sample.update(
            shown=res["ok"],
            visible=res["visible"],
            first=res["first"] - at,
            cleared=res["cleared"] - at if res["cleared"] else None,
            gap=res["gap"],
        )
        s["shown"] += res["ok"]
        s["wrong"] += n < 7
    s["traces"].setdefault(sku, []).append(sample)
    return lo


def check_pages(pages, sku, unit, fee, threshold):
    for v, (_, p, _) in pages.items():
        exact(
            p["path"],
            "/?product=example-" + sku.lower() + ("&ow_card=1" if v == "card" else ""),
        )
        need(
            0 < p["gzip"] < p["bytes"] < 1048576
            and re.fullmatch("[a-f0-9]{64}", p["digest"])
        )
        exact(p["header"], int(v != "card"))
        exact(p["spans"], int(v != "plain"))
        minimum = threshold if not fee and unit >= threshold else None
        expected = reader.note(sku, fee, minimum)
        exact(p["tags"], [] if v == "plain" else [expected])
        if v == "card":
            raw = p["body"].encode()
            exact(p["bytes"], len(raw))
            exact(p["gzip"], len(gzip.compress(raw, compresslevel=6, mtime=0)))
            exact(p["digest"], base.digest(raw))
            exact(
                reader.read_card(raw, sku),
                {"sku": sku, "unit": unit, "shipping": fee, "total": unit + fee},
            )
        else:
            need(p["bytes"] > 10000)


def verify(doc):
    exact(doc["writer"], "tag")
    exact(doc["sources"], run.sources())
    exact(doc["upstream"], run.lab.UPSTREAM)
    exact(
        doc["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(
        doc["store"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    digest = base.digest(json.dumps(run.profiles(), separators=(",", ":")).encode())
    exact(
        doc["pricebuddy"],
        {
            "profiles": digest,
            "arms": list(MODES),
            "cache": 720,
            "laravel": "13.47.0",
            "php": "8.5.4",
        },
    )
    exact(doc["orders"], {"count": 0})
    exact(doc["servers"], ["1.12.2 (2025-03-05)"] * 6)
    for k in MODES:
        exact(doc["templates"][k], doc["templates"][MODES[0]])
        exact(
            sorted(doc["templates"][k].values()),
            sorted(["blank", *ALL, *[s + "-over" for s in ALL]]),
        )
    scores = {
        k: dict.fromkeys(
            (
                "db",
                "invalid",
                "cart",
                "page",
                "bytes",
                "gzip",
                "errors",
                "shown",
                "wrong",
            ),
            0,
        )
        | {"traces": {}}
        for k in MODES
    }
    (case,) = doc["cases"]
    exact(case["plugin"], {"enabled": True, "theme": "ipsum"})
    exact([case["case"], len(case["reads"]), len(case["stages"])], ["tag", 78, 26])
    controls = (
        "cookie",
        "logged",
        "auth",
        "mismatch",
        "wrong",
        "extra",
        "param",
        "variable",
        "ended",
        "long",
    )
    prev = 0
    for (name, v), rec in zip(
        [(c, k) for c in controls for k in ("tag", "card")], case["denied"], strict=True
    ):
        exact(rec[:2], [name, v])
        p = timed(rec[2], prev, case["cutoff"] * 1000)
        exact([p["tags"], p["spans"]], [[], 0])
        if v == "card" and name not in ("long", "ended", "wrong"):
            exact(p["bytes"], 0)
        prev = rec[2][2]
    for n, st in enumerate(case["stages"], 1):
        sku = ALL[n - 1]
        unit = 97500 if n in (3, 19, 20) else 100000
        exact(st["sku"], sku)
        at = st["epoch"]
        close = at + 5000
        settings(st["base"], (3000, 120000), prev, at)
        cart(st["before"], n, unit, 3000, st["base"][2], at)
        rate, minimum = actual(n) if n < 25 else (3000, 120000)
        settings(st["start"], (rate, minimum), at, at + 1600)
        sale = 97000 if n >= 25 else unit
        fee = 0 if sale >= minimum else rate
        exact(sale + fee <= 100000, n >= 7 or n == 4)
        settings(st["close"], (3000, 120000), close, close + 1600)
        for side, step, value in [
            ("start", "discount", sale),
            ("close", "restore", unit),
        ]:
            exact(step in st, n >= 25)
            if n >= 25:
                exact(
                    timed(st[step], st[side][2], st[side][2] + 2000), {"price": value}
                )
        cart(st["control"], n, sale, fee, st.get("discount", st["start"])[2], close)
        cart(
            st["after"], n, unit, 3000, st.get("restore", st["close"])[2], close + 3000
        )
        prev = st["after"][2]
        need(prev < case["cutoff"] * 1000)
        exact("revoked" in st, n == 4)
        last = st["before"][2]
        for i, phase in enumerate(("join", "check", "offer")):
            b = case["reads"][(n - 1) * 3 + i]
            exact([b["sku"], b["phase"]], [sku, phase])
            offer = i == 2
            if offer:
                if n == 4:
                    need(last <= st["revoked"] <= at)
                    exact([b["pages"], b["users"]], [{}, []])
                    continue
                last = st["control"][2]
            charge = fee if offer else 3000
            price = sale if offer else unit
            check_pages(b["pages"], sku, price, charge, minimum if offer else 120000)
            seen = set()
            for k, entry in zip(
                MODES[n % 6 :] + MODES[: n % 6], b["users"], strict=True
            ):
                last = observe(
                    scores[k],
                    entry,
                    k,
                    sku,
                    n,
                    price,
                    charge,
                    last,
                    close if offer else at + 1,
                    at if offer else None,
                    b["pages"],
                    seen,
                )
            need(seen == set(b["pages"]))
        need(last <= st["finished"] < close)
    for s in scores.values():
        need(s["page"] == 77 and not s["wrong"])
    return scores


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fresh", type=Path)
    for k, s in verify(load(p.parse_args().fresh)).items():
        print(k, {n: v for n, v in s.items() if n != "traces"})
