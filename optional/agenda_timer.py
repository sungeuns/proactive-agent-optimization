"""Offline Chromium MV3 alarm trial using a fresh network and temporary profiles."""

import argparse
import json
import subprocess
from pathlib import Path

from optional.resume_browser import installed, require

REPORT = Path(__file__).resolve().parents[1] / "results/agenda-timer.json"


SPREAD = REPORT.with_name("agenda-timer-spread.json")


def measure(spread=False):
    pw = installed("openclaw").parent / "node_modules/playwright-core"
    bindings = [
        ("/usr", "/usr"),
        (installed("node"), "/lab/node"),
        (pw, "/lab/pw"),
        (pw.parent / "acorn", "/lab/node_modules/acorn"),
        (
            Path.home() / ".cache/ms-playwright/chromium-1243/chrome-linux64",
            "/lab/chrome",
        ),
        (Path(__file__).with_suffix(".cjs"), "/lab/agenda.cjs"),
    ]
    command = [
        installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
    ]
    for src, dst in bindings:
        command.extend(["--ro-bind", src, dst])
    command.extend(
        [
            "--chdir",
            "/tmp",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "PATH",
            "/usr/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--",
            "/lab/node",
            "/lab/agenda.cjs",
        ]
    )
    if spread:
        command.append("--spread")
    return json.loads(
        subprocess.check_output(command, stdin=subprocess.DEVNULL, env={}, timeout=215)
    )


MODES = ("stay", "stop", "twice", "before", "mid", "late", "over")
POLICIES = (
    "patch",
    "rebuild",
    "bucket",
    "startup",
    "init",
    "recover",
    "claim",
    "memory",
)
ITEM = ("patch", "rebuild")
REBOOT = ("before", "mid", "late", "over")


def windows(t):
    """Independent reconstruction of grants after the edit, with exclusive deadlines."""
    plan = {}
    for block in range(100):
        for offset, delta in ((1, 1200), (2, 0), (3, 0), (4, 0), (5, 2400)):
            at = t + delta
            plan[6 * block + offset] = (at, at + (5000 if block % 2 else 500))
    return plan


def installation(method, result):
    before, after = result["before"], result["after"]
    many = method in ITEM
    initial = [f"i{k}" for k in range(500, 600)] if many else []
    expected = 500 if many else (0 if method == "memory" else 2)
    require(
        before
        == {
            "calls": 600 if many else 2,
            "clears": 0,
            "remaining": expected,
            "rejected": initial,
            "cleared": [],
        },
        "Unexpected initial capacity",
    )
    if method == "patch":
        names = [f"i{k}" for k in range(600) if k % 6 in (1, 4)]
        require(
            after
            == {
                "calls": 200,
                "clears": 100,
                "remaining": 416,
                "rejected": names,
                "cleared": list(range(0, 500, 6)),
            },
            "Unexpected replacements at capacity",
        )
    else:
        require(
            after
            == {
                "calls": 500 if many else 3,
                "clears": int(method != "memory"),
                "remaining": 500 if many else (0 if method == "memory" else 3),
                "rejected": [],
                "cleared": [],
            },
            "Incorrect rebuild",
        )


def score(row, method):
    t = row["t"]
    arm = row["arms"][method]
    installation(method, arm)
    require(
        t - row["lead"] <= arm["start"] <= arm["end"] < row.get("closed", t) + 1
        and arm["end"] < t,
        "Registration late",
    )
    plan = windows(t)
    slots = {f"b{i}": t + i * 1200 for i in range(3)}
    if method == "patch":
        slots = {f"i{i}": t + 2400 * int(i % 6 >= 4) for i in plan if i < 500}
    elif method == "rebuild":
        slots = {f"i{i}": window[0] for i, window in plan.items()}
    counts = {
        k: 0
        for k in (
            "fire",
            "catch",
            "try",
            "duplicate",
            "blocked",
            "load",
            "install",
            "startup",
            "repair",
        )
    }
    seen, valid, delays, invoked = set(), set(), [], []
    duplicates = early = expired = 0
    for boot, n, kind, at, key, scheduled in arm["events"]:
        require(
            kind in counts and (boot, n) not in seen and at <= row["inspect"],
            "Unrecognized or duplicate log",
        )
        seen.add((boot, n))
        counts[kind] += 1
        if kind not in ("catch", "fire"):
            continue
        require(
            slots.get(key) == scheduled, "Callback inconsistent with registered time"
        )
        require(
            kind == "fire" or method in ("claim", "init", "startup", "recover"),
            "Unexpected catchup",
        )
        if row["name"] in REBOOT:
            require(
                boot > 0 and at >= row["relaunch"],
                "Unexpected dispatch during shutdown",
            )
        invoked.append(key)
        ids = (
            [int(key[1:])]
            if method in ITEM
            else [i for i, w in plan.items() if w[0] == scheduled]
        )
        for i in ids:
            start, end = plan[i]
            if at < start:
                early += 1
            elif at >= end:
                expired += 1
            elif i in valid:
                duplicates += 1
            else:
                valid.add(i)
                delays.append(at - start)
    require(len(seen) == sum(counts.values()), "Log count mismatch")
    for boot in range(counts["load"]):
        entries = [n for b, n in seen if b == boot]
        require(
            sorted(entries) == list(range(len(entries))) and entries,
            "Missing log entry",
        )
    require(max(b for b, _ in seen) == counts["load"] - 1, "Unexpected worker identity")
    if method == "claim":
        require(
            counts["try"] == len(invoked) + counts["duplicate"] + counts["blocked"],
            "Unaccounted dispatch",
        )
        require(len(invoked) == len(set(invoked)), "Claimed twice")
    require(arm["pending"] == 0, "Timers still pending")
    short = sum(plan[i][1] - plan[i][0] == 500 for i in valid)
    return {
        "calls": len(invoked),
        "hit": len(valid),
        "short": short,
        "long": len(valid) - short,
        "again": duplicates,
        "early": early,
        "expired": expired,
        "elapsed": max(delays, default=None),
        "blocked": counts["duplicate"],
        "boot": counts["load"],
        "installs": counts["install"],
        "startup": counts["startup"],
        "catch": counts["catch"],
        "repairs": counts["repair"],
    }


