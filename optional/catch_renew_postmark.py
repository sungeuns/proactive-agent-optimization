"""Replay the signed delivery lab using only retained, non-identifying fields."""

import base64
import json
import sys
import zlib
from collections import Counter
from statistics import median

from tools import offerwatch_renew_postmark as diag
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_intraday as prior
from . import catch_renew_postmark_capture as capture
from . import catch_renew_postmark_cases as plan
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "d16ed69168c1886f21d653d1004754f77a0c3d5a51c91ba33a4c353f008e0320",
    "repeat": "5a6461bb40d493f50d212e4404d5fb9a2b405710d0d2fdb5b3cfa9063a45573e",
}
OUT = capture.path("first").with_name("catch-renew-postmark.json")
CSV = capture.ROOT / "examples/renew-postmark/observations.csv"
MS = 10**6
SKU = plan.KEY[1]
ARMS = plan.ARMS
ROUTES = dict(
    zip(
        plan.METHODS,
        ("a_queue", "b_ledger", "c_direct", "d_both", "e_latest"),
        strict=True,
    )
)


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    x = json.loads(raw)
    same(x["sources"], capture.sources(), "lab inputs")
    need(x["mode"] == mode)
    return x["shop"]


def delivery(event, packets, arms, record, previous, errors, failures, lag=0):
    need(event["orders"] == [2, 2] and event["end"] >= event["start"])
    saving = event["op"] == "save"
    need(saving or event["op"] == "run")
    if saving:
        same(event["updates"], [record], "hook")
        need(event["start"] <= record[1] <= event["end"] and not event["jobs"])
        same(
            sorted(event["eligible"]), sorted([[arm, SKU] for arm in ARMS]), "eligible"
        )
        pending = [arm for arm in ARMS if arm not in arms]
        need(sorted(j[0] for j in event["pending"]) == sorted(pending))
        for _, sku, due in event["pending"]:
            need(sku == SKU and due % 1000 == 0 and due <= event["end"])
    else:
        need(not event["updates"] and not event["eligible"] and not event["pending"])
        need(len(event["jobs"]) == len(arms))
    need(sorted(a for a, _ in event["workers"]) == sorted(arms))
    for i, ((arm, t), reply) in enumerate(
        zip(event["workers"], event["responses"], strict=True)
    ):
        p = next(packets)
        code = 503 if arm in errors else 204
        need(p["size"] > 1000 and record[1] <= t)
        same(
            p,
            {
                "arm": arm,
                "record": record,
                "received": p["received"],
                "size": p["size"],
                "http": code,
                "end": record[1] + plan.SPAN,
                "prior": previous if arm in ("ledger", "both") else None,
            },
            "delivered",
        )
        failures[arm] = failures[arm] + 1 if code == 503 else 0
        same(reply, [arm, SKU, code, p["size"], reply[4], failures[arm]], "response")
        need(
            event["start"]
            <= t
            <= p["received"]
            <= p["received"] + lag
            <= reply[4]
            <= event["end"]
        )
        if not saving:
            lo, hi, us = event["jobs"][i]
            need(event["start"] <= lo <= t <= reply[4] <= hi <= event["end"] and us > 0)
    return event["end"] * MS


