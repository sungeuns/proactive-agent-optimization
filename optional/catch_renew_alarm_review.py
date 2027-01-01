"""Reconstruct the public MCP responses, timer ordering, private lifecycle and frame outcomes."""

import hashlib
import json
import sys

from . import catch_renew_alarm as lab
from . import catch_renew_delivery_review as grade

run, need, exact = lab.run, lab.need, lab.exact
num = run.w.num
TAGS = (
    "book",
    "resumed",
    "ready",
    "wake",
    "first",
    "last",
    "reopen",
    "run",
    "audit",
    "shutdown",
)


def pins():
    result = [
        run.live.trial.digest(p)
        for p in (
            lab.PLAN,
            lab.CJS,
            lab.__file__,
            lab.earlier.__file__,
            lab.host.__file__,
            lab.host.old.__file__,
        )
    ]
    result.append(hashlib.sha256(lab.host.kit.package()).hexdigest())
    exact(result[-1], lab.host.ZIP_SHA)
    return result


def timeline(body, tags):
    received = {}
    data = {}
    last = stamp = num(body["begin"])
    for tag, (seen, e) in zip(tags, body["events"], strict=True):
        need(e["kind"] == tag and last <= num(seen))
        if tag != "shutdown":
            need(stamp <= num(e["at"]) <= seen)
            stamp = e["at"]
        received[tag] = seen
        data[tag] = e
        last = seen
    exact(data["shutdown"], {"kind": "shutdown", "sqlite": True, "interfaces": ["lo"]})
    book, run_event, audit = (data[k] for k in ("book", "run", "audit"))
    need(len({num(e["pid"]) for e in (book, run_event, audit)}) == 3)
    exact([book["fired"], run_event["fired"], audit["fired"]], [0, 1, 0])
    exact(audit["events"], [])
    events = book["events"] + run_event["events"]
    need(len(book["events"]) == 2)
    return received, data, events


def packets(doc, data, received):
    body = doc["timer"]
    ready = data["ready"]
    exact([ready["resources"], ready["tools"]], [1, 0])
    views = grade.read_views(doc)
    end_limit = [
        min(x["start"] for x in doc["early_bills"]),
        doc["claimed"],
        doc["armed_ms"],
        doc["restart_ms"],
    ]
    positions = ("early", "first", "last", "reopen")
    for i, (phase, (name, written), end) in enumerate(
        zip(positions, body["writes"], end_limit, strict=True)
    ):
        exact(name, phase)
        need(views[name].observed_ms <= num(written) <= end)
        if not i:
            need(written <= ready["at"] <= received["ready"] <= body["await"])
            continue
        reply = data[name]
        need(written <= num(reply["start"]) <= reply["at"] <= received[name] <= end)
        # Every reply must agree with both the accumulated seller history and
        # the independent private-ledger replay, including all observation clocks.
        expected = run.packet(list(views.values())[: 3 + i])
        need(
            expected
            == run.packet([views[p] for p in ("initial", "early", "late", name)])
        )
        exact(reply["text"], expected.decode())
        if i < 3:
            exact(doc["packet" if i == 1 else "packet2"], expected.decode())


def timer(doc):
    exact(doc["host_sources"], pins())
    t = doc["t"]
    body = doc["timer"]
    received, data, events = timeline(body, TAGS)
    ids = ["ow-keep", "ow-stop"]
    book, run_event, audit = (data[k] for k in ("book", "run", "audit"))
    exact(
        [r[:3] for r in events],
        [
            [ids[0], "added", None],
            [ids[1], "added", None],
            [ids[1], "removed", None],
            [ids[0], "started", None],
            [ids[0], "finished", "ok"],
            [ids[0], "removed", None],
        ],
    )
    a, b, removed, start, finish, off = [num(r[3]) for r in events]
    restored = data["resumed"]
    exact((restored["before"], restored["pending"]), (ids, ids[:1]))
    need(
        t - 24000
        <= body["begin"]
        <= a
        <= b
        <= book["at"]
        <= removed
        <= restored["at"]
        <= received["resumed"]
        <= doc["initial"]["start"]
    )
    pending = num(body["await"])
    need(received["ready"] <= doc["html_ms"][0] <= doc["html_ms"][1] <= pending < t)
    wake = data["wake"]
    exact((wake["id"], wake["due"]), (ids[0], t))
    need(t <= start <= wake["at"] <= received["wake"] <= doc["first"]["start"])
    need(data["reopen"]["at"] <= finish <= off <= run_event["at"] <= audit["at"])
    packets(doc, data, received)
    return {
        "wake_ms": wake["at"] - t,
        "request_ms": doc["first"]["start"] - t,
        "first_body_ms": data["first"]["at"] - t,
        "armed_ms": doc["armed_ms"] - t,
        "last_body_ms": data["reopen"]["at"] - t,
        "complete_ms": finish - t,
        "audit_ms": audit["at"] - t,
        "fired": 1,
        "revoked_fired": 0,
    }


def verify(rows):
    screens = grade.verify(rows, original=False, report_unknown=True)
    return {r["case"]: timer(r) | {"screens": screens[r["case"]]} for r in rows}


def main(args):
    if args == ["--assemble"]:
        rows = [
            json.loads((lab.FOLDER / f"renew-alarm-{k}.json").read_bytes())
            for k in run.CASES
        ]
        verify(rows)
        with lab.OUTPUT.open("xb") as f:
            f.write(run.w.encode(rows).encode())
    else:
        need(not args)
    print(json.dumps(verify(json.loads(lab.OUTPUT.read_bytes())), indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
