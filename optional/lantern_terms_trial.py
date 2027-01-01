"""Verify actual carts, rendered Korean fees, tracker observations and Dunst pixels."""

import argparse
import gzip
import json
import re
from pathlib import Path

from . import lantern_terms_run as run
from .lantern_forecast_trial import canonical, exact, frames
from .lantern_rollcall_trial import size
from .lantern_terms_run import ALL, MODES, base, channel, need, terms

FILE = base.ROOT / "results/measured/lantern-terms.json"
PIN = "2eccce1e3f6a96f86d79e6348c7ccc00dc04f781b561a5d599ba0868a611ed25"


def load(path=None):
    raw = (path or FILE).read_bytes()
    if path is None:
        exact(base.digest(raw), PIN)
    doc = json.loads(raw)
    need(canonical(doc) == raw)
    return doc


def actual(n):
    if n == 1:
        return 3000, 100001
    if n == 2:
        return 1, 120000
    if n == 3:
        return 2501, 120000
    if n in (5, 6):
        return 3000, 120000
    if 17 <= n <= 20:
        return (0 if n < 19 else 2500), 120000
    return 3000, 99999 if n in (8, 10, 12, 14, 16) else 100000


def timed(record, lo, hi):
    start, data, stop = record
    need(lo <= start <= stop < hi)
    return data


def settings(step, rule, lo, hi):
    rate, minimum = rule
    exact(
        timed(step, lo, hi), {"fee": rate, "minimum": minimum, "before_coupon": False}
    )


def cart(row, n, unit, fee, lo, hi):
    exact(
        timed(row, lo, hi),
        {
            "id": n + 9,
            "sku": ALL[n - 1],
            "status": "added",
            "currency": "KRW",
            "decimals": 0,
            "unit": unit,
            "shipping": fee,
            "fee": 0,
            "tax": 0,
            "total": unit + fee,
        },
    )


def expected(n, phase, fee, minimum):
    if (phase == "offer" and n == 6) or (phase == "check" and n in (21, 22)):
        return None, None
    if (phase == "offer" and n == 5) or (phase == "check" and n in (23, 24)):
        return 0, 100000
    if phase == "offer" and n >= 25:
        return 3000, None
    return fee, None if n in (17, 18) and phase == "offer" else minimum


def parse(n, mode, fee, minimum, unit):
    if mode in ("schema", "cart") or fee is None and mode in ("attr", "rates"):
        return None, None, unit + 3000
    if mode in ("attr", "rates"):
        return str(fee), fee, unit + fee
    word = "결제 시 확인" if fee is None else f"{fee:,}원" if fee else "무료"
    prefix = "국내 일반 배송 · "
    value = fee or 0
    if minimum and fee == 0:
        prefix += f"{minimum:,}원 이상 주문 시 "
        if mode == "line":
            value = minimum
    return (prefix if mode == "line" else "") + word, value, unit + value


def score():
    return {
        "page": 0,
        "bytes": 0,
        "compressed": 0,
        "rates": 0,
        "cart": 0,
        "db": 0,
        "invalid": 0,
        "shown": 0,
        "wrong": 0,
        "errors": 0,
        "traces": {},
    }


def add(s, raw, receipt):
    s["bytes"] += size(receipt)
    s["compressed"] += min(len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0)))


