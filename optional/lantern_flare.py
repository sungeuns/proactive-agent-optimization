"""Independently match coupon writes, queued jobs, agent reads, carts and timed displays."""

from statistics import median

from . import lantern_flare_repeat_run as follow
from . import lantern_flare_run as exp
from . import lantern_pledge as prior
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-flare.json"
PIN = "412e5b8edb3bb1836e2b55a0a550dd842bf91b6c8c910b93b2164a6ca2d77303"
REPEAT_PIN = "d81cfb89aeff1ad021dfbbe6584a127c46b15ec738d124525ea3fc0f79e64547"
TOPICS = ("coupon.updated", "action.woocommerce_update_coupon")
PATHS = ("poll", "queue", "queue_check", "edge", "edge_check")
MODES = tuple(fmt + "_" + path for path in PATHS for fmt in ("html", "json"))
# Changed limits in time order and independently specified worker operations.
SCHEDULE = {
    "long": ("-0--2", "-s--s"),
    "brief": ("-02--", "--s--"),
    "fast": ("-02--", "-ss--"),
    "aligned": ("--02-", "---s-"),
    "outage": ("-0--2", "-f--s"),
    "gap": ("-02--", "-fs--"),
    "stale": ("-02--", "--s--"),
    "unchanged": ("2-2-2", "s-s-s"),
    "revoked": ("-0-2-", "-s-s-"),
    "reopen": ("-0202", "--s-s"),
}


def load():
    return prior.w.evidence(NAME, PIN)


def repeat():
    return prior.w.evidence("results/measured/lantern-flare-repeat.json", REPEAT_PIN)


def queue(signal, edit, pending, previous, seen):
    fields(signal, "updates queued jobs at")
    (prop,) = signal["updates"]
    stamp = number(prop["at"])
    at = number(signal["at"])
    require(edit["start"] <= stamp <= edit["finish"] <= at, "Hook time")
    exact(
        prop,
        {"at": stamp, "changed": edit["limit"] != previous, "limit": edit["limit"]},
    )
    exact(signal["queued"], 2)
    ids = signal["jobs"]
    require(
        type(ids) is list and len(ids) == 2 and all(number(n) > 0 for n in ids),
        "Missing topic",
    )
    if pending:
        exact(ids, pending)
    else:
        require(len(set(ids)) == 2 and not seen.intersection(ids), "Reused job")
        seen.update(ids)
    return at, ids


def worker(log, op, last, pending, fails, cap):
    fields(log, "op start finish jobs states events fails after")
    finish = ordered(log, last)
    exact(log["op"], {"s": "send", "f": "fail", "-": "count"}[op])
    exact(log["jobs"], pending)
    if op == "-":
        exact(log["events"], [])
        exact(log["states"], [])
    else:
        require(len(pending) == 2, "Lost pending event")
        exact(log["states"], ["complete", "complete"])
        cursor = log["start"]
        for i, (topic, event) in enumerate(zip(TOPICS, log["events"], strict=True)):
            stamp = number(event["at"])
            size = number(event["bytes"])
            require(size > 0 and cursor <= stamp <= finish, "Delivery timing")
            cursor = stamp
            dto = {"topic": topic, "bytes": size, "at": stamp}
            if not i:
                dto.update(
                    limit=cap or None,
                    fields=["code", "email_restrictions", "used_by", "meta_data"],
                )
            exact(event, dto)
        pending = []
        fails = fails + 1 if op == "f" else 0
    exact(log["after"], pending)
    exact(log["fails"], [fails, fails])
    return finish, pending, fails


