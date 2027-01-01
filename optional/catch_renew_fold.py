"""Check ordered recovery against two independent alert promises and observed pixels."""

import json
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from statistics import median

from . import catch_renew_fold_live as live
from .catch_renew_correct import CATALOG, bounds, pixels

OUT = Path(__file__).resolve().parents[1] / "results/catch-renew-fold.json"
PINS = {
    "first": "653ec75c1aa3247ef94d6bb0cd7ab3471ad12d1e99d0a17d3cad4091c0d7c4a1",
    "repeat": "d5d3dc4f29a77dc9fcd2787e349a95ca75fce4d8a5937b64cef4d654e3d9bebc",
}
INTERRUPTED = {"cancel", "sold", "price", "standing"}


def need(ok):
    if not ok:
        raise ValueError("Recovery evidence mismatch")


def raw(run):
    file = OUT.parent / "measured" / f"{OUT.stem}-{run}.json"
    data = file.read_bytes()
    need(sha256(data).hexdigest() == PINS[run])
    return json.loads(data)


def truth(row):
    state = {}
    prev = 0
    for (due, expected), (sent, done, terms), (cost, page) in zip(
        live.schedule(row["case"], row["base"]),
        row["changes"],
        row["saves"],
        strict=True,
    ):
        need(terms == expected and prev < sent < done and sent >= int(due * 1000))
        need(
            sent <= cost[0] <= done
            and min(cost[1:]) > 0
            and sent // 1000 <= page["at"] <= cost[0] // 1000
        )
        state.setdefault(terms["id"], {}).update(terms)
        items = []
        for pid, p in sorted(state.items()):
            if p["sale"] is not None:
                need(p["start"] <= page["at"] < p["end"])
                items.append(
                    [
                        pid,
                        CATALOG[pid - 10][1],
                        120000,
                        p["sale"],
                        5000,
                        p["stock"] > 0,
                        p["sale"],
                        p["start"],
                        p["end"],
                    ]
                )
        need(
            page
            == {"v": 1, "at": page["at"], "items": items, "more": False, "next": None}
        )
        prev = done
    need(prev < row["base"] * 1000 + live.BACK)


def target(case, method, end):
    """Determine the expected decision from the prescribed change, without a parser."""
    if method == "stop":
        return 0
    if method == "last":
        return 0 if case in ("sold", "price") else end
    if method == "latest":
        return 0 if case == "standing" else end
    return 0 if case in INTERRUPTED else end - 1000 if case == "cut" else end


def evidence(row, k, back, end):
    log = row["logs"][k]
    (a, b, n, catalog), (c, d, m, active) = log["reads"]
    (sent, got, start, event), (opened, received, cursor, wire) = log["events"]
    pages = [p for _, p in row["saves"]]
    need(
        n > 0
        and m > 0
        and a < b <= log["registered"] <= sent < row["saves"][0][0][0] <= got <= c < d
    )
    need(start is None and event == 'id: 1\ndata: [[10,"CL-01",100000]]\n\n')
    for begin, done, page in ((a, b, catalog), (c, d, active)):
        live.api.wire.fresh(begin / 1000, page["at"], done / 1000)
        need(page["v"] == 1 and not page["more"] and page["next"] is None)
    need(catalog["items"] == CATALOG and active["items"] == pages[0]["items"])
    shown, ticket, duration, pid, sku, total = log["shown"]
    need([pid, sku, total] == [10, "CL-01", 100000] and ticket > 0)
    need(
        d <= shown < row["changes"][1][0]
        and end - shown - 180 <= duration <= end - d - 180
    )
    need(
        cursor == "1"
        and back <= opened <= received
        and wire.encode("ascii") == live.recovery(k, pages)
    )
    command, actual = log["result"]
    want = target(row["case"], k, end)
    decision = "keep" if want == end else "shorten" if want else "close"
    need(received <= command and actual == {"decision": decision, "until_ms": want})
    if decision == "keep":
        need("closed" not in log)
    else:
        begin, done, closed = log["closed"]
        need(ticket == closed and max(command, want - 180) <= begin <= done)
    return {"bytes": len(wire), "decision": decision, "receive_ms": received - back}


