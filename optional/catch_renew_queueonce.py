"""Independent replay of cart receipts, exit boundaries and screen samples."""

import base64
import json
import sys
import zlib
from collections import Counter, defaultdict
from itertools import product

from tools import offerwatch_renew_onecheck_offer as offer

from . import catch_renew_clock_cases as prices
from . import catch_renew_queueonce_capture as capture
from . import catch_renew_rechecktime as reference
from . import catch_renew_resume as prior
from .catch_renew_crossing_woo import HELD, check, digest, same
from .catch_renew_wave import MS

PINS = {
    "first": "9b2465a5ebe6a94f3ccd1ff9ffc4c613b66a93ad4b58e038f5354480166b6dd8",
    "repeat": "aa01fbcf314e2ca7707d40c46664d74a3d478530d0aeace6d92a7a19dadfb3d3",
}
OUT = capture.path("first").with_name("catch-renew-queueonce.json")
CASES = (
    "normal",
    "before",
    "after",
    "spent",
    "take",
    "stock",
    "fee",
    "price",
    "lower",
    "revoke",
    "replace",
    "edge",
)
NEGATIVE = {"stock", "fee", "price", "replace", "revoke"}
DISABLED = {"replace", "revoke"}
METHODS = ("direct", "repeat", "fresh", "queue")
FORMATS = ("html", "json")
ARMS = list(product(FORMATS, METHODS))


def load(mode):
    raw = capture.path(mode).read_bytes()
    same(digest(raw), PINS[mode], "capture hash")
    doc = json.loads(raw)
    same(doc["sources"], capture.sources(), "input files")
    same(doc["mode"], mode, "mode")
    return doc["shop"]


def bill(cart, sku, scene, stats, counts):
    data = prior.request(cart, stats, "cart", [sku], counts)
    check(cart["end"] > cart["start"], "cart timing")
    unit = {"baseline": 97000, "lower": 95000, "price": 96001}.get(scene, 96000)
    fee = int(scene == "fee")
    total = unit + 4000 + fee
    terms = (
        {"status": 400, "error": HELD}
        if scene == "stock"
        else {"status": 201, "unit": unit, "shipping": 4000, "fee": fee, "total": total}
    )
    same(
        data,
        {"zone": "04524", "quantity": 1, "sku": sku, "currency": "KRW", **terms},
        "fresh quote",
    )


