"""Replay mail lengths, expected prices, quote and display evidence without any service."""

import argparse
import json
from functools import lru_cache
from statistics import median

from pao.core import require
from tools.basket_choice import verify_quote
from tools.rule_notice import render

from .woo.rule_mail import KEYS, MULTI, documents, wire
from .woo.rule_trial import OUT, PIN, PLAN, ROOT, WIDE, WIDE_OUT
from .woo.screen import decode, encode, inspect

EXAMPLE = ROOT / "examples/rules/measurements.json"


@lru_cache(maxsize=2048)
def length(body):
    # All eight SMTP addresses have the same length, and only the local part differs.
    return len(wire(0, body))


def screen_result(raw, k, bounds):
    screen = raw["screens"][k]
    data = screen["samples"]
    samples = decode(data)
    score = inspect(data, **bounds)
    require(score == screen["score"])
    bad = {}
    for key, i, delay, original in raw["unknown"]:
        if key != k:
            continue
        require(type(i) is int and 0 <= i < len(samples) and i not in bad)
        require(original in ("blank", "exact", "wrong", "unknown"))
        require(delay > 2 or original == "unknown")
        bad[i] = original
    require(
        set(bad) == {i for i, (_, state) in enumerate(samples) if state == "unknown"}
    )
    # Do not replace a late capture with a match. Remove only recognised, late reads.
    secondary = inspect(
        encode(
            [x for i, x in enumerate(samples) if i not in bad or bad[i] == "unknown"]
        ),
        **bounds,
    )
    return score, secondary


def snapshot(price, rev, names, opened=False):
    values = {f"LAB-{i:03}": 120000 + i for i in range(1, len(names))}
    values["UTC"] = price
    return {
        "rev": rev,
        "group": "LAB-KR",
        "rule": {"minimum": 100000, "fee": 15000, "before_coupon": opened},
        "prices": {k: values[k] for k in names},
    }


def quote(proof, price, expected):
    require(proof["start"] <= proof["end"])
    require(
        verify_quote(proof["quote"], "UTC", price, 10000, "required")
        == ("use", expected)
    )


def audit(raw, n, case, size):
    mode, pos, seconds = case
    require(raw["case"] == list(case) and raw["n"] == n and raw["orders"] == 0)
    names = [f"LAB-{i:03}" for i in range(1, size)]
    names.insert(pos, "UTC")
    high = mode in ("both", "outside", "missed")
    gap = mode in ("missed", "missed_rise")
    revoked = mode == "revoked"
    price = 120000 if mode in ("outside", "rise", "missed_rise") else 100000
    eligible = price == 100000 and not revoked
    old = snapshot(120000 if high else 100000, 1, names)
    prior = snapshot(price, 2, names) if gap else old
    fresh = snapshot(price, 3 if gap else 2, names, True)
    require(
        (raw["order"], raw["old"], raw["prior"], raw["current"])
        == (names, old, prior, fresh)
    )
    start, ready, stop = raw["released"], raw["ready"], seconds * 1000
    cutoff = stop - 240
    require(
        0
        <= raw["start"]
        <= start
        <= ready
        < stop
        <= raw["reset"]
        <= raw["after"]["start"]
    )
    require(raw["revoked"] < 0 if revoked else raw["revoked"] is None)
    require(600 <= raw["control"]["start"] <= raw["control"]["end"] < stop)
    quote(raw["control"], price, price - 10000)
    quote(raw["after"], price, 105000 if price == 100000 else 110000)
    require(all(k in KEYS for k, *_ in raw["unknown"]))
    for name in ("calls", "screens", "sent", "read", "receipts"):
        require(raw[name].keys() == set(KEYS))
    band = "wide" if size == 192 else "normal" if mode == "shipping" else "extra"
    row = {
        "band": band,
        "case": list(case),
        "eligible": eligible,
        "ready": ready,
        "released": start,
        "initial": length(render(old)),
        "by": {},
    }
    for k in KEYS:
        published = raw["sent"][k]
        sent = published["sent"]
        mail = raw["read"][k]
        reads = mail["reads"]
        first = min(r[1] for r in sent)
        require(ready <= published["began"] <= published["built"] <= first)
        require(mail["ready"] < 0 and mail["searches"] >= mail["batches"] >= 1)
        bodies = documents(k, fresh, prior)
        require(len(sent) == len(reads) == len(bodies) == (size if k in MULTI else 1))
        for i, (index, began, ack, amount) in enumerate(sent):
            require(i == index and began <= ack and amount == length(bodies[i]))
        if k in MULTI:
            require(sorted(p[0] for p in reads) == list(range(size)))
        else:
            require(reads[0][0] is None)
        wants = (
            not high
            if k == "cached"
            else price == 100000 and not (k == "delta" and gap)
        )
        time = None
        target = None
        last = first
        for idx, read, selected, amount, picks in reads:
            _, began, _, out = sent[idx or 0]
            require(began <= read <= selected and last <= read and amount == out + 129)
            last = selected
            match = idx == pos or idx is None
            require(picks == (["UTC"] if wants and match else []))
            if match:
                target = selected
            if picks:
                time = selected
        if gap and k == "recover":
            require(reads[0][1] <= mail["refresh"] <= target)
        else:
            require(mail["refresh"] is None)
        calls = raw["calls"][k]
        require(len(calls) == int(time is not None and time < cutoff and not revoked))
        commit = None
        if calls:
            call = calls[0]
            require(time <= call["start"])
            quote(call, price, price - 10000)
            if call["end"] >= cutoff:
                require(call["status"] == "slow" and call["commit"] is None)
            else:
                require(call["end"] <= call["commit"])
                require(call["status"] == ("recorded" if eligible else "ineligible"))
                if eligible:
                    commit = call["commit"]
        require(raw["receipts"][k] == ([["UTC", 90000]] if commit is not None else []))
        request = raw["screens"][k]["requested_ms"]
        if commit is not None and commit < cutoff:
            require(commit <= request < stop)
        else:
            require(request is None)
        score, extra = screen_result(
            raw, k, {"start": start, "end": stop, "eligible": eligible}
        )
        if score["brackets"]:
            require(request is not None and request <= score["brackets"][0]["by"])
        row["by"][k] = {
            "count": len(sent),
            "out": sum(x[3] for x in sent),
            "inbox": sum(x[3] for x in reads),
            "wait": time - first if time is not None else None,
            "check": len(calls),
            "record": int(commit is not None),
            "hit": int(score["confirmed"]),
            "missing": int(not score["coverage"]),
            "secondary": int(extra["confirmed"]),
            "refresh": int(mail["refresh"] is not None),
        }
    return row


