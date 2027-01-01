"""Bounded recheck of a nearly expired price on one opt-in local device."""

import json
import sys

from tools import offerwatch_renew_runner as r

w, p, need = r.w, r.p, r.need
RETRY = 800
WINDOW = 5000
PROFILES = ("html", "offers", "last", "text", "marked")


def page(scope, rows, profile):
    """Operator chooses a contiguous range of actual observations for publication."""
    p.scope(scope)
    p.validate(rows)
    need(profile in PROFILES)
    row = rows[-1]
    kind = "text" if profile == "last" else profile
    evidence = []
    if profile == "last":
        if len(rows) > 1 and rows[-2][4]:
            evidence.append(rows[-2][:4])
    elif profile in ("text", "marked"):
        evidence = p.peaks(rows)
    doc = {
        "format": kind,
        "revision": row[0],
        "time": row[1],
        "body": p.article(scope, row, kind, evidence),
    }
    need(len(doc["body"].encode()) <= p.LIMIT)
    return [doc]


def decode(d, docs):
    need(type(docs) is list and len(docs) == 1)
    rows = r.decode(d["scope"], docs)
    r.verify_rows(rows)
    now = w.now()
    last = rows[-1]
    need(last[1] <= now and last[0] >= d.get("min_revision", 0))
    return w.merge(d["rows"], rows, d["anchor"]), now


def status(d, now):
    if not d["active"]:
        return {"status": "revoked"}
    job = d.get("reopen")
    if not job or job["anchor"] != d["anchor"]:
        return w.EMPTY.copy()
    if now < job["started"] or now >= job["until"]:
        return {"status": "closed"}
    if job["finished"]:
        if d["ready"]:
            return w.visible(d, now)
        if d["pending"]:
            row = d["rows"][-1]
            if (
                not d["pending"][1]
                <= now
                < min(job["until"], row[5], row[1] + w.postage.AGE + 1) - 1000
            ):
                return {"status": "closed"}
            return {
                "status": "ask",
                "revision": d["rows"][-1][0],
                "ticket": d["pending"][0],
            }
        return {"status": "closed"}
    return {
        "status": "wait" if now < job["at"] else "due",
        "at": job["at"],
        "until": job["until"],
    }


def due(path):
    with w.local(path, readonly=True) as d:
        return status(d, w.now())


def defer(path, docs):
    """Never queue this revision. Retain evidence and a local alarm atomically."""
    with w.local(path) as d:
        if not d["active"]:
            return {"status": "revoked"}
        previous = d.get("reopen")
        if previous and previous["finished"]:
            now = w.now()
            if d["ready"] and now >= d["ready"]["until"]:
                d["ready"] = None
                d.pop("display", None)
            if (
                d["pending"]
                and now >= d["pending"][1]
                and status(d, now)["status"] == "closed"
            ):
                d["pending"] = None
        if d["pending"] or d["ready"]:
            return {"status": "busy"}
        rows, now = decode(d, docs)
        last = rows[-1]
        rev, t, u, f, ok, end = last
        need(rev > d["anchor"] and ok and u + f <= d["budget"])
        need(
            0 < end - now <= 1000
            and now - t <= w.postage.AGE
            and end + WINDOW < p.MAX_TIME
        )
        old = d.get("reopen")
        if old and old["base"] == rev:
            return status(d, now)
        d["rows"] = rows
        d["reopen"] = {
            "anchor": d["anchor"],
            "base": rev,
            "at": end,
            "started": now,
            "until": end + WINDOW,
            "finished": False,
        }
        return status(d, now)


def refresh(path, docs):
    """A newer, fresh observation is mandatory, even on an exact price match."""
    with w.local(path) as d:
        st = status(d, w.now())
        if st["status"] in ("ask", "ready"):
            # A second observation cannot silently preserve an outdated approval.
            try:
                check, now = decode(d, docs)
                need(check[-1] == d["rows"][-1] and now < d["reopen"]["until"])
                w.fresh(check[-1], now)
                return status(d, now)
            except r.ERRORS + (OverflowError, AttributeError):
                d["pending"] = d["ready"] = None
                d.pop("display", None)
                return r.HOLD
        if st["status"] != "due":
            return st
        job = d["reopen"]
        rows, now = decode(d, docs)
        need(job["at"] <= now < job["until"] and not d["ready"] and not d["pending"])
        last = rows[-1]
        if last[0] == job["base"]:
            next_at = job["until"] - WINDOW + RETRY
            if now < next_at:
                job["at"] = next_at
            else:
                job["finished"] = True
            return status(d, now)
        need(last[0] > job["base"])
        job["finished"] = True
        d["rows"] = rows
        try:
            need(now + 1000 < job["until"])
            return w.consider(d, rows, now)
        except ValueError:
            d["pending"] = d["ready"] = None
            return r.HOLD


def answer(path, q):
    need(type(q) is dict)
    op = q.get("op")
    if op == "due" and set(q) == {"op"}:
        return due(path)
    if op in ("defer", "refresh") and set(q) == {"op", "docs"}:
        return (defer if op == "defer" else refresh)(path, q["docs"])
    if op == "quote" and set(q) == {"op", "cart"}:
        st = due(path)
        need(st["status"] == "ask" and type(q["cart"]) is dict)
        cart = q["cart"].copy()
        with w.local(path, readonly=True) as d:
            need(
                d["active"]
                and d["pending"]
                and d["pending"][0] == cart["ticket"] == st["ticket"]
            )
            need(p.number(cart["until"], p.MAX_TIME, 1))
            cart["until"] = min(cart["until"], d["reopen"]["until"])
        return w.confirm(path, cart)
    if op == "remember" and set(q) == {"op", "docs"}:
        # A comparison host may have visited an earlier price while it was high.
        with w.local(path) as d:
            if not d["active"]:
                return {"status": "revoked"}
            need(not d.get("reopen") and not d["pending"] and not d["ready"])
            rows, now = decode(d, q["docs"])
            w.fresh(rows[-1], now)
            d["rows"] = rows
            return {"status": "stored"}
    if op in ("read", "revoke", "claim", "release", "check", "receipt", "seen"):
        return r.answer(path, q)
    return r.HOLD


def listen(path):
    with w.local(path, readonly=True):
        pass
    stream = sys.stdin.buffer
    while raw := stream.readline(r.LIMIT + 1):
        complete = len(raw) <= r.LIMIT and raw.endswith(b"\n")
        try:
            need(complete)
            q = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=r.unique,
                parse_float=r.reject,
                parse_constant=r.reject,
            )
            result = answer(path, q)
        except r.ERRORS + (OverflowError, AttributeError):
            result = r.HOLD
        print(p.pack(result), flush=True)
        if not complete:
            return 2
    return 0


def main():
    args = sys.argv[1:]
    try:
        if len(args) == 2 and args[0] == "listen":
            return listen(args[1])
        if len(args) == 3 and args[0] == "page":
            print(p.pack(page(*w.parse(w.load(args[1])), args[2])))
            return 0
        if args == ["demo"]:
            from tools.offerwatch_renew_reopen_demo import demo

            print(p.pack(demo()))
            return 0
        if args[:1] in (["start"], ["revoke"], ["read"]):
            return r.main(args)
    except r.ERRORS + (OverflowError, AttributeError):
        print(p.pack(r.HOLD))
        return 2
    print(
        "OfferWatch Reopen   demo | page CSV PROFILE | start DB CSV BUDGET --consent | listen DB | read DB | revoke DB"
    )
    return 0 if not args or args == ["--help"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
