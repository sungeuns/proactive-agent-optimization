"""Reconcile shared WooCommerce receipts, merchant observations, HTTPS and five displays."""

import argparse
import hashlib
import json
from itertools import pairwise
from pathlib import Path

from tools import agenda as a
from tools.sale_times import require, unique

from . import beacon_live as lab
from . import swift_check

RESULT = swift_check.RESULT.with_name("beacon.json")
decode = swift_check.wire.prev.decode
traffic = swift_check.wire.prev.traffic


def record(name):
    return json.loads(lab.path(name).read_bytes(), object_pairs_hook=unique)


def cart(r):
    first, receipt, p = r["first"], r["cart"], r["policy"]
    require(
        p == lab.wire.grant(first["at"], "save") | {"cadence": 3, "until": p["until"]}
    )
    require(first["at"] + 1000 < r["start"] * 1000 <= receipt["at"])
    require(
        first["state"] == "regular"
        and not first["alerts"]
        and not first["private"]
        and first["spent"] == 0
    )
    require(first["next"] == first["at"] + 3000 <= receipt["at"])
    for i, item in enumerate((first, receipt)):
        on = bool(i)
        require(
            item["page"]
            == {"sale": on, "unit": 97500 if on else 111000, "check_at": None}
        )
        require(item["reads"] == i + 1 and not item["hide"])
        traffic(
            item["public"], item["at"], item.get("checked", r["start"] * 1000), [200]
        )
    require(
        receipt["state"] == "checked"
        and receipt["spent"] == 1
        and receipt["next"] is None
    )
    require(
        receipt["values"] == [97500, 2500, 0, 100000]
        and receipt["subcodes"] == [200, 201]
    )
    stamp = receipt["checked"]
    traffic(receipt["private"], receipt["public"][-1][1], stamp, [200, 207])
    proof = receipt["proof"]
    a.valid(proof, p, receipt["private"][-1][0], stamp)
    require(
        proof["unit"] == 97500
        and proof["start"] == r["start"]
        and proof["end"] == r["start"] + 20
    )
    expiry = (r["start"] + 19) * 1000
    require(
        receipt["alerts"]
        == [
            {
                "number": 1,
                "sku": "LEAD-B",
                "checked": stamp,
                "total": 100000,
                "expires": expiry,
                "hide_by": stamp + a.n.k.DISPLAY,
            }
        ]
    )
    require(
        stamp
        <= r["changing"]
        <= r["changed"]
        <= r["finish"]
        < stamp + a.n.k.DISPLAY
        < expiry
        <= p["until"] * 1000
    )


def truth(r, phase, change):
    z = r["zero"]
    if phase == "before":
        require(r["changed"] <= z - 180)
    else:
        require(z + 530 <= r["changing"] <= r["changed"] < z + 1000)
    b = r["base"]
    for counters in (b, r["after"]):
        require(set(counters) == {"product", "shipping"})
        require(all(type(v) is int and v >= 0 for v in counters.values()))
    bump = {"price": 1, "reset": 1, "same": 1, "stock": 1, "back": 2}.get(change, 0)
    require(
        r["after"]
        == {
            "product": b["product"] + bump,
            "shipping": b["shipping"] + int(change == "shipping"),
        }
    )
    expected = {"price": 97501, "reset": 111000, "same": 97500, "back": 97500}.get(
        change
    )
    require(
        r.get("unit") == expected
        and r.get("temporary") == (97501 if change == "back" else None)
    )
    if change == "stock":
        require(r["stock"] is False and "truth" not in r)
        return False
    require("stock" not in r)
    unit = expected or 97500
    shipping = 4000 if change == "shipping" else 2500
    require(
        r["truth"]
        == {
            "sku": "LEAD-B",
            "unit": unit,
            "shipping": shipping,
            "fee": 0,
            "total": unit + shipping,
        }
    )
    return unit + shipping == 100000 and change != "stop"


