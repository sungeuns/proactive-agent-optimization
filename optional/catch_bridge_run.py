"""Isolated native display trial with synthetic seller events and local checkouts."""

import base64
import hashlib
import json
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools import offerwatch_catch_bridge as device

from . import catch_signal_screen as screen
from . import native_display

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-bridge-plan.ko.md"
FILE = ROOT / "results/measured/catch-bridge.json"
SKU = "SKU0000"
check = device.check
PAIRS = ("same", "extend", "move", "both", "drop", "all")
EXTRA = (
    "withdraw",
    "pause",
    "fee",
    "stock",
    "reprice",
    "late",
    "expired",
    "cache",
    "stuck",
    "asleep",
)
CASES = [label + "-" + k for k in PAIRS for label in ("edit", "new")] + list(EXTRA)
FAULTS = ["stale-id", "split-id", "both-wrong", "both-old"]
LABELS = {
    kind + "-" + mode: (kind, mode)
    for kind in ("html", "json")
    for mode in device.MODES
}


def sources():
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [
            Path(__file__),
            PLAN,
            *(
                Path(x.__file__)
                for x in (device, screen, native_display, screen.finish)
            ),
        ]
    }


def boards(case, t):
    def make(unit, ep, start, end, active=True):
        return {
            "version": 1,
            "store": "shop1",
            "channel": "mobile",
            "currency": "KRW",
            "at": t,
            "offers": [
                {
                    "sku": SKU,
                    "episode": ep,
                    "start": t + start,
                    "end": t + end,
                    "price": unit,
                    "active": active,
                }
            ],
        }

    pattern = case.split("-")[-1]
    changed = pattern in ("drop", "all") or case in EXTRA
    first = make(96000 if changed else 95000, "A", -720, 8)
    first["at"] = t - 300
    current = make(
        95000,
        "A" if case.startswith("edit-") or case == "both-wrong" else "B",
        -8 if pattern in ("both", "move", "all") or case in EXTRA else -720,
        -1
        if case == "expired"
        else 3
        if case == "late"
        else 10
        if pattern in ("both", "extend", "all")
        else 8,
        case not in ("pause", "expired"),
    )
    return first, current


def survey(case, t, turn):
    initial, actual = boards(case, t)
    given = initial if case == "stuck" or (case == "cache" and not turn) else actual
    if case in FAULTS:
        ep = {"stale-id": "A", "split-id": "C", "both-wrong": "B", "both-old": "A"}[
            case
        ]
        given = {**given, "offers": [{**given["offers"][0], "episode": ep}]}
    return {**given, "at": t + turn}, actual


def quote(case, actual, now):
    row = actual["offers"][0]
    return {
        "price": 97000 if case == "reprice" else row["price"],
        "fee": 6000 if case == "fee" else 4000,
        "active": row["active"],
        "stock": case != "stock",
        "sku": SKU,
        "checked_ms": now,
        "episode": {"both-old": "A", "both-wrong": "B"}.get(case, row["episode"]),
        "end": row["end"],
        "currency": "KRW",
        "store": "shop1",
        "channel": "mobile",
    }


def wait(target):
    time.sleep(max(0, target - screen.now()) / 1000)


def visit(case, t, turn, lane, path, panels):
    kind, mode = LABELS[lane]
    given, actual = survey(case, t, turn)
    raw = device.render(given, kind, mode)
    now = screen.now()
    msg = {"body": raw.decode(), "kind": kind, "now": now}
    probe = device.step(path, "check", msg)
    out = {"at": now, "bytes": len(raw), "check": probe}
    if case == "withdraw" and not turn:
        device.step(path, "stop", {})
        out["revoke"] = screen.now()
    if probe["status"] == "check":
        q = quote(case, actual, screen.now())
        out["quote"] = q
        request = {"ticket": probe["ticket"], "quote": q, "now": screen.now()}
        receipt = device.step(path, "confirm", request)
        out["response"] = receipt
        out["confirm"] = request["now"]
        if receipt["status"] == "local_card":
            out["id"] = panels.send(lane, receipt)
        request["now"] = screen.now()
        out["retryAt"] = request["now"]
        out["retry"] = device.step(path, "confirm", request)
    return out


def wave(case, pool, panels, root):
    current = root / case
    current.mkdir()
    t = (screen.now() + 1500) // 1000
    first, _ = boards(case, t)
    for k, (_, mode) in LABELS.items():
        result = device.step(
            current / k,
            "watch",
            {"board": first, "mode": mode, "sku": SKU, "limit": 100000},
        )
        check(result == {"status": "watching"})
    panels.start()
    logs = {k: [] for k in LABELS}
    for turn in (0, 1):
        wait((t + turn) * 1000 + 100)
        if case != "asleep":
            jobs = {
                k: pool.submit(visit, case, t, turn, k, current / k, panels)
                for k in LABELS
            }
            for k, j in jobs.items():
                logs[k].append(j.result())
    wait(t * 1000 + 5110)
    capture = panels.finish()
    print(
        case,
        sum(bool(f["runs"]) for f in capture.values()),
        max(f["gap"] for f in capture.values()),
        flush=True,
    )
    return {
        "name": case,
        "t": t,
        "logs": logs,
        "frames": base64.b64encode(zlib.compress(device.encode(capture))).decode(),
    }


def measure(cases):
    data = {"sources": sources(), "waves": []}
    with (
        tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp,
        screen.Screens(LABELS, sku=SKU) as panels,
        ThreadPoolExecutor(max_workers=len(LABELS)) as pool,
    ):
        data["templates"] = panels.templates
        for case in cases:
            data["waves"].append(wave(case, pool, panels, Path(tmp)))
    check(sources() == data["sources"])
    return data


if __name__ == "__main__":
    check(sys.argv[1:] in (["--smoke"], ["--measure"], ["--replay"]))
    if sys.argv[1] == "--smoke":
        measure(["new-same", "edit-both", "cache"])
    elif sys.argv[1] == "--replay":
        from .catch_bridge import audit, summary

        data = audit(measure(CASES + FAULTS))
        for names in (CASES, FAULTS):
            summary({k: data[k] for k in names})
    else:
        check(not FILE.exists() and FILE.resolve() == FILE)
        evidence = measure(CASES + FAULTS)
        with FILE.open("xb") as dst:
            dst.write(
                json.dumps(evidence, separators=(",", ":"), sort_keys=True).encode()
                + b"\n"
            )
