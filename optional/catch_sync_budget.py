"""Paired polling and save-phase sensitivities. No measured HTTPS or new displays."""

import json
from collections import Counter
from pathlib import Path

from tools.sale_times import unique

from . import catch_finish_shop as finish
from . import catch_scout_shop as scout
from . import catch_source_screen as screen
from . import catch_source_shop as shop
from . import catch_wake_shop as wake
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-sync-budget.json"
PLAN = ROOT / "research/catch-sync-budget-plan.ko.md"
PLAN_SHA = "4b5219eb3d93388465660123278771d0619bb139f8d1dc81daeac324d55050fd"
PIN = "d157afacd4cc242c9c339218e16e8db6f7471fd601925ee9947bdaff574d345a"
PERIODS = (50, 100, 200, 250, 300, 400, 500, 750, 1000, 2000)
RTTS = (0, 20, 50, 100, 200)
TTL, RESERVE, FRESH = 5000, 3630, 1600
SKU = "SKU0000"


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "input": {m.__name__: m.PIN for m in (shop, screen, finish, wake, scout)},
        "audits": {
            m.__name__: digest(Path(m.__file__).read_bytes()) for m in (shop, screen)
        },
        "units": "ms, except explicit counts and idle budget. Divide hits by phases. Conditional delay projections include late outcomes. Separate cohorts, one common clock per site.",
        "assumptions": {
            "ttl_ms": TTL,
            "reserve_ms": RESERVE,
            "fresh_ms": FRESH,
            "service_ms_per_request": 5,
            "first_failure_ms": 600,
            "cold_rtt": 3,
            "warm_rtt": 1,
            "metadata_rtt": 4,
            "cart_rtt": 3,
        },
    }


def chronology(row):
    clocks = []
    for step in row["steps"]:
        start, body, end = step["csv"]
        observed = shop.run.source.parse(body.encode("ascii"))[0] * 1000
        saved = step["edit"][1]["at"]
        lo, hi = max(start, observed), min(end, observed + 999)
        need(saved <= lo <= hi)
        clocks.append((saved, lo, hi))
    need(len(clocks) == 3)
    return clocks


def collect(module):
    data = module.read()
    grades = module.grade(data)["cases"]
    targets = {}
    clocks = {}
    eligible = 0
    for key, row in data["cases"].items():
        clocks[key] = chronology(row)
        grade = grades[key]
        if not grade["eligible"]:
            need(grade["status"] != "local_card")
            continue
        eligible += 1
        if grade["status"] != "local_card":
            need(key in ("late", "clock_gap"))
            continue
        step = row["steps"][-1]
        saved = clocks[key][-1][0]
        posted = step["publish"][2]
        claim = step["clocks"][-1]
        cart_start, cart, cart_end = step["fresh"]
        if module is screen:
            need(grade["timely"] and grade["ms"] >= 3000)
            final = step["send"][0]
            cleared = TTL - grade["margin_ms"]
            first = grade["first_ms"]
        else:
            final = step["finish"][0]
            cleared = 0
            first = final - saved
        high = max(
            s["publish"][1]["end"]
            for s in row["steps"]
            if s["carts"][SKU][1]["total"] > 100000
        )
        hard = (
            min(
                row["watch"]["stop"] * 1000,
                step["edit"][1]["until"],
                (high + 10800) * 1000,
            )
            - saved
        )
        need(
            saved
            <= posted
            <= claim
            <= cart_start
            <= cart["at"]
            <= cart_end
            <= final
            <= first + saved
        )
        need(final < cart["at"] + FRESH and hard > TTL)
        targets[key] = {
            "posted": posted,
            "save_phase": saved % 1000,
            "publish": posted - saved,
            "claim": claim - saved,
            "cart_ms": cart_end - cart_start,
            "cart_age": final - cart["at"],
            "final": final - saved,
            "first": first,
            "cleared": cleared,
            "hard": hard,
        }
    need(eligible == len(targets) + 2)
    return targets, clocks, eligible


def calibration():
    durations = {}
    for label, group in (
        (
            "finish",
            [
                r["final"]["carts"][SKU]
                for r in finish.read()["cases"]
                if r["case"].startswith("natural_") and r["arm"] == "only"
            ],
        ),
        (
            "wake",
            [
                r["steps"][-1]["visit"]["carts"][SKU]
                for r in wake.read()["cases"]
                if r["case"] in ("direct", "hidden")
            ],
        ),
        (
            "scout",
            [
                b["cart"]
                for r in scout.read()["cases"]
                if r["case"] in ("direct", "hidden")
                for b in r["steps"][-1]["visit"]["batches"]
                if "cart" in b
            ],
        ),
    ):
        durations[label] = sorted(end - start for start, _, end in group)
    return durations


