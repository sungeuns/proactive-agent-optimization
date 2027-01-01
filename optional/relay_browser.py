"""Check the captured HTTP, EventSource and quoted total evidence offline."""

import argparse
import json
from collections import Counter
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/relay-browser.json"
FIRST = [
    "steady",
    "duplicate",
    "lost",
    "other",
    "overflow",
    "failed",
    "silent",
    "short",
    "revoke",
    "inflight",
    "after",
    "quiet",
]
SECOND = list(range(325, 926, 40))
POLICIES = [
    ["live", "last", "delta", "pending", "sync", "poll400", "poll200"],
    ["pending", "sync", "one", "two", "poll400", "poll300", "poll200", "poll150"],
]


def require(ok, what):
    if not ok:
        raise ValueError(what)


def fixture(case, kind):
    if isinstance(case, int):
        start, end = case, case + 190
    else:
        start = {"after": 970, "failed": 140, "quiet": None}.get(case, 460)
        end = {"after": 1340, "short": 670, "quiet": None}.get(case, 1100)
    topic = "P42" if kind == "price" else "shipping"
    edits = []
    if start and case != "silent":
        edits.append([start, topic])
    if case in ("other", "quiet"):
        edits.append([590, "P71"])
    if case == "overflow":
        edits.extend([[530, "P72"], [590, "P73"], [640, "P74"]])
    if end:
        edits.append([end, topic])
    return {
        "start": start,
        "end": end,
        "kind": kind,
        "scenario": case,
        "edits": edits,
        "revoke": 600 if case in ("revoke", "inflight") else None,
        "interrupt": case not in ("inflight", "steady", "duplicate"),
    }


def quote(spec, t):
    if spec["scenario"] == "failed" and 0 <= t < 250:
        return 503, {"busy": True}
    active = spec["start"] is not None and spec["start"] <= t < spec["end"]
    price = 150000 if not active and spec["kind"] == "price" else 100000
    fee = 15000 if not active and spec["kind"] == "shipping" else 0
    return 200, {
        "sku": 42,
        "stock": 1,
        "qty": 1,
        "currency": "KRW",
        "price": price,
        "shipping": fee,
        "coupon": 10000,
        "total": price + fee - 10000,
        "until": spec["end"] if active else 1400,
    }


def wire(spec, mode, lane, observed, stats):
    conns = lane["connections"]
    browser = lane["browser"]
    events = browser["messages"]
    data = [(t, key) for t, key in observed if key]
    stream = not mode.startswith("poll")
    require(
        len(conns) == len(browser["opens"])
        and (not stream and not conns or stream and 1 <= len(conns) <= 2),
        "Stream count",
    )
    require(
        len(browser["errors"]) == int(stream and spec["interrupt"]), "Unexpected error"
    )
    idx = 0
    for i, c in enumerate(conns):
        enter, end = c["at"], c["closed"]
        require(enter <= browser["opens"][i] <= end, "Stream timestamps")
        stats.update(
            connection=1, stream_ms=end - enter, sse_bytes=len("retry: 480\n\n")
        )
        if i == 0:
            require(c["cursor"] is None and enter < 0, "Initial stream")
            expected = [(1, [])]
        else:
            require(
                enter >= browser["errors"][0] + 475 and enter < browser["closed"],
                "Retry",
            )
            last = events[idx - 1][1]
            require(c["cursor"] == str(last), "Wrong Last-Event-ID")
            missed = [
                (j, key) for j, (t, key) in enumerate(data, 2) if t < enter and j > last
            ]
            expected = []
            if missed and mode == "last":
                expected = [(missed[-1][0], [missed[-1][1]])]
            elif missed and mode in ("delta", "pending", "one", "two"):
                keys = (
                    ["*"]
                    if len(missed) > 3
                    else list(dict.fromkeys(k for _, k in missed))
                )
                expected = [(missed[-1][0], keys)]
        for j, (t, key) in enumerate(data, 2):
            if enter <= t < end:
                expected.append((j, [key]))
                if spec["scenario"] == "duplicate" and j == 2:
                    expected.append((j, [key]))
        require([(f[1], f[2]) for f in c["frames"]] == expected, "Replay payload")
        for at, num, keys, n in c["frames"]:
            received, *details = events[idx]
            raw = (
                "id: "
                + str(num)
                + "\ndata: "
                + json.dumps(keys, separators=(",", ":"))
                + "\n\n"
            )
            require(
                enter <= at <= received <= end
                and details == [num, keys]
                and n == len(raw),
                "SSE observation",
            )
            idx += 1
            stats.update(frames=1, sse_bytes=n)
    require(idx == len(events), "Extra frame")
    if stream:
        expected_reopen = spec["interrupt"] and browser["closed"] > 780
        require(len(conns) == 1 + int(expected_reopen), "Missed reconnection")


