"""Offline paired files. The caller supplies a trusted latest revision.

Only the seller reads intervening catalogs. Only the private device holds
budgets. The checksum detects file mix-ups, never publisher impersonation.
The output is evidence for a new check and never a display or order.
"""

import base64
import re
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_pace_cli as pace
from . import lantern_latch_pulse_tail as tail
from . import lantern_latch_pulse_tail_resume as resume

ROLE = "tail-review-1"
need = p.need


def mark(series, n, at, terms, identity):
    p.f.positive(n)
    return p.digest([series, n, at, terms, identity])


def answer(series, after, files):
    p.series_id(series)
    p.f.positive(after)
    last = 0
    size = 0
    for seq, raw in enumerate(files, after):
        size += len(raw)
        need(size <= pace.MAX_BYTES and seq - after <= resume.LIMIT)
        at, prices, terms, identity = pace.local._read(raw)
        need(at > last)
        if seq == after:
            keys = sorted(prices)
            catalog = identity
            anchor = mark(series, seq, at, terms, identity)
            window = tail.Window(len(keys), resume.LIMIT)
            # Start the local suffix at the common anchor. Do not read older files.
            window.seq = after - 1
        need(identity == catalog and sorted(prices) == keys)
        full = window.push(seq, tuple(prices[k] for k in keys))
        last = at
    need(last > 0 and seq > after)
    body = resume.offer(seq, len(keys), after, full)
    doc = {
        "version": ROLE,
        "series": series,
        "after": after,
        "through": seq,
        "at": at,
        "anchor": anchor,
        "latest": mark(series, seq, at, terms, identity),
        "body": base64.b64encode(body).decode("ascii"),
    }
    return {"doc": doc, "stamp": p.digest(doc)}


def reply(s, status):
    return {
        "status": status,
        "through": s["seq"],
        "pending": dict(s["pending"]) if status in ("updated", "saved") else {},
        "sent": False,
        "may_display": False,
    }


def enroll(path, series, seq, caps, raw):
    p.series_id(series)
    p.totals(caps)
    at, prices, terms, identity = pace.local._read(raw)
    need(caps.keys() <= prices.keys())
    state = {
        "series": series,
        "seq": seq,
        "at": at,
        "keys": sorted(prices),
        "caps": caps,
        "anchor": mark(series, seq, at, terms, identity),
        "pending": {},
    }
    p.create(Path(path).absolute(), ROLE, state)
    return reply(state, "enrolled")


def review(path, through, raw):
    p.f.positive(through)
    envelope = p.parse(raw)
    p.f.fields(envelope, "doc stamp")
    doc = envelope["doc"]
    p.f.fields(doc, "version series after through at anchor latest body")
    need(envelope["stamp"] == p.digest(doc) and doc["version"] == ROLE)
    p.f.positive(doc["through"])
    p.f.positive(doc["after"])
    need(doc["through"] == through)
    need(
        type(doc["at"]) is int and doc["at"] % 1000 == 0 and 0 < doc["at"] <= p.f.now()
    )
    need(type(doc["latest"]) is str and re.fullmatch("[a-f0-9]{64}", doc["latest"]))
    with p.locked(path, ROLE) as state:
        if state.get("closed"):
            return reply(state, "withdrawn")
        need(doc["series"] == state["series"])
        if through == state["seq"] and state.get("stamp") == envelope["stamp"]:
            return reply(state, "duplicate")
        need(
            doc["anchor"] == state["anchor"]
            and doc["after"] == state["seq"]
            and state["at"] < doc["at"]
        )
        need(type(doc["body"]) is str)
        packet = base64.b64decode(doc["body"], validate=True)
        need(base64.b64encode(packet).decode("ascii") == doc["body"])
        keys = state["keys"]
        caps = tuple(state["caps"].get(k) for k in keys)
        hits = resume.match(through, caps, packet, state["seq"])
        pending = {
            keys[i]: {"origin": start, "through": through, "total": price}
            for i, (start, price) in hits.items()
        }
        state.update(
            seq=through,
            at=doc["at"],
            anchor=doc["latest"],
            stamp=envelope["stamp"],
            pending=pending,
        )
        return reply(state, "updated")


def saved(path, withdraw=False):
    with p.locked(path, ROLE) as state:
        if withdraw:
            seq = state["seq"]
            state.clear()
            state.update(closed=True, seq=seq)
        return reply(state, "withdrawn" if state.get("closed") else "saved")


def options(commands):
    for key in ("enroll", "answer", "review", "status", "withdraw"):
        cmd = commands.add_parser(key, allow_abbrev=False)
        if key in ("enroll", "answer"):
            cmd.add_argument("--series", required=True)
            cmd.add_argument(
                "--seq" if key == "enroll" else "--after", type=int, required=True
            )
        if key == "answer":
            cmd.add_argument("files", nargs="+", type=Path)
            continue
        cmd.add_argument("device", type=Path)
        if key == "enroll":
            cmd.add_argument("budgets", type=Path)
            cmd.add_argument("first", type=Path)
        if key == "review":
            cmd.add_argument("--through", required=True, type=int)
            cmd.add_argument("response", type=Path)


def execute(args):
    if args.mode == "answer":
        need(2 <= len(args.files) <= 33)
        return answer(
            args.series,
            args.after,
            (pace.load(k, p.importer.LIMIT) for k in args.files),
        )
    if args.mode == "enroll":
        return enroll(
            args.device,
            args.series,
            args.seq,
            p.parse(pace.load(args.budgets, pace.CAP_BYTES)),
            pace.load(args.first, p.importer.LIMIT),
        )
    if args.mode == "review":
        return review(args.device, args.through, pace.load(args.response, p.LIMIT))
    need(args.mode in ("withdraw", "status"))
    return saved(args.device, args.mode == "withdraw")
