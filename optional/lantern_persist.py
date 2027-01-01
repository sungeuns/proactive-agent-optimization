"""Offline checks of the subscriber processes, live Woo baskets and display traces."""

from statistics import median

from . import lantern_flare as flare
from . import lantern_persist_run as exp
from .lantern_pledge import phase, w
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-persist.json"
PIN = "7ea579c15c82e1ba9426544310bfa24b3acd0a7c59c4a0f5e340c6757c09a00a"
PATHS = ("ram", "sync", "manual", "repair", "audit")
MODES = tuple(fmt + "_" + path for path in PATHS for fmt in ("html", "json"))
CASES = (
    "normal",
    "offline",
    "before",
    "returned",
    "commit",
    "acked",
    "reset_before",
    "reset_returned",
    "source",
    "stale",
    "revoked",
    "quiet",
)


def load():
    return w.evidence(NAME, PIN)


def receiver(log, kind, path, start, latest, restart, pub, ready):
    fields(log, "start finish steps version session sent received code")
    end = ordered(log, start)
    require(
        end <= latest and number(log["sent"]) > 0 and number(log["received"]) > 0,
        "Missing TCP",
    )
    exact(log["version"], "2.1.0")
    exact(log["session"], restart and not kind.startswith("reset"))
    online = kind in (
        "normal",
        "before",
        "returned",
        "commit",
        "acked",
        "reset_before",
        "reset_returned",
    )
    cut = not restart and online and kind != "normal"
    dup = restart and (
        kind == "before"
        or (kind == "returned" and path == "manual")
        or (kind == "commit" and path != "ram")
    )
    delivery = (dup or kind in ("offline", "revoked", "stale")) if restart else online
    exact(log["code"], 70 if cut else 0)
    timeline = []
    last = log["start"]
    for item in log["steps"]:
        t = number(item[0])
        require(last <= t <= end, "Receiver clock drift")
        last = t
        if item[1] == "message":
            require(pub is not None and t >= pub["start"], "Premature message")
        timeline.append(item[1:])
    sub = ["sub", 1]
    barrier = ["sub", 2]
    seq = [["connect"]]
    if not restart:
        seq.append(sub)
        require(
            log["steps"][1][0] <= ready and (online or end <= ready),
            "Unregistered reader",
        )
    if delivery:
        seq.append(["message", 1, dup])
        ack = ["ack", 1]
        saved = ["commit", kind != "revoked" and not (restart and kind == "commit")]
        done = ["return"]
        if not restart and kind in ("before", "reset_before"):
            pass
        elif not restart and kind in ("returned", "reset_returned"):
            if path not in ("ram", "manual"):
                seq.append(saved)
            seq.append(done)
            if path != "manual":
                seq.append(ack)
            seq.append(barrier)
        elif not restart and kind == "commit":
            if path in ("ram", "manual"):
                seq.append(done)
            if path == "ram":
                seq.append(ack)
            seq.append(saved)
        else:
            if path not in ("ram", "manual"):
                seq.append(saved)
            seq.append(done)
            if path != "manual":
                seq.append(ack)
            if restart:
                seq.append(sub)
            if path in ("ram", "manual"):
                seq.append(saved)
            if path == "manual":
                seq.append(ack)
            seq.append(barrier)
    elif restart:
        seq.append(sub)
    exact(timeline, seq)
    return [event for event in timeline if event[0] in ("commit", "ack", "message")]


def network(row, items, last):
    info = row["wire"]
    kind = row["kind"]
    fields(info, "start finish first second ready publish settled restart revoked")
    finish = ordered(info, last)
    ready = number(info["ready"])
    settled = number(info["settled"])
    require(info["start"] <= ready <= settled <= finish, "Wire clock")
    before = row["before"]
    count = 0 if kind == "quiet" else 2 if kind == "stale" else 1
    exact(len(row["edits"]), count)
    exact(len(row["probes"]), count)
    last = ready
    if count:
        last = base.coupon(
            row["edits"][0], items, (w.CATALOG, 0), last, original=before
        )
    pub = info["publish"]
    if kind in ("source", "quiet"):
        exact(pub, None)
    else:
        fields(pub, "start finish rc")
        exact(pub["rc"], 0)
        last = ordered(pub, last)
    require(last <= settled, "Early settlement")
    last = settled
    for idx, probe in enumerate(row["probes"]):
        if idx:
            last = base.coupon(
                row["edits"][idx], items, (w.CATALOG, 2), last, original=before
            )
        last, amount = scale.invoice(probe, row["edits"][idx], w.PAIR, last)
        exact(amount, 302700 if idx else 297700)
    if kind == "revoked":
        require(last <= number(info["revoked"]), "Early revocation")
        last = info["revoked"]
    else:
        exact(info["revoked"], None)
    require(last <= finish, "Unfinished probes")
    fields(info["first"], " ".join(MODES))
    if kind == "normal":
        exact([info["second"], info["restart"]], [None, None])
    else:
        require(last <= number(info["restart"]) <= finish, "Early recovery")
        fields(info["second"], " ".join(MODES))
    result = {}
    for key in MODES:
        path = key.split("_")[1]
        events = receiver(
            info["first"][key], kind, path, info["start"], settled, False, pub, ready
        )
        if info["second"]:
            events.extend(
                receiver(
                    info["second"][key],
                    kind,
                    path,
                    info["restart"],
                    finish,
                    True,
                    pub,
                    ready,
                )
            )
        stored = sum(e == ["commit", True] for e in events)
        require(stored <= 1, "Repeated revision")
        fallback = path == "audit" or (path == "repair" and kind.startswith("reset"))
        wake = 1 if stored else 0 if fallback and kind != "revoked" else None
        result[key] = {
            "wake": wake,
            "dup": ["message", 1, True] in events,
            "stored": stored,
            "acks": events.count(["ack", 1]),
        }
    return finish, result


