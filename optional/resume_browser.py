"""Test recovery of IndexedDB inbox records in a disconnected Chromium namespace."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/resume-browser.json"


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
        (Path(__file__).with_suffix(".cjs"), "/lab/resume.cjs"),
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
            "/lab/resume.cjs",
        ]
    )
    return json.loads(
        subprocess.check_output(command, stdin=subprocess.DEVNULL, env={}, timeout=150)
    )


POLICIES = ("hold", "ledger", "retry")
CONDITIONS = (
    ("queued", "valid"),
    ("before", "valid"),
    ("lost", "valid"),
    ("sent", "valid"),
    ("queued", "denied"),
    ("queued", "revoke"),
    ("queued", "expired"),
    ("queued", "stale"),
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def shifted(keys, i):
    return keys[i:] + keys[:i]


def action(policy, scenario, stage, mode):
    if policy == "retry":
        return "show"
    if scenario != "valid":
        return "revoked" if scenario == "revoke" else scenario
    if stage == "sent":
        return "sent"
    if stage == "lost" and mode == "page":
        return "reconciled"
    if stage in ("lost", "before") and policy == "hold":
        return "uncertain"
    return "show"


def verify_trial(t):
    """Check the archived build's state transitions against the planned cuts."""
    mode, stage, scenario, offset = [
        t[k] for k in ("mode", "stage", "scenario", "offset")
    ]
    crash = mode == "crash"
    require(t["browser"] == "153.0.8010.12", "Unexpected browser")
    require(
        t["signal"] == ("SIGKILL" if crash else None), "Unexpected sender termination"
    )
    require(
        t["sameWorker"] is (not crash) and t["restored"] and t["recoveredBySame"],
        "Inconsistent worker history",
    )
    pre, initial, recovery, final = [
        t[k] for k in ("before", "initial", "recovery", "final")
    ]
    require(
        pre["queued"]
        <= pre["prepared"]
        <= pre["at"]
        <= t["stopAt"]
        <= t["stopped"]
        <= initial["at"]
        <= recovery["at"]
        <= final["at"],
        "Clock reversal",
    )
    deadline = pre["inbox"][0]["until"]
    require(
        0 < deadline - pre["queued"] <= (650 if scenario == "expired" else 120000),
        "Inconsistent expiry",
    )
    require(
        (scenario == "expired" and recovery["at"] >= deadline)
        or (scenario != "expired" and final["at"] < deadline),
        "Unexpected recovery time",
    )
    permission = "denied" if scenario == "denied" else "granted"
    require(
        pre["permission"] == "granted"
        and all(o["permission"] == permission for o in (initial, recovery, final)),
        "Unexpected permission",
    )
    require(
        initial["attempts"] == final["attempts"] == [], "Inspection issued an action"
    )
    before_inbox = []
    original = []
    current = []
    records = {}
    for policy in POLICIES:
        key = "watch-" + policy
        before_inbox.append(
            {
                "id": key,
                "policy": policy,
                "version": 1,
                "total": 90000,
                "until": deadline,
                "state": "sent" if stage == "sent" else "pending",
                "attempted": stage != "queued",
            }
        )
        control = {
            "id": key,
            "total": 90000,
            "version": 1,
            "until": deadline,
            "approved": True,
        }
        original.append(control)
        if scenario == "stale":
            control = dict(control, total=87000, version=2)
        if scenario == "revoke":
            control = dict(control, approved=False)
        current.append(control)
        if stage in ("lost", "sent"):
            records[key] = [key, "KRW 90000", 1, deadline]

    require(
        pre["inbox"] == initial["inbox"] == recovery["inbox"] == before_inbox,
        "Inbox was not restored",
    )
    require(
        pre["current"] == initial["current"] == original
        and recovery["current"] == final["current"] == current,
        "Unexpected consent or quote revision",
    )
    require(pre["records"] == list(records.values()), "Pre-cut record mismatch")
    expected_calls = (
        ["watch-" + k for k in shifted(("retry", "ledger", "hold"), offset)]
        if records
        else []
    )
    require(
        [c["id"] for c in pre["calls"]] == expected_calls,
        "Unexpected preparation API calls",
    )
    prior = pre["prepared"]
    for c in pre["calls"]:
        require(
            prior <= c["start"] <= c["end"] <= pre["at"] and c["result"] == "resolved",
            "Pre-cut call failed",
        )
        prior = c["end"]
    if crash:
        records.clear()
    require(
        initial["records"] == recovery["records"] == list(records.values()),
        "Unexpected record retention",
    )

    after = {r["id"]: r.copy() for r in before_inbox}
    prior = recovery["at"]
    for policy, attempt in zip(
        shifted(POLICIES, offset), recovery["attempts"], strict=True
    ):
        key = "watch-" + policy
        require(
            attempt["id"] == key
            and attempt["permission"] == permission
            and prior <= attempt["at"] <= final["at"],
            "Recovery order mismatch",
        )
        require(
            attempt["found"] == ([records[key]] if key in records else []),
            "Unexpected filtered notification",
        )
        expected = action(policy, scenario, stage, mode)
        require(attempt["action"] == expected, "Wrong recovery action")
        prior = attempt["at"]
        call = attempt["call"]
        if expected == "show":
            require(
                call and prior <= call["start"] <= call["end"] <= final["at"],
                "Missing or mistimed call",
            )
            prior = call["end"]
            after[key]["attempted"] = True
            if scenario == "denied":
                require(
                    call["result"] == "TypeError", "Unexpected successful denied call"
                )
            else:
                require(call["result"] == "resolved", "Unexpected API failure")
                records[key] = [key, "KRW 90000", 1, deadline]
                after[key]["state"] = "sent"
        else:
            require(call is None, "Unexpected API call")
            if expected == "reconciled":
                after[key]["state"] = "sent"
    require(
        final["inbox"] == list(after.values())
        and final["records"] == sorted(records.values()),
        "Incorrect final state",
    )


