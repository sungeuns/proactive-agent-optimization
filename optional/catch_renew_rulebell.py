"""Check the merchant menu against cart outcomes, then score four real displays."""

import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from statistics import median

from tools import offerwatch_renew_twinbell_choices as choices
from tools import offerwatch_renew_unitbell as wire

from . import catch_renew_rulebell_capture as capture
from . import catch_renew_rulebell_switch as switch
from . import catch_renew_twinbell as base
from . import catch_renew_twinbell_limits as past
from .catch_renew_cartbell_score import score, spans
from .catch_renew_readycast import OPS, exact, need, old, stamps
from .catch_renew_twinbell_audit import public_prediction

PINS = {
    "grid": "d350d09fd9fb6048f0baf08ee10ad50176c633f20c7d18a80639828eab97ed51",
    "mirror": "acaa34e0306cd247e9599d77deacaa77e6a3f3ce39647c20fbbf2c365fe88eee",
    "first": "815d264f2a9f4ebdab196a7252813dc506620cea93d7f9a35c5ef6ecd27080cb",
    "repeat": "7e931f6876155b38bc130588b2b7c790539830fa201eadd39d1db577083740e1",
}
OUT = capture.ROOT / "results/measured/catch-renew-rulebell.json"


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    decoded = gzip.decompress(raw)
    doc = json.loads(decoded, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == decoded)
    exact(doc["mode"], mode)
    return doc


def shop(doc):
    exact(doc["sources"], capture.sources())
    mode = doc["mode"]
    reverse = capture.reverse(mode)
    setup = doc["setup"]
    ids = setup["ids"]
    exact(
        [setup["ready"], setup["reverse"], setup["version"]["woocommerce"]],
        [True, reverse, "11.4.1"],
    )
    need((ids["OW-Q"] > ids["OW-S"]) == reverse and len(set(ids.values())) == 3)
    plan = capture.plan(mode)
    exact(doc["close"], {"closed": True, "counts": [0, 0, 0], "ticks": len(plan)})
    initial = doc["trial"]["stream"]["start"] if doc["trial"] else 0
    prev = initial
    result = []
    for index, ((step, req), row) in enumerate(zip(plan, doc["rows"], strict=True)):
        exact([row["step"], row["request"]], [step, req])
        n, h, pool, unit = req["stock"], req["hold"], req["pool"], req["unit"]
        r = row["store"]
        stamps(prev, row["ask"], r["before"], r["after"])
        if index:
            stamps(
                doc["rows"][index - 1]["store"]["after"] + step[2] * 1000, row["ask"]
            )
        for k in ("html", "api", "seller"):
            stamps(r["after"], r[k + "Start"], r[k + "End"])
        views = max(r[k + "End"] for k in ("html", "api", "seller"))
        parent = ids["OW-BED"]
        shared = pool == "shared"
        managers = [
            parent if shared else ids["OW-Q"],
            ids["OW-S"] if pool == "separate" else parent,
        ]
        held = [sum(h)] * 2 if shared else h
        available = [n - v for v in held]
        exact(
            [r["manager"], r["stock"], r["held"], r["free"], r["reservations"]],
            [managers, [n, n], held, available, sum(v > 0 for v in h)],
        )
        caps = base.public(r, ids, unit)
        rule = req["rule"]
        expected = [
            min(maximum, value or n)
            for value, maximum in zip(
                available,
                [1 if rule == "q1" else 2, 1 if rule == "s1" else 2],
                strict=True,
            )
        ]
        exact(caps, {"html": [n, n], "api": expected})
        actual = {}
        for idx, (b, order) in enumerate(zip(r["carts"], req["orders"], strict=True)):
            stamps(views, b["cartStart"], b["cartEnd"], row["received"])
            if idx >= capture.store.twin.CARTS:
                stamps(
                    r["carts"][idx - capture.store.twin.CARTS]["cartEnd"],
                    b["cartStart"],
                )
            ok = base.validate_cart(b, order, unit, reverse)
            actual[tuple(order)] = ok
        menu = choices.rules.parse(r["seller"].encode())
        expected_menu = (
            None
            if rule == "unknown"
            else [f"{a}{b}" for (a, b), valid in actual.items() if valid]
        )
        if rule == "unknown":
            exact(
                menu,
                {"skus": list(capture.SKUS), "units": [None, None], "allowed": None},
            )
        elif len(actual) == 4:
            exact(
                menu,
                {
                    "skus": list(capture.SKUS),
                    "units": [unit, unit],
                    "allowed": expected_menu,
                },
            )
        else:
            exact(menu["units"], [unit, unit])
            answer = choices.choose(menu, list(capture.SKUS), 2, 2, 4000, 388000)
            exact(answer["enough"], actual[2, 2])
        prev = row["received"]
        result.append((req, r, caps, actual))
    if doc["trial"]:
        stamps(prev, doc["trial"]["stream"]["end"])
    return result


