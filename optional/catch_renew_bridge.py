"""Replay the signed delivery lab using only retained, non-identifying fields."""

import base64
import json
import sys
import zlib
from collections import Counter
from statistics import median

from tools import offerwatch_renew_bridge as diag
from tools import offerwatch_renew_bridge_origin as origin
from tools.offerwatch_renew_postmark import READY_MS
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_bridge_capture as capture
from . import catch_renew_bridge_cases as plan
from . import catch_renew_intraday as prior
from .catch_renew_backstop import pending, screen
from .catch_renew_dispatch import need, sha
from .catch_renew_handoff import DEFAULT, delivery, reopen
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "65d5a7e068e040b780cfe1c56cda9850d1119e84cadc7af23edfbd1cd936f6c8",
    "repeat": "69ef651b7e0052380232d1e95df76357fa6e9d2fb7494c13ede083be4897d296",
}
OUT = capture.path("first").with_name("catch-renew-bridge.json")
CSV = capture.ROOT / "examples/renew-bridge/observations.csv"
MS = 10**6
SKU = plan.KEY[1]
ARMS = plan.ARMS
ROUTES = plan.ROUTES


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    x = json.loads(raw)
    same(x["sources"], capture.sources(), "lab inputs")
    need(x["mode"] == mode)
    return x["shop"]


def documents(save, previous, expiry):
    row = save["updates"][0]
    need(row[1] <= save["publish_start"] <= save["publish_end"] <= save["end"])
    pages = {}
    for kind in ("slow", "history"):
        for fmt in plan.FORMATS:
            raw = origin.render(
                row, previous if kind == "history" else None, expiry, fmt
            )
            pages[plan.variant(kind, fmt)] = raw
    same(
        save["publications"],
        {name: [len(raw), sha(raw)] for name, raw in pages.items()},
        "published representations",
    )
    return pages


