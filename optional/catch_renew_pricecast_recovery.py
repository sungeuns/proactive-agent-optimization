"""Follow-up on the same sockets. No latency or human-exposure inference."""

import base64
import itertools
import json
import sys
import zlib
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256

from tools.offerwatch_renew_pricecast_resume import Resume, cast, fg

from . import catch_renew_pricecast as trial
from .catch_renew_pricecast import check, p, same

OUT = trial.OUT.with_name("catch-renew-pricecast-recovery.json")
FILES = [
    "research/catch-renew-pricecast-recovery-plan.ko.md",
    "tools/offerwatch_renew_pricecast_resume.py",
    "optional/catch_renew_pricecast_recovery.py",
]


def follow(rows):
    c = Counter()
    for row in rows:
        seq = p.editions(p.read(), "reset", row["start"])
        arm = "zipcompact"
        who = object()
        last = None
        for (a, b), (_, _, raw, frames) in zip(
            p.spans("reset"), row["answers"][arm], strict=True
        ):
            body = base64.b64decode(raw, validate=True).split(b"\r\n\r\n", 1)[1]
            messages = trial.decompress(body)[:-2].split(b"\n\n")
            for (when, tag), part, j in zip(frames, messages, range(a, b), strict=True):
                market = seq[j].market
                packet = part + b"\n\n"
                now = when // p.MS
                previous = last if j > a else None
                q = cast.receive(market, packet, previous, now=now)
                check(q == seq[j] and q.tag() == tag, "state")
                new = bool(j and j == a)
                normal = trial.crossed(previous, q)
                extra = []
                if new:
                    for code in market.codes:
                        resume = Resume(last, code, 100000, who)
                        if resume.candidate(market, packet, who, now=now):
                            extra.append(code)
                        check(
                            not resume.candidate(market, packet, who, now=now), "spent"
                        )
                baseline = set(normal)
                restored = set(normal + extra)
                eager = (
                    {
                        k
                        for k, v in zip(market.codes, q.totals, strict=True)
                        if v is not None and v <= 100000
                    }
                    if new
                    else baseline
                )
                oracle = {"OW-F"} if j % 2 else set()
                c.update(chances=len(oracle), restarts=int(new))
                for name, hit in [
                    ("clear", baseline),
                    ("continuity", restored),
                    ("priceOnly", eager),
                ]:
                    c[name + "Right"] += len(hit & oracle) if now < q.at + p.STEP else 0
                    c[name + "False"] += len(hit - oracle)
                last = q
    return c


def controls():
    counts = Counter()
    prices = [None, 99999, 100000, 100001, 200000]
    faults = [
        "clean",
        "gap",
        "expiredBase",
        "newGrant",
        "zone",
        "edit",
        "replay",
        "late",
        "backward",
        "firstAfterExpiry",
        "damaged",
    ]
    market = fg.Market("local", "A", "G", ("P",), 10000)
    for old, new, kind in itertools.product(prices, prices, faults):
        identity = object()
        a = fg.Quote(market, 1, 1000, (old,))
        b = fg.Quote(
            market,
            3 if kind == "gap" else 2,
            999 if kind == "backward" else 1100,
            (new,),
        )
        m = replace(market, zone="B") if kind == "zone" else market
        frame = (
            cast.event(b, a)
            if kind == "edit"
            else cast.event(a if kind == "replay" else b)
        )
        if kind == "damaged":
            frame = frame[:-1]
        token = identity if kind != "newGrant" else object()
        t = {"expiredBase": 4000, "late": 4100, "firstAfterExpiry": 10000}.get(
            kind, 1100
        )
        x = Resume(a, "P", 100000, identity)
        yes = x.candidate(m, frame, token, now=t)
        expected = (
            kind == "clean" and old in (100001, 200000) and new in (99999, 100000)
        )
        check(
            yes == expected
            and not x.candidate(market, cast.event(b), identity, now=1100),
            "negative controls",
        )
        counts.update(cases=1, held=int(not yes), candidates=int(yes), usedAgain=0)
    return counts


def extra_json(seq, case, arm, port, captured):
    """Keep numeric arrays uncompressed inside the per-connection compressor."""
    size = 0
    for (a, b), (_, _, raw, _) in zip(p.spans(case), captured, strict=True):
        size += len(p.request("zipjson", a, port)) + len(p.head("zipjson", None))
        z = zlib.compressobj(6, wbits=31)
        prev = None
        for q in seq[a:b]:
            if prev is None:
                # Python gzip implementations can emit different OS header bytes.
                body = base64.b64decode(raw, validate=True).split(b"\r\n\r\n", 1)[1]
                packet = trial.decompress(body).split(b"\n\n", 1)[0] + b"\n\n"
                check(
                    cast.receive(q.market, packet, now=q.at) == q, "same registration"
                )
            else:
                pairs = [[j, v] for j, v in enumerate(q.totals) if v != prev.totals[j]]
                fields = [
                    q.at - prev.at,
                    cast.check_word(prev, q),
                    pairs if arm == "pairs" else q.totals,
                ]
                packet = f"id:{q.revision}\ndata:".encode() + fg.raw(fields) + b"\n\n"
            size += len(z.compress(packet) + z.flush(zlib.Z_SYNC_FLUSH))
            prev = q
        size += len(z.flush())
    return size


def compute():
    totals = defaultdict(Counter)
    cases = []
    data = p.read()
    for mode in trial.PINS:
        for row in trial.load(mode):
            case = row["case"]
            if case == "reset":
                cases.append(row)
            seq = p.editions(data, case, row["start"])
            for arm in ["pairs", "array"]:
                totals[case][arm] += extra_json(
                    seq, case, arm, row["port"], row["answers"]["zipjson"]
                )
    return {
        "plan": {k: sha256((p.ROOT / k).read_bytes()).hexdigest() for k in FILES},
        "inputs": trial.PINS,
        "modeledHttp": totals,
        "replay": follow(cases),
        "controls": controls(),
    }


if __name__ == "__main__":
    result = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    same(json.loads(OUT.read_bytes()), result, "recovery")
    print(json.dumps({k: v for k, v in result.items() if k not in ("plan", "inputs")}))
