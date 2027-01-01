"""Reconcile grant, queue, merchant, and device clocks in the dispatch experiment."""

from . import lantern_wave as w
from . import lantern_wave_slot_run as exp
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-wave-slot.json"
PIN = "aaf4aa5a2968ffdd1031685839c611d4e0527c61f11d5e044cea5f365bc42132"


def load():
    return w.evidence(NAME, PIN)


def observations(log, page, source, last, approvals):
    finish = ordered(log, last)
    times = [number(t) for t, _ in log["checks"]]
    exact([answer for _, answer in log["checks"]], approvals)
    require(
        times == sorted(times) and log["start"] <= times[0] and times[-2] <= finish,
        "Invalid permission times",
    )
    done = w.read(log["reads"][0], page, source, times[0])
    require(done <= times[1] and finish - log["start"] <= 5000, "Bad phase duration")
    return finish, times


def trial(row, index, page, items, last, seen):
    kind = exp.CASES[index]
    fields(row, "kind before publish start earlier baseline after cases revoke drop")
    exact(row["kind"], kind)
    before, after = row["before"], row["after"]
    mode_order = ("early", "late")[:: -1 if index % 2 else 1]
    last = base.coupon(before, items, (w.CATALOG, 2), last, seen=seen)
    last = w.permission(row["publish"], page, True, last)
    require(last <= number(row["start"]), "Clock before approval")
    last, price = scale.invoice(row["earlier"], before, w.PAIR, row["start"])
    require(price == 302700, "Registration price")
    fields(row["baseline"], "early late")
    fields(row["cases"], "early late")
    for mode in mode_order:
        log = row["baseline"][mode]
        fields(log, "start reads checks status candidate finish")
        last, times = observations(log, page, before, last, [True] * 4)
        require(
            len(log["reads"]) == 1
            and times[-1] <= last
            and log["status"] == "enrolled"
            and log["candidate"] is None,
            "Invalid registration",
        )
    last = base.coupon(after, items, (w.CATALOG, 0), last, original=before)
    deadline = after["end"] * 1000
    results = {}
    for mode in mode_order:
        log = row["cases"][mode]
        late = mode == "late"
        restore = kind in ("restore", "post")
        reset = restore and mode == mode_order[0]
        withdrawn = kind in ("revoke", "post_revoke")
        revoked = late and kind == "revoke"
        changed = late and kind == "restore"
        ready = not (revoked or changed)
        post = kind.startswith("post")
        fields(
            log,
            "start reads checks cart event release status candidate finish lane closed actual repeat"
            + (" restore" if restore else "")
            + (" reset" if reset else ""),
        )
        approvals = (
            [True] * 5 + [False] if revoked else [True] * (9 if changed else 10)
        ) + [not withdrawn]
        finish, times = observations(log, page, after, last, approvals)
        exact(
            log["status"], "revoked" if revoked else "changed" if changed else "ready"
        )
        exact(log["candidate"], w.outcome(after) if ready else None)
        exact(log["repeat"], "revoked" if revoked else "closed" if changed else "spent")
        reads = log["reads"]
        require(len(reads) == 2 - int(revoked), "Wrong final request count")
        cart, price = scale.invoice(log["cart"], after, w.PAIR, times[4])
        require(price == 297700, "Wrong quoted price")
        event, release = number(log["event"]), number(log["release"])
        require(release >= cart + 800, "Early release")
        complete = event
        if restore:
            complete = base.coupon(
                log["restore"], items, (w.CATALOG, 2), event, original=before
            )
        if post:
            require(
                max(finish, release) <= event <= complete <= times[-1],
                "Not a post-check event",
            )
        else:
            require(
                cart + 400 <= event <= complete < cart + 800, "Misplaced intervention"
            )
        if late:
            require(release <= times[5], "Did not wait before final check")
        else:
            require(
                cart <= times[5] and finish < cart + 400,
                "Did not finish before intervention",
            )
        if not revoked:
            checked = w.read(
                reads[1], page, log["restore"] if changed else after, times[6]
            )
            require(checked <= times[7], "Invalid final check")
        require(
            max(finish, release, complete) <= times[-1] <= deadline - 600,
            "No time or authority check",
        )
        closed = number(log["closed"])
        require(times[-1] <= closed < deadline, "Screen clock")
        visible = log["candidate"] if not withdrawn else None
        panel = v.display(
            log["lane"], times[-1], deadline, closed, visible, kind == "stable"
        )
        require(
            not panel["different"] and (visible is None or panel["ms"] >= 500),
            "Incomplete display",
        )
        last, price = scale.invoice(
            log["actual"], log.get("restore", after), w.PAIR, closed
        )
        require(price == (302700 if restore else 297700), "Independent check")
        if reset:
            last = base.coupon(
                log["reset"], items, (w.CATALOG, 0), last, original=before
            )
        results[mode] = {
            "http": 3 + len(reads),
            "gap_ms": log["lane"]["send"] - checked if visible else None,
            "from_release_ms": log["lane"]["send"] - release if visible else None,
            "event_ms": event - cart,
            "release_ms": release - cart,
            "timely": panel["success"],
            "wrong": panel["stale"],
            "ms": panel["ms"],
        }
    last = w.permission(row["revoke"], page, False, last)
    last = scale.control(row["drop"], "drop", last)
    require(last < deadline, "Expired case")
    return last, results


def check(doc):
    try:
        pages, items, last = w.setup(doc, "wave-slot", exp.sources())
        seen, results = set(), {}
        require(len(doc["rows"]) == len(exp.CASES), "Missing condition")
        for index, row in enumerate(doc["rows"]):
            last, results[exp.CASES[index]] = trial(
                row, index, pages[2], items, last, seen
            )
        count = sum(v["http"] for r in results.values() for v in r.values())
        require(
            number(doc["requests"]) == 3 + 6 * len(results) + count
            and number(doc["guests"]) == 5 * len(results),
            "Request totals",
        )
        return results
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed dispatch study") from exc


if __name__ == "__main__":
    for name, summary in check(load()).items():
        print(name, summary)
