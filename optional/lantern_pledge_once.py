"""Check timing, consent, measured prices and the three paired display traces."""

from . import lantern_pledge as p
from . import lantern_pledge_once_run as exp
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-pledge-once.json"
PIN = "5cdab777e2b551ed23cbdcb43fd64f0ba9bf2b26fac9e2aa127a5cb531c1510c"
REPEAT = "results/measured/lantern-pledge-once-repeat.json"
NEXT = "6c383c2077e2afb0fc2d0cd9e13342c4e32adf8e5191e4565c2e1fd07d524b7e"
CASES = ("immediate", "prior", "post", "delay", "before_stop", "after_stop")
MODES = ("strict", "verified", "brief")


def load(*, repeat=False):
    return p.w.evidence(REPEAT, NEXT) if repeat else p.w.evidence(NAME, PIN)


def visit(entry, last, items, limit, opened=False):
    fields(entry, "start finish wire op result" + (" return" if opened else ""))
    end = ordered(entry, last)
    require(
        entry["op"] == "read" and number(entry["wire"]) > 0 and entry["start"] < end,
        "Unverified cart",
    )
    p.compare(entry, items, False, limit)
    if opened:
        exact(entry["return"], "over")
    return end


def trial(row, kind, pages, items, last, seen):
    fields(
        row,
        "kind before permit start earlier baseline after block restore stopped extra now lanes closed actual private opened drop",
    )
    exact(row["kind"], kind)
    before, after = row["before"], row["after"]
    catalog = p.w.CATALOG
    last = base.coupon(before, items, (catalog, 2), last, seen=seen)
    last = p.approval(row["permit"], before["code"], False, last)
    require(last <= number(row["start"]), "Early start")
    last, price = scale.invoice(row["earlier"], before, p.w.PAIR, row["start"])
    require(price == 302700, "Initial condition")
    last = p.phase(row["baseline"], "json", pages, before, last, True, 0)
    last = base.coupon(after, items, (catalog, 0), last, original=before)
    last = p.phase(row["block"], "json", pages, after, last, False, 0, separate=True)

    def restore(stamp):
        return base.coupon(row["restore"], items, (catalog, 2), stamp, original=before)

    def stop(stamp):
        require(number(row["stopped"]) >= stamp, "Unordered withdrawal")
        exact(row["restore"], None)
        return row["stopped"]

    if kind == "prior":
        last = restore(last)
    if kind == "before_stop":
        last = stop(last)
    extra = row["extra"]
    fields(extra, "status checks read stamp finish repeat")
    exact(extra["repeat"], "spent")
    exact(
        extra["status"],
        "denied"
        if kind == "before_stop"
        else "changed"
        if kind == "prior"
        else "confirmed",
    )
    reads = int(kind != "before_stop")
    checks = extra["checks"]
    require(len(checks) == 1 + reads and last <= number(checks[0][0]), "Checks")
    for check in checks:
        exact(check, [number(check[0]), bool(reads)])
    last = checks[0][0]
    stamp = extra["stamp"]
    if reads:
        last = visit(extra["read"], last, items, kind == "prior")
        if kind != "prior":
            require(last <= number(stamp) <= checks[1][0], "Wrong observation time")
        require(last <= checks[1][0] and last - checks[0][0] <= 5000, "Unordered read")
    else:
        exact(extra["read"], None)
    if kind in ("before_stop", "prior"):
        exact(stamp, None)
    require(number(extra["finish"]) >= checks[-1][0], "Early finish")
    last = extra["finish"]
    if kind == "post":
        last = restore(last)
    if kind == "after_stop":
        last = stop(last)
    if not kind.endswith("_stop"):
        exact(row["stopped"], None)
    now = number(row["now"])
    closed = number(row["closed"])
    deadline = before["end"] * 1000
    require(last <= now < closed < deadline, "Unexpected dispatch")
    if kind in ("post", "delay"):
        require(now - stamp >= 300, "Missing wait")
    fields(row["lanes"], " ".join(MODES))
    results = {}
    valid = kind in ("immediate", "delay")
    last = now
    for mode in MODES:
        shown = mode != "strict" and exp.once.allow(
            consent=row["stopped"] is None,
            finished=stamp,
            now=now,
            until=deadline,
            limit=100 if mode == "brief" else None,
        )
        exact(
            shown,
            mode == "verified"
            and kind in ("immediate", "post", "delay")
            or mode == "brief"
            and kind == "immediate",
        )
        lane = row["lanes"][mode]
        panel = v.display(
            lane, last, deadline, closed, p.w.outcome(after) if shown else None, valid
        )
        # Unknown pixels are a separate failure, including a single startup
        # sample. A confirmed wrong price remains an error even with a transition.
        strict_hit = panel["success"] and not panel["different"]
        if shown:
            last = lane["send"]
        results[mode] = {
            "hit": int(strict_hit),
            "unknown": int(panel["different"]),
            "miss": int(valid and not strict_hit),
            "wrong": int(panel["stale"]),
            "extra": reads if mode != "strict" else 0,
        }
    capped = kind in ("prior", "post")
    last, price = scale.invoice(
        row["actual"], row["restore"] if capped else after, p.w.PAIR, closed
    )
    require(price == (302700 if capped else 297700), "External cart")
    if kind in ("immediate", "post", "delay"):
        last = visit(row["private"], last, items, capped)
        if not capped:
            last = restore(last)
        last = visit(row["opened"], last, items, True, True)
        reads += 2
    else:
        exact([row["opened"], row["private"]], [None, None])
    last = scale.control(row["drop"], "drop", last)
    require(last < deadline, "Late closure")
    return last, results, 9 + reads


def check(doc):
    try:
        pages, items, last = p.w.setup(doc, "pledge-once", exp.sources())
        require(exp.CASES == CASES and exp.MODES == MODES, "Unexpected modes")
        rows, seen = {}, set()
        requests = 3
        for kind, row in zip(CASES, doc["rows"], strict=True):
            last, rows[kind], n = trial(row, kind, pages, items, last, seen)
            requests += n
        require(
            number(doc["requests"]) == requests
            and number(doc["guests"]) == 3 * len(rows),
            "Totals",
        )
        return rows
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed confirmation study") from exc


if __name__ == "__main__":
    for repeat in (False, True):
        doc = load(repeat=repeat)
        rows = check(doc)
        for mode in MODES:
            print(
                "repeat" if repeat else "initial",
                mode,
                {
                    key: sum(r[mode][key] for r in rows.values())
                    for key in ("hit", "miss", "wrong", "unknown", "extra")
                },
            )
        print({key: doc[key] for key in ("requests", "guests", "orders")})
