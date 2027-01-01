"""Measure late withdrawal of persistent Chromium notifications without a desktop."""

import argparse
import json
import subprocess
from pathlib import Path

from optional.resume_browser import installed, require

REPORT = Path(__file__).resolve().parents[1] / "results/cutoff-browser.json"


def measure():
    driver = installed("openclaw").parent / "node_modules/playwright-core"
    chrome = Path.home() / ".cache/ms-playwright/chromium-1243/chrome-linux64"
    cmd = [
        installed("bwrap"),
        "--new-session",
        "--die-with-parent",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
    ]
    for source, dest in (
        ("usr/lib", "/lib"),
        ("usr/lib64", "/lib64"),
        ("usr/bin", "/bin"),
    ):
        cmd.extend(["--symlink", source, dest])
    for source, dest in (
        ("/usr", "/usr"),
        (installed("node"), "/lab/node"),
        (driver, "/lab/pw"),
        (driver.parent / "acorn", "/lab/node_modules/acorn"),
        (chrome, "/lab/chrome"),
        (Path(__file__).with_suffix(".cjs"), "/lab/cutoff.cjs"),
    ):
        cmd.extend(["--ro-bind", source, dest])
    cmd.extend(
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
            "/lab/cutoff.cjs",
        ]
    )
    return json.loads(
        subprocess.check_output(cmd, stdin=subprocess.DEVNULL, env={}, timeout=120)
    )


PRICE = 90000
POLICIES = ("tag", "price", "held", "version", "serial", "unique2")
TIMERS = ("active", "stopped", "restart")
REMOTE = ("listen", "quiet", "stopped")


def tags(rows):
    lookup = {r[0]: r[1:] for r in rows}
    require(len(lookup) == len(rows), "Duplicate tag in registry")
    return lookup


def race(r):
    amount, until = r["amount"], r["until"]
    old = {
        tag: [1, PRICE, until]
        for tag in ("tag", "price", "version", "held", "unique1", "serial")
    }
    old["other"] = [1, PRICE, until + 60000]
    require(
        tags(r["old"]) == old and r["priorGeneration"] == 1 and r["drained"] == 0,
        "Original selection missing",
    )
    require(
        r["selected"] < until
        and r["selected"] <= r["closing"] <= r["at"] < until + 30000,
        "Bad interleaving",
    )
    require(
        (r["closing"] >= until) == (r["reason"] == "deadline"),
        "Withdrawal outside selected interval",
    )
    renewed = {tag: [2, amount, until + 30000] for tag in POLICIES}
    renewed.update({key: old[key] for key in ("unique1", "other")})
    require(tags(r["renewed"]) == renewed, "Incorrect replacement or overlap")
    current = tags(r["after"])
    for snapshot in (tags(r["immediate"]), current):
        require(
            snapshot.items() <= renewed.items()
            and snapshot.get("other") == old["other"],
            "Another watch changed",
        )
    require(
        r["check"] == r["after"] and "unique1" not in current,
        "Old notice remains or page disagrees",
    )
    return current


def timing(r):
    until = r["until"]
    other = ["other", 1, PRICE, until + 30000]
    marker = ["marker", 1, PRICE, until]
    timer = ["timer", 1, PRICE, until]
    require(r["initial"] == [marker, other, timer], "Timer not armed")
    require(
        r["at"]
        <= r["tabClosed"]
        <= r["interrupted"]
        < until
        <= r["checked"]
        <= r["sweep"]["at"]
        < until + 30000,
        "Timer deadline misplaced",
    )
    require(r["newWorker"] is (r["mode"] != "active"), "Wrong worker lifecycle")
    signal = r["outcome"]
    if signal:
        require(
            r["mode"] == "active"
            and signal["kind"] == "timer"
            and signal["windows"] == 0
            and signal["found"] == 1,
            "Unexpected timer callback",
        )
        require(
            until <= signal["at"] <= r["checked"] and signal["after"] == r["pending"],
            "Timer evidence mismatch",
        )
    pending = tags(r["pending"])
    require(
        pending.items() <= tags(r["initial"]).items(),
        "Unexpected restored notification",
    )
    due = sorted(
        tag for tag, record in pending.items() if record[-1] <= r["sweep"]["at"]
    )
    require(r["sweep"]["closed"] == due, "Sweep targeted wrong record")
    require(
        r["sweep"]["after"] == r["check"] == ([other] if "other" in pending else []),
        "Sweep not confirmed",
    )
    return pending