def validate_polls(name, r, m):
    phase, change, push, outage = lab.CASES[name]
    z = r["zero"]
    lane = r["lanes"][m]
    logs = lane["polls"]
    tags = m in lab.client.REVISIONS
    checks = iter(logs)
    receipt = r["cart"]
    if tags:
        idx, t, u, code, n, v = next(checks, [None] * 6)
        require(idx == -1 and r["start"] * 1000 <= t <= u <= receipt["at"])
        require(
            code == 200
            and n == len(lab.render(m, r["base"]))
            and v == lab.client.parse(m, lab.render(m, r["base"]))
        )
    why = "limit"
    sent = True
    deadline = z + lab.WINDOW
    if m == "push" and (change == "stop" or push):
        why = "stop" if change == "stop" else "notice"
        sent = phase == "during"
        deadline = r["changed"]
    if m != "push":
        for slot in lab.SLOTS:
            if change == "stop" and z + slot > r["changed"]:
                why, deadline = "stop", r["changed"]
                break
            idx, begin, done, code, size, value = next(checks, [None] * 6)
            require(idx == slot and z + slot <= begin <= done < z + slot + 450)
            before = done < r["changing"]
            after = begin >= r["changed"]
            require(before or after or (slot == 500 and phase == "during"))
            if tags:
                if outage and after:
                    require(code == 503 and size == 0 and value is None)
                    why = "unavailable"
                else:
                    counters = r["after"] if after else r["base"]
                    raw = lab.render(m, counters)
                    require(
                        code == 200
                        and size == len(raw)
                        and value == lab.client.parse(m, raw)
                    )
                    if value != logs[0][5]:
                        why = "revision"
            else:
                price = r.get("unit", 97500) if after else 97500
                require(
                    code == 200
                    and 0 < size <= 8192
                    and value
                    == {"unit": price, "sale": price != 111000, "check_at": None}
                )
                if price != 97500:
                    why = "price"
            if why != "limit":
                sent, deadline = slot != 0, done
                break
    require(next(checks, None) is None and lane["reason"] == why)
    require(("sent" in lane) == sent == ("closed" in lane))
    if sent:
        low = z if m == "push" else logs[int(tags)][2]
        require(low <= lane["sent"] < z + 450)
        require(deadline <= lane["closed"] < deadline + 150)


def screen(r, m, valid):
    lane = r["lanes"][m]
    frames = decode(lane["frames"])
    gaps = [b[0] - a[0] for a, b in pairwise(frames)]
    require(0 < min(gaps) <= max(gaps) <= 100)
    require(
        frames[0][0] < 0
        and frames[-1][0] > lab.WINDOW + 100
        and frames[0][1] == frames[-1][1] == "blank"
    )
    require(all(k in ("blank", "exact", "unknown") for _, k in frames))
    unknown = [t for t, k in frames if k == "unknown"]
    on = [t for t, k in frames if k == "exact"]
    require(bool(on) == ("sent" in lane))
    if on:
        require(all(s == "exact" for t, s in frames if on[0] <= t <= on[-1]))
        require(
            lane["sent"] - r["zero"]
            <= on[0]
            <= on[-1]
            <= lane["closed"] - r["zero"] + max(gaps)
        )
    boundary = r["changed"] - r["zero"]
    # Do not infer content. An unclassified onset cannot prove a valid hit.
    # Permit one transition only when the visible span is independently proven.
    # Never count unknown time as a correct or stale price.
    if unknown:
        require(not valid and on and len(unknown) == 1)
        require(lane["sent"] - r["zero"] <= unknown[0] < on[0])
        require(on[0] < boundary or boundary <= unknown[0] < on[0] < on[-1])
        require(on[0] - unknown[0] <= max(gaps))
    correct = [t for t in on if valid or t < boundary]
    stale = [t for t in on if not valid and t >= boundary]

    def span(samples):
        return samples[-1] - samples[0] if samples else 0

    return {
        "unknown_ms": unknown,
        "shown": bool(on),
        "hit": valid and span(correct) >= 3000,
        "valid_ms": span(correct),
        "stale_ms": span(stale),
        "stale_seen": bool(stale),
        "gap_ms": max(gaps),
        "http": len(lane["polls"]),
        "bytes": sum(v[4] for v in lane["polls"]),
        "reason": lane["reason"],
    }


def verify(name, r, *, modes=lab.MODES, audit=validate_polls):
    phase, change, push, outage = lab.CASES[name]
    require(
        r["controller"]
        == hashlib.sha256(Path(lab.client.__file__).read_bytes()).hexdigest()
    )
    require(r["kit"] == lab.swift_faults.SHA)
    k = list(lab.CASES).index(name) % len(modes)
    require(tuple(r["lanes"]) == modes[k:] + modes[:k])
    require(len(r["calibration"]) == len(modes))
    for marks in r["calibration"]:
        require(
            set(marks) == {"blank", "exact", "wrong"} and len(set(marks.values())) == 3
        )
        require(all(len(v) == 64 and int(v, 16) > 0 for v in marks.values()))
    cart(r)
    valid = truth(r, phase, change)
    for m in modes:
        audit(name, r, m)
    return {
        "phase": phase,
        "change": change,
        "push": push,
        "outage": outage,
        "valid": valid,
        "changed_ms": r["changed"] - r["zero"],
        "methods": {m: screen(r, m, valid) for m in modes},
    }


def report():
    lab.swift_faults.archive()
    cases = {}
    last = 0
    for name in lab.CASES:
        r = record(name)
        require(r["cart"]["at"] > last)
        cases[name] = verify(name, r)
        last = r["finish"]
    sums = {
        m: {
            k: sum(v["methods"][m][k] for v in cases.values())
            for k in ("hit", "stale_seen", "stale_ms", "http", "bytes")
        }
        for m in lab.MODES
    }
    return {
        "cases": cases,
        "totals": sums,
        "eligible": sum(v["valid"] for v in cases.values()),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = report()
    if cli.parse_args().write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(json.loads(RESULT.read_bytes(), object_pairs_hook=unique) == data)
    print(data["totals"])
