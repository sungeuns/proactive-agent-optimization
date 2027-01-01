"""Reconstruct the recorded CLI guest views. --live starts only a disposable sandbox."""

import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

from .woo import runtime

ROOT = runtime.ROOT
HERE = Path(__file__).resolve().parent
OUT = ROOT / "results/measured/catch-renew-planned.json"
PLAN = ROOT / "research/catch-renew-planned-plan.ko.md"
PLAN_PIN = "19b12f6c9c0fe64b6c8223fc0ef62262e8a2cb78595397a57a3d9e049b7aae24"
RAW_PIN = "1f38c9d280ac6d5b8d242b8cd4720b7e4a67bac4ff71ebdcc1873a12ebfb43c4"
PIN = "a6be223bdabe7b83eb86ccfcf4f2b24b3fb67e6fad02323bfc57a02f5df84266"
ZONES = ("Asia/Seoul", "America/New_York")
NAMES = [f"PL-{n}" for n in range(101, 107)]
STAGES = (
    "bare",
    "announced",
    "changed",
    "corrected",
    "first",
    "between",
    "later",
    "closed",
)
POLICIES = (
    "cached",
    "corrected",
    "check_cached",
    "check_corrected",
    "sweep",
    "posthoc",
)
FIELDS = ("html", "jsonld", "store")
SCHEMA = {
    "steps": ["action", "guest"],
    "guest.body": [
        "sku",
        "stored",
        "price_html",
        "summary_html",
        "product_jsonld",
        "store_api",
    ],
    "stored": ["current", "sale", "active", "from_s", "to_s", "in_stock"],
    "pending": ["sku", "edge", "due_s"],
    "completed": ["sku", "edge", "due_s", "start_ms", "end_ms", "status"],
    "indices": "guest.body[2:6] refer to fragments",
    "event": ["sku", "start_s"],
}
TXT = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d"
NOTICE = re.compile(
    rf"할인 예정 ({TXT}) 부터 ({TXT}) 까지\. 현재 판매 조건을 확인하세요\."
)


