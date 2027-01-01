"""Can a bounded public message still preserve each private price test?"""

import json
import sys
from random import Random

from tools import offerwatch_renew_intraday_packet as codec

from . import catch_renew_intraday_capacity as cap
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

OUT = cap.OUT.with_name("catch-renew-intraday-packet.json")


def device(row, created, budget):
    return {
        "kind": "intraday-1",
        "scope": row[:3],
        "active": True,
        "include": True,
        "created": created,
        "claimed": -1,
        "sustained": cap.HOLD,
        "minimum": 5000,
        "cap": budget,
    }


def check(raw):
    current, prior = cap.feed.parse(raw)
    data = codec.packet(current, prior, cap.HOLD)
    parsed, last, minimum = codec.decode(data)
    same(current, parsed, "current")
    need(minimum == cap.HOLD and len(prior) == len(last))
    # The last possible registration time that can use this price and one ms later.
    passed = refused = 0
    for i, (_, right, price, _) in enumerate(prior):
        for delta in (0, 1):
            t = right - minimum + delta
            account = device(current, cap.BASE + t, price - 1)
            check = cap.agent.spans.matches(prior, t, minimum, price - 1)
            need(check == (not delta))
            private = codec.narrow(data, account, current[4] + 1)
            need(cap.decision(current, account, private) == check)
            passed += int(check)
            refused += int(not check)
    return {
        "kept": len(last),
        "allow": passed,
        "reject": refused,
        "bytes": len(data),
        "sha256": sha(data),
        "html": len(cap.expected(current, prior, "html")),
        "json": len(cap.expected(current, prior, "json")),
    }


def irregular(n):
    g = Random(300)
    lines = [cap.feed.HEADER]
    t = cap.BASE
    price = 120000
    for j in range(n):
        duration = g.randrange(1200, 6000)
        lines.append(f"Demo,RP-01,63122,{j + 1},{t},{t + duration},{price},4000,1")
        t += duration
        price -= g.randrange(1, 40)
    lines.append(f"Demo,RP-01,63122,{n + 1},{t},{t + 20000},96000,4000,1")
    return ("\n".join(lines) + "\n").encode()


def payload():
    n = 200
    out = {}
    for k, raw in (("regular", cap.offer("fall", n)), ("uneven", irregular(n))):
        out[k] = check(raw)
    for n in (1000, 10000):
        row, periods = cap.feed.parse(cap.offer("fall", n))
        raw = codec.packet(row, periods, cap.HOLD)
        _, parts, _ = codec.decode(raw)
        need(len(parts) == n)
        out[str(n)] = {
            "periods": len(parts),
            "bytes": len(raw),
            "json": len(cap.expected(row, periods, "json")),
        }
    for n in range(201, 1001):
        row, periods = cap.feed.parse(irregular(n))
        try:
            codec.packet(row, periods, cap.HOLD)
        except ValueError:
            out["unevenFirstHold"] = n
            break
    need("unevenFirstHold" in out)
    return out


def main():
    d = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(d, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), d, "deltas")
    print("packet", d)


if __name__ == "__main__":
    main()