def fits(qty, caps):
    return all(needed <= limit for needed, limit in zip(qty, caps, strict=True))


def grid(doc):
    need(doc["trial"] is doc["market"] is None)
    before = past.load("capped")
    baseline = {
        (
            item["request"]["pool"],
            item["request"]["stock"],
            tuple(item["request"]["hold"]),
        ): item
        for item in before["rows"]
    }
    size = Counter()
    groups = {k: Counter() for k in capture.RULES}
    timings = defaultdict(list)
    public = defaultdict(Counter)
    exposed = defaultdict(Counter)
    outcomes = {}
    steps = Counter()
    for req, r, caps, actual in shop(doc):
        rule, n, h, pool = req["rule"], req["stock"], tuple(req["hold"]), req["pool"]
        totals = groups[rule]
        totals["states"] += 1
        menu = choices.rules.parse(r["seller"].encode())
        if rule == "two":
            prior = baseline.pop((pool, n, h))
            exact(req, prior["request"] | {"rule": "two"})
            original = prior["store"]
            exact(caps, base.public(original, before["setup"]["ids"], 96000))
            exact(
                [b["cart"] for b in r["carts"]], [b["cart"] for b in original["carts"]]
            )
            exact(original["seller"]["relation"], "unknown")
        if rule != "unknown":
            for key in ("html", "api", "seller"):
                blobs = r[key] if key == "api" else [r[key]]
                for raw in blobs:
                    data = raw.encode()
                    size[key] += len(data)
                    size[key + "Gzip"] += len(gzip.compress(data, mtime=0))
                timings[key].append(r[key + "End"] - r[key + "Start"])
            timings["cartSet"].append(
                max(b["cartEnd"] for b in r["carts"])
                - min(b["cartStart"] for b in r["carts"])
            )
            size["knownStates"] += 1
        signature = base.signature(r)
        for b in r["carts"]:
            amounts = tuple(b["qty"])
            success = actual[amounts]
            a, s = amounts
            steps["add"] += len(b["steps"])
            steps["partial"] += not success and sum(b["actual"]) > 0
            unit = req["unit"]
            total = (a + s) * unit + 4000
            for budget in (total - 1, total, total + 1):
                result = choices.choose(menu, list(capture.SKUS), a, s, 4000, budget)
                if rule == "unknown":
                    exact(result, {"total": None, "enough": None, "verdict": "review"})
                else:
                    verdict = (
                        "short"
                        if not success
                        else "over"
                        if total > budget
                        else "possible"
                    )
                    exact(
                        result, {"total": total, "enough": success, "verdict": verdict}
                    )
                totals["budgets"] += 1
            free = r["free"]
            physical = a + s <= free[0] if pool == "shared" else fits(amounts, free)
            admissible = (
                a <= 1
                if rule in ("q1", "unknown")
                else s <= 1
                if rule == "s1"
                else (a + s <= 3 if rule == "sum3" else True)
            )
            exact(success, physical and admissible)
            prediction = public_prediction(caps["html"], caps["api"], amounts)
            proved = result["enough"]
            answers = {
                "html": fits(amounts, caps["html"]),
                "api": fits(amounts, caps["api"]),
                "stock": physical,
                "skip": prediction,
                "menu": proved,
            }
            for key, value in answers.items():
                totals[key + "False"] += value is True and not success
                totals[key + "Miss"] += value is False and success
                totals[key + "Review"] += value is None
                totals[key + "Lost"] += value is None and success
            totals["orders"] += 1
            totals["eligible"] += success
            totals["confirmAllCandidates"] += answers["api"]
            public[signature, amounts][success] += 1
            if rule != "unknown":
                exposed[signature, tuple(free), pool, amounts][success] += 1
            outcomes[rule, n, pool, h, amounts] = (success, proved, b["cart"], answers)
    need(not baseline)

    def add(keys):
        counter = Counter()
        for key in keys:
            counter.update(groups[key])
        return dict(counter)

    return sorted(outcomes.items()), {
        "rules": groups,
        "all": add(capture.RULES),
        "supported": add(capture.RULES[:-1]),
        "ambiguity": base.ambiguity(public),
        "knownEvenWithStock": base.ambiguity(exposed),
        "bytes": dict(size),
        "actions": dict(steps),
        "medianUs": {k: median(v) for k, v in timings.items()},
    }