def worker(j, method, role, scene, sku, start, last, end, stats, counts):
    same(j["role"], role, "phase")
    check(
        start <= j["start"] < j["first"] <= j["end"] <= j["closed"] <= last,
        "child lifetime",
    )
    stage = role == "stage"
    render = role == "render"
    queued = method == "queue"
    prior_show = scene in ("normal", "after")
    decision = None
    code = 0
    fields = {"start", "role", "first", "end", "code", "closed"}
    if stage:
        cart = True
        decision = "queued" if queued else "won"
        allow = prior_show and not queued
        if not prior_show:
            code = 73
    elif queued:
        active = render or scene not in ("after", "spent", *DISABLED)
        fields.add("pending")
        same(
            j["pending"],
            {
                "state": "ready",
                "items": [{"sku": sku, "event": "H7"}] if active else [],
            },
            "queue membership",
        )
        if active:
            fields.add("grant")
            same(j["grant"], "owner", "ownership")
        if render and scene == "take":
            fields.add("expires")
            code = 75
            check(
                j["first"] // MS + 500 <= j["expires"] <= j["end"] // MS + 500, "lease"
            )
        cart = active and code != 75
        if cart:
            decision = "rejected" if scene in NEGATIVE else "won"
        if render and scene == "spent":
            code = 76
        allow = decision == "won" and code == 0
    else:
        check(method in ("fresh", "repeat") and role == "retry", "replay")
        cart = method == "fresh" and scene not in DISABLED
        allow = scene not in DISABLED and (method == "repeat" or scene not in NEGATIVE)
    when = j["first"]
    if cart:
        fields.add("cart")
        q = j["cart"]
        bill(q, sku, "current" if stage else scene, stats, counts)
        check(when <= q["start"] < q["end"] <= j["end"], "quote in lifetime")
        when = q["end"]
    if decision:
        fields.update(["decision", "recorded"])
        same(j["decision"], decision, "authorization")
        check(when <= j["recorded"] <= j["end"], "commit")
        when = j["recorded"]
    if "issue" in j:
        fields.update(["issue", "amount"])
        before, after, tag, duration = j["issue"]
        check(
            allow
            and when <= before < after <= j["end"]
            and type(tag) is int
            and tag > 0,
            "command",
        )
        same(duration, min(755, end - before // MS - 25), "duration")
        check(duration >= 510, "window")
        same(j["amount"], 99000 if scene == "lower" and cart else 100000, "text")
        if scene == "after" and role != "retry":
            code = 74
    elif allow:
        check(scene == "edge" and end - j["end"] // MS <= 550, "withheld at deadline")
    same(j["code"], code, "exit")
    same(sorted(j), sorted(fields), "worker fields")
    counts.update(children=1, exits=int(code != 0), commands=int("issue" in j))


def visibility(batch, i, job, sku, end):
    first = low = None
    last = batch["start"] - 1
    span = unknown = 0
    frames = batch["frames"]
    for tick, rows in enumerate(frames):
        same(len(rows), len(ARMS), "lanes")
        ns, label = rows[i]
        check(last <= ns and ns >= batch["start"] + 25 * MS * tick, "frame order")
        if label == "unknown":
            unknown += 1
        if label in ("blank", "unknown"):
            low = None
        else:
            check(
                job and "issue" in job and job["issue"][0] <= ns, "unrequested pixels"
            )
            same(label, "lower" if job["amount"] == 99000 else sku, "pixels")
            if first is None:
                first = ns
            if low is None or ns - last > 100 * MS:
                low = ns
            if ns < end * MS:
                span = max(span, ns - low)
        last = ns
    check(last >= batch["last"] and frames[-1][i][1] == "blank", "observation end")
    return first is not None, span >= 500 * MS, unknown


def paths(scene):
    yield "stage", list(range(8))
    if scene in ("normal", "after", "take", "spent"):
        yield "render", None
    if scene != "normal":
        yield "retry", None


def examine(record, scene, arms, stats, expenses, after):
    sku = {"fee": "OW-F", "stock": "OW-C"}.get(scene, "OW-A")
    same(record["scene"], scene, "scene")
    same(record["arms"], arms, "arm order")
    sale = record["sale"]
    same(sale["state"]["counts"], [2, 2, 0], "start state")
    check(after <= sale["state"]["at"] * MS <= sale["ready"] * MS, "reissue")
    end = (sale["base"] + (2 if scene == "edge" else 30)) * 1000
    received = record["row"]["receivedAt"]
    same(
        record["row"],
        {
            "sku": sku,
            "receivedAt": received,
            "state": "active",
            "cost": 125,
            "hint": {"reviewAt": received},
            "until": end,
        },
        "registration",
    )
    check(sale["ready"] <= received < end - 1000, "issued")
    same(list(sale["catalog"]), list(prices.SKUS), "catalog")
    for fmt in FORMATS:
        _, ends, _ = prices.read(sale, fmt, True)
        same(ends, dict.fromkeys(prices.SKUS, end), "expiry")
        raw = record["raw"][fmt]
        same(
            raw,
            offer.encode(prices.document(sale["catalog"][sku], fmt, True), fmt, "H7"),
            "payload",
        )
        same(
            offer.read(raw, fmt), {"event": "H7", "unit": 96000, "until": end}, "appeal"
        )
    after = received * MS
    result = [Counter() for _ in arms]
    takeover = 0
    for (role, indices), batch in zip(paths(scene), record["rounds"], strict=True):
        same(batch["role"], role, "batch")
        start, last = batch["start"], batch["last"]
        if role == "retry":
            if scene in ("stock", "fee", "price", "lower"):
                change = record["change"]
                same(change["counts"], [2, 2, int(scene == "stock")], "reservation")
                check(after <= change["at"] * MS, "updated")
                after = change["at"] * MS
            if scene in DISABLED:
                new = record["replacement"]
                change = {"state": "revoked"}
                if scene == "replace":
                    when = new["receivedAt"]
                    check(when > received and when <= start // MS, "replacement")
                    change = {"receivedAt": when, "hint": {"reviewAt": when}}
                same(new, {**record["row"], **change}, "change")
            oracle = record["reference"]
            check(
                after <= oracle["start"] < oracle["end"] <= start, "independent oracle"
            )
            bill(oracle, sku, scene, stats, expenses)
            if scene == "take":
                check(oracle["start"] >= takeover * MS, "lease finished")
            if scene == "edge":
                check((end - 900) * MS <= start < end * MS, "late restart")
        check(after <= start < last, "phase order")
        if indices is None:
            indices = [
                i
                for i, (_, m) in enumerate(arms)
                if (m == "queue" if role == "render" else m != "direct")
            ]
        same(list(batch["jobs"]), list(map(str, indices)), "process set")
        for i, (_, method) in enumerate(arms):
            j = batch["jobs"].get(str(i))
            score = result[i]
            if j:
                worker(j, method, role, scene, sku, start, last, end, stats, score)
                takeover = max(takeover, j.get("expires", 0))
            shown, timely, unknown = visibility(batch, i, j, sku, end)
            wrong = shown and (
                scene in NEGATIVE or (scene == "lower" and j["amount"] != 99000)
            )
            score.update(
                exposures=int(shown),
                qualified=int(timely and not wrong),
                wrong=int(wrong),
                unknownFrames=unknown,
            )
        after = batch["frames"][-1][-1][0]
    for score in result:
        score.pop("queries", None)
        score.pop("phpUs", None)
        score.update(
            chances=int(scene not in NEGATIVE),
            hits=int(score["qualified"] > 0),
            duplicates=max(0, score["exposures"] - 1),
        )
    return result, after


def audit(shop, reverse):
    reference.inspect(shop)
    label, raw = shop["lower"]
    pixels = zlib.decompress(base64.b64decode(raw, validate=True))
    same(digest(pixels), label, "lower price template")
    check(len(pixels) == 620 * 170 * 4 and label not in shop["templates"], "palette")
    stats = iter(shop["metrics"])
    same(shop["setup"]["counts"], [2, 2, 0], "preparation")
    after = shop["setup"]["at"] * MS
    expenses = Counter()
    for sku, q in zip(prices.SKUS, shop["baseline"], strict=True):
        check(after <= q["start"], "initial")
        bill(q, sku, "baseline", stats, expenses)
        after = q["end"]
    direction = -1 if reverse else 1
    arms = ARMS[::direction]
    table = {}
    for scene, row in zip(CASES[::direction], shop["scenes"], strict=True):
        scores, after = examine(row, scene, arms, stats, expenses, after)
        table[scene] = dict(zip(arms, scores, strict=True))
    same(list(stats), [], "extra cart")
    same(expenses["requests"], 19, "setup and reference")
    return table


def compute():
    methods = defaultdict(Counter)
    formats = {m: defaultdict(Counter) for m in METHODS}
    scenarios = {s: defaultdict(Counter) for s in CASES}
    for mode in PINS:
        rows = audit(load(mode), mode == "repeat")
        for scene, values in rows.items():
            for (fmt, m), result in values.items():
                methods[m].update(result)
                formats[m][fmt].update(result)
                scenarios[scene][m].update(result)
    return {"inputs": PINS, "totals": methods, "formats": formats, "scenes": scenarios}


if __name__ == "__main__":
    report = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(report, f, indent=2, sort_keys=True)
            f.write("\n")
    same(json.loads(OUT.read_bytes()), report, "expected totals")
    print(json.dumps(report["totals"]))
