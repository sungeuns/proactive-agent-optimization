"""Validate merchant clocks, PriceBuddy writes, cart totals and isolated pixels."""

import json
from datetime import datetime, timezone
from itertools import combinations

from . import lantern_forecast_repeat as repeat
from . import lantern_forecast_run as lab
from .lantern_forecast_run import CASES, MODES, need

FILE = lab.ROOT / "results/measured/lantern-forecast.json"
PIN = "8dbda760654fd9feffb504c5915d2001cd452a41dbbdd78a2c549681179793e0"
SECOND = FILE.with_name("lantern-forecast-repeat.json")
SECOND_PIN = "37cee561e733a2c1438e8609a59f54adec113f75c1eaea74723b0fc342687134"


def canonical(obj):
    return (
        json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        + "\n"
    ).encode()


def exact(value, expected):
    need(canonical(value) == canonical(expected))


def load(again=False):
    raw = (SECOND if again else FILE).read_bytes()
    need(lab.digest(raw) == (SECOND_PIN if again else PIN))
    data = json.loads(raw)
    need(canonical(data) == raw)
    return data


def cart(value, amount):
    start, row, finish = value
    need(0 < start <= finish)
    exact(
        row,
        {
            "status": "added",
            "sku": "LEAD-B",
            "id": 11,
            "currency": "KRW",
            "decimals": 0,
            "shipping": 2500,
            "fee": 0,
            "tax": 0,
            "unit": amount,
            "total": amount + 2500,
        },
    )


def frames(record, at, close):
    sent, samples = record
    need(at <= sent < close)
    last = sent
    begin = None
    duration = 0
    first = None
    cleared = None
    gap = 0
    for t, state, end in samples:
        need(last <= t <= end and state in ("blank", "exact", "unknown"))
        gap = max(gap, end - last)
        if state == "exact":
            need(end < close and cleared is None)
            if first is None:
                first = end
            if begin is None or end - last > 100:
                begin = end
            duration = max(duration, t - begin)
        else:
            begin = None
            if state == "blank" and first is not None and cleared is None:
                cleared = end
        last = t
    need(last >= close and samples[-1][1] == "blank" and first is not None)
    return {
        "visible": duration,
        "gap": gap,
        "first": first,
        "cleared": cleared,
        "ok": int(duration >= 500 and cleared is not None and cleared < close),
    }