@dataclass(frozen=True)
class PairWatch:
    # Screen checks apply to private, equal-price combinations with one shipping fee.
    qty: tuple[int, int] = (2, 2)
    block: str = "rule-flat"
    unknown_rule: str = "unknown"

    @property
    def low(self):
        return sum(self.qty) * 96000 + 4000

    @property
    def high(self):
        return sum(self.qty) * 97000 + 4000


DEFAULT_WATCH = PairWatch()


def verify_chain(doc, book, watch=DEFAULT_WATCH):
    trial = doc["trial"]
    exact(
        [
            trial[k]
            for k in ("interfaces", "mode", "model_calls", "sessions", "sent", "tools")
        ],
        [["lo"], doc["mode"], 0, 4, 0, 0],
    )
    need(len(trial["templates"]) == 4)
    for x in trial["templates"]:
        exact(sorted(x.values()), ["blank", "exact", "wrong"])
    stream = trial["stream"]
    wakes, stops, reasons = {}, {}, {}
    for i, rev, at, got, off, on in stream["batches"]:
        stamps(book[i][rev][1], at, got)
        if on:
            reasons[i, rev] = on[0][2]
            exact([off, on], [[], [[0, rev, reasons[i, rev]]]])
            need((i, rev) not in wakes)
            wakes[i, rev] = got
        else:
            exact(len(off), 1)
            slot, entry = off[0]
            need(slot == 0 and (i, entry) not in stops)
            stops[i, entry] = (rev, got)
    for i, channel in enumerate(book):
        amount = entry = prior = None
        expected = 0
        for rev, (price, _us, _wall, state) in channel.items():
            if entry is not None and price != amount:
                end = stops[i, entry][0]
                need(
                    rev <= end
                    and all(channel[v][0] == price for v in range(rev, end + 1))
                )
                entry = None
            reason = None
            if price == watch.low:
                if amount == watch.high:
                    reason = "price"
                elif prior == "held":
                    reason = "return"
            prior = state
            if reason:
                exact(reasons[i, rev], reason)
                need((i, rev) in wakes)
                entry = rev
                expected += 1
            amount = price
        exact(len([k for k, _ in wakes if k == i]), expected)
        n, checks, last, cpu = stream["stats"][i]
        exact([n, checks, last], [len(channel), expected * 3, len(channel)])
        need(cpu > 0)
    exact(sorted(wakes), sorted(stops))
    calls = {}
    for r in stream["reviews"]:
        i, e = r["id"] - 1, r["entry"]
        need((i, e) not in calls and r["state"] == "won")
        t, rev, total, wall, expiry = r["callback"]
        exact([e, total], [rev, watch.low])
        price, accepted, at, _ = book[i][rev]
        exact([r["reason"], r["qty"]], [reasons[i, e], sum(watch.qty)])
        exact(price, total)
        stamps(accepted, wakes[i, e], r["begin"])
        prev = r["begin"]
        for (op, a, b, out), status in zip(r["events"], OPS, strict=True):
            exact([op, out], list(status))
            stamps(prev, a, b)
            prev = b
        stamps(prev, t, r["end"])
        need(at <= wall < expiry == min(at + 3000, trial["until"]))
        calls[i, e] = t
    exact(sorted(calls), sorted(wakes))
    return calls, stops


def screens(doc, calls, stops, watch=DEFAULT_WATCH):
    stream = doc["trial"]["stream"]
    capture = stream["capture"]
    visible = {}
    off = set()
    for kind, amount, entry, called, start, end, ref in capture["events"]:
        stamps(stream["start"], called, start, end, stream["end"])
        if kind == "close":
            key = (amount - 1, entry)
            need(key not in off)
            stamps(stops[key][1], called)
            exact(ref, visible[key][0])
            visible[key].append(end)
            off.add(key)
        else:
            key = (kind - 1, entry)
            need(key not in visible and ref > 0)
            exact([amount, called], [watch.low, calls[key]])
            visible[key] = [ref, start]
    exact(sorted(calls), sorted(visible))
    exact(sorted(calls), sorted(off))
    previous = stream["start"]
    unknown = 0
    frames = capture["frames"]
    need(frames)
    for frame in frames:
        need(len(frame) == 4)
        for i, (a, b, label) in enumerate(frame):
            stamps(previous, a, b, stream["end"])
            previous = b
            need(label in ("blank", "exact", "unknown"))
            if label == "exact":
                need(
                    any(
                        k == i and start <= b and a <= end + 100000
                        for (k, _), (_, start, end) in visible.items()
                    )
                )
            unknown += label == "unknown"
    need(all(t[2] == "blank" for t in frames[-1]))
    return unknown