def validate(data):
    require(
        data["playwright"] and len({r["version"] for r in data["rows"]}) == 1,
        "Version mismatch",
    )
    output = {}
    for row in data["rows"]:
        mode, rep, t = row["name"], row["round"], row["t"]
        require(set(row["arms"]) == set(POLICIES), "Missing policy")
        require(row["lead"] == (34000 if mode == "long" else 3000), "Bad lead")
        require(row["inspect"] >= t + 4400, "Inspection too early")
        if mode != "stay":
            require(row["closed"] < t, "Late shutdown")
        if mode in REBOOT:
            require(
                row["closed"] <= row["relaunch"] <= row["open"] < row["inspect"],
                "Bad restart ordering",
            )
        if mode == "twice":
            require(t < row["stoppedAgain"] < t + 1200, "Second stop missed slot")
        require((mode, rep) not in output, "Duplicate trial")
        output[mode, rep] = {m: score(row, m) for m in POLICIES}
    require(
        set(output) == {(m, r) for m in MODES for r in (0, 1)} | {("long", 0)},
        "Trials missing",
    )
    return output


def spread_scores(data):
    """Verify registration and contiguous wake coverage for all distinct starts."""
    require(
        [r["stop"] for r in data["rows"]] == [False, True], "Missing spread control"
    )
    output = {}
    for row in data["rows"]:
        t, stop = row["t"], row["stop"]
        require(
            row["armed"] < t and row["inspect"] >= t + 4300, "Invalid spread horizon"
        )
        require(set(row["arms"]) == {"q0", "q1", "q100", "q1000"}, "Missing comparison")
        result = output[stop] = {}
        for name, arm in row["arms"].items():
            quantum = int(name[1:])
            expected = {0: 1, 1: 600, 100: 31, 1000: 4}[quantum]
            require(
                arm["attempted"] == expected
                and arm["registered"] == min(expected, 500)
                and arm["rejected"] == max(0, expected - 500)
                and arm["pending"] == 0
                and t - 2000 <= arm["end"] <= row["armed"],
                "Unexpected spread registration",
            )
            delays = []
            for boot, first, last, due, at, read in arm["receipts"]:
                require(
                    boot == int(stop) and first == len(delays) and first <= last < 600,
                    "Overlapping or missing work",
                )
                require(at <= read <= row["inspect"], "Invalid observation")
                delta = first * 5
                if quantum:
                    delta = ((delta + quantum - 1) // quantum) * quantum
                    end = min(599, delta // 5)
                else:
                    end = min(599, (read - t) // 5)
                require(due == t + delta and last == end, "Broken slot")
                delays.extend(read - t - 5 * i for i in range(first, last + 1))
            require(
                len(delays) == (500 if quantum == 1 else 600),
                "Incomplete spread receipt",
            )
            if quantum:
                require(
                    len(arm["receipts"]) == arm["registered"], "Wake count mismatch"
                )
            result[name] = {
                "calls": len(arm["receipts"]),
                "short": sum(0 <= d < 500 for d in delays),
                "long": sum(0 <= d < 5000 for d in delays),
                "max": max(delays),
            }
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Replace evidence with a fresh isolated run",
    )
    args = parser.parse_args()
    data = measure() if args.measure else json.loads(REPORT.read_bytes())
    summary = validate(data)
    extra = measure(True) if args.measure else json.loads(SPREAD.read_bytes())
    stats = spread_scores(extra)
    if args.measure:
        SPREAD.write_text(json.dumps(extra, separators=(",", ":")) + "\n")
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print("distinct starts", stats)
    print("trial rep", *POLICIES, "(unique eligible / repeats)")
    for (mode, rep), record in summary.items():
        print(mode, rep, *(f"{s['hit']}/{s['again']}" for s in record.values()))


if __name__ == "__main__":
    main()