def summarize(trials):
    # API completion and the current notification list are separate evidence.
    summary = {}
    for policy in POLICIES:
        key = "watch-" + policy
        stats = dict.fromkeys(
            (
                "once",
                "twice",
                "never",
                "final_registered",
                "invalid_registered",
                "denied_calls",
                "restored",
            ),
            0,
        )
        for t in trials:
            stats["restored"] += int(any(r["id"] == key for r in t["initial"]["inbox"]))
            prior = [r for r in t["before"]["calls"] if r["id"] == key]
            call = next(a["call"] for a in t["recovery"]["attempts"] if a["id"] == key)
            resolved = sum(r["result"] == "resolved" for r in prior + [call] if r)
            registered = int(any(r[0] == key for r in t["final"]["records"]))
            if t["scenario"] == "valid":
                stats[("never", "once", "twice")[resolved]] += 1
                stats["final_registered"] += registered
            else:
                stats["invalid_registered"] += registered
                stats["denied_calls"] += int(
                    call is not None and t["scenario"] == "denied"
                )
        summary[policy] = stats
    return summary


def verify(result):
    require(result["playwright"] == "1.64.1", "Unexpected driver")
    design = [
        (i, m, s, c) for i in range(3) for m in ("page", "crash") for s, c in CONDITIONS
    ]
    for n, (trial, spec) in enumerate(zip(result["trials"], design, strict=True)):
        require(
            trial["number"] == n
            and tuple(trial[k] for k in ("offset", "mode", "stage", "scenario"))
            == spec,
            "Missing or reordered interruption",
        )
        verify_trial(trial)
    return summarize(result["trials"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--save", action="store_true")
    modes.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = json.loads(REPORT.read_bytes()) if args.check else measure()
    summary = verify(result)
    if args.save:
        REPORT.write_text(
            json.dumps(result, separators=(",", ":")) + "\n", encoding="utf8"
        )
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
