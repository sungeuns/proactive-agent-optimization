"""Replay the CMS observations, public change lists, carts and sampled screens offline."""

import json

from . import lantern_flare as flare
from . import lantern_sparse_run as exp
from .lantern_pledge import phase, w
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-sparse.json"
PIN = "8fb16891b53faee1ae6967d02f91966803a1b15f30edc21cbd1df6591e697119"
PATHS = ("page", "store", "last", "range", "scan")
MODES = tuple(fmt + "_" + path for path in PATHS for fmt in ("html", "json"))
SCHEDULE = {
    "normal": ("", "+"),
    "hidden": ("b", "+b"),
    "overflow": ("b", "+bb"),
    "silent": ("", "x"),
    "partial": ("b", "xb"),
    "reset": ("b", "+"),
    "missing": ("b", "+"),
    "stale": ("b", "+"),
    "short": ("", "+-"),
    "quiet": ("", ""),
    "unchanged": ("-", "-"),
    "other": ("b", "bb"),
    "noisy": ("b", "bbb"),
    "revoked": ("b", "+"),
}


def load():
    return w.evidence(NAME, PIN)


def listing(fmt, epoch, changes, stamp):
    n = len(changes)
    tail = list(enumerate(changes, 1))[-2:]
    if fmt == "html":
        entries = "".join(f"<li>{i}번 변경 {k}</li>" for i, k in tail)
        return f"<p>매장 demo · 기간 {epoch} · 순번 {n} · 확인 {stamp}ms</p>\n<ul>{entries}</ul>"
    return json.dumps(
        {"store": "demo", "epoch": epoch, "head": n, "at": stamp, "tail": tail},
        separators=(",", ":"),
    )


def test_notice(rec, key, kind, second, stamp, changes, offset, past):
    fmt, path = key.split("_")
    sent = listing(fmt, "two" if kind == "reset" and second else "one", changes, stamp)
    inspect = path != "page" and not (second and kind == "revoked")
    if second and kind == "revoked":
        sent, reason, wake = None, "revoked", False
    elif path == "page":
        sent, reason, wake = None, "direct", True
    elif second and kind == "stale":
        sent, reason, wake = past[key], "stale", True
    elif second and kind == "missing":
        sent, reason, wake = None, "unavailable", True
    elif second and kind == "reset":
        reason, wake = "reset", True
    elif offset == len(changes):
        reason, wake = "quiet", False
    elif path == "store":
        reason, wake = "changed", True
    elif path == "last":
        reason, wake = "last", changes[-1] == "tea"
    elif len(changes) - offset > 2:
        reason, wake = "gap", True
    elif "tea" in changes[offset:]:
        reason, wake = "match", True
    else:
        reason, wake = "other", False
    exact(rec["notice"], sent)
    exact(rec["reason"], reason)
    past[key] = sent
    return wake, int(inspect), len((sent or "").encode())


def control(meta, last, op, state):
    fields(meta, "op start finish state events")
    finish = ordered(meta, last)
    exact(meta["op"], op)
    exact(meta["state"], state)
    if state is not None:
        exact(meta["events"], [])
    return finish


