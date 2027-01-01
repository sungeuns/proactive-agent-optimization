"""Reconstruct all timers from observed inputs, then check cart and screen receipts."""

import json
from datetime import datetime, timezone

from . import lantern_forecast_run as lab
from . import lantern_knock_repeat as repeat
from .lantern_forecast_trial import arm, canonical, cart, exact, summary
from .lantern_knock_run import CASES, FORMAT, MODES, need, sources

FILE = lab.ROOT / "results/measured/lantern-knock.json"
PIN = "d3d39719ebcd68837a061ddb7c12f9eae6ca30f529c401b6c2d4d886c141a392"
SECOND = FILE.with_name("lantern-knock-repeat.json")
SECOND_PIN = "229b8f48a9f279bb4a7afae7ae8b713428d440340e8f7283dc293a8cefa1f6f2"
OUTAGES = list(repeat.CASES)[:8]
MAIN = list(CASES)[:9]
FAULTS = list(CASES)[9:14]
GUARDS = list(CASES)[14:]


def load(again=False):
    raw = (SECOND if again else FILE).read_bytes()
    need(lab.digest(raw) == (SECOND_PIN if again else PIN))
    data = json.loads(raw)
    need(canonical(data) == raw)
    return data


def recipients(again, case, topic):
    if not again:
        return ("time",) if topic == "edit" else ("json", "refresh")
    if case == "neither":
        return ()
    if topic == "edit":
        return () if case == "no_edit" else ("time", "korean")
    return () if case.startswith("no_start") else ("early", "korean", "json", "refresh")


def verify(data):
    again = data["writer"] == "knock-repeat"
    exact(data["writer"], "knock-repeat" if again else "knock")
    exact(data["sources"], repeat.sources() if again else sources())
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
        announced, edits = cases[case]
        actual = edits[-1][1] if edits else announced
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

        events = []

        def queue(topic, seq, at, case=case, events=events):
            if case != "lost":
                for _ in range(3 if case == "copies" else 1):
                    events.append(
                        (
                            at + (2300 if case == "delay" else 0),
                            topic,
                            {"sku": "LEAD-B", "seq": seq},
                        )
                    )

        t0 = zero
        for j, ((ms, t), (save, hook)) in enumerate(
            zip(edits, r["edits"], strict=True), 1
        ):
            expected_time = zero + t * 1000 if t else None
            exact(save[1], scheduled(expected_time))
            exact(hook[1], {"at": hook[1]["at"], "sku": "LEAD-B", "updates": 1})
            need(
                max(t0, ms + zero)
                <= save[0]
                <= hook[1]["at"]
                <= save[2]
                <= hook[0]
                <= hook[2]
                < (expected_time or initial)
            )
            t0 = hook[2]
            queue("edit", j, t0)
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
            exact(
                r["start"][1]["signals"],
                [{"sku": "LEAD-B", "product": 11, "read": opening // 1000}],
            )
            exact(r["end"][1]["signals"], [])
            queue("start", 1, r["start"][2])
            cart(r["active"], sale)
            need(r["start"][2] <= r["active"][0] <= r["active"][2] < closing)
            need(r["end"][2] <= r["boundary"][0] <= r["boundary"][2] < r["after"][0])
            need(r["after"][0] >= closing + 1150)
            price = r["boundary"][1]["unit"]
            need(price in (sale, 111000))
            cart(r["boundary"], price)
        else:
            need(not {"start", "end", "active", "boundary"}.intersection(r))

        for (planned, topic, msg), (at, seen, source, payload) in zip(
            events, r["arrivals"], strict=True
        ):
            exact([at, source, payload], [planned, topic, msg])
            need(at <= seen < r["after"][0])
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
        pending = list(r["arrivals"])
        seen_seq = {}

        def transport(
            before,
            pending=pending,
            todo=todo,
            seen_seq=seen_seq,
            scores=scores,
            case=case,
        ):
            while pending and pending[0][1] <= before:
                _, when, topic, e = pending.pop(0)
                for key in recipients(again, case, topic):
                    if key not in todo or seen_seq.get((topic, key), 0) >= e["seq"]:
                        continue
                    seen_seq[topic, key] = e["seq"]
                    if topic != "edit" or len(scores[key]["checks"]) == 1:
                        todo[key] = min(todo[key], when)

        for b in r["reads"]:
            a, page, f = b["page"]
            target = b["target"]

            transport(a)
            need(last <= a <= f and target == min(todo.values()) and target <= a)
            need(target or f < zero)
            shown = initial
            for (_, t), (save, hook) in zip(edits, r["edits"], strict=True):
                need(f < save[0] or a >= hook[2])
                if a >= hook[2]:
                    shown = zero + t * 1000 if t else None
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

                exact(db["key"], key)
                fmt = FORMAT[key]
                counts = {fmt: totals[key]}
                value = arm(
                    case,
                    repeat.view(page, fmt) if again else page,
                    fmt,
                    db | {"key": fmt},
                    row,
                    counts,
                    last,
                    [opening, closing],
                    amount,
                )
                totals[key] = counts[fmt]
                last = db["finish"]
                score = scores[key]
                n = len(score["checks"])
                need((n == 0) == (target == 0) and n <= 2)
                score["checks"].append(target - zero if target else None)
                exact(row["hint"], None if fmt == "plain" else due)
                if db["notified"]:
                    score.update(db=1, **value)
                elif case != "revoke" and n < 2:
                    if fmt == "plain":
                        nxt = zero + (6250, 10250)[n]
                    else:
                        nxt = due + 500 if due and due > last else zero + 10500
                        if key == "early" and n == 0:
                            nxt = min(nxt, zero + 4500)
                    if last < nxt:
                        todo[key] = nxt
        need(not todo and last <= r["after"][0])
        output[case] = scores
    return output


def groups(scores):
    for subset in (OUTAGES, GUARDS) if "quick" in scores else (MAIN, FAULTS, GUARDS):
        yield summary({k: scores[k] for k in subset})


if __name__ == "__main__":
    report = verify(load())
    for case, group in report.items():
        print(case, *[group[k]["state"] for k in MODES])
    for row in groups(report):
        print(row)
    for row in groups(verify(load(True))):
        print(row)
