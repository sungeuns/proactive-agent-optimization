"""Turn one seller's KRW delivery history into a public packet. Simulate a local watch."""

import argparse
import itertools
import json
import re
from pathlib import Path

if __package__:
    from . import offerwatch_renew_landed as p
else:
    import offerwatch_renew_landed as p

HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
need = p.need
AGE = 30000


def clean(s):
    need(type(s) is str and 0 < len(s) <= p.LIMIT and s.isascii())
    return s.replace("\r\n", "\n").removesuffix("\n")


def decimal(s):
    need(re.fullmatch("0|[1-9][0-9]{0,15}", s))
    return int(s)


def publish(s):
    header, *lines = clean(s).split("\n")
    need(header == HEADER and 1 <= len(lines) <= 20000)
    rows = []
    key = None
    for line in lines:
        fields = line.split(",")
        need(len(fields) == 9 and fields[7] in ("0", "1"))
        key = key or fields[:3]
        need(key == fields[:3])
        rev, t, u, f, ok, end = map(decimal, fields[3:])
        rows.append([rev, t, u, f, bool(ok), end])
    return compact(lean(key, rows))


def lean(key, rows):
    doc = p.publish(key, rows)
    cost = sum(doc["now"][2:4])
    doc["past"] = [r for r in doc["past"] if sum(r[2:]) > cost]
    return doc


def compact(doc):
    """Store repeated changes exactly, keeping the shorter JSON representation."""
    p.validate_packet(doc)
    rows = doc["past"]
    if len(rows) < 3:
        return doc
    out = rows[:1]
    for prev, row in itertools.pairwise(rows):
        delta = [b - a for a, b in zip(prev, row, strict=True)]
        if len(out) > 1 and out[-1][1:] == delta:
            out[-1][0] += 1
        else:
            out.append([1, *delta])
    alternative = dict(doc, profile="kr-step-1", past=out)
    return min((doc, alternative), key=lambda table: len(p.pack(table)))


def expand(doc):
    need(type(doc) is dict)
    if doc.get("profile") == "kr-step-1":
        seq = doc.get("past")
        need(type(seq) is list and 2 <= len(seq) <= 19999)
        rows = seq[:1]
        need(
            type(rows[0]) is list
            and len(rows[0]) == 4
            and all(p.number(x, 2**53) for x in rows[0])
        )
        for run in seq[1:]:
            need(type(run) is list and len(run) == 5)
            n, *delta = run
            need(
                p.number(n, 20000 - len(rows), 1)
                and all(type(x) is int and abs(x) < 2**53 for x in delta)
            )
            for _ in range(n):
                rows.append([a + b for a, b in zip(rows[-1], delta, strict=True)])
        doc = dict(doc, profile="kr-one-1", past=rows)
    p.validate_packet(doc)
    rev_limit, t_limit = doc["now"][:2]
    need(rev_limit - doc["floor"] < 20000)
    for r, observed, _, _ in reversed(doc["past"]):
        need(t_limit - observed >= rev_limit - r)
        rev_limit, t_limit = r, observed
    need(t_limit >= rev_limit - doc["floor"] + 1)
    return doc


def read(s):
    raw = clean(s)
    data = json.loads(raw)
    need(p.pack(data) == raw)
    return data


def check(doc, watch):
    doc = expand(doc)
    need(
        type(watch) is dict
        and set(watch) == {"scope", "anchor", "budget", "at", "consent", "receipt"}
    )
    key, at, cap = watch["scope"], watch["at"], watch["budget"]
    if not p.candidate(doc, key, watch["anchor"], cap, at, watch["consent"]):
        return {"status": "skip"}
    rev, t, _, _, _, end = doc["now"]
    need(at + 1000 < min(end, t + AGE + 1))
    q = watch["receipt"]
    if q is None:
        return {"status": "ask", "revision": rev}
    need(
        type(q) is dict
        and set(q)
        == {"scope", "revision", "checked", "unit", "fee", "available", "until"}
    )
    p.scope(q["scope"])
    need(
        q["scope"] == key
        and p.number(q["revision"], 2**53, rev)
        and q["revision"] <= rev + 1
    )
    need(
        p.number(q["checked"], at + 1, t + (q["revision"] > rev))
        and at - q["checked"] <= AGE
    )
    need(
        p.number(q["unit"], 10**10, 1)
        and p.number(q["fee"])
        and type(q["available"]) is bool
        and p.number(q["until"], p.MAX_TIME, at + 1001)
    )
    state = [q["unit"], q["fee"], q["available"], q["until"]]
    need(q["revision"] != rev or state == doc["now"][2:])
    total = q["unit"] + q["fee"]
    if not q["available"] or total > cap:
        return {"status": "skip"}
    return {
        "status": "would_alert",
        "total": total,
        "through": min(end, q["until"], t + AGE + 1),
        "revision": q["revision"],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["publish", "check"])
    cli.add_argument("input", type=Path)
    cli.add_argument("watch", type=Path, nargs="?")
    args = cli.parse_args()

    def load(path):
        with path.open("rb") as f:
            return f.read(p.LIMIT + 1).decode("ascii")

    try:
        need((args.watch is None) == (args.action == "publish"))
        raw = load(args.input)
        print(
            p.pack(
                publish(raw)
                if args.watch is None
                else check(read(raw), read(load(args.watch)))
            )
        )
    except (ValueError, RecursionError, OSError):
        print(p.pack({"status": "hold"}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
