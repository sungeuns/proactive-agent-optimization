"""Verify a single, isolated stale observation in each controlled trial."""

from . import lantern_wave as w
from . import lantern_wave_race_run as exp
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-wave-race.json"
PIN = "bbfc22c9b3caa272059cc58c3bcafc98aefa8a82a87fdf0fdec44d49ed405ff1"


def load():
    return w.evidence(NAME, PIN)


def trial(row, kind, page, items, last, seen):
    fields(
        row, "kind before publish start earlier prime baseline after cases revoke drop"
    )
    exact(row["kind"], kind)
    before, after = row["before"], row["after"]
    last = base.coupon(before, items, (w.CATALOG, 2), last, seen=seen)
    last = w.permission(row["publish"], page, True, last)
    require(last <= number(row["start"]), "Clock before publication")
    last, price = scale.invoice(row["earlier"], before, w.PAIR, row["start"])
    require(price == 302700, "Original price")
    prime = row["prime"]
    if kind == "undo":
        exact(prime, None)
    deadline = before["end"] * 1000
    requests, carts = 2, 1
    summary = {}
    for registering, key in ((True, "baseline"), (False, "cases")):
        if registering == (kind == "prior"):
            if kind != "undo":
                last = w.read(prime, page, before, last)
                requests += 1
            last = base.coupon(after, items, (w.CATALOG, 0), last, original=before)
        source = before if registering and kind != "prior" else after
        fields(row[key], "reuse group")
        for arm in ("reuse", "group"):
            log = row[key][arm]
            reuse = arm == "reuse"
            restore = not registering and kind == "undo"
            old = reuse and (registering == (kind == "prior"))
            ready = not registering and (reuse != (kind == "miss"))
            cart = ready or restore
            fields(
                log,
                "start finish checks status candidate reads uses cart"
                + ("" if registering else " repeat actual lane closed")
                + (" restore" if restore else "")
                + (" reset" if restore and reuse else ""),
            )
            finish = ordered(log, last)
            require(
                finish + 600 <= deadline and finish - log["start"] <= 5000,
                "Elapsed time",
            )
            checks = [number(t) for t in log["checks"]]
            expected_checks = 10 if ready else 9 if restore else 4
            require(
                len(checks) == expected_checks
                and [log["start"], *checks, finish]
                == sorted([log["start"], *checks, finish]),
                "Wrong consent times",
            )
            status = (
                "enrolled"
                if registering
                else "ready"
                if ready
                else "changed"
                if restore
                else "unchanged"
            )
            exact(log["status"], status)
            exact(log["candidate"], w.outcome(after) if ready else None)
            reads = log["reads"]
            require(
                len(reads) == 1 + cart - old and len(log["uses"]) == int(old),
                "Unexpected observation count",
            )
            requests += len(reads)
            last = checks[0]
            if not old or restore:
                last = w.read(reads[0], page, source, last)
                require(last <= checks[1], "Missing consent after first read")
            if cart:
                last, price = scale.invoice(log["cart"], after, w.PAIR, checks[4])
                require(price == 297700, "Candidate price")
                requests += 2
                carts += 1
                if restore:
                    last = base.coupon(
                        log["restore"], items, (w.CATALOG, 2), last, original=before
                    )
                require(last <= checks[5], "Cart check out of sequence")
                last = checks[6]
                if not old:
                    last = w.read(reads[1], page, log.get("restore", after), last)
            else:
                exact(log["cart"], None)
            if old:
                stored = reads[0] if restore else prime
                when = number(log["uses"][0])
                require(
                    max(last, stored["finish"]) <= when < stored["start"] + 1000,
                    "Outside reuse interval",
                )
                summary["age_ms"] = when - stored["start"]
                last = when
            require(last <= checks[7 if cart else 1], "Missing consent after read")
            last = finish
            if registering:
                continue
            exact(log["repeat"], "spent" if ready else "closed")
            last, price = scale.invoice(
                log["actual"], log.get("restore", after), w.PAIR, last
            )
            requests += 2
            carts += 1
            require(price == (302700 if restore else 297700), "Wrong independent price")
            closed = number(log["closed"])
            require(last <= closed < deadline, "Late screen")
            valid = kind == "miss"
            panel = v.display(
                log["lane"], last, deadline, closed, log["candidate"], valid
            )
            require(
                not panel["different"] and (not ready or panel["ms"] >= 500),
                "Indeterminate display",
            )
            summary[arm] = {
                "timely": panel["success"],
                "wrong": panel["stale"],
                "missed": valid and not panel["success"],
                "ms": panel["ms"],
            }
            last = closed
            if restore and reuse:
                last = base.coupon(
                    log["reset"], items, (w.CATALOG, 0), last, original=before
                )
    last = w.permission(row["revoke"], page, False, last)
    last = scale.control(row["drop"], "drop", last)
    require(last < deadline, "Expired trial")
    return last, requests, carts, summary


def check(doc):
    try:
        pages, items, last = w.setup(doc, "wave-race", exp.sources())
        seen, result = set(), {}
        requests, guests = 3, 0
        for kind, row in zip(exp.CASES, doc["rows"], strict=True):
            last, http, carts, result[kind] = trial(
                row, kind, pages[2], items, last, seen
            )
            requests += http
            guests += carts
        require(
            number(doc["requests"]) == requests and number(doc["guests"]) == guests,
            "Request totals",
        )
        return result
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed race study") from exc


if __name__ == "__main__":
    for name, summary in check(load()).items():
        print(name, summary)
