"""Replay each public read, device transfer, price decision and visible frame."""

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime

from tools import offerwatch_renew_freshgroup as fg

from . import catch_renew_changepass as old
from . import catch_renew_freshgroup_capture as capture
from . import catch_renew_freshgroup_cases as plan
from .catch_renew_changepass import KEYS, MS, check, digest, same, wave

PINS = {
    "first": "7401c5f5afb7e6f094dd963c7c389a14de3ddd2c09dc70e8d27b4ce9330be84c",
    "repeat": "d693e6f5c95f06d091a345f7deb237b7c7e01ef2bff984cda848f9bc8f747e23",
}
OUT = capture.path("first").with_name("catch-renew-freshgroup.json")


def load(mode):
    raw = capture.path(mode).read_bytes()
    same(digest(raw), PINS[mode], "capture")
    doc = json.loads(raw)
    same(doc["sources"], capture.sources(), "harness")
    same(doc["mode"], mode, "installation")
    return doc["shop"]


def catalog(page, scene):
    # The inherited shop computes validThrough from a future anchor. These
    # trials start at each actual request wave, never at that anchor.
    anchor = page["base"] * 1000
    expiry = anchor + 30000
    state = page["state"]
    same(state["counts"], [2, 2, int(scene == "risk")], "initial holds")
    check(
        0 < anchor - state["at"] <= 3000 and state["at"] <= page["ready"] < expiry,
        "catalog chronology",
    )
    same(list(page["catalog"]), KEYS, "product scope")
    for k, r in page["catalog"].items():
        off = r["offer"]
        when = datetime.fromisoformat(off["validThrough"].replace("Z", "+00:00"))
        check(
            when.tzinfo
            and when.timestamp() * 1000 == r["until"] == expiry
            and int(off["price"]) == r["unit"] == wave.unit(k),
            "expiry and unit",
        )
    return expiry


def benchmark(shop, rep, stats):
    refs = defaultdict(Counter)
    wave.probe(shop["warm"], ("cart", ["OW-A"]), "warm", stats, refs["warm"])
    prev = shop["warm"]["end"]
    step = -1 if rep else 1
    same(list(shop["bench"]), ["plain", "risk"][::step], "references")
    for scene, b in shop["bench"].items():
        expiry = catalog(b["sale"], scene)
        check(
            prev
            <= b["sale"]["state"]["at"] * MS
            <= b["sale"]["ready"] * MS
            <= b["full"]["start"],
            "sale",
        )
        keys = KEYS[::step]
        quotes = wave.probe(b["full"], ("full", keys), scene, stats, refs["full"])
        prev = b["full"]["end"]
        for k, q in zip(keys, b["carts"], strict=True):
            check(prev <= q["start"] < q["end"] < expiry * MS, "reference time")
            totals = wave.probe(q, ("cart", [k]), scene, stats, refs["cart"])
            same(totals[k], quotes[k], "cart equivalence")
            prev = q["end"]
    return refs, prev


def prices(rev):
    values = old.rows("risk" if rev == 5 else "quiet")
    if 2 <= rev <= 4:
        values["OW-08"][0] = 95000 + rev - 1
    return values


def totals(rev):
    return tuple(
        u + s + f if stock > held else None
        for u, s, f, stock, held in prices(rev).values()
    )


