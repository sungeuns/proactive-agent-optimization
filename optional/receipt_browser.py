"""Inspect browser notification registrations in a network-isolated local trial."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/receipt-browser.json"


def installed(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError("Missing executable: " + name)
    return Path(path).resolve(strict=True)


def measure():
    pw = installed("openclaw").parent / "node_modules/playwright-core"
    cache = Path.home() / ".cache/ms-playwright"
    binds = [
        ("/usr", "/usr"),
        (installed("node"), "/lab/node"),
        (pw, "/lab/pw"),
        (pw.parent / "acorn", "/lab/node_modules/acorn"),
        (cache / "chromium-1243/chrome-linux64", "/lab/chrome"),
        (
            cache / "chromium_headless_shell-1243/chrome-headless-shell-linux64",
            "/lab/shell",
        ),
        (Path(__file__).with_suffix(".cjs"), "/lab/receipt.cjs"),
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
    for source, target in binds:
        command.extend(["--ro-bind", source, target])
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
            "/lab/receipt.cjs",
        ]
    )
    return json.loads(
        subprocess.check_output(command, stdin=subprocess.DEVNULL, env={}, timeout=150)
    )


# Fixed sequence and amounts from the worker experiment. The first page opens
# generation 1, a registration update activates generation 2, and the browser
# relaunch starts a third worker instance from the second registration.
PLAN = (
    ("denied", "show", "a", 90000),
    ("initial", "show", "a", 90000),
    ("peer", "show", "b", 75000),
    ("new_page", "read", "a", None),
    ("replace", "show", "a", 88000),
    ("repeat", "show", "a", 88000),
    ("new_worker", "read", "a", None),
    ("no_sender", "show", "a", 87000),
    ("old_retry", "show", "a", 90000),
    ("repair", "show", "a", 87000),
    ("close_peer", "close", "b", None),
    ("short_lived", "show", "c", 99000),
    ("past_deadline", "read", "c", None),
    ("expired_attempt", "show", "c", 99000),
    ("close_expired", "close", "c", None),
    ("reopened", "read", "a", None),
    ("reopened_later", "read", "a", None),
    ("post_restart", "show", "a", 85000),
    ("revoked", "show", "a", 84000),
    ("regranted", "read", "a", None),
    ("cleanup", "close", "a", None),
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify_trial(trial):
    """Replay this build's archived observations, not a universal browser contract."""
    full = trial["engine"] == "chromium"
    require(trial["browser"] == "153.0.8010.12", "Unexpected version")
    require(
        trial["restart"]
        == {"permission": "default" if full else "denied", "registered": True},
        "Unexpected restart",
    )
    events = trial["events"]
    require(len(events) == len(PLAN), "Incomplete trial")
    deadline = events[0]["until"]
    short = events[11]["until"]
    previous = 0
    records = {}
    instance = 1
    for e, (name, op, tag, total) in zip(events, PLAN, strict=True):
        require(
            (e["name"], e["op"], e["tag"], e["total"]) == (name, op, tag, total),
            "Wrong event",
        )
        require(
            previous <= e["started"] <= e["finished"] <= e["checked"], "Clock reversal"
        )
        if name == "new_worker":
            instance = 2
        if name == "reopened":
            instance = 3
            records.clear()
        if name == "reopened_later":
            require(e["started"] >= previous + 500, "Restart check too early")
        require(
            e["instance"] == instance and e["generation"] == str(min(instance, 2)),
            "Worker continuity mismatch",
        )
        detached = name == "no_sender"
        require(
            e["detached"] is detached and e["windows"] == int(not detached),
            "Unexpected page count",
        )
        if detached:
            require(
                previous <= e["queued"] <= e["closed"] < e["started"],
                "Sender still open",
            )
        requested = "denied" if name in ("denied", "revoked") else "granted"
        permitted = full and requested == "granted"
        require(
            e["requested"] == e["permissionState"] == requested,
            "Unexpected permission query",
        )
        require(
            e["permission"] == ("granted" if permitted else "denied"),
            "Unexpected notification permission",
        )
        if name == "short_lived":
            require(
                e["started"] < short <= e["started"] + 600 and e["checked"] < short,
                "Bad short deadline",
            )
        if name in ("past_deadline", "expired_attempt", "close_expired"):
            require(short <= e["started"], "Not yet expired")
        require(e["checked"] < deadline, "Long-lived control expired")
        until = (short if tag == "c" else deadline) if op == "show" else None
        require(e["until"] == until, "Wrong deadline")
        status = "read"
        if op == "show":
            if e["started"] >= until:
                status = "expired"
            elif permitted:
                status = "resolved"
                records[tag] = {
                    "tag": tag,
                    "title": "OfferWatch",
                    "body": f"KRW {total}",
                    "data": {"total": total, "until": until},
                }
            else:
                status = "rejected"
        elif op == "close":
            status = "close:" + str(int(tag in records))
            records.pop(tag, None)
        require(
            e["status"] == status
            and e["error"] == ("TypeError" if status == "rejected" else None),
            "Unexpected notification result",
        )
        visible = [records[k] for k in sorted(records)] if permitted else []
        require(
            e["immediate"] == e["records"] == e["pageRecords"] == visible,
            "Registration snapshots disagree",
        )
        require(
            e["filtered"] == [r["data"]["total"] for r in visible if r["tag"] == tag],
            "Bad filtered query",
        )
        previous = e["checked"]


def verify(result):
    require(result["playwright"] == "1.64.1", "Unexpected driver")
    trials = result["trials"]
    require(
        [(t["repetition"], t["engine"]) for t in trials]
        == [(i, k) for i in range(3) for k in ("chromium", "shell")],
        "Unexpected experiment design",
    )
    for trial in trials:
        verify_trial(trial)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--save", action="store_true")
    modes.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = json.loads(REPORT.read_bytes()) if args.check else measure()
    verify(result)
    if args.save:
        REPORT.write_text(
            json.dumps(result, separators=(",", ":")) + "\n", encoding="utf8"
        )
    for engine in ("chromium", "shell"):
        events = [
            e for t in result["trials"] if t["engine"] == engine for e in t["events"]
        ]
        print(
            engine,
            len(events),
            "observations,",
            sum(e["status"] == "resolved" for e in events),
            "resolved calls",
        )


if __name__ == "__main__":
    main()
