"""Host-driven private agent. Input is one local JSON object per line, never a URL."""

import argparse
import json
import sqlite3
import sys

from tools import offerwatch_renew_show_app as app

show, w = app.show, app.watch
p, need = w.p, w.need
LIMIT = 2 * p.LIMIT + 2048
FORMATS = ("html", "offers", "text", "marked")
MODES = ("html", "offers", "early", "late", "both", "text", "marked", "csv")
HOLD = {"status": "hold"}


def csv(key, rows):
    return (
        w.postage.HEADER
        + "\n"
        + "".join(
            ",".join(map(str, [*key, r, t, u, f, int(ok), end])) + "\n"
            for r, t, u, f, ok, end in rows
        )
    )


def document(key, rows, mode):
    """A fixed grammar. Intermediate visits are cached cost snapshots."""
    need(mode in MODES and len(rows) == 4)
    _, b, c, now = rows
    selected = {"early": [b, now], "late": [c, now], "both": [b, c, now]}.get(
        mode, [now]
    )
    if mode == "csv":
        return [{"format": "csv", "body": csv(key, rows)}]
    kind = mode if mode in FORMATS else "html"
    history = [x[:4] for x in (b, c) if x[4]] if kind in ("text", "marked") else []
    return [
        {
            "format": kind,
            "revision": r[0],
            "time": r[1],
            "body": p.article(key, r, kind, history),
        }
        for r in selected
    ]


def decode(key, docs):
    need(type(docs) is list and 1 <= len(docs) <= 3)
    if len(docs) == 1 and type(docs[0]) is dict and docs[0].get("format") == "csv":
        d = docs[0]
        need(
            set(d) == {"format", "body"}
            and type(d["body"]) is str
            and d["body"].startswith(w.postage.HEADER + "\n")
        )
        k, rows = w.parse(d["body"])
        need(k == key)
        return rows
    rows = []
    for d in docs:
        need(type(d) is dict and set(d) == {"format", "revision", "time", "body"})
        kind = d["format"]
        need(kind in FORMATS and (len(docs) == 1 or kind == "html"))
        last, past = p.read(d["body"], key, kind, d["revision"], d["time"])
        p.validate([last])
        # The grammar carries old purchase evidence, never an old expiry. The
        # missing deadline stays unknown when a row is merged into the ledger.
        for item in past:
            need(type(item) is list and len(item) == 4)
            rows.append([*item, True, None])
        rows.append(last)
    return rows


def verify_rows(rows):
    need(1 <= len(rows) <= w.LIMIT)
    prev = None
    for r in rows:
        p.validate([r if r[5] is not None else r[:5] + [r[1] + 1]])
        if prev:
            need(0 < r[0] - prev[0] <= r[1] - prev[1])
        prev = r
    need(rows[-1][5] is not None)


def visit(path, docs):
    with w.local(path) as d:
        if not d["active"]:
            return {"status": "revoked"}
        try:
            rows = decode(d["scope"], docs)
            verify_rows(rows)
            merged = w.merge(d["rows"], rows, d["anchor"])
            return w.consider(d, merged, w.now())
        except (
            TypeError,
            ValueError,
            KeyError,
            IndexError,
            RecursionError,
            OverflowError,
            AttributeError,
        ):
            d["ready"] = d["pending"] = None
            return HOLD


def compare(text, budget):
    """Four measured rows, scored as historical candidates. No cart or delivery."""
    need(p.number(budget, 10**11, 1))
    key, rows = w.parse(text)
    need(len(rows) == 4 and rows[-1][0] - rows[0][0] == 3)
    result = {}
    for mode in MODES:
        docs = document(key, rows, mode)
        source = decode(key, docs)
        verify_rows(source)
        last = rows[-1]
        known = {r[0] for r in [rows[0], *source]}
        above = any(x[4] and x[2] + x[3] > budget for x in [rows[0], *source[:-1]])
        state = "skip"
        if last[4] and last[2] + last[3] <= budget:
            if above:
                state = "ask"
            elif len(known) < 4:
                state = "incomplete"
        result[mode] = [state, len(docs), sum(len(x["body"].encode()) for x in docs)]
    return {"mode": "history", "visits": result}


def answer(path, q):
    need(type(q) is dict)
    op = q.get("op")
    if op == "visit":
        return visit(path, q["docs"] if set(q) == {"op", "docs"} else [])
    if op == "quote" and set(q) == {"op", "cart"}:
        return w.confirm(path, q["cart"])
    if op == "claim" and set(q) == {"op", "ttl"}:
        return show.claim(path, q["ttl"])
    if op == "seen" and set(q) == {"op", "handle", "times"}:
        return show.finish(path, q["handle"], q["times"])
    if op == "receipt" and set(q) == {"op", "event"}:
        return show.receipt(path, q["event"])
    if op in ("check", "release") and set(q) == {"op", "handle"}:
        if op == "check":
            return {"status": "live" if show.check(path, q["handle"]) else "stale"}
        return {"status": "released" if show.release(path, q["handle"]) else "stale"}
    if op in ("read", "revoke") and set(q) == {"op"}:
        return (w.inbox if op == "read" else w.revoke)(path)
    return HOLD


def unique(entries):
    obj = dict(entries)
    need(len(obj) == len(entries))
    return obj


def reject(_):
    raise ValueError


ERRORS = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    RecursionError,
    OSError,
    sqlite3.Error,
)


def listen(path, src, dst):
    # One ledger per trusted host pipe. Untrusted seller bytes go in docs only.
    with w.local(path, readonly=True):
        pass
    while raw := src.readline(LIMIT + 1):
        complete = len(raw) <= LIMIT and raw.endswith(b"\n")
        try:
            need(complete)
            q = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=unique,
                parse_float=reject,
                parse_constant=reject,
            )
            out = answer(path, q)
        except ERRORS:
            out = HOLD
        dst.write((p.pack(out) + "\n").encode("ascii"))
        dst.flush()
        if not complete:
            return 2
    return 0


def main(args=None):
    args = sys.argv[1:] if args is None else args
    if args and args[0] in (
        *app.PASSTHROUGH,
        "inspect",
        "demo",
        "claim",
        "finish",
        "receipt",
        "release",
        "check",
    ):
        return app.main(args)
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Initialize with start DB CSV BUDGET --consent. Supports Show commands and read-only mcp.",
    )
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("listen", help="local JSON lines").add_argument("path")
    trial = sub.add_parser("compare", help="four-row historical replay")
    trial.add_argument("path")
    trial.add_argument("budget", type=int)
    action = parser.parse_args(args)
    try:
        if action.op == "listen":
            return listen(action.path, sys.stdin.buffer, sys.stdout.buffer)
        print(p.pack(compare(w.load(action.path), action.budget)))
        return 0
    except ERRORS:
        print(p.pack(HOLD))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
