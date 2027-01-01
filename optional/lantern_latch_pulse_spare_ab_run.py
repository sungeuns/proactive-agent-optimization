"""A matched 2x2 experiment. Vary presentation and previous-price information."""

import gzip
import re
import struct
import sys
from unittest.mock import patch

from . import lantern_latch_pulse_tail_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

old, p, sparse, paths = lab.old, lab.p, lab.sparse, lab.paths
SKUS, CAPS, SERIES = lab.SKUS, lab.CAPS, lab.SERIES
STEM = "lantern-latch-pulse-spare-ab-screen"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "47fc8fd8099b99f852b846415eadc9af23ac3b7dd6ab86e538f55b22649d0ce4"
FILE = ROOT / "results/measured" / f"{STEM}.json"
BASE_SOURCES = lab.sources
ARMS = ("current_html", "current_int", "pair_html", "pair_int")
H, A, AB, C = lab.H, lab.A, lab.AB, lab.C
K = (100000, 102000)
CASES = (
    ("instant", (H, A), (), "none"),
    ("multi", (H, AB), (), "none"),
    ("at_limit", (H, K), (), "none"),
    ("reentry", (A, H, A), (2,), "none"),
    ("same_total", (AB, H, AB), (2,), "none"),
    ("sustained", (H, A, A), (2,), "none"),
    ("extra_drop", (H, A, C), (2,), "none"),
    ("mixed", (H, A, AB), (2,), "none"),
    ("expired_before_return", (H, A, H), (2,), "none"),
    ("newest", (H, A, H, A), (2, 3), "none"),
    ("already_inside", (A, C), (), "none"),
    *(
        (fault, (H, A), (), fault)
        for fault in ("price", "stock", "expired", "withdraw", "denied")
    ),
)


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return BASE_SOURCES() | {
        path: digest((ROOT / path).read_bytes())
        for path in (PLAN, "optional/lantern_latch_pulse_spare_ab_run.py")
    }


def encode(arm, seq, before, now):
    need(arm in ARMS and set(now) == set(SKUS))
    p.totals(now)
    p.f.positive(seq)
    if seq == 1 or arm.startswith("current"):
        if arm.endswith("html"):
            return paths.encode("current_html", now)
        return sparse.totals(seq, tuple(now[k] for k in SKUS))
    p.totals(before)
    need(set(before) == set(SKUS))
    if arm == "pair_html":
        return (
            '<!doctype html><html lang="ko"><meta charset="utf-8"><title>매장 가격표</title>'
            "<table><tr><th>상품</th><th>직전 배송 포함 원</th><th>현재 배송 포함 원</th></tr>"
            + "".join(
                f"<tr><td>{k}</td><td>{before[k]:,}</td><td>{now[k]:,}</td></tr>"
                for k in SKUS
            )
            + "</table>"
        ).encode()
    values = tuple(n for k in SKUS for n in (before[k], now[k]))
    return b"P" + sparse.totals(seq, values)[1:]


def decode(arm, seq, raw):
    need(arm in ARMS and type(raw) is bytes and 0 < len(raw) <= p.LIMIT)
    p.f.positive(seq)
    before = None
    if seq == 1 or arm.startswith("current"):
        now = (
            paths.decode("current_html", raw)
            if arm.endswith("html")
            else sparse.unpack(seq, SKUS, raw)
        )
    elif arm == "pair_html":
        rows = re.findall(
            r"<tr><td>(SKU[0-9]{4})</td><td>([0-9,]{1,15})</td><td>([0-9,]{1,15})</td></tr>",
            raw.decode(),
        )
        need(tuple(k for k, _, _ in rows) == SKUS)
        before = {k: int(v.replace(",", "")) for k, v, _ in rows}
        now = {k: int(v.replace(",", "")) for k, _, v in rows}
    else:
        need(raw[:1] == b"P")
        values = sparse.unpack(seq, ("0", "1", "2", "3"), b"T" + raw[1:])
        before = {k: values[str(i * 2)] for i, k in enumerate(SKUS)}
        now = {k: values[str(i * 2 + 1)] for i, k in enumerate(SKUS)}
    need(encode(arm, seq, before, now) == raw)
    return before, now


def send(host, arm, t, after, at, until, prior, prices, summary):
    # The trusted local caller supplies the revision and fixed SKU order.
    return sparse.stamp(at, until) + encode(arm, t, prior, prices)


def receive(arm, db, t, after, raw):
    start = old.now()
    zipped = gzip.compress(raw, compresslevel=6, mtime=0)
    data = gzip.decompress(zipped) if len(zipped) < len(raw) else raw
    need(data == raw)
    at, deadline = struct.unpack(">QQ", data[:16])
    need(at <= start < deadline)
    previous, now = decode(arm, t, data[16:])
    if t == 1:
        reply = paths.apply("current_html", db, now, SERIES, CAPS, t, at, after)
    else:
        # Exactly one review per fresh enrollment. The only difference is
        # which prior table can be read by the identical comparison rule.
        with p.locked(db, "agent") as state:
            need(state["series"] == SERIES and state["head"][0] == after == 1)
            need(state["head"][1] < at and not state["pending"])
            if previous is None:
                previous = state["prices"]
            pending = {
                k: {"origin": t, "through": t, "total": now[k]}
                for k, cap in state["caps"].items()
                if now[k] <= cap < previous[k]
            }
            state.update(
                prices=now, pending=pending, head=p.checkpoint(SERIES, t, at, now)
            )
            reply = p.reply(state, "updated")
    return {"start": start, "end": old.now(), "reply": reply}


def measure():
    # Keep the same shop, independent DBs, deadlines, cart checks, retries,
    # rotating Xvfb monitors and no-order guards as the previous screen lab.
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