def read(repeat=False):
    rows = []
    for file, plan, size in ((OUT, PLAN, 48), (WIDE_OUT, WIDE, 192)):
        path = file.with_stem(file.stem + "-repeat") if repeat else file
        log = json.loads(path.read_bytes())
        require(
            log["smtp"] == PIN and log.get("observer") == ("spawn" if repeat else None)
        )
        require(
            log["versions"]
            == {
                "database": "11.8.6",
                "db_schema": "11.4.1",
                "php": "8.5.4",
                "timezone": "UTC",
                "woocommerce": "11.4.1",
                "wordpress": "7.2",
            }
        )
        require(len(log["rows"]) == len(plan))
        for n, case in enumerate(plan):
            rows.append(audit(log["rows"][n], n, case, size))
    return rows


def summary(rows):
    print(
        "coverage",
        sum(not v["missing"] for row in rows for v in row["by"].values()),
        "/",
        len(rows) * 8,
    )
    for name in ("normal", "extra", "wide"):
        group = [r for r in rows if r["band"] == name]
        print(
            name,
            "n",
            len(group),
            "eligible",
            sum(r["eligible"] for r in group),
            "setup B",
            group[0]["initial"],
            "ready ms",
            median(r["ready"] for r in group),
        )
        print(
            "method | mails B_out B_in checks records hits unknown hits2 refresh | median candidate ms"
        )
        for k in KEYS:
            a = [r["by"][k] for r in group]
            ms = [v["wait"] for v in a if v["wait"] is not None]
            print(
                k,
                *(
                    sum(v[key] for v in a)
                    for key in (
                        "count",
                        "out",
                        "inbox",
                        "check",
                        "record",
                        "hit",
                        "missing",
                        "secondary",
                        "refresh",
                    )
                ),
                median(ms) if ms else "-",
            )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--save", action="store_true")
    cli.add_argument("--first", action="store_true")
    args = cli.parse_args()
    sets = {"first": read()}
    if not args.first:
        sets["repeat"] = read(True)
    for kind, data in sets.items():
        print(kind)
        summary(data)
    if args.save:
        require(not args.first)
        EXAMPLE.write_text(json.dumps(sets, separators=(",", ":")) + "\n")
