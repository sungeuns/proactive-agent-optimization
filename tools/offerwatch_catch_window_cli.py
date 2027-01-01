"""OfferWatch CheckPlan. Dry planning and an opt-in one-shot wake command."""

import sqlite3
import sys
import tempfile
from pathlib import Path

from tools import offerwatch_catch_window_device as device
from tools import offerwatch_catch_window_jitter as jitter

w = device.w
need = w.need


def samples(base):
    bounds = [(0, 2), (2, 3), (2, 3), (3, 5), (3, 5), (5, 7)]
    slots = [base + 8000 * i for i in range(8)]
    rows = [
        {"sku": f"WX-{i}", "start_ms": slots[a] - 2000, "end_ms": slots[z] + 6000}
        for i, (a, z) in enumerate(bounds, 1)
    ]
    policy = {
        "skus": [row["sku"] for row in rows],
        "consent": False,
        "slots_ms": slots,
        "visits": 2,
        "until_ms": slots[-1] + 8000,
        "grace_ms": 500,
        "settle_ms": 1000,
        "reserve_ms": 5000,
    }
    return {"policy": policy, "rows": rows}


def preview(data):
    w.fields(data, "policy", "rows")
    p = data["policy"]
    need(type(p) is dict and type(p["consent"]) is bool)
    return w.plan(data["rows"], p | {"consent": True})


def demo():
    clock_ms = 1800000000000

    def clock():
        return clock_ms

    base = clock_ms + 10000
    data = samples(base)
    html = w.visible(data["rows"])
    expected = preview(data)
    need(w.from_html(html.encode()) == data["rows"] and expected["covered"] == 6)
    data["policy"]["consent"] = True
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "demo.db"
        device.device(path, "start", data, clock=clock)
        actions = []
        for part in expected["schedule"]:
            clock_ms = part["at_ms"]
            event = device.device(path, "take", clock=clock)
            need(event["status"] == "check" and part["skus"] == event["skus"])
            need(device.device(path, "take", clock=clock)["status"] != "check")
            actions.append(
                {"offset_s": (clock_ms - base) // 1000, "skus": event["skus"]}
            )
        cancelled = device.device(path, "cancel", clock=clock)
        need(cancelled["status"] == "cancelled")
        return {
            "simulation": True,
            "planned_checks": actions,
            "displays": 0,
            "orders": 0,
        }


def execute(args):
    if args[:1] == ["discover"]:
        from tools import offerwatch_catch_gap_cli as gap

        return gap.execute(args[1:])
    if args == ["demo"]:
        return demo()
    if args == ["example"]:
        return samples(device.now() + 60000)
    if args in (["preview"], ["forecast"], ["html"]):
        data = w.read(sys.stdin.buffer.read(131073))
        if args == ["preview"]:
            return preview(data)
        if args == ["html"]:
            return w.visible(data)
        w.fields(data, "policy", "rows", "offsets_ms")
        need(type(data["policy"]["consent"]) is bool)
        return jitter.forecast(
            data["rows"], data["policy"] | {"consent": True}, data["offsets_ms"]
        )
    need(len(args) == 2)
    op, path = args
    if op == "wait":
        return device.wait(path)
    data = (
        w.read(sys.stdin.buffer.read(131073))
        if op in ("start", "guard", "replace")
        else None
    )
    return device.device(path, op, data)


def main():
    try:
        out = execute(sys.argv[1:])
        sys.stdout.write(out if type(out) is str else w.encode(out) + "\n")
        return 0
    except (
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        OSError,
        RecursionError,
        sqlite3.Error,
    ):
        print(w.encode({"status": "hold"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
