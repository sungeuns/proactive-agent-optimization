"""Offline wire reconstruction. The expected schedule and price oracle are local."""

import base64
import json
import sys
import zlib
from collections import Counter, defaultdict
from statistics import median

from tools.offerwatch_renew_pricecast_stream import cast, fg

from . import catch_renew_pricecast_capture as capture
from . import catch_renew_pricecast_cases as p
from .catch_renew_freshgroup import check, digest, same

PINS = {
    "first": "a251bc84cca47539673cf1c64f4e5fbad4266e20ca0ea747f993fd523dc2642d",
    "repeat": "c38328ea5eef2c1fe61095d60243c285ff0707e9ba85d19b8349894ab1a0f6b7",
}
OUT = capture.path("first").with_name("catch-renew-pricecast.json")


def load(mode):
    raw = capture.path(mode).read_bytes()
    same(digest(raw), PINS[mode], "HTTP record")
    data = json.loads(raw)
    same(data["sources"], capture.sources(), "measuring code")
    same(data["mode"], mode, "order")
    return data["runs"]


def decompress(body):
    obj = zlib.decompressobj(31)
    raw = obj.decompress(body, 100000)
    check(obj.eof and not obj.unused_data, "outer gzip")
    return raw


def frame_mode(frame):
    return chr(cast.WIRE.fullmatch(frame)[2][0])


def crossed(previous, q):
    if previous is None:
        return []
    return [
        k
        for k, a, b in zip(q.market.codes, previous.totals, q.totals, strict=True)
        if a is not None and b is not None and a > 100000 >= b
    ]


def audit(row, data, case, rep):
    same(row["case"], case, "schedule")
    seq = p.editions(data, case, row["start"])
    codes = seq[0].market.codes
    same(len(codes), 64, "market")
    oracle = []
    expensive = set()
    for i, q in enumerate(seq):
        c, f = [q.totals[codes.index(k)] for k in ("OW-C", "OW-F")]
        same((c, f), (100000, 100000) if i % 2 else (None, 100001), "stock and fee")
        active = {
            k
            for k, v in zip(codes, q.totals, strict=True)
            if v is not None and v <= 100000
        }
        good = active & expensive if i else set()
        expensive = {
            k
            for k, v in zip(codes, q.totals, strict=True)
            if v is not None and v > 100000
        }
        check(("OW-F" in good) == bool(i % 2) and "OW-C" not in good, "oracle")
        oracle.append(good)
    same(sum(map(len, oracle)), 26 if case == "dense" else 16, "eligible")
    order = p.ARMS[::-1] if rep else p.ARMS
    check(0 < row["port"] < 65536, "loopback")
    out = {}
    for field in ["answers", "sent"]:
        same(list(row[field]), list(order), "arms")
    for arm in order:
        c = Counter()
        delay = []
        poll = arm == "poll"
        prev = None
        sent = row["sent"][arm]
        same(len(sent), p.SIZE, "server clock count")
        records = iter(row["answers"][arm])
        end = 0
        for a, b in p.spans(case):
            prev = None
            for i in range(a, b) if poll else (a,):
                begin, closed, encoded, frames = next(records)
                check(
                    end <= begin < closed
                    and (not poll or begin >= seq[i].at * p.MS - 1000),
                    "HTTP order",
                )
                response = base64.b64decode(encoded, validate=True)
                header, body = response.split(b"\r\n\r\n", 1)
                check(
                    header + b"\r\n\r\n" == p.head(arm, len(body)), "response headers"
                )
                req = p.request(arm, i, row["port"])
                c.update(
                    requests=1,
                    up=len(req),
                    down=len(response),
                    body=len(body),
                    http=len(req) + len(response),
                )
                if poll:
                    packets = [body]
                else:
                    raw = decompress(body) if arm.startswith("zip") else body
                    check(raw.endswith(b"\n\n"), "complete SSE")
                    packets = [v + b"\n\n" for v in raw[:-2].split(b"\n\n")]
                end = begin
                for j, packet, (t, tag) in zip(
                    range(i, i + 1 if poll else b), packets, frames, strict=True
                ):
                    q = seq[j]
                    check(
                        begin <= sent[j] <= t
                        and sent[j] >= q.at * p.MS - 1000
                        and max(end, q.at * p.MS) <= t <= closed,
                        "availability",
                    )
                    end = t
                    if poll:
                        actual = fg.receive(q.market, packet, prev, now=t // p.MS)
                        same(
                            fg.unpack(packet),
                            fg.unpack(fg.payload(q, prev)),
                            "GET entity",
                        )
                    else:
                        actual = cast.receive(q.market, packet, prev, now=t // p.MS)
                        expected = cast.event(q, prev, mode=arm.removeprefix("zip"))
                        kind = frame_mode(packet)
                        same(kind, frame_mode(expected), "selected frame")
                        if kind in ("d", "["):
                            check(packet == expected, "delta")
                        c["form" + kind] += 1
                    check(actual == q and tag == q.tag(), "decoded state")
                    notice = crossed(prev, actual)
                    good = oracle[j]
                    timely = t < (q.at + p.STEP) * p.MS
                    c.update(
                        frames=1,
                        amounts=len(q.totals),
                        opportunities=len(good),
                        hits=len(good.intersection(notice)) if timely else 0,
                        false=len(set(notice) - set(good)),
                        missingBase=len(good) if prev is None else 0,
                        late=len(notice) if not timely else 0,
                    )
                    delay.append(t - q.at * p.MS)
                    prev = actual
                end = closed
        same(list(records), [], "other HTTP")
        out[arm] = (c, delay)
    return out, end


def compute():
    data = p.read()
    groups = defaultdict(lambda: defaultdict(Counter))
    samples = defaultdict(list)
    for mode in PINS:
        rep = mode == "repeat"
        end = 0
        for row, case in zip(
            load(mode), p.CASES[::-1] if rep else p.CASES, strict=True
        ):
            check(row["start"] > end, "case ordering")
            metrics, end = audit(row, data, case, rep)
            for arm, (c, delay) in metrics.items():
                groups[case][arm].update(c)
                samples[case, arm].extend(delay)
    for (case, arm), ts in samples.items():
        groups[case][arm].update(
            medianUs=round(median(ts) / 1000),
            p95Us=round(sorted(ts)[(len(ts) * 95 - 1) // 100] / 1000),
        )
    return {"inputs": PINS, "shop": p.SOURCE, "groups": groups}


if __name__ == "__main__":
    result = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    same(json.loads(OUT.read_bytes()), result, "replay")
    for name, values in result["groups"].items():
        for a, c in values.items():
            print(
                name,
                a,
                *[
                    c[k]
                    for k in [
                        "requests",
                        "http",
                        "body",
                        "hits",
                        "false",
                        "missingBase",
                        "medianUs",
                        "p95Us",
                    ]
                ],
            )