def remote(r):
    watch = ["watch", 1, PRICE, r["until"]]
    other = ["other", 1, PRICE, r["until"]]
    require(r["initial"] == [other, watch], "Missing original remote watch")
    require(
        r["at"]
        <= r["tabClosed"]
        <= r["armed"]
        < r["revoked"]
        <= r["checked"]
        <= r["sync"]["at"]
        < r["until"],
        "Not an early withdrawal",
    )
    arrivals = r["arrivals"]
    require(
        len(arrivals) == (1 if r["mode"] == "quiet" else 2)
        and r["checked"] <= arrivals[-1] <= r["sync"]["at"],
        "Unexpected seller reads",
    )
    if len(arrivals) == 2:
        require(r["at"] <= arrivals[0] <= r["armed"], "No outstanding read")
    require(
        r["newWorker"] is (r["mode"] == "stopped"), "Incorrect remote worker lifecycle"
    )
    signal = r["outcome"]
    if signal:
        require(
            r["mode"] == "listen"
            and signal["kind"] == "revocation"
            and signal["windows"] == 0
            and signal["closed"] == 1,
            "Bad background close",
        )
        require(
            r["revoked"] <= signal["at"] <= r["checked"] and signal["after"] == [other],
            "Bad seller timing",
        )
    require(
        r["pending"] == ([other] if signal else [other, watch]),
        "Page disagrees with withdrawal",
    )
    sync = r["sync"]
    require(
        sync["kind"] == "revocation"
        and sync["windows"] == 1
        and sync["closed"] == int(signal is None),
        "Unconfirmed synchronization",
    )
    require(sync["after"] == r["check"] == [other], "Explicit synchronization failed")
    return signal is not None


def verify(report):
    require(report["playwright"] == "1.64.1", "Driver mismatch")
    races, timers, withdrawals = (
        report[k] for k in ("races", "timeouts", "revocations")
    )
    require(
        all(r["browser"] == "153.0.8010.12" for r in races + timers + withdrawals),
        "Browser mismatch",
    )
    require(
        (len(races), len(timers), len(withdrawals)) == (12, 9, 9),
        "Incomplete trial set",
    )
    summary = {
        "profiles": len(races) + len(timers) + len(withdrawals),
        "retained": {},
        "timer": {},
        "remote": {},
    }
    for amount in (PRICE, 87000):
        selected = [r for r in races if r["amount"] == amount]
        for reason in ("deadline", "revoke"):
            require(
                sum(r["reason"] == reason for r in selected) == 3,
                "Incomplete race design",
            )
        remaining = [race(r) for r in selected]
        summary["retained"][str(amount)] = {
            key: sum(key in left for left in remaining) for key in POLICIES
        }
    for mode in TIMERS:
        selected = [r for r in timers if r["mode"] == mode]
        require(len(selected) == 3, "Wrong timer count")
        pending = [timing(r) for r in selected]
        summary["timer"][mode] = {
            "remaining": {
                key: sum(key in left for left in pending)
                for key in ("marker", "timer", "other")
            },
            "close_attempt_ms": [
                r["outcome"]["at"] - r["until"] for r in selected if r["outcome"]
            ],
            "observed_ms": [r["checked"] - r["until"] for r in selected],
            "swept": sum(len(r["sweep"]["closed"]) for r in selected),
        }
    for mode in REMOTE:
        selected = [r for r in withdrawals if r["mode"] == mode]
        require(len(selected) == 3, "Wrong remote trial count")
        summary["remote"][mode] = {
            "closed_before_sync": sum(remote(r) for r in selected),
            "close_attempt_ms": [
                r["outcome"]["at"] - r["revoked"] for r in selected if r["outcome"]
            ],
            "observed_ms": [r["checked"] - r["revoked"] for r in selected],
            "closed_at_sync": sum(r["sync"]["closed"] for r in selected),
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    methods = parser.add_mutually_exclusive_group(required=True)
    methods.add_argument(
        "--save",
        action="store_true",
        help="Run disposable Chromium and store measurements",
    )
    methods.add_argument(
        "--check", action="store_true", help="Only replay saved observations"
    )
    args = parser.parse_args()
    report = measure() if args.save else json.loads(REPORT.read_bytes())
    summary = verify(report)
    if args.save:
        REPORT.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