def samples(case, repeat, high, low):
    """Recompute every allowed HTTP reply, including requests racing the atomic rename."""
    first, stop = case["first"], case["stop"]
    need(case["ready"] < first and first // MS < case["rise"]["updates"][0][1])
    need(stop >= max(x[0] for x in case["frames"][-1]) > case["expiry"] * MS)
    reads = case["reads"]
    need(reads[0][3] // MS < case["rise"]["updates"][0][1])
    last = reads[-1][0]
    need(first + last * plan.FAST * MS < stop)
    need(0 < last < 150 and first + (last + 1) * plan.FAST * MS >= stop)
    schedule = ((j, *item) for j in range(last + 1) for item in plan.tick(j, repeat))
    tags = {}
    events = {}
    previous = 0
    high_seen = False
    for i, (row, slot) in enumerate(zip(reads, schedule, strict=True)):
        j, kind, fmt, at, lo, hi, done, code, size, sent, etag = row
        need((j, kind, fmt) == slot)
        need(max(previous, first + j * plan.FAST * MS) <= at <= lo <= hi <= done)
        previous = done
        key = (kind, fmt)
        need(sent == tags.get(key, ""))
        choices = [None]
        for label, save in (("high", case["rise"]), ("low", case["final"])):
            if lo // MS > save["publish_end"]:
                choices = [label]
            elif hi // MS >= save["publish_start"]:
                choices.append(label)
        possible = {}
        for label in choices:
            if label == "low" and case["scene"] == "stale_feed":
                label = "high" if high_seen else None
            if label is None or plan.block(
                case["scene"], label == "low", hi // MS - case["start"]
            ):
                possible[503, 0, ""] = None
                continue
            raw = (high if label == "high" else low)[plan.variant(kind, fmt)]
            tag = '"' + sha(raw) + '"'
            if tag == sent:
                possible[304, 0, tag] = None
            else:
                possible[200, len(raw), tag] = raw
        need((code, size, etag) in possible)
        raw = possible[code, size, etag]
        if raw:
            tags[key] = etag
            p = origin.parse(raw, fmt)
            if p["record"] == case["rise"]["updates"][0]:
                high_seen = True
            events[i] = p | {
                "arm": "get",
                "http": 200,
                "received": done // MS,
                "size": size,
            }
    return events


def join(case, observations):
    """A shared queue records enqueue order. No device can see the other format."""
    available = {}
    for ix, p in observations.items():
        row = case["reads"][ix]
        available["get", ix] = (row[6], p, row[1], row[2])
    for i, w in enumerate(case["packets"]):
        if w["forward"]:
            available["live", i] = (w["commit"], w["data"], None, None)
    _, done, found = case["scan"]
    if found["guard"]:
        available["scan", 0] = (done, found["guard"], None, None)
    stamp = 0
    events = []
    positions = {"get": -1, "live": -1, "scan": -1}
    for t, source, index in case["journal"]:
        need((source, index) in available and index > positions[source])
        positions[source] = index
        after, p, kind, fmt = available.pop((source, index))
        need(t >= max(stamp, after))
        stamp = t
        if source == "get" and index + 1 < len(case["reads"]):
            need(t <= case["reads"][index + 1][3])
        events.append((source, t, p, kind, fmt, index))
    need(not available)
    return events


def received(case, r, events, after):
    seq = case["final"]["updates"][0][0]
    method, fmt = r["method"], r["format"]
    chosen = plan.stream(method)
    reader = plan.Reader(method, fmt)
    allowed = plan.old.channels("guard")
    posts = [
        w["data"]
        for w in case["packets"]
        if w["data"]["record"][0] == seq
        and w["data"]["arm"] in allowed
        and method in plan.PUSH
    ]
    reads = [x for x in case["reads"] if x[1:3] == [chosen, fmt]]
    need(bool(posts) == (method in plan.PUSH) and bool(reads) == bool(chosen))
    decisions = iter(r["decisions"])
    head = 0
    prime = hit = raw = via = None
    known = False
    first = None
    previous = after
    for stage, t, p, kind, form, index in events:
        if stage == "get":
            if (kind, form) != (chosen, fmt):
                continue
        elif method not in plan.PUSH or p["arm"] not in allowed:
            continue
        n = p["record"][0]
        need(n in (seq - 1, seq))
        decision = next(decisions, None)
        need(decision is not None)
        arm, key, at, status, mode = decision
        need(arm == p["arm"] and n == key and stage == mode and at >= max(t, previous))
        previous = at
        state, body = reader.consume(p, at // MS)
        independent = (
            "duplicate"
            if n == head
            else "older"
            if n < head
            else "expired"
            if at // MS >= p["end"]
            else "new"
        )
        need(status == state == independent)
        if n == seq and first is None:
            if arm == "get":
                worker = case["reads"][index][3] // MS
            else:
                worker = next(
                    dict(x["workers"])[arm]
                    for x in case["drain"]
                    if arm in dict(x["workers"])
                )
            first = (
                worker if worker >= case["start"] else "",
                p["received"],
                p["http"],
            )
        if body:
            if n == seq:
                need(raw is None and r["published"] >= at)
                known = p["prior"] is not None or head == n - 1
                hit, raw, via = p, body, stage
            else:
                prime = r["primed"]
                need(prime and prime[0] == sha(body) and prime[1] >= at)
        head = max(head, n)
    need(next(decisions, None) is None and prime == r["primed"])
    return raw, hit, known, posts, reads, first or ("", "", ""), via


def lane(case, r, metrics, after, mode, events):
    method, fmt = r["method"], r["format"]
    scene = case["scene"]
    ok = scene in plan.POSITIVE
    seq, start, _, _ = case["final"]["updates"][0]
    end = case["expiry"]
    raw, hit, known, posts, reads, first, via = received(case, r, events, after)
    high = case["rise"]["updates"][0]
    long = high[2] > plan.LOW and start - high[1] >= plan.D
    need(long == (scene not in ("flash", "already")))
    need(ok == (long and scene not in ("withdraw", "fee", "weak_week")))
    if raw is None:
        need(r["source"] is r["published"] is r["at"] is None and not r["woke"])
        should = False
    else:
        need(hit["http"] in (200, 204))
        same(r["source"], [len(raw), sha(raw)], "device input")
        row, periods, minimum = plan.a.decode(raw)
        same(row, plan.KEY + [seq, start, end, 1, plan.LOW], "offer")
        need(minimum == plan.D)
        day = plan.a.a.DAY
        intervals = (
            [[high[1] % day, start % day, high[2], 1]]
            if known and minimum and start - high[1] >= minimum
            else []
        )
        same(periods, intervals, "past prices")
        need(max(after, hit["received"] * MS) <= r["published"] <= r["at"])
        should = (not minimum or long and known) and scene != "weak_week"
        if (
            r["published"] // MS > end - READY_MS
            or r["at"] // MS > end - READY_MS
            and not r["items"]
        ):
            should = False
    expected = (
        [{"sku": SKU, "revision": seq, "total": 100000, "until": end}] if should else []
    )
    same(r["items"], expected, "MCP")
    cart_at = ""
    claimed = False
    if scene in ("withdraw", "fee"):
        need(r["cart"] and not r["issued"])
    if r["cart"]:
        need(expected and r["woke"] and r["at"] // MS < end - 1450)
        stop = prior.cart(
            r["cart"], r["at"], metrics, 100000, True, int(scene == "fee")
        )
        revoked = scene == "withdraw"
        same(r["revoked"], {"status": "revoked"} if revoked else None, "consent")
        same(r["again"], [] if revoked else expected, "receipt")
        reason = "revoked" if revoked else "cart" if scene == "fee" else "claimed"
        claimed = reason == "claimed"
        same(
            r["claim"],
            {"status": reason, "items": expected if claimed else []},
            "claim",
        )
        same(r["end"], expected if scene == "fee" else [], "consumption")
        if scene != "fee":
            cart_at = stop // MS
    else:
        need(all(r[k] is None for k in ("again", "revoked", "claim", "end")))
    if claimed:
        same(r["replay"], {"status": "consumed", "items": []}, "daily cap")
    else:
        need(r["replay"] is None)
    if r["issued"]:
        t, done, hint = r["issued"]
        need(
            claimed
            and stop <= t <= done
            and hint > 0
            and t // MS < end - 1450
            and r["timeout"] == duration(end, t // MS)
        )
    else:
        need(r["timeout"] is None)
    kind, frames = screen(r, case, ok)
    row = [
        mode + "." + scene,
        ROUTES[method] + "." + fmt,
        int(ok),
        start,
        end,
        *first,
        cart_at,
        *frames,
        len(posts),
        len(reads),
        sum(x[8] for x in reads),
    ]
    return {
        "csv": ",".join(map(str, row)),
        "case": mode + "." + scene,
        "method": method,
        "format": fmt,
        "expected": ok,
        "outcome": kind,
        "matchedPrice": known,
        "via": via,
        "cart": bool(r["cart"]),
        "issued": bool(r["issued"]),
        "posts": len(posts),
        "gets": len(reads),
        "early503": sum(
            x[7] == 503 and x[5] // MS < case["rise"]["publish_start"] for x in reads
        ),
        "bytes": sum(x[8] for x in reads),
        "webhookBytes": sum(p["size"] for p in posts),
        "duplicates": sum(x[3] == "duplicate" and x[1] == seq for x in r["decisions"]),
        "shownMs": frames[0] - start if kind == "shown" else None,
        "codeCounts": dict(Counter(str(x[7]) for x in reads)),
    }


def audit(shop, mode):
    repeat = mode == "repeat"
    prior.prev.wc.validate_install(shop)
    need(
        list(shop["catalog"]) == prior.prev.ITEMS
        and len(set(shop["catalog"].values())) == 12
    )
    need(set(shop["images"]) == set(prior.prev.ITEMS) | {"blank"})
    pixels = {}
    for name, v in shop["images"].items():
        data = zlib.decompress(base64.b64decode(v, validate=True))
        need(len(data) == 620 * 170 * 4)
        pixels[sha(data)] = name
    need(len(pixels) == 13 and pixels == shop["templates"])
    clock = shop["public"]["at"] * MS
    metrics = iter(shop["metrics"])

    reg = shop["registration"]
    need(sorted(shop["pings"]) == sorted(ARMS))
    same(reg["registration"], {key: [201, "wp_api_v3"] for key in ARMS}, "registration")
    need(reg["orders"] == [2, 2] and not reg["pending"] and clock <= reg["start"] * MS)
    clock = reg["end"] * MS
    previous = None
    records = []

    failures = Counter()
    known = set()

    def saved(event, amount, after, op="save"):
        nonlocal previous
        seq = previous[0] + 1 if previous else 1
        (record,) = event["updates"]
        need(
            event["op"] == op
            and event["start"] >= after // MS
            and event["start"] <= record[1] <= event["end"]
        )
        same(record, [seq, record[1], amount, 1], "saved revision")
        need(not event["responses"] and not event["workers"] and not event["jobs"])
        same(
            sorted(event["eligible"]),
            sorted([[arm, SKU] for arm in DEFAULT]),
            "registered jobs",
        )
        tasks = pending(event)
        need(set(tasks) == set(DEFAULT))
        before = previous
        previous = record
        return event["end"] * MS, before, tasks

    for n, (case, scene) in enumerate(
        zip(shop["runs"], plan.STEPS[::-1] if repeat else plan.STEPS, strict=True)
    ):
        need(case["scene"] == scene and len(case["lanes"]) == 10)
        start, end = case["start"], case["expiry"]
        need(end % 1000 == 0 and 3800 <= end - start <= 5000)
        packets = iter(case["packets"])
        for r in case["lanes"]:
            need(clock // MS <= r["joined"] <= case["ready"] // MS)
            clock = r["joined"] * MS
        amount = plan.LOW if scene == "already" else plan.HIGH
        rise, final = case["rise"], case["final"]
        clock, before, tasks = saved(rise, amount, case["ready"])
        same(
            rise["state"], [amount - 4000, amount - 4000, 0, 0, False], "initial price"
        )
        high = documents(rise, before, previous[1] + 4000)
        need(rise["price_at_hook"] == amount - 4000 and not rise["schedule"])
        clock = prior.cart(case["proof"], clock, metrics, amount)
        if scene not in plan.COALESCED:
            row = case["earlier"]
            need(row["start"] >= clock // MS)
            clock = delivery(
                row,
                packets,
                DEFAULT,
                previous,
                before,
                "normal",
                failures,
                tasks,
                0,
            )
            need(not tasks)
        else:
            need(case["earlier"] is None)
            same(tasks, pending(final), "coalesced")
        clock, before, tasks = saved(final, plan.LOW, clock)
        same(final["state"], [96000, 101000, 96000, end, True], "live sale")
        need(final["price_at_hook"] == 96000)
        need(
            start == previous[1]
            and start - before[1] >= (100 if scene == "flash" else plan.WAIT)
        )
        need(sha(plan.history(scene, start // plan.a.a.DAY)) == case["history"])
        (sale_job,) = final["schedule"]
        need(sale_job[0] > 0 and sale_job[1] == end)
        low = documents(final, before, end)
        events = join(case, samples(case, repeat, high, low))
        scheduled = clock
        for row, (check, target) in zip(
            case["drain"], plan.schedule(scene, start, end), strict=True
        ):
            need(row["start"] >= max(scheduled // MS, target))
            if check:
                need((row["guard"][2] >= end - 1450) == (scene == "shared_delay"))
            same(row["schedule"], [sale_job], "sale deadline")
            scheduled = delivery(
                row,
                packets,
                ("queue",),
                previous,
                before,
                plan.fault(scene),
                failures,
                tasks,
                end,
                check,
            )
        reopen(case)
        need(not tasks and next(packets, None) is None)
        clock = prior.cart(case["fresh"], clock, metrics, plan.LOW)
        if scene == "fee":
            clock = prior.prev.edited(case["edit"], clock, SKU, True, 1)
        else:
            need(case["edit"] is case["reset"] is None)
        for i, r in enumerate(case["lanes"]):
            need(
                (i, *plan.order(n, i, repeat))
                == (r["screen"], r["format"], r["method"])
            )
            records.append(lane(case, r, metrics, clock, mode, events))
        clock = max(scheduled, max(t for t, _ in case["frames"][-1]))
        if scene == "fee":
            clock = prior.prev.edited(case["reset"], clock, SKU, False, 1)
        expiry = case["expired"]
        need(expiry["start"] >= end and not expiry["schedule"])
        same(expiry["expired"], sale_job, "same native sale job")
        clock, before, tasks = saved(expiry, plan.HIGH, clock, "expire")
        documents(expiry, before, previous[1] + 4000)
        state = expiry["state"]
        need(state[0] in (96000, 101000) and state[1:4] == [101000, 96000, end])
        need(expiry["price_at_hook"] in (96000, 101000))
        total = case["at_end"][2]["bill"]["total"]
        need(total in (plan.LOW, plan.HIGH))
        clock = prior.cart(case["at_end"], clock, metrics, total)
        clock = prior.cart(
            case["restored"], max((end + 1050) * MS, clock), metrics, plan.HIGH
        )
        need(case["cleanup"]["start"] >= clock // MS)
        tail = iter(case["tail"])
        clock = delivery(
            case["cleanup"],
            tail,
            DEFAULT,
            previous,
            before,
            "normal",
            failures,
            tasks,
            end,
        )
        need(not tasks and next(tail, None) is None)
        ids = [sale_job[0]] + [
            j[1]
            for x in [case["earlier"], *case["drain"], case["cleanup"]]
            if x
            for j in x["jobs"]
        ]
        need(len(ids) == len(set(ids)) and not known.intersection(ids))
        known.update(ids)
    need(next(metrics, None) is None)
    return records


def summary(rows):
    group = {}
    for method, key in ROUTES.items():
        for fmt in diag.FORMATS:
            part = [r for r in rows if (r["method"], r["format"]) == (method, fmt)]
            lag = [r["shownMs"] for r in part if r["shownMs"] is not None]
            codes = Counter()
            for r in part:
                codes.update(r["codeCounts"])
            counts = Counter(r["outcome"] for r in part)
            success = [r for r in part if r["outcome"] == "shown"]
            group[key + "." + fmt] = {
                **{
                    x: sum(r[x] for r in part)
                    for x in (
                        "posts",
                        "gets",
                        "early503",
                        "bytes",
                        "webhookBytes",
                        "duplicates",
                        "cart",
                        "issued",
                    )
                },
                "responses": dict(codes),
                "outcomes": dict(counts),
                "via": dict(Counter(r["via"] for r in success)),
                "medianShownMs": median(lag) if lag else None,
                "worstShownMs": max(lag, default=None),
                "missed": [
                    r["case"] for r in part if r["outcome"] in ("miss", "short")
                ],
                "indeterminate": [
                    r["case"]
                    for r in part
                    if r["expected"]
                    and r["outcome"] in ("unknown", "multiple", "unfinished")
                ],
                "indeterminateNegative": [
                    r["case"]
                    for r in part
                    if not r["expected"]
                    and r["outcome"] in ("unknown", "multiple", "unfinished")
                ],
            }
    return group


def compare(rows, first, second):
    """Use only jointly readable displays. Secondary timing is paired on double hits."""

    def take(key):
        return {
            r["case"]: r
            for r in rows
            if r["expected"] and (r["method"], r["format"]) == key
        }

    left, right = take(first), take(second)
    need(left and left.keys() == right.keys())
    counts = Counter()
    times = []
    for name, r in left.items():
        a, b = r["outcome"], right[name]["outcome"]
        if {a, b} - {"miss", "short", "shown"}:
            counts["unknown"] += 1
        elif a == b == "shown":
            counts["both"] += 1
            times.append(right[name]["shownMs"] - r["shownMs"])
        elif a == "shown":
            counts["lost"] += 1
        elif b == "shown":
            counts["gained"] += 1
        else:
            counts["neither"] += 1
    return {
        **{n: counts[n] for n in ("unknown", "both", "lost", "gained", "neither")},
        "medianChangeMs": median(times) if times else None,
    }


def payload():
    rows = []
    cases = []
    checks = 0
    for mode in PINS:
        shop = read(mode)
        rows.extend(audit(shop, mode))
        checks += len(shop["metrics"])
        for c in shop["runs"]:
            cases.append(
                {
                    "name": mode + "." + c["scene"],
                    "windowMs": c["expiry"] - c["start"],
                    "lastPrice": c["restored"][2]["bill"]["total"],
                    "afterEndPrice": c["at_end"][2]["bill"]["total"],
                    "replaySuppressed": sum(bool(r["replay"]) for r in c["lanes"]),
                    "largestStartLagUs": max(
                        (x[3] - c["first"] - x[0] * plan.FAST * MS) // 1000
                        for x in c["reads"]
                    ),
                    "totalGet": len(c["reads"]),
                    "postCount": len(c["packets"]) + len(c["tail"]),
                    "activeMs": (c["stop"] - c["first"]) // MS,
                }
            )
    csv = ("\n".join([diag.HEADER] + sorted(r["csv"] for r in rows)) + "\n").encode()
    trials = {fmt: diag.evaluate(csv, fmt) for fmt in diag.FORMATS}
    stats = summary(rows)
    for report in trials.values():
        for key, counts in report["routes"].items():
            record = stats[key]
            need(counts["correct"] == record["outcomes"].get("shown", 0))
            need(
                counts["unknown"] == len(record["indeterminate"])
                and counts["negative_unknown"] == len(record["indeterminateNegative"])
                and counts["missed"] == len(record["missed"])
            )
            need(
                counts["posts"] == record["posts"]
                and counts["gets"] == record["gets"]
                and counts["get_bytes"] == record["bytes"]
            )
    data = {
        "formats": {k: compare(rows, (k, "html"), (k, "json")) for k in ROUTES},
        "methods": {
            fmt: {
                a + "_" + b: compare(rows, (a, fmt), (b, fmt))
                for a, b in (
                    ("guard", "bridge"),
                    ("slow", "history"),
                    ("fast", "slow"),
                    ("fast", "history"),
                    ("history", "bridge"),
                )
            }
            for fmt in diag.FORMATS
        },
        "traces": PINS,
        "csvSha256": sha(csv),
        "checks": checks,
        "cases": cases,
        "summary": stats,
        "evaluation": trials,
    }
    return csv, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


def main():
    csv, report = payload()
    if sys.argv[1:] == ["--write"]:
        CSV.parent.mkdir(parents=True, exist_ok=True)
        CSV.write_bytes(csv)
        OUT.write_bytes(report)
    need(csv == CSV.read_bytes() and report == OUT.read_bytes())
    print("Bridge", len(csv.splitlines()) - 1, sha(report))


if __name__ == "__main__":
    main()