def packets(
    doc, records, channels=capture.CHANNELS, watch=DEFAULT_WATCH, *, predictions=None
):
    if predictions is not None:
        exact(len(predictions), len(records))
        need(all(len(row) == 4 for row in predictions))
    mode = doc["mode"]
    order = list(range(4))
    if capture.reverse(mode):
        order.reverse()
    trial = doc["trial"]
    stream = trial["stream"]
    exact(
        doc["market"],
        {
            "shop": "shop",
            "zone": "04524",
            "block": watch.block,
            "codes": ["OW-Q-S"],
            "until": trial["until"],
        },
    )
    writers = [wire.Publisher(doc["market"], "json") for _ in order]
    book = [{} for _ in writers]
    q = [[] for _ in writers]
    for lane, b, c, size in stream["accepted"]:
        need(lane in order)
        stamps(stream["start"], b, c, stream["end"])
        if q[lane]:
            stamps(q[lane][-1][1], b)
        q[lane].append((b, c, size))
    for j, (row, (req, _r, caps, actual)) in enumerate(
        zip(doc["rows"], records, strict=True), 1
    ):
        delay = row["step"][1]
        exact([p["i"] for p in row["packets"]], order)
        exact(len({p["stamp"] for p in row["packets"]}), 1)
        for p in row["packets"]:
            i = p["i"]
            exact([p["source"], p["seq"]], [channels[i], j])
            stamps(row["received"], p["ready"])
            if predictions is not None:
                sufficient = predictions[j - 1][i]
                need(sufficient is None or type(sufficient) is bool)
            elif i <= 1:
                sufficient = fits(watch.qty, caps[channels[i]])
            elif i == 3 and req["rule"] == watch.unknown_rule:
                sufficient = None
            else:
                sufficient = actual[watch.qty]
            data = (
                ["count", req["unit"], 4000, sum(watch.qty)]
                if sufficient
                else ["unknown", None, None, None]
                if sufficient is None
                else ["limit", None, None, 0]
            )
            amount = sum(watch.qty) * req["unit"] + 4000 if sufficient else None
            state = (
                "ready" if sufficient else "unknown" if sufficient is None else "held"
            )
            exact([p["delay"], p["body"]], [delay, data])
            exact(wire.resolve(sum(watch.qty), data), (amount, state))
            stamp = p["stamp"]
            w = writers[i]
            packet = w.issue(j, stamp, *data, now=stamp)
            wall, seen = wire.decode(w.market, packet, w.fmt, j)
            exact([wall, list(seen)], [stamp, data])
            b, c, size = q[i][j - 1]
            exact([len(packet), size], [p["bytes"]] * 2)
            stamps(p["ready"] + delay * 1000, p["sent"], b, c)
            book[i][j] = (amount, b, stamp, state)
    exact(list(map(len, book)), [len(records)] * 4)
    exact(list(map(len, book)), list(map(len, q)))
    return book


