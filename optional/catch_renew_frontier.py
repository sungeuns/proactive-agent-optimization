"""Bounded private receipt costs over observed re-discount histories."""

import argparse
import gzip
import json
import random
from functools import cache

from . import catch_renew_partition as p

loc = p.loc
check, encode, sha = p.check, p.encode, p.sha
PLAN = p.PLAN.with_name("catch-renew-frontier-plan.ko.md")
OUT = p.OUT.with_name("catch-renew-frontier.json")
PIN = "e23ef144eef7a18ad57403d5e5f9ffed9e462fa10b09362b041e4112629e5bd9"
RESULT = "4e572566c18d40e21c2f772fe33748b090174f6d7b77e65da0692470e52ecf27"
SIZES = (64, 256, 1024, 4096)
GAPS = (3, 7, 10)
WAYS = ("visit", "locker", "door", "far")
DEALS = ("none", "coupon")
TARIFFS = (
    (0, 0, 50, 75, 100, 150, 200, 250),
    (0, 50, 100, 150, 200, 250, 350, None),
    (50, 100, 200, 300, 400, 500, None, None),
)
PUBLIC = ("all", "price", "pair", "gross", "private", "reserve", "age")
METHODS = (*PUBLIC, "mode", "both", "coupon", "delegate")
OVER = dict(zip(METHODS, (0, 0, 0, 0, 0, 0, 1, 1, 1, 2, 4), strict=True))
META = ("n", "age", "budget", "proofs")
PROFILE = ("target", "nominal", "blocked", "over", "outside", "extra")
FIELDS = ("sent", "reply", "miss", "other", "tie", "excess")
STRESS = ("random", "first")
EFFECT = ("target", "miss", "other")


@cache
def tariff(k):
    gen = random.Random(271000000 + k)
    return (0, *(gen.choice(spec) for spec in TARIFFS))


def code(fee):
    if fee is None:
        return 31
    check(0 <= fee <= 750 and fee % 25 == 0)
    return fee // 25


@cache
def vector(k):
    a, b, c = tariff(k)[1:]
    return ((code(a) << 10) | (code(b) << 5) | code(c)).to_bytes(2, "big")


def decode_vector(blob):
    check(len(blob) == 2)
    value = int.from_bytes(blob, "big")
    check(value < 2**15)
    digits = ((value >> shift) & 31 for shift in (10, 5, 0))
    return (0, *(None if v == 31 else v * 25 for v in digits))


def snapshot(t, rows, prior=None):
    """Append one fee vector per replaced live SKU. Costs exclude common header."""
    prices = p.snapshot(t, rows, prior)
    base = {} if prior is None else prior
    live = sorted(k for k in rows if rows[k] != base.get(k))
    zipped, fees = loc.wrap(b"".join(map(vector, live)))
    payload = ((len(prices) << 1) | zipped).to_bytes(4, "big") + prices + fees
    n, compressed = divmod(int.from_bytes(payload[:4], "big"), 2)
    decoded = p.restore(payload[4 : 4 + n], t, prior)
    check(rows == decoded)
    order = sorted(k for k in decoded if decoded[k] != base.get(k))
    rest = payload[4 + n :]
    raw = gzip.decompress(rest) if compressed else rest
    check(len(raw) == len(order) * 2)
    check(
        all(
            decode_vector(raw[2 * i : 2 * i + 2]) == tariff(k)
            for i, k in enumerate(order)
        )
    )
    return len(payload) - 8, len(prices) - 8


def disclose(route, gap, mode, coupon_position, budget):
    """Optional extra fields. A coupon value of 16 denotes no coupon."""
    check(gap in GAPS and mode in range(4) and coupon_position in range(17))
    check(0 < budget <= 65535)
    age = GAPS.index(gap)
    pair = age * 4 + mode
    if route == "mode":
        body = bytes([mode])
    elif route == "age":
        body = bytes([age])
    elif route == "both":
        body = bytes([pair])
    elif route in ("coupon", "delegate"):
        body = (pair * 32 + coupon_position).to_bytes(2, "big")
        if route == "delegate":
            body += budget.to_bytes(2, "big")
    else:
        body = b""
    check(len(body) == OVER[route])
    return body