def trial(row, i, kind, pages, items, last, coupons):
    fields(
        row,
        "kind before start earlier baseline wire probes edits arms lanes closed drop",
    )
    exact(row["kind"], kind)
    before = row["before"]
    last = base.coupon(before, items, (w.CATALOG, 2), last, seen=coupons)
    require(last <= number(row["start"]), "Early registration")
    last, amount = scale.invoice(row["earlier"], before, w.PAIR, row["start"])
    exact(amount, 302700)
    fields(row["baseline"], " ".join(MODES))
    shift = i % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    for key in order:
        last = phase(
            row["baseline"][key], key, pages, before, last, True, 0, separate=True
        )
    last, data = network(row, items, last)
    offer = row["edits"][-1] if row["edits"] else before
    fields(row["arms"], " ".join(MODES))
    active = set()
    for key in order:
        entry = row["arms"][key]
        exact(entry["wake"], data[key]["wake"])
        log = {k: x for k, x in entry.items() if k != "wake"}
        last = flare.read(log, key, pages, offer, last, entry["wake"] is not None)
        reads = row["baseline"][key]["reads"] + log["reads"]
        if log["candidate"]:
            active.add(key)
            reads.append(log["cart"])
        data[key].update(
            http=len(reads) + int(key in active),
            wire=sum(rec["wire"] for rec in reads),
            shown=False,
            ms=0,
            lag=None,
        )
    if active:
        fields(row["lanes"], " ".join(MODES))
        closed = number(row["closed"])
        origin = offer["finish"]
        until = min(origin + 10000, before["end"] * 1000)
        require(
            last <= closed < until and offer["limit"] == 0 and kind != "revoked",
            "Ineligible display",
        )
        for key in MODES:
            lane = row["lanes"][key]
            result = v.display(
                lane, last, until, closed, row["arms"][key]["candidate"], True
            )
            if key in active:
                require(
                    result["success"] and not result["different"], "Incorrect display"
                )
                data[key].update(
                    shown=True, ms=result["ms"], lag=lane["first"] - origin
                )
                last = lane["send"]
        last = closed
    else:
        exact([row["closed"], row["lanes"]], [None, None])
    last = scale.control(row["drop"], "drop", last)
    require(last < before["end"] * 1000, "Late removal")
    return last, data, 1 + len(row["probes"]), len(active)


def check(doc):
    try:
        pages, items, last = w.setup(doc, "persist", exp.sources())
        exact(CASES, exp.CASES)
        exact(MODES, exp.MODES)
        guests = 0
        total = 3
        results = {}
        coupons = set()
        for i, (kind, row) in enumerate(zip(CASES, doc["rows"], strict=True)):
            last, data, probes, shown = trial(row, i, kind, pages, items, last, coupons)
            guests += probes + shown
            total += probes * 2 + sum(r["http"] for r in data.values())
            results[kind] = data
        exact(doc["guests"], guests)
        exact(doc["requests"], total)
        return results
    except (
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
    ) as e:
        raise RuntimeError("Malformed persistence evidence") from e


def summary(results):
    out = {}
    for key in MODES:
        data = [r[key] for r in results.values()]
        times = [r["lag"] for r in data if r["shown"]]
        out[key] = {
            **{
                field: sum(r[field] for r in data)
                for field in ("shown", "http", "wire", "dup", "stored", "acks")
            },
            "median": median(times),
            "max": max(times),
        }
    return out


if __name__ == "__main__":
    doc = load()
    for k, x in summary(check(doc)).items():
        print(k, x)
    print({k: doc[k] for k in ("requests", "guests", "orders")})