def arm(case, page, key, db, row, totals, at, window, unit):
    raw, hint = lab.parse(page, key)
    exact(row["hint"], hint)
    exact(db["key"], key)
    exact(db["price"], unit)
    exact(db["current"], unit)
    (request,) = db["requests"]
    exact(request[1], lab.digest(raw.encode()))
    need(at <= db["start"] <= request[0] <= db["finish"])
    need(db["start"] // 1000 <= db["last"] <= db["finish"] // 1000)
    alert = unit <= 98000
    exact(db["notified"], alert)
    exact(db["title"], f"Price drop: LEAD-B (₩{unit:,})" if alert else None)
    totals[key] += alert
    exact(db["total"], totals[key])
    if not alert:
        exact(sorted(row), ["db", "hint"])
        return {}
    exact(lab.window(page), window)
    actual = row["cart"][1]["unit"]
    if actual != unit:
        need(
            actual == 111000
            and row["cart"][0] >= window[1]
            and row["cart"][2] >= window[1] + 1000
        )
    cart(row["cart"], actual)
    t = row["decision"]
    need(db["finish"] <= row["cart"][0] <= row["cart"][2] <= t)
    permit = (
        actual == unit
        and unit + 2500 <= 100000
        and window[0] <= t
        and t + 900 < window[1]
        and case != "revoke"
    )
    exact("screen" in row, permit)
    if not permit:
        return {
            "state": "over"
            if unit + 2500 > 100000
            else "expired"
            if db["start"] >= window[1]
            else "late"
        }
    x = frames(row["screen"], t, window[1])
    return x | {"state": "seen" if x["ok"] else "short"}


def verify(data):
    again = data["writer"] == "forecast-repeat"
    exact(data["writer"], "forecast-repeat" if again else "forecast")
    exact(data["sources"], repeat.sources() if again else lab.sources())
    cases = repeat.CASES if again else CASES
    exact(data["orders"], {"count": 0})
    exact(data["upstream"], lab.lab.UPSTREAM)
    exact(
        data["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(
        data["pricebuddy"],
        {"arms": list(MODES), "cache": 720, "laravel": "13.47.0", "php": "8.5.4"},
    )
    exact(
        data["store"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    exact(data["servers"], ["1.12.2 (2025-03-05)"] * 6)
    for key in MODES:
        exact(sorted(data["templates"][key].values()), ["blank", "exact", "wrong"])
    totals = dict.fromkeys(MODES, 0)
    output = {}
    previous = 0
    for i, (case, r) in enumerate(zip(cases, data["cases"], strict=True)):
        announced, actual, edit = cases[case]
        exact(r["case"], case)
        zero = r["epoch"]
        need(
            previous
            <= r["initial"][0]
            <= r["initial"][2]
            <= r["prior"][0]
            <= r["prior"][2]
            < zero
            and zero % 1000 == 0
        )
        sale = 97501 if case == "over" else 97500
        initial = zero + announced * 1000
        opening = zero + actual * 1000 if actual else None
        closing = opening + 3000 if opening else None

        def scheduled(t):
            return {"jobs": [t // 1000, t // 1000 + 3] if t else [], "regular": 111000}

        exact(r["initial"][1], scheduled(initial))
        cart(r["prior"], 111000)
        cart(r["after"], 111000)
        previous = r["after"][2]
        need(("edit" in r) == bool(edit))
        if edit:
            exact(r["edit"][1], scheduled(opening))
            need(zero + edit <= r["edit"][0] <= r["edit"][2] < (opening or initial))
        if case == "revoke":
            need(zero + 300 <= r["revoked"] < zero + 1500)
        if actual:
            for step, when, price, was in (
                ("start", opening, sale, 111000),
                ("end", closing, 111000, sale),
            ):
                a, x, b = r[step]
                need(when <= a <= b < when + 1000)
                exact(
                    [x[k] for k in ("edge", "due", "saved", "was")],
                    [step, when // 1000, price, was],
                )
            cart(r["active"], sale)
            need(r["start"][2] <= r["active"][0] <= r["active"][2] < closing)
            need(r["end"][2] <= r["boundary"][0] <= r["boundary"][2] < r["after"][0])
            need(r["after"][0] >= closing + 1150)
            price = r["boundary"][1]["unit"]
            need(price in (sale, 111000))
            cart(r["boundary"], price)
        else:
            need(not {"start", "end", "active", "boundary"}.intersection(r))
        order = MODES[i % 6 :] + MODES[: i % 6]
        scores = {
            k: {
                "state": "revoked" if case == "revoke" else "quiet",
                "checks": [],
                "db": 0,
                "ok": 0,
            }
            for k in order
        }
        todo = {k: 0 for k in order}
        last = r["prior"][2]
        for b in r["reads"]:
            a, page, f = b["page"]
            target = b["target"]
            need(last <= a <= f and target == min(todo.values()) and target <= a)
            need(target or f < zero)
            if edit:
                need(f < r["edit"][0] or a >= r["edit"][2])
            shown = opening if edit and a >= r["edit"][2] else initial
            active = bool(actual and opening <= a < closing)
            # The end job stored the regular price. The storefront can still
            # expose the sale through that clock second. Require independent
            # cart evidence and the original deadline, never extend eligibility.
            boundary = bool(
                actual
                and closing <= a <= f < closing + 1000
                and r["boundary"][2] <= a
                and r["boundary"][1]["unit"] == sale
            )
            amount = sale if active or boundary else 111000
            due = shown if shown and f < shown else None
            actual_hint = lab.PATTERN.findall(page["html"])
            expected = (
                [
                    datetime.fromtimestamp(due // 1000, timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
                ]
                if due
                else []
            )
            exact(actual_hint, expected)
            exact(page["schema"]["offers"][0]["price"], str(amount))
            exact(lab.window(page), [opening, closing] if active or boundary else None)
            keys = [key for key in order if todo.get(key) == target]
            last = f
            for key, row in zip(keys, b["users"], strict=True):
                del todo[key]
                db = row["db"]
                value = arm(
                    case, page, key, db, row, totals, last, [opening, closing], amount
                )
                last = db["finish"]
                score = scores[key]
                score["checks"].append(target - zero if target else None)
                exact(row["hint"], None if key in ("plain", "early") else due)
                if db["notified"]:
                    score.update(db=1, **value)
                elif case != "revoke":
                    count = len(score["checks"]) - 1
                    if count == 2:
                        continue
                    if again and key in ("plain", "early"):
                        nxt = (
                            zero
                            + ((6250, 10250) if key == "plain" else (4250, 8250))[count]
                        )
                    elif key == "early":
                        nxt = zero + (8500 if count else 2500)
                    else:
                        first = (
                            (4500 if key == "refresh" else 3350)
                            if again
                            else (1500 if key == "refresh" else 4500)
                        )
                        nxt = zero + (10500 if count else first)
                        if row["hint"]:
                            nxt = due + 500 if count else min(nxt, due + 500)
                    need(last < nxt)
                    todo[key] = nxt
        need(not todo and last <= r["after"][0])
        output[case] = scores
    return output


def summary(scores):
    return {
        k: {
            "reads": sum(len(row[k]["checks"]) for row in scores.values()),
            "db": sum(row[k]["db"] for row in scores.values()),
            "shown": sum(row[k]["ok"] for row in scores.values()),
            "false": sum(
                row[k]["ok"]
                for c, row in scores.items()
                if c in ("over", "revoke", "cancel")
            ),
        }
        for k in MODES
    }


def best_fixed(budget):
    # First instant at which each nonempty set of feasible events starts.
    # Both checks are made at common offsets across events. No scheduling hints.
    times = [
        s * 1000
        for c, (_, s, _) in CASES.items()
        if c not in ("cancel", "over", "revoke")
    ]
    return max(
        (sum(any(t <= x and x + budget < t + 3000 for x in pair) for t in times), pair)
        for pair in combinations(sorted(set(times)), 2)
    )


if __name__ == "__main__":
    evidence = load()
    print(summary(verify(evidence)))
    later = verify(load(True))
    for group in (True, False):
        print(summary({k: v for k, v in later.items() if (k in CASES) == group}))
    print(
        "two fixed, optimistic", [(d, best_fixed(d)) for d in [0, 500, 999, 1000, 1400]]
    )