def wire(t, keys, rows, mode):
    """The common response header carries count and compression. Recheck all rows."""
    ordered = sorted(rows, key=lambda r: r.sku)
    body = p.send(t, keys, 20, ordered)
    width = 2 if mode is None else int(mode != 0)
    if width == 2:
        body.extend(b"".join(vector(r.sku) for r in ordered))
    elif width:
        body.extend(code(tariff(r.sku)[mode]) for r in ordered)
    zipped, blob = loc.wrap(bytes(body))
    raw = gzip.decompress(blob) if zipped else blob
    at = len(raw) - len(ordered) * width
    got = p.read(t, keys, 20, raw[:at])
    check(list(got.values()) == ordered)
    if width == 2:
        check(
            all(
                decode_vector(raw[at + 2 * i : at + 2 * i + 2]) == tariff(k)
                for i, k in enumerate(got)
            )
        )
    elif width:
        check(all(raw[at + i] == code(tariff(k)[mode]) for i, k in enumerate(got)))
    return len(blob)


def bundles(rows, t, start):
    """All allowed starts and modes, with no coupon, bounded coupons or one exclusion."""
    plain = {
        "all": set(rows),
        "price": set(p.frontier(rows)),
        **{k: set() for k in PUBLIC[2:]},
    }
    modes = []
    for m in range(len(WAYS)):
        published = sorted(
            (r.price + fee, r.sku, r)
            for r in rows
            if (fee := tariff(r.sku)[m]) is not None
        )
        by_mode = set()
        by_both = set()
        for gap in GAPS:
            active = [v for v in published if v[2].when > t - gap]
            if not active:
                continue
            plain["gross"].add(active[0][2])
            if not m:
                plain["pair"].update(v[2] for v in active[:2])
            first = active[0][:2]
            second = active[1][:2] if len(active) > 1 else first
            for total, k, r in active:
                low = (total - r.price // 5, k)
                if low <= second:
                    plain["reserve"].add(r)
                if low <= first:
                    plain["private"].add(r)
                    by_mode.add(r)
                    if t - gap == start:
                        plain["age"].add(r)
                        by_both.add(r)
        modes.append({"mode": by_mode, "both": by_both})
    return plain, modes


def rank(rows, start, mode, coupon=0, exclude=0):
    best = None
    for r in rows:
        if r.when <= start or r.sku == exclude:
            continue
        fee = tariff(r.sku)[mode]
        if fee is None:
            continue
        value = (r.price + fee - (r.price // 5 if r.sku == coupon else 0), r.sku)
        if best is None or value < best:
            best = value
    return best


def inside(winner, budget):
    return winner if winner and winner[0] <= budget else None


def direct(history, t, q):
    """Independent forward scan for one watch using the true enrollment plate."""
    eligible = []
    for k in q.keys:
        v = history[t].get(k, 0)
        if v <= 0:
            continue
        normal = 0
        for j in range(q.start + 1, t):
            p0 = history[j].get(k, 0)
            if p0 < 0:
                normal = -p0
                seen = j
        if v < normal:
            eligible.append(p.Proof(v, k, normal, seen))
    return eligible


def reference(eligible, mode, coupon, cap):
    costs = []
    for row in eligible:
        if (charge := tariff(row.sku)[mode]) is None:
            continue
        final = charge + (row.price if row.sku != coupon else (4 * row.price + 4) // 5)
        if final <= cap:
            costs.append((final, row.sku))
    return sorted(costs)


def exposure(history, t, q):
    caps = []
    for gap in GAPS:
        obs = [history[t - gap].get(k, 0) for k in q.keys]
        if min(obs) > 0:
            caps.append(sorted(obs)[7])
    check(q.budget in caps)
    return len(caps) == 1, len(set(caps)) == 1


def blank():
    return {
        "meta": dict.fromkeys(META, 0),
        "cases": {
            w: {
                d: {
                    "counts": dict.fromkeys(PROFILE, 0),
                    "routes": {k: dict.fromkeys(FIELDS, 0) for k in METHODS},
                    "stress": {k: dict.fromkeys(EFFECT, 0) for k in STRESS},
                }
                for d in DEALS
            }
            for w in WAYS
        },
    }


def error(row, best, pick):
    if pick != best:
        check(best is not None)
        if not pick:
            row["miss"] += 1
        else:
            check(best < pick)
            row["other"] += 1
            if "tie" in row:
                row["tie"] += int(pick[0] == best[0])
                row["excess"] += pick[0] - best[0]


def evaluate(s, history, t, tables, q, voucher, block):
    rows = {k: tables[k] for k in q.keys if k in tables}
    active = direct(history, t, q)
    check(sorted(active) == sorted(r for r in rows.values() if r.when > q.start))
    nominal = loc.candidate(tables, q)
    m = s["meta"]
    m["n"] += 1
    m["proofs"] += len(rows)
    a, b = exposure(history, t, q)
    m["age"] += int(a)
    m["budget"] += int(b)
    req = p.pack(q.keys, 20)
    check(len(req) == 40 and p.unpack(req, 20, 16) == list(q.keys))
    plain, modes = bundles(rows.values(), t, q.start)
    bodies = {}

    def cost(selection, mode):
        key = mode, frozenset(selection)
        if key not in bodies:
            bodies[key] = wire(t, q.keys, selection, mode)
        return bodies[key]

    fixed = {k: cost(selection, None) for k, selection in plain.items()}
    for mode, way in enumerate(WAYS):
        partial = modes[mode]
        fixed.update({k: cost(v, mode) for k, v in partial.items()})
        for deal, coupon in zip(DEALS, (0, voucher), strict=True):
            disclose(
                "delegate",
                t - q.start,
                mode,
                q.keys.index(coupon) if coupon else 16,
                q.budget,
            )
            case = s["cases"][way][deal]
            counts = case["counts"]
            expected = reference(active, mode, coupon, q.budget)
            true = expected[0] if expected else None
            counts["target"] += int(bool(true))
            counts["nominal"] += int(bool(nominal))
            counts["outside"] += int(nominal is not None and true is None)
            counts["extra"] += int(nominal is None and true is not None)
            if nominal:
                fee = tariff(nominal.sku)[mode]
                if fee is None:
                    counts["blocked"] += 1
                elif (
                    nominal.price
                    + fee
                    - (nominal.price // 5 if nominal.sku == coupon else 0)
                    > q.budget
                ):
                    counts["over"] += 1
            raw = rank(rows.values(), q.start, mode, coupon)
            check(inside(raw, q.budget) == true)
            for route, selection in (
                plain
                | partial
                | {
                    "coupon": (() if not raw else (rows[raw[1]],)),
                    "delegate": (() if not true else (rows[true[1]],)),
                }
            ).items():
                answer = inside(rank(selection, q.start, mode, coupon), q.budget)
                if route not in ("price", "pair", "gross"):
                    check(answer == true)
                record = case["routes"][route]
                record["sent"] += len(selection)
                record["reply"] += (
                    fixed[route] if route in fixed else cost(selection, mode)
                )
                error(record, true, answer)
            for scenario, excluded in zip(
                STRESS, (block, true[1] if true else 0), strict=True
            ):
                replacement = next(
                    (val for val in expected if val[1] != excluded), None
                )
                record = case["stress"][scenario]
                record["target"] += int(bool(replacement))
                retained = inside(
                    rank(plain["private"], q.start, mode, coupon, excluded), q.budget
                )
                fallback = inside(
                    rank(plain["reserve"], q.start, mode, coupon, excluded), q.budget
                )
                check(fallback == replacement)
                error(record, replacement, retained)


def combine(dst, src):
    for k, v in src.items():
        if type(v) is int:
            dst[k] += v
        else:
            combine(dst[k], v)


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    prev = p.verify()
    history = loc.source()
    samples = {focus: {str(z): blank() for z in SIZES} for focus in p.FOCI}
    panels = []
    prior = None
    for t in range(10, 22):
        tables = [loc.evidence(h, t) for h in history]
        grouped = p.group(tables)
        full, ref = snapshot(t, grouped)
        changed, old = snapshot(t, grouped, prior)
        check(
            ref == prev["panels"][t - 10]["full"]
            and old == prev["panels"][t - 10]["patch"]
        )
        panels.append({"full": full, "patch": changed})
        prior = grouped
        for focus in p.FOCI:
            rng = random.Random(271500 + t)
            s = blank()
            for i, q in enumerate(loc.cohort(history, t, "four", focus), 1):
                evaluate(
                    s,
                    history[q.scope],
                    t,
                    tables[q.scope],
                    q,
                    rng.choice(q.keys),
                    rng.choice(q.keys),
                )
                if i in SIZES:
                    combine(samples[focus][str(i)], s)
    return attach(
        {"plan": PIN, "partition": p.RESULT, "panels": panels, "samples": samples}, prev
    )


def origins(panels, prior):
    result = {}
    for s in p.SLOTS:
        last = set()
        total = calls = changes = 0
        for panel, mask in zip(panels, prior["zones"], strict=True):
            now = {j % s for j in range(16) if mask & (1 << j)}
            n = len(now)
            delta = len(now & last) if panel["patch"] < panel["full"] else 0
            calls += n
            changes += delta
            total += (n - delta) * panel["full"] + delta * panel["patch"]
            last = now
        result[str(s)] = [calls, total, changes]
    return result


def attach(doc, prev):
    for focus, series in doc["samples"].items():
        for z, record in series.items():
            record["origin"] = origins(doc["panels"], prev["samples"][focus][z])
    return doc


def cost(record, way, deal, method, slots, fee):
    check(type(fee) is int and fee >= 0)
    frame = 16 + fee
    calls, total, _ = record["origin"][str(slots)]
    route = "delegate" if method == "direct" else method
    stats = record["cases"][way][deal]["routes"][route]
    traffic = stats["reply"] + (40 + OVER[route] + frame) * record["meta"]["n"]
    return (traffic if method == "direct" else total + frame * calls, traffic)


def audit_case(sample, way, deal, case, ref):
    n = sample["meta"]["n"]
    check(set(case) == {"counts", "routes", "stress"})
    c = case["counts"]
    check(set(c) == set(PROFILE))
    loc.numbers(c.values())
    nominal = c["nominal"]
    goal = c["target"]
    check(nominal == ref["counts"]["target"])
    check(c["outside"] <= c["blocked"] + c["over"] <= nominal)
    check(goal == nominal - c["outside"] + c["extra"] <= n)
    check(c["extra"] <= goal)
    if deal == "none":
        check(not c["extra"])
    else:
        check(goal >= sample["cases"][way]["none"]["counts"]["target"])
    if way in ("visit", "locker"):
        check(not c["blocked"])
    if way == "visit":
        check(not c["over"] and not c["outside"])
    routes = case["routes"]
    check(set(routes) == set(METHODS))
    for name, r in routes.items():
        check(set(r) == set(FIELDS))
        loc.numbers(r.values())
        check(r["miss"] + r["other"] <= goal and r["tie"] <= r["other"])
        check(r["other"] - r["tie"] <= r["excess"])
        check(r["sent"] <= sample["meta"]["proofs"])
        check(r["sent"] <= r["reply"] <= r["sent"] * (8 if name in PUBLIC else 7))
        if (
            name not in ("price", "pair", "gross")
            or (name == "gross" and deal == "none")
            or (way == "visit" and deal == "none")
        ):
            check(not (r["miss"] or r["other"] or r["excess"]))
        if name in PUBLIC:
            control = sample["cases"]["visit"]["none"]["routes"][name]
            check(r["sent"] == control["sent"] and r["reply"] == control["reply"])
        elif name in ("mode", "both"):
            control = sample["cases"][way]["none"]["routes"][name]
            check(r["sent"] == control["sent"] and r["reply"] == control["reply"])
    sent = {name: v["sent"] for name, v in routes.items()}
    check(sent["price"] == ref["body"]["front"]["sent"])
    check(sent["all"] == ref["body"]["20"]["sent"])
    check(sent["gross"] <= sent["private"] <= sent["reserve"] <= sent["all"])
    check(sent["pair"] <= sent["reserve"])
    check(goal == sent["delegate"] <= sent["coupon"] <= n)
    for name in ("age", "mode"):
        check(sent["coupon"] <= sent["both"] <= sent[name] <= sent["private"])
    check(set(case["stress"]) == set(STRESS))
    for s in case["stress"].values():
        check(set(s) == set(EFFECT))
        loc.numbers(s.values())
        check(s["miss"] + s["other"] <= s["target"] <= goal)
    check(case["stress"]["first"]["target"] <= case["stress"]["random"]["target"])


def ordered(small, large):
    if type(small) is int:
        check(small <= large)
        return
    for k, v in small.items():
        ordered(v, large[k])


def validate(doc):
    check(set(doc) == {"plan", "partition", "panels", "samples"})
    check(sha(PLAN.read_bytes()) == doc["plan"] == PIN and doc["partition"] == p.RESULT)
    previous = p.verify()
    panels = doc["panels"]
    check(len(panels) == 12 and panels[0]["full"] == panels[0]["patch"])
    for panel, baseline in zip(panels, previous["panels"], strict=True):
        check(set(panel) == {"full", "patch"})
        loc.numbers(panel.values())
        check(all(panel[k] >= baseline[k] + 4 for k in panel))
    check(set(doc["samples"]) == set(p.FOCI))
    for focus, group in doc["samples"].items():
        check(set(group) == set(map(str, SIZES)))
        small = None
        for size in SIZES:
            sample = group[str(size)]
            ref = previous["samples"][focus][str(size)]
            check(set(sample) == {"meta", "origin", "cases"})
            m = sample["meta"]
            check(set(m) == set(META))
            loc.numbers(m.values())
            check(m["age"] <= m["budget"] <= m["n"] == size * 12)
            check(m["proofs"] == ref["body"]["20"]["sent"])
            check(sample["origin"] == origins(panels, ref))
            for s, r in sample["origin"].items():
                loc.numbers(r)
                check(
                    r[0] == ref["routes"][s]["calls"]
                    and r[1] >= ref["routes"][s]["warm"]
                )
            check(set(sample["cases"]) == set(WAYS))
            for way, cases in sample["cases"].items():
                check(set(cases) == set(DEALS))
                for deal, case in cases.items():
                    audit_case(sample, way, deal, case, ref)
            if small:
                ordered(small["meta"], m)
                ordered(small["cases"], sample["cases"])
            small = sample
    return doc


def verify():
    blob = OUT.read_bytes()
    doc = json.loads(blob)
    check(encode(doc) == blob and sha(blob) == RESULT)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for focus in p.FOCI:
        sample = doc["samples"][focus]["4096"]
        current = sample["cases"]["door"]["coupon"]
        print(
            focus,
            sample["meta"],
            current["counts"],
            current["routes"]["price"],
            cost(sample, "door", "coupon", "private", 1, 512),
        )
