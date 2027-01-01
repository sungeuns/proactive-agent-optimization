"""Recheck the recorded local mail experiment and export anonymous time pairs."""

import argparse
import json
from pathlib import Path
from statistics import median

from pao.core import require
from tools.basket_choice import verify_quote

from .woo import inbox_trial as run
from .woo.screen import decode, inspect

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/inbox/measured.json"


def live(r):
    return r["case"] not in ("outside", "stop")


def project(r, arm):
    origin = r["release"] or 0
    times = r["worker"][2]
    mail = times[r["rep"]]["created"] if times else None
    arrived = r["readings"]["observer"]["exists"]
    read = r["readings"][arm]["read"]
    arrival = arrived[0] if arrived and (read is None or arrived[0] <= read) else None
    quotes = [q["end"] for q in r["checks"][arm] if q["decision"] == "recorded"]
    score = r["screens"][arm]["score"]
    hit = score["confirmed"]
    count = int(hit) if score["coverage"] and not score["flags"] else None
    fields = {
        "mail": mail,
        "arrive": arrival,
        "read": read,
        "quote": quotes[0] if quotes else None,
        "show": score["brackets"][0]["by"] if hit else None,
    }
    observed = [v for v in fields.values() if v is not None]
    require(observed == sorted(observed))
    return {
        **{k: v - origin if v is not None else None for k, v in fields.items()},
        "exact": True if hit else None,
        "count": count,
    }


def example(rows):
    for i, r in enumerate(rows, 1):
        origin = r["release"] or 0
        rev = r["revoke"]
        yield {
            "id": i,
            "eligible": live(r),
            "end": 6000 - origin,
            "revoked": rev - origin if rev is not None else None,
            "a": project(r, "poll"),
            "b": project(r, "sync"),
        }


def mailbox(r, case):
    name, delay, resume, _ = case
    begin, ready, times = r["worker"]
    require(15 <= begin <= ready < 325)
    require(r["phase"] == (800, 3200)[r["rep"]])
    require(r["unread_tasks"] == ([2, 2] if delay is None else [0, 0]))
    require((times is None) == (delay is None))
    if times:
        require(len(times) == 2)
        for msg in times:
            require(
                max(ready, delay) <= msg["created"] <= msg["start"] <= msg["ack"] < 6000
            )
        require(times[0]["ack"] <= times[1]["created"])
    readers = r["readings"]
    require(set(readers) == {*run.KEYS[:5], "observer", "observer2"})
    for k, a in readers.items():
        observer = k.startswith("observer")
        typed = k in ("typed", "observer2")
        missed = not observer and name in ("missed", "reopen")
        require(
            (resume if resume and not observer else -850)
            <= a["connect"]
            <= a["selected"]
        )
        searches, signals, read = a["search"], a["exists"], a["read"]
        if times:
            sent = times[r["rep"] ^ int(typed)]["start"]
            require(all(t >= max(a["selected"], sent) for t in signals))
        else:
            require(not signals and read is None)
        if observer:
            require(not searches and len(signals) == int(bool(times)))
        elif k in ("poll", "often"):
            slots = (r["phase"],) if k == "poll" else (900, 2200, 3700, 4700)
            slots = [x for x in slots if x >= resume]
            require(not signals and len(searches) <= len(slots))
            require(read is not None or len(searches) == len(slots))
            require(all(q[0] >= slots[i] for i, q in enumerate(searches)))
        else:
            require(len(signals) == int(bool(times) and not missed))
            require(len(searches) == int(k != "signal") + len(signals))
            if signals:
                require(signals[-1] <= searches[-1][0])
        previous = a["selected"]
        for i, (start, end, found) in enumerate(searches):
            require(
                previous <= start <= end
                and found == int(i == len(searches) - 1 and read is not None)
            )
            previous = end
        if read is None:
            require(a["found_by"] is None and "body" not in a)
        else:
            require(times and searches and max(sent, previous) <= read < 6000)
            method = (
                "poll" if k in ("poll", "often") else "select" if missed else "idle"
            )
            require(a["found_by"] == method)
            b = a["body"]
            require(
                0 < b["bytes"] <= 65536
                and b["structured"] is typed
                and b["price"] == 100000
            )


def validate_quote(q, regime, start):
    require(0 <= q["start"] <= q["end"] < 6000)
    free = regime == "yes" or (start is not None and q["start"] >= start)
    total = 90000 if free else 105000
    require(q["total"] == total)
    require(
        verify_quote(q["quote"], "UTC", 100000, 10000, "required") == ("use", total)
    )