def timeline(doc, records=None, channels=capture.CHANNELS, watch=DEFAULT_WATCH):
    if records is None:
        records = shop(doc)
    book = packets(doc, records, channels, watch)
    calls, stops = verify_chain(doc, book, watch)
    unknown = screens(doc, calls, stops, watch)
    frames = doc["trial"]["stream"]["capture"]["frames"]
    views = list(zip(*frames, strict=True))
    rows = doc["rows"]
    cases = []
    for j in range(0, len(rows), 5):
        _base, low, turn, high, tail = rows[j : j + 5]
        name = low["step"][0]
        start = low["store"]["after"]
        until = tail["store"]["after"]
        allowed = [rows[t] for t in (j + 1, j + 2) if records[t][3][watch.qty]]
        window = None
        if allowed:
            first = allowed[0]
            last = turn if allowed[-1] is low else high
            begin = first["store"]["after"]
            stop, after = last["store"]["before"], last["store"]["after"]
            stamps(start, begin, stop, after, until)
            window = (stop - begin) // 1000
        lanes = []
        for i, view in enumerate(views):
            parts = [s for s in view if start <= s[0] and s[1] < until]
            exact_indices = [k for k, x in enumerate(parts) if x[2] == "exact"]
            events = [
                (source, calls[i, seq])
                for seq, source in ((j + 2, low), (j + 3, turn))
                if (i, seq) in calls
            ]
            exact(len(events), int(bool(exact_indices)))
            if events:
                trigger, at = events[0]
                need(parts[exact_indices[0]][1] >= at)
                need(any(x[2] == "blank" for x in parts[exact_indices[-1] + 1 :]))
            if not allowed:
                _, pieces = spans(parts, start, until)
                lanes.append({"false": bool(events), "wrongMs": sum(pieces) // 1000})
                continue
            early = bool(events) and trigger is not first
            if not events:
                need(i == 3 and name == "recoverUnknown")
            elif early:
                need(trigger is low and at < first["store"]["before"])
            else:
                stamps(begin, at, stop)
            _, bad = spans(parts, start, first["store"]["before"])
            scored = score(parts, begin, stop, after, until)
            lanes.append(
                {
                    "early": early,
                    "validMs": scored["valid"],
                    "beforeMs": sum(bad) // 1000,
                    "afterMs": scored["stale"],
                    "onsetUs": at - begin if events else None,
                }
            )
        cases.append(
            {
                "case": name,
                "mode": doc["mode"],
                "pool": low["request"]["pool"],
                "durationMs": window,
                "lanes": lanes,
            }
        )
    exact(
        len(calls),
        sum(
            sum(x["onsetUs"] is not None for x in r["lanes"])
            if r["durationMs"] is not None
            else sum(x["false"] for x in r["lanes"])
            for r in cases
        ),
    )
    return cases, {
        "reviews": len(calls),
        "samples": 4 * len(frames),
        "unknown": unknown,
    }


def counts(cases):
    good = [r for r in cases if r["durationMs"] is not None]
    bad = [r for r in cases if r["durationMs"] is None]
    scores = []
    for i in range(4):
        live = [r["lanes"][i] for r in good]
        empty = [r["lanes"][i] for r in bad]
        scores.append(
            {
                "timely": {
                    str(t): sum(not x["early"] and x["validMs"] >= t for x in live)
                    for t in (250, 500, 750)
                },
                "silent": sum(x["onsetUs"] is None for x in live),
                "early": sum(x["early"] for x in live),
                "false": sum(x["false"] for x in empty),
                "beforeMs": sum(x["beforeMs"] for x in live),
                "afterMs": sum(x["afterMs"] for x in live),
                "neverMs": sum(x["wrongMs"] for x in empty),
                "medianUs": median(
                    x["onsetUs"]
                    for x in live
                    if not x["early"] and x["onsetUs"] is not None
                ),
            }
        )
    return {"eligible": len(good), "never": len(bad), "lanes": scores}


def switches():
    buf = switch.FILE.read_bytes()
    exact(
        old.lab.digest(buf),
        "8f55150ac4cfec422d857b7af3a4979405e2e7f8c1ec153f225f73b5af62ea65",
    )
    raw = gzip.decompress(buf)
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    result = switch.inspect(doc)
    # Exploratory, after discovering a new quantity field id on every render.
    forms = []
    for row in doc["rows"]:
        html = row["store"]["html"]
        ids = re.findall(r'(?:for|id)="(quantity_[0-9a-f]{13})"', html)
        need(len(ids) == 2 and ids[0] == ids[1] and html.count(ids[0]) == 2)
        forms.append(html.replace(ids[0], "quantity_local"))
    result["sameFormIgnoringQuantityId"] = sum(
        forms[i] == forms[i + 1] == forms[i + 2] for i in range(0, len(forms), 3)
    )
    return result


def report():
    a, one = timeline(load("first"))
    b, two = timeline(load("repeat"))
    left, first = grid(load("grid"))
    right, second = grid(load("mirror"))
    exact(left, right)
    for field in ("rules", "all", "supported", "ambiguity", "knownEvenWithStock"):
        exact(first[field], second[field])
    return {
        "switch": switches(),
        "grid": first,
        "mirror": second,
        "screens": counts(a + b),
        "sessions": [one, two],
        "cases": a + b,
    }


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print(data["grid"]["all"])
    print(data["sessions"], data["screens"])