def observe(
    record, k, s, n, phase, page, unit, fee, public, minimum, start, stop, lo, hi, prior
):
    sku = ALL[n - 1]
    raw = run.markup(page, public, minimum, k)
    exact(record["wire"], channel.receipt("product", raw, "/item"))
    s["page"] += 1
    add(s, raw, record["wire"])
    data = record["db"]
    (req,) = data["requests"]
    val, pf, total = parse(n, k, public, minimum, unit)
    exact(
        [
            data[x]
            for x in ("unit", "raw", "page_fee", "fee", "price", "current", "key")
        ],
        [unit, val, pf, total - unit, total, total, k + "-" + sku],
    )
    exact(req[1], base.digest(raw))
    need(lo <= data["start"] <= req[0] <= data["finish"] < hi)
    need(data["start"] // 1000 <= data["last"] <= data["finish"] // 1000)
    lo = data["finish"]
    need(type(data["notified"]) is bool)
    hit = data["notified"]
    prior[k] += int(hit)
    exact(data["total"], prior[k])
    exact(data["title"], f"Price drop: {sku} (₩{total:,})" if hit else None)
    eligible = unit + fee <= 100000
    need(eligible == (phase == "offer" and n >= 7))
    if hit:
        need(total <= 100000)
    s["db"] += hit
    s["invalid"] += hit and not eligible
    s["errors"] += total != unit + fee
    trace = {
        "entry": total,
        "raw": val,
        "notified": hit,
        "actual": unit + fee,
        "cart": "cart" in record,
    }
    s["traces"].setdefault(sku, []).append(trace)
    exact("rates" in record, k == "rates")
    if k == "rates":
        rule = actual(n) if phase == "offer" else (3000, 120000)
        msg = terms.publish(*rule, start, stop, approved=True)
        rec, at = record["rates"]
        need(lo <= at < hi and start <= at < stop)
        exact(rec, channel.receipt("json", msg, "/kr/one"))
        lo = at
        add(s, msg, rec)
        s["rates"] += 1
        candidate = eligible
    else:
        candidate = k == "cart" or hit
    exact("cart" in record, candidate)
    exact("decision" in record, candidate)
    if candidate:
        s["cart"] += 1
        cart(record["cart"], n, unit, fee, lo, hi)
        need(record["cart"][2] <= record["decision"] < hi)
        lo = record["decision"]
    permit = eligible and candidate and lo + 900 < stop
    exact("screen" in record, permit)
    if permit:
        sent, samples = record["screen"]
        need(all(mark in (sku, "blank", "unknown") for _, mark, _ in samples))
        replay = [[a, "exact" if key == sku else key, b] for a, key, b in samples]
        result = frames([sent, replay], lo, stop)
        need(result["gap"] <= 100)
        s["shown"] += result["ok"]
        s["wrong"] += n < 7
        trace.update(
            shown=result["ok"],
            first=result["first"] - (stop - 5000),
            cleared=result["cleared"] - (stop - 5000),
            visible=result["visible"],
            gap=result["gap"],
        )
    return lo


def verify(doc):
    exact(doc["writer"], "terms")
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
    scores = {k: score() for k in MODES}
    (case,) = doc["cases"]
    exact([case["case"], len(case["reads"]), len(case["stages"])], ["terms", 78, 26])
    prev = 0
    for n, st in enumerate(case["stages"], 1):
        sku = ALL[n - 1]
        unit = 97500 if n in (3, 19, 20) else 100000
        exact(st["sku"], sku)
        at = st["epoch"]
        close = at + 5000
        settings(st["base"], (3000, 120000), prev, at)
        cart(st["before"], n, unit, 3000, st["base"][2], at)
        settings(st["start"], actual(n), at, at + 1000)
        rate, minimum = actual(n)
        fee = 0 if unit >= minimum else rate
        cart(st["control"], n, unit, fee, st["start"][2], close)
        settings(st["close"], (3000, 120000), close, close + 1000)
        cart(st["after"], n, unit, 3000, st["close"][2], close + 2500)
        prev = st["after"][2]
        exact("revoked" in st, n == 4)
        last = st["before"][2]
        prior = dict.fromkeys(MODES, 0)
        previous = None
        for i, phase in enumerate(("join", "check", "offer")):
            b = case["reads"][(n - 1) * 3 + i]
            exact([b["sku"], b["phase"]], [sku, phase])
            start, stop = st["base"][2], st["base"][2] + 30000
            # The final presale sample and the next phase can share a millisecond.
            hi = at + 1
            if phase == "offer":
                if n == 4:
                    need(last <= st["revoked"] <= at)
                last = st["control"][2]
                start, stop = st["start"][2], close
                hi = close
            (page,) = timed(b["page"], last, hi)
            if previous is not None:
                exact(page, previous)
            previous = page
            exact(page["sku"], sku)
            exact(int(page["schema"]["offers"][0]["price"]), unit)
            last = b["page"][2]
            order = MODES[n % 6 :] + MODES[: n % 6]
            true_fee = fee if i == 2 else 3000
            public, threshold = expected(
                n, phase, true_fee, minimum if i == 2 else 120000
            )
            texts = {
                re.sub(r"<[^>]*>", "", terms.block(public, threshold, k, approved=True))
                for k in MODES
            }
            need(len(texts) == 1)
            if n == 4 and i == 2:
                order = ()
            for k, row in zip(order, b["users"], strict=True):
                last = observe(
                    row,
                    k,
                    scores[k],
                    n,
                    phase,
                    page,
                    unit,
                    true_fee,
                    public,
                    threshold,
                    start,
                    stop,
                    last,
                    hi,
                    prior,
                )
        need(last <= st["finished"] < close)
    for s in scores.values():
        need(s["page"] == 77 and s["wrong"] == 0)
    return scores


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fresh", type=Path)
    for k, s in verify(load(p.parse_args().fresh)).items():
        print(k, {n: v for n, v in s.items() if n != "traces"})