def origin(q, method, rev, stats, c, start):
    data = old.request(q, method, stats, c, start)
    at = data["at"]
    check(type(at) is int and q["start"] // MS <= at <= q["end"] // MS, "store clock")
    if method == "full":
        same(list(data["rows"]), KEYS, "public order")
        same(
            data,
            {
                "quantity": 1,
                "currency": "KRW",
                "zone": "04524",
                "at": at,
                "rows": prices(rev),
            },
            "public charges",
        )
        c.update(items=64, reads=1)
    else:
        same(data, {"revision": rev, "at": at}, "publication")
        c[method] += 1
    return at


def sources(w, market, scene, method, rev, final, stats, c):
    full = {}
    used = 0
    previous_at = 0
    retry = scene == "lost" and final
    for q in w["events"]:
        kind = q["policy"]
        check(
            kind == "full" or (kind == "proof" and method == "proof" and final),
            "unexpected read",
        )
        observed = 1 if kind == "proof" and scene == "silent" else rev
        at = origin(q, kind, observed, stats, c, w["start"])
        check(previous_at <= at and q["end"] <= w["finish"], "backend sequence")
        previous_at = at
        if q.get("discarded"):
            check(retry and used == 0 and kind == "full", "lost answer")
            c["lost"] += 1
            continue
        if kind == "proof" and observed == 5:
            continue
        check(q["start"] not in full, "duplicate read")
        full[q["start"]] = (q["end"], fg.Quote(market, observed, at, totals(observed)))
        used += 1
    same(
        sum(int(q.get("discarded", False)) for q in w["events"]), int(retry), "retried"
    )
    if retry:
        check(
            any(q["start"] >= w["events"][0]["end"] for q in w["events"][1:]), "repair"
        )
    if method == "proof" and final:
        same(
            sum(q["policy"] == "proof" for q in w["events"]), len(full), "head overhead"
        )
    return full


def display(w, answers, sent, c):
    # NS() is sampled BEFORE each screen read. The next screen's start
    # bounds its completion, even if the OS switches threads in between.
    frames = [[sample.copy() for sample in row] for row in w["frames"]]
    start = w["start"]
    conservative = 0
    for i, code in enumerate(plan.FACES):
        issued = sent.get(code)
        low = last = None
        longest = 0
        for n, row in enumerate(frames):
            ns, pixel = row[i]
            high = (
                row[i + 1][0]
                if i < 7
                else frames[n + 1][0][0]
                if n + 1 < len(frames)
                else w["finish"]
            )
            check(ns <= high, "observation bound")
            if pixel == code:
                check(issued is not None and issued[0] <= high, "unsolicited")
                if ns < issued[0]:
                    c["straddled"] += 1
                    row[i][1] = "unknown"
                    pixel = "unknown"
            if pixel != code or high >= start + 1350 * MS:
                low = None
                continue
            if low is None or high - last > 100 * MS:
                low = high
            last = ns
            longest = max(longest, ns - low)
        valid = wave.truth("risk", code)
        conservative += int(
            valid is not None and valid <= 100000 and longest >= 500 * MS
        )
    old.visible({**w, "frames": frames, "answers": answers, "sent": sent}, "risk", c)
    same(c["timely"], conservative, "conservative display time")


def inspect_wave(w, market, scene, method, rev, final, ids, devices, stats):
    start = w["start"]
    c = Counter(waves=1)
    full = sources(w, market, scene, method, rev, final, stats, c)
    shared = defaultdict(list)
    compact = method not in ("alone", "shared")
    expected = totals(rev)
    sent = {}
    answers = {}
    active = final and scene == "burst"
    ready = 0
    for i, r in zip(ids, w["clients"], strict=True):
        (
            who,
            begin,
            accept,
            join,
            ref,
            have,
            served,
            done,
            up,
            down,
            body,
            at,
            v,
            tag,
            kind,
            notice,
        ) = r
        same(who, i, "device")
        check(
            start <= begin <= accept <= join <= have <= served <= done <= w["finish"],
            "two hops",
        )
        previous = devices.get(i)
        check((previous is not None) == final, "prior approval")
        if ref == 0:
            check(final and method == "ttl", "unsourced")
            quote = max(devices.values(), key=lambda d: d.at)
            c["cached"] += 1
        else:
            check(ref in full, "read reference")
            end, quote = full[ref]
            check(end <= have, "early return")
            shared[ref].append((join, have, previous.revision if previous else 0))
        same([at, v, tag], [quote.at, quote.revision, quote.tag()], "public version")
        payload = fg.payload(quote, previous, compact=compact)
        frame = fg.unpack(payload)
        same(kind, frame[3], "encoding")
        same(
            [up, down, body],
            [
                len(plan.request(previous.revision if previous and compact else 0)),
                len(plan.headers(len(payload))) + len(payload),
                len(payload),
            ],
            "device wire",
        )
        actual = fg.receive(market, payload, previous, now=done // MS)
        check(quote == actual, "reconstruction")
        if not final:
            devices[i] = actual
        c.update(
            deviceRequests=1,
            deviceBytes=up + down,
            deviceBody=body,
            deviceUs=(done - begin) // 1000,
            encodeUs=(served - have) // 1000,
        )
        c["send" + kind.title()] += 1
        ready = max(ready, done)
        timely = done < start + 700 * MS
        c["within700"] += int(timely)
        c["correctGroups"] += int(actual.totals == expected)
        for price, true in zip(actual.totals, expected, strict=True):
            good = true is not None and true <= 100000
            yes = price is not None and price <= 100000
            c["decisions"] += 1
            c["eligible"] += int(good)
            c["right"] += int(true == price)
            c["caught"] += int(timely and good and price == true)
            c["wrong"] += int(timely and yes and price != true)
        if active and i < 8:
            sku = plan.focus(i)
            price = actual.totals[KEYS.index(sku)]
            answers[sku] = [done, price]
            if notice is not None:
                a, hint, b = notice
                sent[sku] = [a, b, hint]
            elif price is not None and price <= 100000:
                check(done >= start + 699 * MS, "omitted display")
        else:
            same(notice, None, "unrequested display")
    same(sorted(shared), sorted(full), "orphan source")
    for ref, clients in shared.items():
        check(min(a for a, _, _ in clients) <= ref, "source before owner")
        check(
            max(a for a, _, _ in clients) <= min(b for _, b, _ in clients),
            "non-overlapping clients",
        )
        if method == "alone":
            same(len(clients), 1, "independent reads")
        if method == "keyed":
            same(len({k for _, _, k in clients}), 1, "different editions")
    c["waveUs"] += (ready - start) // 1000
    if active:
        display(w, answers, sent, c)
    else:
        same(w["frames"], [], "unscheduled screen")
    c["bothBytes"] = c["wireBytes"] + c["deviceBytes"]
    return c


def audit_trial(row, case, prev, stats, rep):
    scene, method = case
    same(
        row["formats"],
        [plan.fmt(i, rep) for i in range(plan.SIZES[scene])],
        "input formats",
    )
    same((row["scene"], row["method"]), case, "scenario")
    sale = row["sale"]
    until = catalog(sale, "plain")
    check(prev <= sale["state"]["at"] * MS, "catalog clock")
    for fmt in ("html", "json"):
        data, ends, _ = wave.plan.feed.read(sale, fmt, True)
        same(ends, dict.fromkeys(KEYS, until), "expiry")
        same(
            {item["sku"]: item["price"] for item in data["items"]},
            dict(zip(KEYS, totals(1), strict=True)),
            "initial amounts",
        )
    market = fg.Market("shop", "04524", "G1", plan.SKUS, until)
    prev = sale["ready"] * MS
    stages = iter(row["waves"])
    marks = iter(row["marks"])
    changes = iter(row["changes"])
    devices = {}
    counters = defaultdict(Counter)
    for final in (False, True):
        for j, ids in enumerate(plan.stages(scene, final)):
            rev = (1 if scene == "quiet" else 5) if final else j + 1
            if (not final and j) or (final and not j and scene != "quiet"):
                change = next(changes)
                check(prev <= change["at"] * MS, "change time")
                same(change["counts"], [2, 2, int(final)], "stock")
                prev = change["at"] * MS
            if method == "proof" and (
                not final or (j == 0 and scene not in ("silent", "quiet"))
            ):
                q = next(marks)
                origin(q, "mark", rev, stats, counters["publish"], prev)
                prev = q["end"]
            w = next(stages)
            check(prev <= w["start"] < w["finish"] < until * MS, "clock")
            c = inspect_wave(w, market, scene, method, rev, final, ids, devices, stats)
            counters["final" if final else "initial"].update(c)
            prev = w["finish"]
    same([list(v) for v in (changes, stages, marks)], [[], [], []], "stray phase")
    counters["publish"]["bothBytes"] = counters["publish"]["wireBytes"]
    counters["total"] = sum(counters.values(), Counter())
    return prev, counters


def audit(shop, rep):
    old.validate_install(shop)
    wave.screens(shop)
    ids = shop["expanded"]
    same(list(ids), KEYS, "expanded")
    check(
        len(set(ids.values())) == 64
        and all(ids[k] == v for k, v in shop["ids"].items()),
        "ids",
    )
    stats = iter(shop["metrics"])
    refs, prev = benchmark(shop, rep, stats)
    trials = []
    for row, case in zip(shop["trials"], plan.matrix(rep), strict=True):
        prev, counters = audit_trial(row, case, prev, stats, rep)
        trials.append((*case, counters))
    same(list(stats), [], "meter attribution")
    return refs, trials


def compute(modes=PINS):
    refs = defaultdict(Counter)
    groups = {k: defaultdict(lambda: defaultdict(Counter)) for k in plan.SIZES}
    for mode in modes:
        bench, trials = audit(load(mode), mode == "repeat")
        for k, costs in bench.items():
            refs[k].update(costs)
        for scene, method, stages in trials:
            for key, value in stages.items():
                groups[scene][method][key].update(value)
    return {"inputs": {m: PINS[m] for m in modes}, "reference": refs, "groups": groups}


if __name__ == "__main__":
    result = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    same(json.loads(OUT.read_bytes()), result, "aggregate")
    print(
        json.dumps(
            {m: c["total"]["requests"] for m, c in result["groups"]["burst"].items()}
        )
    )