def need(ok):
    if not ok:
        raise ValueError("Invalid advance schedule observation")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(data):
    return (json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n").encode()


def sources():
    need(sha(PLAN.read_bytes()) == PLAN_PIN)
    files = [
        PLAN,
        HERE / "catch_renew_planned.php",
        HERE / "catch_renew_planned_live.py",
        HERE / "catch_renew_planned_run.sh",
        HERE / "woo" / "bootstrap.php",
        HERE / "woo" / "patch.php",
        HERE / "woo" / "hooks.php",
        Path(runtime.__file__),
    ]
    return {
        str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in files
    } | runtime.PACKAGES


class Text(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.parts = []
        self.feed(html)
        self.close()
        self.value = " ".join(" ".join(self.parts).split())

    def handle_data(self, data):
        self.parts.append(data)


def parse_notice(text):
    match = NOTICE.fullmatch(text)
    if not match:
        return None
    try:
        a, b = (int(datetime.fromisoformat(x).timestamp()) for x in match.groups())
    except ValueError:
        return None
    return [a, b] if a < b else None


def present(obj, stamp, zone):
    value = json.dumps(obj, ensure_ascii=False)
    terms = [str(stamp)]
    for tz in (timezone.utc, zone):
        dt = datetime.fromtimestamp(stamp, tz)
        terms.extend(
            [
                dt.strftime("%Y-%m-%dT%H:%M:%S"),
                dt.strftime("%Y-%m-%d %H:%M:%S"),
                dt.strftime("%d %b %Y %H:%M:%S"),
            ]
        )
    return any(t in value for t in terms)


def live_candidate(view, at):
    # No private seller fields. Ignore stale or contradictory advance copy.
    api = view["store"]
    offer = view["offer"]
    if not (
        api["on_sale"]
        and api["is_in_stock"]
        and offer["availability"] == "https://schema.org/InStock"
    ):
        return False
    start, end = offer.get("validFrom", ""), offer.get("validThrough", "")
    if not (re.fullmatch(TXT, start) and re.fullmatch(TXT, end)):
        return False
    now = at / 1000
    prices = api["prices"]
    return (
        datetime.fromisoformat(start).timestamp()
        <= now
        < datetime.fromisoformat(end).timestamp()
        and prices["currency_code"] == offer["priceCurrency"] == "KRW"
        and 0
        < int(offer["price"])
        == int(prices["price"])
        == int(prices["sale_price"])
        < int(prices["regular_price"])
    )


def replay(views, visits, truth):
    plans = {
        key: [(k, r["notice"][0]) for k, r in views[key].items() if r["notice"]]
        for key in ("announced", "corrected")
    }
    plans["sweep"] = [
        (k, t) for t in sorted({t for _, t in plans["corrected"]}) for k in NAMES
    ]
    result = {}
    for key in POLICIES:
        broad = key in ("sweep", "posthoc")
        names = plans[
            "sweep" if broad else "announced" if key.endswith("cached") else "corrected"
        ]
        check = key.startswith("check") or broad
        lookups = []
        chosen = []
        for sku, t in names:
            if key == "posthoc":
                # Exploratory replay. Up to one verified selection per SKU.
                item = views["corrected"][sku]
                if item["cancelled"] or (item["notice"] and t < item["notice"][0]):
                    continue
                if any(k == sku for k, _ in chosen):
                    continue
            stage, at = visits[t]
            if check:
                lookups.append([sku, t])
            if not check or live_candidate(views[stage][sku], at):
                chosen.append((sku, t))
        result[key] = {
            "choices": [list(x) for x in sorted(chosen)],
            "checks": len(lookups),
            "lookups": lookups,
            "hit": len(set(chosen) & truth),
            "wrong": len(set(chosen) - truth),
            "miss": len(truth - set(chosen)),
        }
    return result


def convert(stores, fn):
    result = deepcopy(stores)
    for shop in result:
        for _, guest in shop["steps"]:
            for row in guest["body"]:
                row[2:] = [fn(x) for x in row[2:]]
    return result


def restore(data):
    return convert(data["shops"], data["fragments"].__getitem__)


def build(stores):
    by_key = {}
    fragments = []

    def add(value):
        key = encode(value)
        if key not in by_key:
            by_key[key] = len(fragments)
            fragments.append(value)
        return by_key[key]

    compact = convert(stores, add)
    return {
        "sources": sources(),
        "schema": SCHEMA,
        "raw_sha256": sha(encode(stores)),
        "shops": compact,
        "fragments": fragments,
        "summary": summarize(stores),
    }


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    data = json.loads(raw)
    original = restore(data)
    need(sha(encode(original)) == RAW_PIN and encode(build(original)) == raw)
    return data


def schedule(first, step, n):
    if step >= 2 and n in (102, 105):
        return None
    t = first + 12 * int(step >= 2 and n in (103, 104))
    return [t, t + 6]


def announcement(n, first, step, zone):
    if step == 0 or n == 106:
        return ""
    if step >= 3 and n == 105:
        return "할인 예고 취소. 현재 판매 조건을 확인하세요."
    t = first + 12 * int(n == 104 and step >= 3)
    start, end = (datetime.fromtimestamp(s, zone).isoformat() for s in (t, t + 6))
    return f"할인 예정 {start} 부터 {end} 까지. 현재 판매 조건을 확인하세요."


def inspect_guest(row, first, step, at, zone, counts):
    sku, state, price, summary, ld, api = row
    n = int(sku[-3:])
    period = schedule(first, step, n)
    sale = 95000 - 100 * (n - 101)
    active = bool(period and period[0] * 1000 <= at < period[1] * 1000)
    unit = sale if active else 120000
    need(
        state == [unit, sale if period else 0, active, *(period or [None, None]), True]
    )
    need(
        ld["@type"] == "Product"
        and ld["sku"] == sku == api["sku"]
        and api["type"] == "simple"
    )
    (offer,) = ld["offers"]
    prices = api["prices"]
    need(
        offer["@type"] == "Offer"
        and prices["currency_code"] == offer["priceCurrency"] == "KRW"
    )
    need(offer["price"] == prices["price"] == prices["sale_price"] == str(unit))
    need(
        api["on_sale"] == active
        and api["is_in_stock"]
        and prices["regular_price"] == "120000"
    )
    need(
        offer["availability"] == "https://schema.org/InStock"
        and prices["currency_minor_unit"] == 0
    )
    need(f"{unit:,}" in Text(price).value and ("<ins" in price) == active)
    need(f"{unit:,}" in Text(api["price_html"]).value)
    text = announcement(n, first, step, zone)
    bodies = (
        Text(summary).value,
        ld["description"],
        Text(api["short_description"]).value,
    )
    need(all(b == text for b in bodies))
    notice = parse_notice(bodies[2])
    for channel, description in zip(FIELDS, bodies, strict=True):
        counts[channel + "_announcements"] += int(parse_notice(description) is not None)
    bounds = [offer.get("validFrom"), offer.get("validThrough")]
    expected = (
        [datetime.fromtimestamp(x, zone).isoformat() for x in period]
        if active
        else [None, None]
    )
    need(bounds == expected)
    need(offer["priceValidUntil"] == offer["priceSpecification"][0]["validThrough"])
    counts["active"] += int(active)
    counts["offer_intervals"] += int(all(bounds))
    if period:
        stripped = [
            price,
            offer,
            {k: v for k, v in api.items() if k != "short_description"},
        ]
        if step == 0:
            for x in (price, summary, ld, api):
                need(not any(present(x, t, zone) for t in period))
        for idx, out in enumerate(stripped):
            need(any(present(out, t, zone) for t in period) == (idx == 1 and active))
        if at < period[0] * 1000:
            counts["pending_sales"] += 1
            content = json.dumps(row[2:], ensure_ascii=False)
            need(str(sale) not in content and f"{sale:,}" not in content)
    view = {
        "offer": offer,
        "store": api,
        "notice": notice,
        "cancelled": bodies[2] == "할인 예고 취소. 현재 판매 조건을 확인하세요.",
    }
    need(live_candidate(view, at) == active)
    return view


def audit_shop(shop, key):
    v = shop["versions"]
    need(
        v["timezone"] == key
        and v["woocommerce"] == "11.4.1"
        and v["wordpress"] == "7.2"
    )
    zone = ZoneInfo(key)
    steps = shop["steps"]
    first = steps[0][0]["first"]
    t = first * 1000
    prior = 0
    counts = {}
    observed = {}
    actual = set()
    checks = {}
    ops = ["seed", "publish", "reschedule", "correct"] + ["run"] * 4
    writes = [NAMES, NAMES[:5], NAMES[1:5], NAMES[3:5]]
    expected = []
    delays = []
    for j, ((change, guest), stage, op) in enumerate(
        zip(steps, STAGES, ops, strict=True)
    ):
        need(prior < change["start"] <= change["end"] < guest["start"] <= guest["end"])
        need(
            change["orders"] == guest["orders"] == 0
            and change["first"] == guest["first"] == first
        )
        need(change["op"] == op and guest["op"] == "read")
        if j < 4:
            need(change["body"] == writes[j] and guest["end"] < t)
            expected = []
            for k in NAMES:
                pair = schedule(first, j, int(k[-3:]))
                if pair:
                    expected.extend([[k, "start", pair[0]], [k, "end", pair[1]]])
        else:
            start = first + 6 * (j - 4)
            need(start * 1000 <= change["start"] <= guest["end"] < (start + 6) * 1000)
            due = [r for r in expected if r[2] == start]
            need(sorted(due) == sorted(r[:3] for r in change["body"]) and len(due) == 2)
            for _, _, stamp, a, b, status in change["body"]:
                need(
                    change["start"] <= a <= b <= change["end"] and status == "complete"
                )
                delays.append(a - stamp * 1000)
            expected = [r for r in expected if r[2] != start]
            if j in (4, 6):
                checks[start] = (stage, guest["end"])
        need(sorted(change["pending"]) == sorted(guest["pending"]) == sorted(expected))
        need([r[0] for r in guest["body"]] == NAMES)
        views = {}
        c = Counter()
        for row in guest["body"]:
            views[row[0]] = inspect_guest(row, first, j, guest["end"], zone, c)
            if row[1][2]:
                actual.add((row[0], row[1][3]))
        prior = guest["end"]
        counts[stage] = dict(c, relative_ms=prior - t, available_jobs=len(expected))
        observed[stage] = views
    public_pairs = list(zip(steps[1][1]["body"], steps[2][1]["body"], strict=True))
    changed = [a[0] for a, b in public_pairs if a[1] != b[1]]
    same = [a[0] for a, b in public_pairs if a[1] != b[1] and a[2:] == b[2:]]
    return {
        "stages": counts,
        "truth": [list(x) for x in sorted(actual)],
        "policies": replay(observed, checks, actual),
        "changed": changed,
        "public_unchanged": same,
        "action_delays_ms": delays,
    }


def summarize(stores):
    reports = {k: audit_shop(s, k) for k, s in zip(ZONES, stores, strict=True)}
    totals = {
        key: {
            name: sum(r["policies"][key][name] for r in reports.values())
            for name in ("hit", "wrong", "miss", "checks")
        }
        for key in POLICIES
    }
    return {"by_zone": reports, "total": totals}


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        stores = json.loads(
            subprocess.check_output(
                ["sh", HERE / "catch_renew_planned_run.sh"], timeout=160
            )
        )
        print(encode(build(stores)).decode(), end="")
    else:
        need(not sys.argv[1:])
        d = read()
        for zone, r in d["summary"]["by_zone"].items():
            print(
                zone,
                r["public_unchanged"],
                [row["relative_ms"] for row in r["stages"].values()],
            )
        print(d["summary"]["total"])