def read(entry, key, pages, offer, last, wake):
    if wake and offer["limit"] == 0:
        return prior.phase(entry, key, pages, offer, last, False, 0, separate=True)
    fields(entry, "start finish status candidate reads checks")
    finish = ordered(entry, last)
    exact(entry["candidate"], None)
    if not wake:
        exact(entry["checks"], [])
        exact(entry["reads"], [])
        exact(entry["status"], "idle")
    else:
        exact(entry["status"], "unchanged")
        times = [number(n) for n in entry["checks"]]
        require(
            len(times) == 4
            and times == sorted(times)
            and entry["start"] <= times[0] <= times[-1] <= finish,
            "Consent timing",
        )
        (page,) = entry["reads"]
        fmt = key.split("_")[0]
        moment = base.read(page, pages[1 if fmt == "html" else 2], fmt, offer, times[0])
        require(moment <= times[1] and finish - entry["start"] <= 5000, "Stale check")
    return finish


def trial(row, i, kind, pages, items, last, coupons, seen, fails, tolerance):
    fields(row, "kind before start earlier baseline origin rounds drop")
    exact(row["kind"], kind)
    writes, runs = SCHEDULE[kind]
    before = row["before"]
    last = base.coupon(before, items, (prior.w.CATALOG, 2), last, seen=coupons)
    require(last <= number(row["start"]), "Registration before creation")
    last, orig = scale.invoice(row["earlier"], before, prior.w.PAIR, row["start"])
    exact(orig, 302700)
    fields(row["baseline"], " ".join(MODES))
    order = MODES[i:] + MODES[:i]
    totals = {}
    for key in order:
        record = row["baseline"][key]
        last = prior.phase(record, key, pages, before, last, True, 0, separate=True)
        totals[key] = {
            "pages": 1,
            "wire": record["reads"][0]["wire"],
            "wake": [],
            "display": None,
            "lag": None,
            "ms": 0,
            "other": False,
        }
    origin = number(row["origin"])
    require(last <= origin, "Baseline unfinished")
    pending = []
    probes = 1
    offer = before
    until = offer["end"] * 1000
    for step, (mark, op, entry) in enumerate(
        zip(writes, runs, row["rounds"], strict=True), 1
    ):
        fields(entry, "start edit signal probe worker tick arms lanes closed finish")
        finish = ordered(entry, last)
        last = entry["start"]
        require(
            origin + (step - 1) * 5000 <= last < origin + (step - 1) * 5000 + tolerance,
            "Unscheduled tick",
        )
        if mark == "-":
            exact([entry["edit"], entry["signal"]], [None, None])
        else:
            previous = offer["limit"]
            offer = entry["edit"]
            base.coupon(
                offer, items, (prior.w.CATALOG, int(mark)), last, original=before
            )
            last, pending = queue(entry["signal"], offer, pending, previous, seen)
        last, pending, fails = worker(
            entry["worker"], op, last, pending, fails, offer["limit"]
        )
        if mark == "0":
            last, amount = scale.invoice(entry["probe"], offer, prior.w.PAIR, last)
            exact(amount, 297700)
            probes += 1
        else:
            exact(entry["probe"], None)
        revoked = kind == "revoked" and step >= 2
        local = step == 3 if kind == "stale" else mark == "0" and op != "f"
        exact(
            entry["tick"],
            {
                "step": step,
                "queued": op == "s",
                "expanded": local,
                "permitted": not revoked,
            },
        )
        triggers = {
            "poll": step % 2 == 1,
            "queue": op == "s",
            "queue_check": op == "s" or step == 3,
            "edge": local,
            "edge_check": local or step == 3,
        }
        fields(entry["arms"], " ".join(MODES))
        active = set()
        for key in order:
            result = totals[key]
            wake = (
                triggers[key.split("_", 1)[1]]
                and not revoked
                and result["display"] is None
            )
            rec = entry["arms"][key]
            last = read(rec, key, pages, offer, last, wake)
            result["pages"] += len(rec["reads"])
            result["wire"] += sum(r["wire"] for r in rec["reads"])
            if wake:
                result["wake"].append(step)
            if rec["candidate"]:
                active.add(key)
                result["wire"] += rec["cart"]["wire"]
        if active:
            fields(entry["lanes"], " ".join(MODES))
            closed = number(entry["closed"])
            require(last <= closed <= finish < until, "Late display")
            for key in MODES:
                lane = entry["lanes"][key]
                report = v.display(
                    lane, last, until, closed, entry["arms"][key]["candidate"], True
                )
                if key in active:
                    require(
                        report["success"] and lane["first"] >= offer["finish"],
                        "Ineligible display",
                    )
                    totals[key].update(
                        display=step,
                        lag=lane["first"] - offer["finish"],
                        ms=report["ms"],
                        other=report["different"],
                    )
                    last = lane["send"]
        else:
            exact([entry["lanes"], entry["closed"]], [None, None])
        require(last <= finish < until, "Trial timeline")
        last = finish
    last = scale.control(row["drop"], "drop", last)
    require(last < until and not pending, "Unfinished coupon")
    return last, fails, totals, probes