def screen(r, case, ok):
    kind, _ = prior.prev.visible(r, case["frames"], case["start"] * MS, SKU, ok)
    if kind == "unknown":
        return kind, ["", "", "", "unknown"]
    observations = [frame[r["screen"]] for frame in case["frames"]]
    on = [i for i, (_, label) in enumerate(observations) if label == SKU]
    if not on:
        return kind, ["", "", "", "quiet"]
    need(on == list(range(on[0], on[-1] + 1)) and on[-1] + 1 < len(observations))
    return kind, [
        *(observations[i][0] // MS for i in (on[0], on[-1], on[-1] + 1)),
        "shown",
    ]


def lane(case, r, metrics, after, mode):
    method, fmt = r["method"], r["format"]
    scene = case["scene"]
    ok = scene in plan.POSITIVE
    seq, start, _, _ = case["final"]["updates"][0]
    end = start + plan.SPAN
    packets = case["packets"]
    channel = plan.channel(method)
    hit = plan.current(packets, method, seq)
    raw = plan.body(packets, seq, fmt, method)
    previous = plan.current(packets, method, seq - 1)
    seen = bool(previous and previous["http"] == 204)
    high = case["rise"]["updates"][0]
    long = high[2] > plan.LOW and start - high[1] >= plan.D
    need(long == (scene not in ("flash", "already")))
    need(ok == (long and scene not in ("withdraw", "fee", "weak_week")))
    process = case["final"] if channel in ("direct", "both") else case["drain"]
    worker = dict(process["workers"])[channel]
    if raw is None:
        need(
            hit["http"] == 503
            and r["source"] is r["published"] is r["at"] is None
            and not r["woke"]
        )
        should = False
    else:
        need(hit["http"] == 204)
        same(r["source"], [len(raw), sha(raw)], "device input")
        row, periods, minimum = plan.a.decode(raw)
        same(row, plan.KEY + [seq, start, end, 1, plan.LOW], "offer")
        need(minimum == plan.METHODS[method])
        witnessed = seen or method in ("ledger", "both")
        day = plan.a.a.DAY
        intervals = (
            [[high[1] % day, start % day, high[2], 1]]
            if minimum and witnessed and start - high[1] >= minimum
            else []
        )
        same(periods, intervals, "past prices")
        need(max(after, process["end"] * MS) <= r["published"] <= r["at"])
        should = (not minimum or long and witnessed) and scene != "weak_week"
        if (
            r["published"] // MS > end - diag.READY_MS
            or r["at"] // MS > end - diag.READY_MS
            and not r["items"]
        ):
            should = False
    expected = (
        [{"sku": SKU, "revision": seq, "total": 100000, "until": end}] if should else []
    )
    same(r["items"], expected, "MCP")
    cart_at = ""
    claimed = False
    if r["cart"]:
        need(expected and r["woke"] and r["at"] // MS < start + 2550)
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
    if r["issued"]:
        t, done, hint = r["issued"]
        need(
            claimed
            and stop <= t <= done
            and hint > 0
            and t // MS < start + 2550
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
        worker,
        hit["received"],
        hit["http"],
        cart_at,
        *frames,
    ]
    return {
        "csv": ",".join(map(str, row)),
        "scene": scene,
        "method": method,
        "format": fmt,
        "expected": ok,
        "outcome": kind,
        "cart": bool(r["cart"]),
        "accepted": hit["http"] == 204,
        "issued": bool(r["issued"]),
        "bytes": len(raw) if raw else 0,
        "arrivedMs": hit["received"] - start,
        "workerMs": worker - start,
        "via": channel,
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
    costs = []
    failures = Counter()
    seq = 0

    def step(row, packets, amount, after, failed, defer=False, lag=0):
        nonlocal previous, seq
        saved = row["updates"][0]
        seq += 1
        need(
            saved == [seq, saved[1], amount, 1]
            and row["op"] == "save"
            and row["start"] >= after // MS
        )
        end = delivery(
            row,
            packets,
            () if defer else ARMS[2:],
            saved,
            previous,
            failed,
            failures,
            lag,
        )
        before = previous
        previous = saved
        return end, before

    def drain(row, packets, before, after, failed, defer=False, lag=0):
        need(row["op"] == "run" and row["start"] >= after // MS)
        return delivery(
            row,
            packets,
            ARMS if defer else ARMS[:2],
            previous,
            before,
            failed,
            failures,
            lag,
        )

    for n, (case, scene) in enumerate(
        zip(shop["runs"], plan.STEPS[::-1] if repeat else plan.STEPS, strict=True)
    ):
        need(
            case["scene"] == scene
            and len(case["lanes"]) == 10
            and len(case["frames"]) == 166
        )
        packets = iter(case["packets"])
        for r in case["lanes"]:
            need(clock // MS <= r["joined"] <= case["ready"] // MS)
            clock = r["joined"] * MS
        amount = plan.LOW if scene == "already" else plan.HIGH
        errors = plan.fail(scene, True)
        clock, before = step(case["rise"], packets, amount, case["ready"], errors)
        clock = prior.cart(case["proof"], clock, metrics, amount)
        if scene in plan.DRAIN:
            clock = drain(case["earlier"], packets, before, clock, errors)
        else:
            need(case["earlier"] is None)
            same(case["rise"]["pending"], case["final"]["pending"], "coalesced queue")
        errors = plan.fail(scene, False)
        clock, before = step(case["final"], packets, plan.LOW, clock, errors)
        start = case["start"]
        need(
            start == previous[1]
            and start - before[1] >= (100 if scene == "flash" else plan.WAIT)
        )
        need(sha(plan.history(scene, start // plan.a.a.DAY)) == case["history"])
        drain(
            case["drain"],
            packets,
            before,
            max(clock, (start + plan.LAG.get(scene, 0)) * MS),
            errors,
        )
        need(next(packets, None) is None)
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
            records.append(lane(case, r, metrics, clock, mode))
        clock = max(t for t, _ in case["frames"][-1])
        if scene == "fee":
            clock = prior.prev.edited(case["reset"], clock, SKU, False, 1)
    need(next(metrics, None) is None)
    for bench, (defer, lag) in zip(
        shop["cost"], plan.BENCH[::-1] if repeat else plan.BENCH, strict=True
    ):
        need(bench["defer"] == defer and bench["lag"] == lag)
        packets = iter(bench["packets"])
        saved, run = bench["save"], bench["run"]
        clock, before = step(saved, packets, plan.LOW, clock, (), defer, lag)
        clock = drain(run, packets, before, clock, (), defer, lag)
        need(next(packets, None) is None)
        costs.append(
            {
                "mode": mode,
                "allQueued": defer,
                "delayMs": lag,
                "saveMs": saved["end"] - saved["start"],
                "runMs": run["end"] - run["start"],
            }
        )
    return records, costs


def payload():
    rows = []
    costs = []
    extra = []
    jobs = messages = carts = 0
    for mode in PINS:
        shop = read(mode)
        entries, times = audit(shop, mode)
        rows.extend(entries)
        costs.extend(times)
        carts += len(shop["metrics"])
        for case in shop["runs"]:
            packets = case["packets"]
            seq = case["final"]["updates"][0][0]
            messages += len(packets)
            jobs += sum(
                len(case[name]["jobs"]) for name in ("earlier", "drain") if case[name]
            )
            for a, b in (("both", "direct"), ("ledger", "queue")):
                extra.append(
                    plan.current(packets, a, seq)["size"]
                    - plan.current(packets, b, seq)["size"]
                )
    csv = ("\n".join([diag.HEADER] + sorted(r["csv"] for r in rows)) + "\n").encode()
    stats = diag.diagnose(csv)
    summary = {}
    for method in ROUTES:
        group = [r for r in rows if r["method"] == method]
        pos = [r for r in group if r["expected"]]
        summary[method] = {
            "scored": len(group),
            "positive": len(pos),
            "httpSuccess": sum(r["accepted"] for r in pos),
            "outcomes": dict(Counter(r["outcome"] for r in group)),
            "httpMedianMs": median(r["arrivedMs"] for r in group),
            "cartChecks": sum(r["cart"] for r in group),
            "cartPositive": sum(r["cart"] for r in pos),
            "positiveByCase": {
                scene: sum(r["scene"] == scene and r["outcome"] == "shown" for r in pos)
                for scene in plan.POSITIVE
            },
        }
        for fmt in ("html", "json"):
            counts = stats["routes"][ROUTES[method] + "." + fmt]
            need(
                counts["correct"]
                == sum(r["format"] == fmt and r["outcome"] == "shown" for r in pos)
            )
    result = {
        "traces": PINS,
        "csvSha256": sha(csv),
        "jobs": jobs,
        "posts": messages,
        "guestChecks": carts,
        "addedBytes": dict(Counter(map(str, extra))),
        "summary": summary,
        "cost": costs,
        "diagnosis": stats,
    }
    return csv, (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()


def main():
    csv, report = payload()
    if sys.argv[1:] == ["--write"]:
        CSV.parent.mkdir(parents=True, exist_ok=True)
        CSV.write_bytes(csv)
        OUT.write_bytes(report)
    need(csv == CSV.read_bytes() and report == OUT.read_bytes())
    print("Postmark", len(csv.splitlines()) - 1, sha(report))


if __name__ == "__main__":
    main()