def trial(row, i, kind, pages, items, last, coupons):
    fields(row, "kind before start earlier init baseline rounds drop")
    exact(row["kind"], kind)
    offer = before = row["before"]
    last = base.coupon(before, items, (w.CATALOG, 2), last, seen=coupons)
    require(last <= number(row["start"]), "Registration")
    last, amount = scale.invoice(row["earlier"], before, w.PAIR, row["start"])
    exact(amount, 302700)
    state = {"tea": 2, "other": 2}
    last = control(row["init"], last, "init", state)
    fields(row["baseline"], " ".join(MODES))
    shift = i % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    data = {}
    for key in order:
        record = row["baseline"][key]
        last = phase(record, key, pages, before, last, True, 0, separate=True)
        fmt, path = key.split("_")
        cost = (
            len(listing(fmt, "one", [], row["init"]["finish"]).encode())
            if path != "page"
            else 0
        )
        data[key] = {
            "http": 1,
            "bytes": record["reads"][0]["wire"],
            "contacts": int(path != "page"),
            "body": cost,
            "reasons": [],
            "checks": 0,
            "shown": False,
            "ms": 0,
            "lag": None,
        }
    past = {}
    changes = []
    probes = 1
    screens = 0
    first_stamp = None
    for idx, (marks, entry) in enumerate(
        zip(SCHEDULE[kind], row["rounds"], strict=True)
    ):
        fields(entry, "start writes report stamp arms lanes closed finish")
        end = ordered(entry, last)
        last = entry["start"]
        offset = len(changes)
        repair = False
        for mark, write in zip(marks, entry["writes"], strict=True):
            fields(write, "log edit probe")
            log = write["log"]
            key = "other" if mark == "b" else "tea"
            target = 2 - state[key] if mark == "b" else 2 if mark == "-" else 0
            changed = target != state[key]
            state[key] = target
            last = control(log, last, "flip" if mark == "b" else "edit", None)
            (event,) = log["events"]
            t = number(event["at"])
            require(log["start"] <= t <= last, "Event clock")
            exact(event, {"key": key, "limit": target, "changed": changed, "at": t})
            if mark == "b":
                exact([write["edit"], write["probe"]], [None, None])
            else:
                offer = write["edit"]
                base.coupon(
                    offer, items, (w.CATALOG, target), log["start"], original=before
                )
                require(offer["start"] <= t <= offer["finish"] <= last, "Update order")
                if changed:
                    last, amount = scale.invoice(write["probe"], offer, w.PAIR, last)
                    exact(amount, 297700 if not target else 302700)
                    probes += 1
                else:
                    exact(write["probe"], None)
            if mark == "x":
                repair = True
            elif changed:
                changes.append(key)
        last = control(entry["report"], last, "scan", state)
        if idx and kind == "reset":
            changes = []
        stamp = number(entry["stamp"])
        require(last <= stamp <= end, "Report clock")
        if not idx:
            first_stamp = stamp
        elif kind == "stale":
            require(stamp - first_stamp > 2000, "Old report must be stale")
        last = stamp
        fields(entry["arms"], " ".join(MODES))
        active = set()
        for key in order:
            rec = entry["arms"][key]
            notices = changes + (["tea"] if repair and key.endswith("_scan") else [])
            wake, count, size = test_notice(
                rec, key, kind, idx, stamp, notices, offset, past
            )
            phase_log = {
                k: val for k, val in rec.items() if k not in {"reason", "notice"}
            }
            last = flare.read(phase_log, key, pages, offer, last, wake)
            reads = rec["reads"]
            out = data[key]
            out["http"] += len(reads)
            out["bytes"] += sum(r["wire"] for r in reads)
            out["contacts"] += count
            out["body"] += size
            out["reasons"].append(rec["reason"])
            out["checks"] += int(wake)
            if rec["candidate"]:
                active.add(key)
                out["http"] += 2
                out["bytes"] += rec["cart"]["wire"]
        if not active:
            exact([entry["lanes"], entry["closed"]], [None, None])
        else:
            fields(entry["lanes"], " ".join(MODES))
            until = min(before["end"] * 1000, offer["finish"] + 10000)
            closed = number(entry["closed"])
            require(
                idx and kind != "revoked" and last <= closed < until and closed <= end,
                "Display clock",
            )
            for key in MODES:
                lane = entry["lanes"][key]
                result = v.display(
                    lane, last, until, closed, entry["arms"][key]["candidate"], True
                )
                if key in active:
                    require(
                        result["success"] and not result["different"], "Display error"
                    )
                    data[key].update(
                        shown=True, ms=result["ms"], lag=lane["first"] - offer["finish"]
                    )
                    last = lane["send"]
            screens += len(active)
        require(last <= end, "Time reversal")
        last = end
    last = scale.control(row["drop"], "drop", last)
    require(last < before["end"] * 1000, "Coupon age")
    return last, data, probes, screens


def check(doc):
    try:
        pages, items, last = w.setup(doc, "sparse", exp.sources())
        exact(SCHEDULE, exp.CASES)
        exact(MODES, exp.MODES)
        guests = 0
        total = 3
        data = {}
        coupons = set()
        for i, (kind, row) in enumerate(zip(SCHEDULE, doc["rows"], strict=True)):
            last, scores, probes, screens = trial(
                row, i, kind, pages, items, last, coupons
            )
            guests += probes + screens
            total += 2 * probes + sum(r["http"] for r in scores.values())
            data[kind] = scores
        exact(doc["requests"], total)
        exact(doc["guests"], guests)
        return data
    except (
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
    ) as err:
        raise RuntimeError("Invalid sparse study") from err


def summary(results):
    return {
        k: {
            field: sum(group[k][field] for group in results.values())
            for field in ("shown", "checks", "http", "contacts", "bytes", "body")
        }
        for k in MODES
    }


if __name__ == "__main__":
    doc = load()
    for k, record in summary(check(doc)).items():
        print(k, record)
    print({k: doc[k] for k in ("requests", "guests", "orders")})