def observed(row, i, k, back, end):
    case = row["case"]
    frames = row["frames"]
    second, third = [cost[0] for cost, _ in row["saves"][1:]]
    view = bounds(row, i, k, second)
    info = evidence(row, k, back, end)
    last = view["last"] + second - back
    blank = view["blank"] + second - back
    initial = view["initial_ms"]
    ok = initial > 0 and not view["reappeared"]

    def passes(until):
        if until == 0:
            return ok and 0 <= blank <= 150
        return ok and until - back - 350 <= last < blank <= until - back

    at_risk = []
    if case in INTERRUPTED:
        # Only count exact samples fully inside an interval of unsupported price.
        restore = back if case == "standing" else third
        at_risk = [
            (a, b) for a, b, s in frames if second <= a <= b < restore and s[i] == "A"
        ]
    return {
        **info,
        "initial_ms": initial,
        "last_ms": last,
        "blank_ms": blank,
        "unknown": view["unknown"],
        "reappeared": view["reappeared"],
        "unsupported_samples": len(at_risk),
        "unsupported_span_ms": max(0, at_risk[-1][0] - at_risk[0][1]) if at_risk else 0,
        "continuous": passes(target(case, "continuous", end)),
        "current": passes(target(case, "latest", end)),
    }


def audit(run, data):
    pixels(data)
    need(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    paths = Counter()
    for method, path, size, headers in data["audit"]:
        need(
            method == "GET"
            and size == 0
            and headers == ["accept-encoding", "cache-control", "connection", "host"]
        )
        paths[path] += 1
    lanes = live.LANES if run == "first" else live.LANES[::-1]
    cases = live.CASES if run == "first" else live.CASES[::-1]
    count = len(lanes) * len(cases)
    need(paths == {live.api.CATALOG: count, live.api.BULLETIN: count})
    out = []
    for case, row in zip(cases, data["rows"], strict=True):
        need(row["case"] == case and list(row["logs"]) == list(lanes))
        truth(row)
        frames = row["frames"]
        need(all(a <= b and len(s) == len(lanes) for a, b, s in frames))
        need(all(x[1] <= y[0] for x, y in pairwise(frames)))
        base = row["base"] * 1000
        back = base + live.BACK
        end = base + 6000
        need(frames[0][1] < base and frames[-1][0] > end)
        gap = max(b[1] - a[0] for a, b in pairwise(frames))
        readings = {k: observed(row, i, k, back, end) for i, k in enumerate(lanes)}
        out.append({"run": run, "case": case, "max_gap_ms": gap, "lanes": readings})
    return out


def summary(rows, k):
    all_rows = [row["lanes"][k] for row in rows]
    interrupted = [row["lanes"][k] for row in rows if row["case"] in INTERRUPTED]
    return {
        "continuous": sum(r["continuous"] for r in all_rows),
        "current": sum(r["current"] for r in all_rows),
        "sse_bytes": sum(r["bytes"] for r in all_rows),
        "median_receive_ms": median(r["receive_ms"] for r in all_rows),
        "interrupted_median_blank_ms": median(r["blank_ms"] for r in interrupted),
        "interrupted_max_blank_ms": max(r["blank_ms"] for r in interrupted),
        "interrupted_median_unsupported_span_ms": median(
            r["unsupported_span_ms"] for r in interrupted
        ),
        "interrupted_shown_offline": sum(
            r["unsupported_samples"] > 0 for r in interrupted
        ),
    }


def report():
    rows = [row for run in PINS for row in audit(run, raw(run))]
    return {
        "sha256": PINS,
        "trials": len(rows),
        "summary": {k: summary(rows, k) for k in live.LANES},
        "rows": rows,
    }


def main():
    obj = report()
    need(obj == json.loads(OUT.read_bytes()))
    print(
        "Reconnect trials",
        obj["trials"],
        "continuous / current",
        [(k, v["continuous"], v["current"]) for k, v in obj["summary"].items()],
    )


if __name__ == "__main__":
    main()
