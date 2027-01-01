"""Validate the private-process overlap experiment from public projections only."""

import json
from collections import Counter
from statistics import median

from optional.woo import settle as lab
from tools.sale_times import require


def read(snapshot=False):
    raw = (lab.SNAPSHOT if snapshot else lab.REPORT).read_bytes()
    data = json.loads(raw)
    require(raw == json.dumps(data, separators=(",", ":")).encode() + b"\n")
    return data


def same(a, b):
    require(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def stamp(t, after=0):
    require(type(t) is int and t >= after)
    return t


def state(fee, auto):
    return [fee, "on" if auto else "off"]


def cache(fee, auto):
    return [fee, None] if auto else [None, fee]


def amounts(fee):
    return [97500, 2500, fee, 100000 + fee]


def request(
    record,
    after,
    status,
    fee,
    auto,
    *,
    empty=False,
    barrier=None,
    warm=False,
    mode="normal",
    initial=None,
):
    begin = stamp(record["begin"], after + 1)
    done = stamp(record["done"], begin + 1)
    marks = []
    calculated = observed = fee
    expected_hint = fee
    if barrier is not None:
        marks = [barrier]
        phase = barrier["point"]
        left = stamp(barrier["begin"], begin)
        right = stamp(barrier["resume"], left + 1)
        require(right < done)
        had_key = warm or auto or (phase == "after" and mode != "db")
        prior = cache(initial, auto) if had_key else [None, None]
        invalidate = mode == "both" or (not auto and mode == "key")
        retained = [None, None] if invalidate else prior
        observed = initial if had_key and not invalidate else fee
        expected_hint = fee if mode == "db" else observed
        calculated = initial if phase == "after" else expected_hint
        same(
            barrier,
            {
                "point": phase,
                "begin": left,
                "resume": right,
                "ack": barrier["ack"],
                "before": state(initial, auto),
                "after": state(fee, auto),
                "cache": prior,
                "cached": prior,
                "retained": retained,
            },
        )
    charges = record["charges"]
    require(
        type(charges) is list
        and len(charges) == (0 if empty else 1 if status == 201 else 2)
    )
    t = begin
    for when, value in charges:
        t = stamp(when, t)
        require(t <= done)
        same(value, calculated)
        if barrier:
            require(
                t <= barrier["begin"]
                if barrier["point"] == "after"
                else t >= barrier["resume"]
            )
    same(
        record,
        {
            "begin": begin,
            "done": done,
            "status": status,
            "early": initial if warm else None,
            "barriers": marks,
            "charges": charges,
            "cart": None if empty else amounts(calculated),
            "hint": expected_hint,
            "option": observed,
            "db": state(fee, auto),
            "cache": cache(observed, auto),
        },
    )
    return done


def verify(report, snapshot=False):
    require(set(report) == {"versions", "rows", "opened", "inventory"})
    same(
        report["versions"],
        {
            "wordpress": "7.2",
            "woocommerce": "11.4.1",
            "php": "8.5.4",
            "database": "11.8.6",
            "timezone": "Asia/Seoul",
            "db_schema": "11.4.1",
        },
    )
    same(
        report["inventory"],
        {"units": 1, "stored": 1, "held": 0, "reservations": 0, "orders": 0},
    )
    same(report["opened"], 24 if snapshot else 116)
    cursor = 0
    for row, case in zip(
        report["rows"], lab.snapshot_cases() if snapshot else lab.cases(), strict=True
    ):
        require(
            set(row)
            == {
                "case",
                "setup",
                "prep",
                "woke",
                "edits",
                "release",
                "blocked",
                "follow",
                "independent",
            }
        )
        same(row["case"], case)
        auto, path, warm, mode, phase, edit = case
        initial = 2200 if edit == "lower" else 0
        same(row["setup"], {"state": state(initial, auto)})
        address = path == "address"
        for r, status in zip(
            row["prep"], [200] if address else [200, 200, 201], strict=True
        ):
            cursor = request(r, cursor, status, initial, auto, empty=status == 200)
        waited = row["blocked"]
        (barrier,) = waited["barriers"]
        same(barrier["point"], phase)
        same(barrier["ack"], edit != "timeout")
        wake = stamp(row["woke"], barrier["begin"])
        if edit == "timeout":
            require(barrier["resume"] - barrier["begin"] >= 59_000_000)
        release = stamp(row["release"], wake + 1)
        for actor, values in zip(row["edits"], lab.writes(edit), strict=True):
            when = stamp(
                actor["begin"], max(wake, waited["done"] if edit == "timeout" else wake)
            )
            prev = initial
            for (price, ok, actual, t), amount in zip(
                actor["writes"], values, strict=True
            ):
                when = stamp(t, when)
                same([price, ok], [amount, amount != prev])
                require(
                    type(actual) is int
                    and (actual in (1100, 2200) if edit == "race" else actual == amount)
                )
                prev = amount
            require(stamp(actor["done"], when) < release)
            final = actor["state"][0]
            if edit == "race":
                require(final in (1100, 2200))
            else:
                same(final, initial if edit == "rollback" else prev)
            same(
                actor,
                {
                    "begin": actor["begin"],
                    "writes": actor["writes"],
                    "state": state(final, auto),
                    "done": actor["done"],
                },
            )
        if edit != "timeout":
            require(release <= barrier["resume"])
        if edit == "race":
            final = barrier["after"][0]
            require(final in (1100, 2200))
        during = (
            initial
            if edit == "timeout" or (snapshot and edit == "repeatable")
            else final
        )
        if snapshot:
            require(len(row["edits"]) == 1 and len(row["edits"][0]["writes"]) == 1)
            waited = waited.copy()
            same(waited.pop("db_outside"), state(final, auto))
        cursor = request(
            waited,
            cursor,
            200,
            during,
            auto,
            empty=address,
            barrier=barrier,
            warm=warm,
            mode=mode,
            initial=initial,
        )
        cursor = request(
            row["follow"], max(cursor, release), 201 if address else 200, final, auto
        )
        for r, status in zip(row["independent"], (200, 200, 201), strict=True):
            cursor = request(r, cursor, status, final, auto, empty=status == 200)
    return report["rows"]


def aggregate(rows):
    counts = Counter()
    waits = []
    for row in rows:
        blocked = row["blocked"]
        (gate,) = blocked["barriers"]
        latest = row["independent"][-1]["cart"][2]
        cart = blocked["cart"]
        counts.update(
            rows=1,
            signals=int(gate["ack"]),
            rest=len(row["prep"]) + 5,
            read_old=int(blocked["option"] != latest),
            hint_old=int(blocked["hint"] != latest),
            stale_sql=int(blocked["db"][0] != latest),
            populated=int(bool(cart)),
            stale_cart=int(bool(cart) and cart[2] != latest),
            unsafe=int(bool(cart) and cart[3] <= 100000 and latest > 0),
            dissent=int(bool(cart) and blocked["hint"] != cart[2]),
            follow_current=int(row["follow"]["cart"][2] == latest),
        )
        waits.append((gate["resume"] - gate["begin"]) / 1_000_000)
    return dict(counts) | {
        "pause_ms": [round(t, 3) for t in (min(waits), median(waits), max(waits))]
    }


def analyze(report):
    rows = verify(report)
    main = rows[:32]
    return {
        "all": aggregate(rows),
        "acknowledged": aggregate(
            [r for r in rows if r["blocked"]["barriers"][0]["ack"]]
        ),
        "pre_callback": {
            k: aggregate([r for r in main if r["case"][3] == k])
            for k in ("normal", "key", "both", "db")
        },
        "controls": {
            k: aggregate([r for r in rows[32:] if k in r["case"][4:]])
            for k in (
                "lower",
                "same",
                "repeat",
                "rollback",
                "restore",
                "timeout",
                "race",
                "fee",
                "after",
            )
        },
    }


def isolation(report):
    rows = verify(report, True)
    return {
        k: aggregate([r for r in rows if r["case"][-1] == k])
        for k in ("committed", "repeatable")
    }


if __name__ == "__main__":
    print(
        json.dumps(
            {"ordinary": analyze(read()), "isolation": isolation(read(True))}, indent=2
        )
    )
