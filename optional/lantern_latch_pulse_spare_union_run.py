"""Repeat the matched Woo trials with a dual check on an identical price packet."""

import struct
import sys
from unittest.mock import patch

from tools import lantern_latch_pulse_tail_resume as resume

from . import lantern_latch_pulse_spare_ab_run as ab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

lab, old, p = ab.lab, ab.old, ab.p
CASES, SKUS, SERIES, CAPS = ab.CASES, ab.SKUS, ab.SERIES, ab.CAPS
ARMS = ("current_html", "pair_int", "union_int", "tail4")
STEM = "lantern-latch-pulse-spare-union-screen"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "e26858613e345432f1c19842d211c4dd730305cdfd869c610cb09dc0e1079af7"
TAIL_RECEIVE = lab.receive


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return ab.sources() | {
        path: digest((ROOT / path).read_bytes())
        for path in (
            PLAN,
            "tools/lantern_latch_pulse_tail_resume.py",
            "optional/lantern_latch_pulse_spare_union_run.py",
        )
    }


def empty(t):
    return bytes(resume._header(t, len(SKUS), 4, 0))


def send(host, arm, t, after, at, until, prior, prices, summary):
    if arm == "tail4" and t > 1:
        return ab.sparse.stamp(at, until) + (summary or empty(t))
    kind = {"union_int": "pair_int", "tail4": "current_int"}.get(arm, arm)
    return ab.send(host, kind, t, after, at, until, prior, prices, summary)


def receive(arm, db, t, after, raw):
    if arm in ("current_html", "pair_int") or (arm == "union_int" and t == 1):
        return ab.receive("pair_int" if arm == "union_int" else arm, db, t, after, raw)
    if arm == "tail4" and (t == 1 or raw[16:] != empty(t)):
        return TAIL_RECEIVE(arm, db, t, after, raw)
    start = old.now()
    at, deadline = struct.unpack(">QQ", raw[:16])
    need(at <= start < deadline)
    with p.locked(db, "agent") as state:
        need(state["series"] == SERIES and state["head"][0] == after == 1)
        need(state["head"][1] < at and not state["pending"])
        if arm == "tail4":
            need(state["depth"] == 4 and raw[16:] == empty(t))
            state.update(head=[t, at], deadline=deadline, prices={}, pending={})
        else:
            need(arm == "union_int")
            before, now = ab.decode("pair_int", t, raw[16:])
            # t is a review label. A saved-price-only match does not
            # assert an observed crossing at t. Audit origin separately.
            pending = {
                k: {"origin": t, "through": t, "total": now[k]}
                for k, cap in state["caps"].items()
                if now[k] <= cap < max(before[k], state["prices"][k])
            }
            state.update(
                head=p.checkpoint(SERIES, t, at, now), prices=now, pending=pending
            )
        reply = p.reply(state, "updated")
    return {"start": start, "end": old.now(), "reply": reply}


def measure():
    with patch.multiple(
        lab, ARMS=ARMS, CASES=CASES, send=send, receive=receive, sources=sources
    ):
        return lab.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