def check(doc, *, parallel=False):
    try:
        writer, hashes = (
            ("flare-repeat", follow.sources()) if parallel else ("flare", exp.sources())
        )
        pages, items, last = prior.w.setup(doc, writer, hashes)
        exact(list(SCHEDULE), list(exp.CASES))
        exact(MODES, exp.MODES)
        seen, coupons, results = set(), set(), {}
        fails = guests = 0
        count = 3
        for i, (kind, row) in enumerate(zip(SCHEDULE, doc["rows"], strict=True)):
            last, fails, data, probes = trial(
                row,
                i,
                kind,
                pages,
                items,
                last,
                coupons,
                seen,
                fails,
                500 if parallel else 5000,
            )
            guests += probes + sum(r["display"] is not None for r in data.values())
            count += sum(r["pages"] for r in data.values())
            results[kind] = data
        exact(doc["guests"], guests)
        exact(doc["requests"], count + guests * 2)
        return results
    except (
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
    ) as e:
        raise RuntimeError("Malformed signal evidence") from e


def summary(results):
    out = {}
    for key in MODES:
        rows = [cases[key] for cases in results.values()]
        shown = [r for r in rows if r["display"]]
        pages = sum(r["pages"] for r in rows)
        out[key] = {
            "displays": len(shown),
            "pages": pages,
            "http": pages + len(shown) * 2,
            "wire": sum(r["wire"] for r in rows),
            "median_lag": median(r["lag"] for r in shown) if shown else None,
            "unclassified": sum(r["other"] for r in shown),
        }
    return out


def timing(doc):
    offsets = []
    windows = {}
    payloads = [[], []]
    saves = 0
    openings = 0
    for row in doc["rows"]:
        opened = None
        lengths = []
        for n, r in enumerate(row["rounds"]):
            offsets.append(r["start"] - row["origin"] - 5000 * n)
            for col, event in zip(payloads, r["worker"]["events"], strict=False):
                col.append(event["bytes"])
            if r["edit"]:
                saves += 1
                if not r["edit"]["limit"]:
                    opened = r["edit"]["finish"]
                    openings += 1
                elif opened is not None:
                    lengths.append(r["edit"]["start"] - opened)
                    opened = None
        windows[row["kind"]] = lengths
    return {
        "late": sum(x >= 500 for x in offsets),
        "max": max(offsets),
        "windows": windows,
        "writes": saves,
        "expansions": openings,
        "jobs": len(payloads[0]),
        "full": sum(payloads[0]),
        "id": sum(payloads[1]),
    }


def compare():
    original, second = load(), repeat()
    a, b = check(original), check(second, parallel=True)
    for kind in SCHEDULE:
        for mode in MODES:
            for key in ("display", "wake", "pages"):
                exact(a[kind][mode][key], b[kind][mode][key])
            for sample in (a, b):
                exact(sample[kind][mode]["other"], False)
    return a, b


if __name__ == "__main__":
    initial, again = compare()
    for doc, data in ((load(), initial), (repeat(), again)):
        print(doc["writer"], timing(doc))
        for k, entry in summary(data).items():
            print(k, entry)
        print({k: doc[k] for k in ("requests", "guests", "orders")})