def trace(r, k, regime):
    screen = r["screens"][k]
    start, rev = r["release"], r["revoke"]
    expected = []
    if k not in ("direct", "twice"):
        read = r["readings"]["sync" if k == "backup" else k]["read"]
        if read is not None and (k != "backup" or read < 3900):
            expected.append(("mail", read))
    if k == "twice":
        expected.append(("early", 900))
    if k in ("direct", "twice", "backup"):
        expected.append(("backup" if k == "backup" else "direct", 3900))
    receipts = []
    prev = 0
    queries = iter(r["checks"][k])
    for version, (why, t) in enumerate(expected, 2):
        if receipts or (rev is not None and t >= rev):
            break
        q = next(queries, None)
        require(q is not None and q["reason"] == why and max(t, prev) <= q["start"])
        validate_quote(q, regime, start)
        prev = q["commit"]
        require(q["end"] <= prev <= 5500 and (rev is None or prev < rev))
        qualifies = q["total"] <= 100000
        require(q["decision"] == ("recorded" if qualifies else "ineligible"))
        if qualifies:
            receipts.append([version, 90000])
    require(next(queries, None) is None and receipts == r["inbox"][k])
    sent = screen["requested_ms"]
    if receipts:
        require(live(r) and prev <= sent <= 5500)
    else:
        require(sent is None)
    score = inspect(screen["samples"], start=start or 0, end=6000, eligible=live(r))
    require(score == screen["score"] and set(score["flags"]) <= {"unknown_pixels"})
    for bracket in score["brackets"]:
        require(sent is not None and sent <= bracket["by"])
    samples = decode(screen["samples"])
    unknown = [i for i, (_, v) in enumerate(samples) if v == "unknown"]
    require(unknown == [i for arm, i, _, _ in r["unknown"] if arm == k])


def verify(data):
    require(data["wpc"] == run.PIN and data["smtp"] == run.SERVER_PIN)
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    plan = [(i, c) for i in (0, 1) for c in run.CASES]
    for (rep, case), r in zip(plan, data["rows"], strict=True):
        name, _, _, regime = case
        require((r["case"], r["rep"], r["orders"]) == (name, rep, 0))
        require(
            r["initial"] == r["restored"]
            and verify_quote(r["initial"], "UTC", 150000, 10000, "required")
            == ("use", 140000)
        )
        require(
            all(
                set(r[field]) == set(run.KEYS)
                for field in ("screens", "checks", "inbox")
            )
        )
        release = r["release"]
        require((release is not None) == (regime in ("switch", "revoked")))
        require((r["revoke"] is not None) == (regime == "revoked"))
        for q, t in zip(r["control"], (325, 3450), strict=True):
            require(q["start"] >= t)
            validate_quote(q, regime, release)
        if release is not None:
            require(
                r["control"][0]["end"] < 3000 <= release <= r["control"][1]["start"]
            )
            if r["revoke"] is not None:
                require(1300 <= r["revoke"] < release)
        require(
            all(
                k in run.KEYS and (t > 2 or v == "unknown")
                for k, _, t, v in r["unknown"]
            )
        )
        mailbox(r, case)
        for k in run.KEYS:
            trace(r, k, regime)
    return data["rows"]


def paired_waits(rows, arm):
    """Use a single observer for two readers of the same unmodified email."""
    require(arm in ("poll", "often", "signal"))
    pairs = []
    for r in rows:
        if not live(r):
            continue
        readings = r["readings"]
        a, b = (readings[k]["read"] for k in (arm, "sync"))
        if a is None or b is None:
            continue
        (arrived,) = readings["observer"]["exists"]
        if arrived <= min(a, b):
            pairs.append((a - arrived, b - arrived))
    return len(pairs), *(median(column) for column in zip(*pairs, strict=True))


def summary(rows):
    for k in run.KEYS:
        latencies = []
        unknown = 0
        for r in rows:
            score = r["screens"][k]["score"]
            if live(r):
                unknown += int(not score["coverage"])
                if score["confirmed"]:
                    latencies.append(score["brackets"][0]["by"] - (r["release"] or 0))
        yield (
            k,
            len(latencies),
            unknown,
            sum(len(r["inbox"][k]) for r in rows),
            sum(len(r["checks"][k]) for r in rows),
            median(latencies) if latencies else None,
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--examples", action="store_true", help="Write the paired file if absent."
    )
    source = verify(json.loads(run.OUT.read_bytes()))
    args = cli.parse_args()
    exported = list(example(source))
    if args.examples and not EXAMPLE.exists():
        EXAMPLE.parent.mkdir(exist_ok=True, parents=True)
        with EXAMPLE.open("x", encoding="utf-8") as out:
            json.dump(exported, out, indent=2)
            out.write("\n")
    require(json.loads(EXAMPLE.read_bytes()) == exported)
    print("method hits unknown stored quotes median_ms")
    for row in summary(source):
        print(*row)
    print("method shared_reads median_ms sync_median_ms")
    for arm in ("poll", "often", "signal"):
        print(arm, *paired_waits(source, arm))