def supply(path, rtt):
    return {"cold": 3 * rtt + 5, "warm": rtt + 5, "metadata": 4 * rtt + 10}[path]


def limits(rows, path, rtt, slow=0, attest=False, shift=0):
    # Each limit is the minimum integral TTL at zero wait, inclusive.
    # Hard expiry and the cart age cannot be relaxed by a longer TTL.
    net = supply(path, rtt)
    out = []
    for row in rows.values():
        penalty = 0 if attest else (row["save_phase"] + shift) % 1000
        cart = 3 * rtt + max(0, slow - row["cart_ms"])
        claim = row["claim"] + net + RESERVE + penalty
        final = max(row["final"] + RESERVE, row["cleared"]) + net + cart
        out.append(
            (
                row["posted"] + shift,
                max(claim, final) + 1,
                row["hard"] - final if row["cart_age"] + cart < FRESH else 0,
                row["first"] + net + cart,
            )
        )
    return out


def capacity(point):
    _, floor, slots, _ = point
    return max(0, min(TTL - floor + 1, slots))


def retry(period, failed):
    return ((600 + period - 1) // period) * period if failed else 0


def evaluate(points, period, failed=False):
    delay = retry(period, failed)
    combined = [0] * period
    latencies = []
    for at, floor, slots, first in points:
        for phase in range(period):
            wait = (phase - at) % period + delay
            combined[phase] += int(floor + wait <= TTL and wait < slots)
            latencies.append(first + wait)
    hits = sum(combined)
    need(hits == sum(min(period, max(0, capacity(v) - delay)) for v in points))
    latest = period - 1 + delay
    required = (
        max(p[1] for p in points) + latest
        if min(p[2] for p in points) > latest
        else None
    )
    exact(required is not None and required <= TTL, min(combined) == len(points))
    latencies.sort()
    return {
        "hits": hits,
        "phases": period,
        "worst": min(combined),
        "best": max(combined),
        "all": combined.count(len(points)),
        "minimum_ttl_ms": required,
        "p95_ms": latencies[(95 * len(latencies) - 1) // 100],
        "max_ms": latencies[-1],
    }


def boundary(points, service, failed=False):
    # The largest 95% period cannot exceed the average available slots / .95.
    caps = list(map(capacity, points))
    safe = mean = None
    for period in range(service, 100 * sum(caps) // (95 * len(caps)) + 1):
        lost = retry(period, failed)
        if min(caps) >= period + lost:
            safe = period
        if 100 * sum(min(period, max(0, c - lost)) for c in caps) >= 95 * period * len(
            caps
        ):
            mean = period
    return safe, mean


def sweep(rows, path, rtt, failed=False):
    service = supply(path, rtt)
    points = limits(rows, path, rtt)
    safe, mean = boundary(points, service, failed)
    return {
        "service_ms": service,
        "safe_ms": safe,
        "mean95_ms": mean,
        "rows": {str(p): evaluate(points, p, failed) for p in PERIODS if p >= service},
    }


def shifted(clocks):
    counts = Counter()
    for shift in range(1000):
        admitted = [0, 0]
        for triple in clocks.values():
            saves = [(s + shift) // 1000 for s, _, _ in triple]
            if not saves[0] < saves[1] < saves[2]:
                continue
            for k, bound in enumerate((2, 1)):
                admitted[k] += all(
                    (r[bound] + shift) // 1000 == save
                    for r, save in zip(triple, saves, strict=True)
                )
        need(admitted[0] <= admitted[1])
        counts[tuple(admitted)] += 1
    return {
        "cases": len(clocks),
        "phase_count": 1000,
        "guaranteed": sum(x * n for (x, _), n in counts.items()),
        "possible": sum(y * n for (_, y), n in counts.items()),
        "distribution": [[*key, n] for key, n in sorted(counts.items())],
    }


def joint(rows, clocks):
    # 1,000 source offsets crossed with a shared 300 ms reader phase.
    # Marginal hit sums can be counted exactly from each waiting window.
    base = limits(rows, "cold", 50, attest=True)
    guaranteed = possible = before_gate = 0
    for shift in range(1000):
        points = limits(rows, "cold", 50, shift=shift)
        for key, point in zip(rows, points, strict=True):
            hits = min(300, capacity(point))
            before_gate += hits
            triple = clocks[key]
            ticks = [(a + shift) // 1000 for a, _, _ in triple]
            if not ticks[0] < ticks[1] < ticks[2]:
                continue
            if all(
                (lo + shift) // 1000 == tick
                for (_, lo, _), tick in zip(triple, ticks, strict=True)
            ):
                possible += hits
            if all(
                (hi + shift) // 1000 == tick
                for (_, _, hi), tick in zip(triple, ticks, strict=True)
            ):
                guaranteed += hits
    upper = 1000 * sum(min(300, capacity(v)) for v in base)
    need(guaranteed <= possible <= before_gate <= upper)
    return {
        "phases": 300000,
        "guaranteed": guaranteed,
        "possible": possible,
        "without_csv_gate": before_gate,
        "attested": upper,
    }


def site(module, prior):
    rows, clocks, eligible = collect(module)
    n = len(rows)
    screen_site = module is screen
    need(n == (4 if screen_site else 8))
    paths = {
        method: {str(r): sweep(rows, method, r) for r in RTTS}
        for method in ("cold", "warm", "metadata")
    }
    paths["outage"] = {str(r): sweep(rows, "cold", r, True) for r in RTTS}
    now = {str(r): evaluate(limits(rows, "warm", r), 1) for r in RTTS}
    cart = {}
    for k, v in prior.items():
        points = limits(rows, "cold", 50, slow=max(v))
        cart[k] = {
            "safe_ms": boundary(points, supply("cold", 50))[0],
            "at300": evaluate(points, 300),
        }
    return rows, {
        "eligible": eligible,
        "completed": n,
        "conditions": len(clocks),
        "endpoint": "first_pixel" if screen_site else "card",
        "cases": {
            k: {field: v for field, v in row.items() if field != "posted"}
            for k, row in rows.items()
        },
        "paths": paths,
        "instant_warm": now,
        "cart_stress": cart,
        "clock": shifted(clocks),
        "ordinary_clock": shifted(
            {k: v for k, v in clocks.items() if k != "clock_gap"}
        ),
        "joint": joint(rows, clocks),
    }


def control():
    # The last admissible integer, a shared phase with opposing windows,
    # a missed first post and independent cart expiry.
    a = (0, TTL - 1, 9999, 0)
    b = (2, TTL - 1, 9999, 0)
    need(evaluate([a, b], 4)["worst"] == evaluate([a, b], 4)["best"] == 1)
    need(evaluate([a, a], 4)["all"] == 2)
    need(evaluate([a], 2)["minimum_ttl_ms"] == TTL)
    need(evaluate([a], 3)["minimum_ttl_ms"] == TTL + 1)
    need(evaluate([a], 1, True)["hits"] == 0)
    need(evaluate([(0, 1, 0, 0)], 1)["minimum_ttl_ms"] is None)
    need(boundary([a], 1) == (2, 2))
    need(
        shifted({"demo": [(0, 100, 200), (1000, 1100, 1200), (2000, 2100, 2200)]})[
            "guaranteed"
        ]
        == 800
    )


def compute():
    control()
    prior = calibration()
    _, card = site(shop, prior)
    rows, pixels = site(screen, prior)
    transfer = {}
    for r in RTTS:
        safe = card["paths"]["cold"][str(r)]["safe_ms"]
        transfer[str(r)] = (
            None
            if safe is None
            else {"period": safe, **evaluate(limits(rows, "cold", r), safe)}
        )
    costs = {}
    for period in PERIODS:
        calls = 3600000 // period
        costs[str(period)] = {
            "requests": calls,
            "connections": calls,
            "idle_bytes": calls * 1024,
            "cpu_ms": calls,
            "separate_16": calls * 16,
        }
    return {
        "sources": sources(),
        "sites": {"card": card, "screen": pixels},
        "calibration": prior,
        "transfer": transfer,
        "idle_per_hour": costs,
    }


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    exact(compute(), doc)
    return doc


if __name__ == "__main__":
    report = read()
    for endpoint, site_data in report["sites"].items():
        print(endpoint, site_data["completed"], "/", site_data["eligible"])
        for path, runs in site_data["paths"].items():
            print(
                path,
                [(r, runs[str(r)]["safe_ms"], runs[str(r)]["mean95_ms"]) for r in RTTS],
            )
