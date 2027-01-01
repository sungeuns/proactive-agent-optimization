"""Opt-in isolated Woo → merchant CSV → private local mirror → real display."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from statistics import median
from threading import Event
from unittest.mock import patch

from tools import offerwatch_catch_source_cart as cart
from tools import offerwatch_catch_source_cli as cli
from tools.sale_times import unique

from . import catch_source_shop as audit
from . import catch_source_shop_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

old, rec, SKU, SERIES = run.old, run.rec, run.SKU, run.SERIES
clock, reply = audit.clock, audit.reply
CASES = (
    "direct",
    "hidden",
    "fee_only",
    "free",
    "shipping",
    "withdrawn",
    "late",
    "clock_gap",
)
FILE = ROOT / "results/measured/catch-source-screen.json"
PLAN = ROOT / "research/catch-source-screen-plan.ko.md"
PLAN_SHA = "05d8f2f707977f80dd2c1e94239afb50935864da1f2660bb8fb746f6943b1d54"


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    prior = digest(canonical(run.sources()))
    need(prior == audit.INPUTS)
    # Bind all collector code before running. The audit below can be developed offline.
    block = Path(__file__).read_bytes().split(b"\n# OFFLINE AUDIT\n")
    need(len(block) == 2)
    return {
        "plan": PLAN_SHA,
        "collector": digest(block[0]),
        "shop": prior,
        **{
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (cli, cart, old.base.display, old.prev, old.prior)
        },
    }


def checkout(screen, buyer, site, paths, db, public, name, row):
    edit = row["edit"][1]
    sha = row["publish"][1]["sha256"]
    need(buyer != public and buyer.read_bytes() == public.read_bytes())
    info = {
        "profile": run.source.PROFILE,
        "series": SERIES,
        "saved": edit["at"],
        "sale": edit["until"],
        "consent": name != "withdrawn",
        "sha256": sha,
    }
    row["context"] = info
    row["confirm"] = rec(cart.handle, "confirm", db, SERIES, buyer, info)
    result = row["confirm"][1]
    if result["status"] != "checkout":
        return
    token = result.pop("request")
    fee = edit["fee"]
    if name == "shipping":
        row["challenge"] = rec(run.php, site, "set", "keep", 6000)
        fee = 6000
    with patch.object(run.base, "PHP", paths[fee]):
        row["fresh"] = rec(run.base.call, site, "quote", SKU)
    request = info | {"request": token, "cart": row["fresh"][1]}
    row["quote"] = rec(cart.handle, "quote", db, SERIES, buyer, request)
    result = row["quote"][1]
    if result["status"] == "local_card" and old.now() < result["start_before_ms"]:
        key = old.panel(((result["sku"], result["total"]),))
        need(key in old.PANELS)
        row["key"] = key
        row["send"] = rec(screen.send, key, timeout=result["duration_ms"])
    row["repeat"] = rec(cart.handle, "quote", db, SERIES, buyer, request)


def case(screen, monitor, site, pool, paths, folder, name, ops):
    samples = []
    transfers = []
    buyer = folder / "buyer" / "copy.ndjson"
    publish, consume = run.source.publish, run.consume
    receipt = {}

    def post(*args):
        result = publish(*args)
        receipt.update(result)
        return result

    def receive(db, public, clocks):
        if not transfers:
            buyer.parent.mkdir(mode=0o700)
        offset = buyer.stat().st_size if transfers else 0
        delta = public.read_bytes()[offset:]
        transfer = rec(cli.mirror, SERIES, buyer, receipt["sha256"], delta)
        transfers.append({"bytes": len(delta), "mirror": transfer})
        need(buyer.read_bytes() == public.read_bytes())
        return consume(db, buyer, clocks)

    started, done = Event(), Event()
    task = monitor.submit(
        old.prior.monitor, {name: (None, screen, 0)}, {name: samples}, started, done
    )
    try:
        need(started.wait(2))
        original = run_case
        with (
            patch.object(run.source, "publish", post),
            patch.object(run, "consume", receive),
            patch.object(run, "checkout", partial(checkout, screen, buyer)),
        ):
            row = original(site, pool, paths, folder, name, ops)
        last = row["steps"][-1]
        old.until(max(last["edit"][1]["at"] + 5050, old.now() + 850))
    finally:
        done.set()
        task.result(timeout=3)
    print(
        name,
        [r["bytes"] for r in transfers],
        "sent" if "send" in last else "held",
        len(samples),
        flush=True,
    )
    return row | {"transfers": transfers, "samples": samples}


run_case = run.case


def measure():
    sig = sources()
    print(digest(canonical(sig)), flush=True)
    with (
        patch.dict(old.base.display.PANEL, old.PANELS),
        patch.object(old.prev, "PANELS", old.PANELS),
        old.base.display.desktop() as screen,
        ThreadPoolExecutor(1) as monitor,
        patch.object(run, "case", partial(case, screen, monitor)),
        patch.object(run, "CASES", {key: run.CASES[key] for key in CASES}),
    ):
        old.prev.calibrate(screen)
        doc = run.measure()
        screen.check()
        doc["templates"] = screen.templates
    need(sig == sources())
    return doc | {"sources": sig}


def collect():
    need(FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as out:
        out.write(raw)
    print(len(raw), digest(raw))


if __name__ == "__main__" and sys.argv[1:] == ["--measure"]:
    collect()
    raise SystemExit

# OFFLINE AUDIT
INPUTS = "903027c88162eb6677ad433d75dab72dc857df57b891827c8061fb83f2d6138c"
PIN = "2160dfef020a5e655936abeda7ddd9bb4af6fe0689d6b96ab2bdc9479e731178"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def receive(step, transfer, offset, i, at, t, stats, keys, name):
    keys.update(("consume", "clocks"))
    a, result, b = step["consume"]
    raw = step["journal"].encode("ascii")
    clocks = step["clocks"]
    clock(t, a, *clocks, b)
    exact(sorted(transfer), ["bytes", "mirror"])
    exact(transfer["bytes"], len(raw) - offset)
    stop = audit.receipt(
        transfer["mirror"],
        a,
        {
            "status": "synced",
            "series": SERIES,
            "lines": i + 1,
            "end": at,
            "bytes": len(raw),
            "sha256": digest(raw),
        },
    )
    clock(stop, clocks[0])
    stats["mirrors"] += 1
    stats["delta_bytes"] += len(raw) - offset
    stats["read_bytes"] += len(raw)
    if i == 0:
        exact(len(clocks), 1)
        expected = reply("waiting")
    else:
        exact(len(clocks), 2)
        if name == "late":
            clock(step["edit"][1]["at"] + 1600, a)
        expected = (
            reply("fetch", end=at, claimed_ms=clocks[-1])
            if clocks[-1] < at * 1000 + 1370
            else reply("too_late")
        )
    exact(result, expected)
    return b, len(raw), expected["status"]


def authorize(name, step, t, edit, amount, keys, stats, receipts):
    keys.update(("context", "confirm"))
    saved, sale = edit["at"], edit["until"]
    sha = digest(step["journal"].encode("ascii"))
    profile = "KR-single-no-extras-v1"
    exact(
        step["context"],
        {
            "series": SERIES,
            "profile": profile,
            "saved": saved,
            "sale": sale,
            "consent": name != "withdrawn",
            "sha256": sha,
        },
    )
    stats["confirms"] += 1
    if name == "withdrawn":
        return audit.receipt(step["confirm"], t, reply("withdrawn")), "withdrawn"
    limit = min(saved + 5000, sale)
    a, result, b = step["confirm"]
    if result["status"] == "late":
        need(b >= limit - 3630)
        return audit.receipt(step["confirm"], t, reply("late")), "late"
    checked = result["checked_ms"]
    clock(a, checked, b, limit - 3631)
    t = audit.receipt(
        step["confirm"],
        t,
        reply(
            "checkout",
            sku=SKU,
            series=SERIES,
            saved=saved,
            sale=sale,
            profile=profile,
            sha256=sha,
            checked_ms=checked,
            start_before_ms=limit - 3630,
        ),
    )
    if name == "shipping":
        keys.add("challenge")
        edit, t = audit.seller(step["challenge"], t, ("keep", 6000), edit)
    keys.update(("fresh", "quote", "repeat"))
    fresh = step["fresh"]
    audit.prior.cart(
        fresh,
        SKU,
        {"items": {SKU: (edit["unit"], edit["fee"], True)}, "until": sale},
        t,
        sale,
    )
    stats["fresh_carts"] += 1
    cart_total = fresh[1]["total"]
    a, result, b = step["quote"]
    clock(fresh[2], a, b)
    cutoff = min(limit - 3630, fresh[1]["at"] + 1600)
    if b >= cutoff:
        expected = reply("late")
    elif amount != cart_total:
        expected = reply("cart")
    else:
        clock(a, result["issued_ms"], b)
        expected = reply(
            "local_card",
            issued_ms=result["issued_ms"],
            sku=SKU,
            currency="KRW",
            total=cart_total,
            duration_ms=3500,
            start_before_ms=cutoff,
            remove_by_ms=limit,
        )
    exact(result, expected)
    status = result["status"]
    t = b
    if status == "local_card":
        keys.update(("send", "key"))
        exact(step["key"], f"{SKU}={amount}")
        start, ident, t = step["send"]
        clock(b, start, cutoff - 1)
        clock(start, t)
        need(type(ident) is int and ident > 0 and ident not in receipts)
        receipts.add(ident)
    t = audit.receipt(
        step["repeat"], t, reply("spent" if status == "local_card" else status)
    )
    return t, status


def pixels(row, edit, t, tables, status, eligible):
    samples = row["samples"]
    step = row["steps"][-1]
    saved = edit["at"]
    clock(t, samples[-1][0], samples[-1][2])
    clock(saved + 5050, samples[-1][0])
    live = tables[-1][1]
    spans, gap, unknown = audit.prior.prior.s.periods(samples, saved, saved, live)
    exact(spans[run.PEER], [])
    shown = spans[SKU]
    exact(len(shown), int(status == "local_card"))
    out = {
        "status": status,
        "eligible": eligible,
        "frames": len(samples),
        "gap_ms": gap,
        "unknown": unknown,
        "prices": [board[SKU] for _, board in tables],
        "shown": bool(shown),
        "unwanted": bool(shown) and not eligible,
        "ms": 0,
        "first_ms": None,
        "margin_ms": None,
    }
    if shown:
        span = shown[0]
        need(not span["wrong"] and not span["shared"] and live[SKU] <= 100000)
        clock(step["send"][0], span["first"], span["cleared"])
        out["first_ms"] = span["first"] - saved
        out["margin_ms"] = min(saved + 5000, edit["until"]) - span["cleared"]
        out["ms"] = span["ms"]
    out["timely"] = eligible and out["ms"] >= 3000 and out["margin_ms"] > 0
    return samples[-1][2], out


def grade(doc):
    exact(
        sorted(doc),
        ["after", "before", "cases", "grant", "seed", "sources", "templates"],
    )
    exact(doc["sources"], sources())
    exact(digest(canonical(doc["sources"])), INPUTS)
    exact(doc["before"], doc["after"])
    exact(doc["before"], {"orders": 0, "sessions": 1})
    exact(sorted(doc["templates"].values()), sorted([*old.PANELS, "blank"]))
    need(
        all(
            len(key) == 64 and bytes.fromhex(key).hex() == key
            for key in doc["templates"]
        )
    )
    grant = doc["grant"]
    ids = {sku: int(k) for k, sku in grant["items"].items()}
    exact(sorted(ids), [SKU, run.PEER])
    exact(
        grant,
        {
            "profile": "KR-single-no-extras-v1",
            "items": {str(k): v for v, k in ids.items()},
            "until": grant["until"],
        },
    )
    _, t = audit.prior.prior.audit.edit(doc["seed"], 0, (120000, 99000), 12000)
    exact(sorted(doc["cases"]), sorted(CASES))
    stats = Counter()
    cases = {}
    receipts = set()
    for name in CASES:
        row = doc["cases"][name]
        exact(sorted(row), ["arm", "samples", "steps", "transfers", "watch"])
        exact(
            row["watch"],
            {
                "series": SERIES,
                "sku": SKU,
                "cap": 100000,
                "stop": row["arm"][0] // 1000 + 120,
            },
        )
        clock(t, row["samples"][0][0], row["samples"][0][2], row["arm"][0])
        t = audit.receipt(row["arm"], t, reply("armed"))
        tables = []
        edit = None
        transfer = offset = 0
        held = False
        for i, (step, spec) in enumerate(
            zip(row["steps"], run.CASES[name], strict=True)
        ):
            keys = {"edit", "csv", "products", "carts"}
            edit, t = audit.seller(step["edit"], t, spec, edit)
            t, table, listing = audit.observations(step, t, ids, edit, stats)
            tables.append(table)
            if i == 0:
                clock(row["arm"][2], table[0] * 1000)
            if name == "clock_gap" and i == 2:
                clock((edit["at"] // 1000 + 1) * 1000, step["csv"][0])
            if held or edit["at"] // 1000 != table[0]:
                keys.add("hold")
                exact(step["hold"], "discontinuity" if held else "clock")
                held = True
                status = "clock"
            else:
                keys.update(("publish", "journal"))
                t = audit.publication(step, t, tables, stats)
                if i != 1:
                    t, offset, status = receive(
                        step,
                        row["transfers"][transfer],
                        offset,
                        i,
                        table[0],
                        t,
                        stats,
                        keys,
                        name,
                    )
                    transfer += 1
                    if status == "fetch":
                        t, status = authorize(
                            name, step, t, edit, listing["cart"], keys, stats, receipts
                        )
            exact(sorted(step), sorted(keys))
        exact(transfer, len(row["transfers"]))
        need(audit.opportunity([board[SKU] for _, board in tables]))
        eligible = name not in ("shipping", "withdrawn")
        clock(t, row["watch"]["stop"] * 1000 - 1)
        t, event = pixels(row, edit, t, tables, status, eligible)
        clock(t, grant["until"] * 1000 - 1)
        cases[name] = event
        for key in ("eligible", "timely", "unwanted", "shown", "unknown", "frames"):
            stats[key] += event[key]
    exact(len(receipts), stats["shown"])
    stats["cart_requests"] = 3 * (stats["fresh_carts"] + stats["reference_carts"])
    stats["max_gap_ms"] = max(event["gap_ms"] for event in cases.values())
    valid = [event for event in cases.values() if event["timely"]]
    if valid:
        stats["median_first_ms"] = median(event["first_ms"] for event in valid)
        stats["min_ms"] = min(event["ms"] for event in valid)
        stats["min_margin_ms"] = min(event["margin_ms"] for event in valid)
    return {"cases": cases, "orders": doc["after"]["orders"], **stats}


if __name__ == "__main__":
    need(len(sys.argv) == 1)
    print(json.dumps(grade(read()), indent=2))
