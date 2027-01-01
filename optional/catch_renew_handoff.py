"""Replay the signed delivery lab using only retained, non-identifying fields."""

import base64
import json
import sys
import zlib
from collections import Counter
from statistics import median

from tools import offerwatch_renew_handoff as diag
from tools.offerwatch_renew_postmark import READY_MS
from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_handoff_capture as capture
from . import catch_renew_handoff_cases as plan
from . import catch_renew_intraday as prior
from .catch_renew_backstop import pending, screen
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "0c4437c5943aae300ca6522d380aafdc70cea1a06b13a8070b662b67e340cc79",
    "repeat": "5cecd6c9f0db7ca3e96297f0e5e91ef7da72084f190a8654e7c6dc7e708eab96",
}
OUT = capture.path("first").with_name("catch-renew-handoff.json")
CSV = capture.ROOT / "examples/renew-handoff/observations.csv"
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


DEFAULT = ("queue", "ledger")


def delivery(
    event, packets, arms, record, previous, scene, failures, tasks, sale_to, check=False
):
    seq = record[0]
    extra = {}
    if check:
        slow = scene in ("no_start", "no_start_commit")
        current, seen, at = event["guard"]
        need(current == seq and seen == (seq - 1 if slow else seq))
        need(event["start"] <= at <= event["end"])
        if slow:
            task = event["extra"]["direct"]
            need(task > 0 and "direct" not in tasks)
            extra["direct"] = task
            tasks["direct"] = (task, at // 1000 * 1000)
        arms = tuple(k for k in tasks if k != "queue")
    else:
        need("guard" not in event)
    need(("queue" in arms) == ("ack" in event))
    need(event["op"] == "run" and not event["updates"] and not event["eligible"])
    need(len(event["jobs"]) == len(arms))
    need(sorted(a for a, _ in event["workers"]) == sorted(arms))
    last = event["start"]
    for job, (arm, t), reply in zip(
        event["jobs"], event["workers"], event["responses"], strict=True
    ):
        entry = next(packets)
        p = entry["data"]
        problem = plan.behavior(scene, arm)
        code = 503 if problem == "reject" else 204
        saved = problem not in ("reject", "no_record", "stale", "false_ack")
        commit = entry["commit"]
        if saved:
            need(
                type(commit) is int
                and p["received"] * MS <= commit < (reply[4] + 1) * MS
            )
        else:
            need(commit is None)
        ack = ""
        if problem == "stale":
            ack = f"{SKU}.{seq - 1}"
        elif problem == "false_ack" or (saved and problem != "missing_header"):
            ack = f"{SKU}.{seq}"
        need(
            entry["forward"] is (saved and problem != "silent") and entry["ack"] == ack
        )
        if arm == "queue":
            same(event["ack"], [code, ack, seq], "returned receipt")
            if code != 204 or ack != f"{SKU}.{seq}":
                task, due = pending(event)["both"]
                need("both" not in tasks and due >= reply[4] // 1000 * 1000)
                extra["both"] = task
                tasks["both"] = (task, due)
        need(p["size"] > 1000 and record[1] <= t)
        expiry = sale_to if sale_to > record[1] else record[1] + 4000
        same(
            p,
            {
                "arm": arm,
                "record": record,
                "received": p["received"],
                "size": p["size"],
                "http": code,
                "end": expiry,
                "prior": previous,
                "sale_to": sale_to,
            },
            "delivered",
        )
        failures[arm] = failures[arm] + 1 if code == 503 else 0
        same(reply, [arm, SKU, code, p["size"], reply[4], failures[arm]], "response")
        key, tid, lo, hi, us = job
        need(
            arm in tasks and key == arm and tid == tasks[arm][0] and lo >= tasks[arm][1]
        )
        tasks.pop(arm)
        need(
            last <= lo <= t <= p["received"] <= reply[4] <= hi <= event["end"]
            and us > 0
        )
        last = hi
    same(event.get("extra", {}), extra, "additional jobs")
    same(pending(event), tasks, "remaining jobs")
    return event["end"] * MS


def reopen(case):
    start, end, found = case["scan"]
    need((case["start"] + plan.SCAN) * MS <= start <= end < case["expiry"] * MS)
    for ev, (_, at) in zip(
        case["drain"],
        plan.schedule(case["scene"], case["start"], case["expiry"]),
        strict=True,
    ):
        if at > case["start"] + plan.SCAN:
            need(ev["start"] >= end // MS)
        else:
            need(ev["end"] <= start // MS)
    expected = {}
    for method in ("reopen", "guard"):
        saved = [
            w["data"]
            for w in case["packets"]
            if w["commit"]
            and w["commit"] <= start
            and w["data"]["arm"] in plan.channels(method)
        ]
        expected[method] = min(
            saved, key=lambda p: (-p["record"][0], p["received"]), default=None
        )
    same(found, expected, "separate read-only process")


def received(case, r, after):
    method = r["method"]
    seq = case["final"]["updates"][0][0]
    events = []
    current = []
    for w in case["packets"]:
        p = w["data"]
        if p["arm"] not in plan.channels(method):
            continue
        if p["record"][0] == seq:
            current.append(p)
        if w["forward"]:
            events.append(
                (w["commit"], "before" if p["record"][0] < seq else "live", p)
            )
    _, done, found = case["scan"]
    if found.get(method):
        events.append((done, "scan", found[method]))
    reader = plan.Reader(method, r["format"])
    stamp = head = 0
    prime = source = hit = None
    for (available, stage, p), decision in zip(
        sorted(events, key=lambda e: e[0]), r["decisions"], strict=True
    ):
        number = p["record"][0]
        arm, key, t, state, actual = decision
        need(
            actual == stage
            and arm == p["arm"]
            and key == number
            and t >= max(stamp, available)
        )
        if stage != "before":
            need(t >= after)
        else:
            need(number + 1 == seq and t // MS <= case["final"]["start"])
        stamp = t
        independent = (
            "duplicate"
            if key == head
            else "older"
            if key < head
            else "expired"
            if t // MS >= p["end"]
            else "new"
        )
        head = max(head, key)
        status, raw = reader.consume(p, t // MS)
        need(independent == state == status)
        if not raw:
            continue
        if number == seq:
            need(source is None and r["published"] >= t)
            source, hit = raw, p
        else:
            prime = r["primed"]
            need(
                stage == "before"
                and prime
                and t <= prime[1]
                and prime[0] == sha(raw)
                and prime[1] // MS <= case["final"]["start"]
            )
    need(prime == r["primed"] and 1 <= len(current) <= 2)
    return source, hit or current[0], current


def lane(case, r, metrics, after, mode):
    method, fmt = r["method"], r["format"]
    scene = case["scene"]
    ok = scene in plan.POSITIVE
    seq, start, _, _ = case["final"]["updates"][0]
    end = case["expiry"]
    raw, hit, current = received(case, r, after)
    first = current[0]
    channel = first["arm"]
    high = case["rise"]["updates"][0]
    long = high[2] > plan.LOW and start - high[1] >= plan.D
    need(long == (scene not in ("flash", "already")))
    need(ok == (long and scene not in ("withdraw", "fee", "weak_week")))
    process = next(x for x in case["drain"] if channel in dict(x["workers"]))
    worker = dict(process["workers"])[channel]
    if raw is None:
        need(r["source"] is r["published"] is r["at"] is None and not r["woke"])
        should = False
    else:
        need(hit["http"] == 204)
        same(r["source"], [len(raw), sha(raw)], "device input")
        row, periods, minimum = plan.a.decode(raw)
        same(row, plan.KEY + [seq, start, end, 1, plan.LOW], "offer")
        need(minimum == plan.D)
        day = plan.a.a.DAY
        intervals = (
            [[high[1] % day, start % day, high[2], 1]]
            if minimum and start - high[1] >= minimum
            else []
        )
        same(periods, intervals, "past prices")
        need(max(after, hit["received"] * MS) <= r["published"] <= r["at"])
        should = (not minimum or long) and scene != "weak_week"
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
        worker,
        first["received"],
        first["http"],
        cart_at,
        *frames,
        len(current),
    ]
    return {
        "csv": ",".join(map(str, row)),
        "scene": scene,
        "method": method,
        "format": fmt,
        "expected": ok,
        "outcome": kind,
        "cart": bool(r["cart"]),
        "accepted": first["http"] == 204,
        "rescued503": first["http"] == 503 and raw is not None,
        "block": r["claim"]["status"] if scene in ("withdraw", "fee") else None,
        "issued": bool(r["issued"]),
        "bytes": len(raw) if raw else 0,
        "arrivedMs": first["received"] - start,
        "workerMs": worker - start,
        "via": hit["arm"],
        "forwarded": raw is not None,
        "posts": len(current),
        "webhookBytes": sum(p["size"] for p in current),
        "duplicates": sum(x[3] == "duplicate" and x[1] == seq for x in r["decisions"]),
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
                scene,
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
            records.append(lane(case, r, metrics, clock, mode))
        clock = max(scheduled, max(t for t, _ in case["frames"][-1]))
        if scene == "fee":
            clock = prior.prev.edited(case["reset"], clock, SKU, False, 1)
        expiry = case["expired"]
        need(expiry["start"] >= end and not expiry["schedule"])
        same(expiry["expired"], sale_job, "same native sale job")
        clock, before, tasks = saved(expiry, plan.HIGH, clock, "expire")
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


def payload():
    rows = []
    cases = []
    checks = 0
    for mode in PINS:
        shop = read(mode)
        rows.extend(audit(shop, mode))
        checks += len(shop["metrics"])
        for c in shop["runs"]:
            seq, start = c["final"]["updates"][0][:2]
            end = c["expiry"]
            at = c["at_end"]
            current = [w["data"] for w in c["packets"] if w["data"]["record"][0] == seq]
            cases.append(
                {
                    "name": mode + "." + c["scene"],
                    "windowMs": end - start,
                    "scanAtMs": c["scan"][0] // MS - start,
                    "scanDurationUs": (c["scan"][1] - c["scan"][0]) // 1000,
                    "guardAtMs": next(
                        row["guard"][2] for row in c["drain"] if "guard" in row
                    )
                    - start,
                    "commitCount": sum(
                        w["commit"] is not None and w["data"]["record"][0] == seq
                        for w in c["packets"]
                    ),
                    "saveMs": c["final"]["end"] - c["final"]["start"],
                    "hookPriceAtEnd": c["expired"]["price_at_hook"],
                    "cartAtEnd": at[2]["bill"]["total"],
                    "firstCartLagMs": at[1] // MS - end,
                    "nextCartLagMs": c["restored"][1] // MS - end,
                    "cartAfter": c["restored"][2]["bill"]["total"],
                    "posts": len(c["packets"]),
                    "closurePosts": len(c["tail"]),
                    "messageBytes": {p["arm"]: p["size"] for p in current},
                    "duplicateDecisions": sum(
                        x[3] == "duplicate" and x[1] == seq
                        for r in c["lanes"]
                        for x in r["decisions"]
                    ),
                    "replaySuppressed": sum(bool(r["replay"]) for r in c["lanes"]),
                }
            )
    csv = ("\n".join([diag.HEADER] + sorted(r["csv"] for r in rows)) + "\n").encode()
    trials = {fmt: diag.evaluate(csv, fmt) for fmt in diag.FORMATS}
    stats = {}
    for name, key in ROUTES.items():
        group = [r for r in rows if r["method"] == name]
        positive = [r for r in group if r["expected"]]
        stats[key] = {
            "positive": len(positive),
            "negative": len(group) - len(positive),
            "outcomes": dict(Counter(r["outcome"] for r in group)),
            "firstReceiptMs": median(r["arrivedMs"] for r in group),
            "rescued503": sum(r["rescued503"] for r in positive),
            "blocked": dict(Counter(r["block"] for r in group if r["block"])),
            "cartChecks": sum(r["cart"] for r in group),
            "published": sum(r["forwarded"] for r in positive),
            "duplicateDecisions": sum(r["duplicates"] for r in group),
            "finalPostsPerFormat": sum(
                r["posts"] for r in group if r["format"] == "html"
            ),
            "finalBytesPerFormat": sum(
                r["webhookBytes"] for r in group if r["format"] == "html"
            ),
            "issued": sum(r["issued"] for r in group),
            "accepted": sum(r["accepted"] for r in positive),
            "displayByCase": {
                scene: sum(
                    r["scene"] == scene and r["outcome"] == "shown" for r in positive
                )
                for scene in plan.POSITIVE
            },
        }
        for fmt in ("html", "json"):
            need(
                trials[fmt]["routes"][key + "." + fmt]["correct"]
                == sum(r["format"] == fmt and r["outcome"] == "shown" for r in positive)
            )
    data = {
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
    print("Handoff", len(csv.splitlines()) - 1, sha(report))


if __name__ == "__main__":
    main()