def grade(spec, mode, lane, observed, stats):
    b = lane["browser"]
    stop = spec["revoke"] or 1400
    allowed = spec["start"] is not None and spec["revoke"] is None
    stats.update(trials=1, eligible=int(allowed))
    wire(spec, mode, lane, observed, stats)
    q = b["checks"]
    require(
        q
        and q[0]["reason"] == "enroll"
        and q[0]["done"] < 0
        and len(q) == len(lane["quotes"]),
        "Initial check",
    )
    valid = []
    for i, (x, y) in enumerate(zip(q, lane["quotes"], strict=True)):
        at = x["at"]
        require(
            at <= y["at"] <= y["done"] <= x["done"]
            and y["at"] < stop
            and (not i or q[i - 1]["done"] <= at),
            "Order or consent",
        )
        status, body = quote(spec, y["at"])
        require(
            x["status"] == y["status"] == status and x["body"] == y["body"] == body,
            "Quote mismatch",
        )
        stats.update(quote=1, failed=int(status == 503))
        if i:
            reason = x["reason"]
            if mode.startswith("poll"):
                require(
                    reason == "poll" and abs(at - i * int(mode[4:])) < 50,
                    "Polling cadence",
                )
            elif reason == "signal":
                require(
                    any(
                        0 <= at - t < 30 and set(keys) & {"*", "P42", "shipping"}
                        for t, _, keys in b["messages"]
                    ),
                    "Unrelated signal",
                )
            elif reason == "resume":
                require(
                    len(b["opens"]) == 2
                    and 0 <= at - b["opens"][1] < 30
                    and (
                        mode == "sync"
                        or mode in ("pending", "one", "two")
                        and q[i - 1]["status"] == 503
                    ),
                    "Resume without permission",
                )
            else:
                slots = {"one": [240], "two": [160, 320]}.get(mode, [])
                require(
                    reason == "gap"
                    and any(abs(at - b["errors"][0] - dt) < 40 for dt in slots),
                    "Gap check",
                )
        if (
            status == 200
            and body["total"] == 90000
            and x["done"] < min(stop, body["until"])
        ):
            valid.append(x["done"])
    require(len(b["saved"]) == len(valid) <= 1, "Quote decision")
    if valid:
        t, total = b["saved"][0]
        require(
            allowed
            and total == 90000
            and valid[0] <= t < spec["end"]
            and t <= b["closed"] <= t + 20,
            "Unauthorized save",
        )
        stats.update(saved=1)
    else:
        require(abs(stop - b["closed"]) < 50, "Premature closure")
    require(all(x["at"] <= b["closed"] for x in q), "Read after success")


def audit(panel, phase=False):
    policies = POLICIES[phase]
    cases = SECOND if phase else FIRST
    aggregate = {k: Counter() for k in policies}
    expected = [fixture(c, kind) for c in cases for kind in ("price", "shipping")]
    require([x["spec"] for x in panel["results"]] == expected, "Changed trial matrix")
    for row in panel["results"]:
        spec = row["spec"]
        events = spec["edits"] + ([[310, None]] if spec["interrupt"] else [])
        require(set(row["arms"]) == set(policies), "Missing path")
        for (a, k), (t, key) in zip(sorted(events), row["observed"], strict=True):
            require(k == key and abs(t - a) < 35, "Clock drift")
        for mode, lane in row["arms"].items():
            grade(spec, mode, lane, row["observed"], aggregate[mode])
    return aggregate


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("captures", type=Path, nargs="*")
    files = args.parse_args().captures
    if files:
        require(len(files) == 2, "Expected main and phase files")
        data = [json.loads(p.read_bytes()) for p in files]
    else:
        data = json.loads(REPORT.read_bytes())
    require(len(data) == 2, "Missing panel")
    print(
        "phase policy eligible saved quote connections requests frames SSE_B stream_ms"
    )
    for index, panel in enumerate(data):
        for k, v in audit(panel, bool(index)).items():
            print(
                index,
                k,
                v["eligible"],
                v["saved"],
                v["quote"],
                v["connection"],
                v["quote"] + v["connection"],
                v["frames"],
                v["sse_bytes"],
                v["stream_ms"],
            )


if __name__ == "__main__":
    main()
