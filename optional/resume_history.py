"""Dunst history after a lost reply. Only isolated synthetic displays and buses."""

import argparse
import hashlib
import inspect
import json
import secrets
import subprocess
import sys
import time
from contextlib import ExitStack
from itertools import pairwise
from unittest.mock import patch

from optional import native_display as native
from pilot.display import grade

REPORT = native.ROOT / "results/resume-history.json"
BATCHES = (
    ("expired", "cleared", "removed", "queued", "evicted", "limit_zero", "disabled"),
    ("active", "absent", "other_tag", "other_body"),
)
LIMITS = (4, 4, 4, 4, 1, 0, 4)
ROUND_COUNT = 3
CHECK = 810
RELEASE = 1130
END = 1570
SKIP = {"absent", "other_tag", "other_body"}


def decide(entries, app, title, body, nonce, displayed, waiting):
    # Strong content match first. Occupancy alone cannot identify a particular alert.
    terms = tag = exact = 0
    for item in entries:
        source = item.get("appname") == app
        same = source and item.get("summary") == title and item.get("body") == body
        key = source and item.get("stack_tag") == nonce
        terms += same
        tag += key
        exact += same and key
    action = "suppress" if exact else "defer" if displayed or waiting else "retry"
    return {
        "records": len(entries),
        "same_terms": terms,
        "same_tag": tag,
        "exact": exact,
        "displayed": displayed,
        "waiting": waiting,
        "action": action,
    }


def worker():
    import json
    import os
    import sys
    import time

    import dbus

    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    if address != "unix:path=" + os.environ["HOME"] + "/bus" or not address.startswith(
        "unix:path=/tmp/offer-screen-"
    ):
        raise RuntimeError("Expected disposable session")
    # Recovery receives no scenario, screenshot, previous ID, status or event log.
    t0, title, body, nonce, operation = json.loads(sys.argv[1])
    connection = dbus.bus.BusConnection(address)
    service = "org.freedesktop.Notifications"
    endpoint = "/org/freedesktop/Notifications"
    cmd = "org.dunstproject.cmd0"
    app = "OfferWatch"

    def stamp():
        return time.monotonic_ns() // 1000000 - t0

    result = {"at": stamp()}
    if operation == "recover":
        proxy = connection.get_object(service, endpoint)
        entries = dbus.Interface(proxy, cmd).NotificationListHistory(timeout=2)
        props = dbus.Interface(proxy, "org.freedesktop.DBus.Properties").GetAll(
            cmd, timeout=2
        )
        result.update(
            decide(
                entries,
                app,
                title,
                body,
                nonce,
                int(props["displayedLength"]),
                int(props["waitingLength"]),
            )
        )
        operation = 200 if result["action"] == "retry" else None
    result["sent"] = None
    if operation:
        call = dbus.lowlevel.MethodCallMessage(service, endpoint, service, "Notify")
        call.set_no_reply(False)
        hints = {
            "x-dunst-stack-tag": dbus.String(nonce),
            "transient": dbus.Boolean(False),
        }
        call.append(
            app, 0, "", title, body, [], hints, operation, signature="susssasa{sv}i"
        )
        connection.send_message(call)
        connection.flush()
        result["sent"] = stamp()
        time.sleep(0.035)
    connection.close()
    print(json.dumps(result))


def launch(screen, zero, nonce, operation):
    code = inspect.getsource(decide) + inspect.getsource(worker) + "\nworker()"
    payload = json.dumps([zero, *native.PANEL["exact"], nonce, operation])
    # Only the private bus is needed. The fresh sender has no display variable.
    env = {
        k: screen.env[k] for k in ("HOME", "LANG", "DBUS_SESSION_BUS_ADDRESS", "PATH")
    }
    return subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", code, payload],
        env=env,
        cwd=env["HOME"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
    )


def change(screen, cmd, case, nonce):
    import dbus

    if case == "cleared":
        cmd.NotificationClearHistory(timeout=2)
    if case == "removed":
        cmd.NotificationCloseAll(timeout=2)
    if case in {"evicted", "other_tag", "other_body"}:
        # Insert a known decoy without showing it. The sole retained entry can be
        # either the same terms with another key or the same key with new terms.
        screen.pause(True)
        title, body = native.PANEL["wrong" if case == "other_body" else "exact"]
        key = nonce if case == "other_body" else nonce + "-other"
        screen.notify.Notify(
            "OfferWatch",
            dbus.UInt32(0),
            "",
            title,
            body,
            dbus.Array([], signature="s"),
            dbus.Dictionary({"x-dunst-stack-tag": dbus.String(key)}, signature="sv"),
            dbus.Int32(200),
            timeout=2,
        )
        cmd.NotificationCloseAll(timeout=2)
        screen.pause(False)


def score(row):
    trace = row["samples"]
    evidence = grade(samples=trace, start=0, end=END, max_gap=80)
    return {
        "covered": evidence["coverage"],
        "episodes": len(evidence["brackets"]),
        "seen_before": any(
            s == "exact" and t < row["recovery"]["at"] for t, s in trace
        ),
        "seen_after": any(
            s == "exact" and t >= row["recovery"]["at"] for t, s in trace
        ),
        "max_gap": max(b[0] - a[0] for a, b in pairwise(trace)),
    }


def trial(screens, cases):
    import dbus

    screens = screens[: len(cases)]
    nonces = {case: secrets.token_hex(12) for case in cases}
    rows = []
    controls = []
    for i, (screen, case) in enumerate(zip(screens, cases, strict=True)):
        native.must(screen.state() == "blank", "dirty screen")
        cmd = dbus.Interface(screen.notify, native.COMMANDS)
        cmd.NotificationClearHistory(timeout=2)
        screen.pause(case in {"queued", "removed"})
        controls.append(cmd)
        rows.append({"case": case, "history_length": LIMITS[i], "samples": []})
    zero = native.ms() + 100
    first_pids = set()
    stage = 0
    children = []
    with ExitStack() as stack:
        while native.ms() - zero < END + 120:
            for screen, row in zip(screens, rows, strict=True):
                t = native.ms()
                pixels = screen.pixels()
                stamp = native.ms()
                state = screen.templates.get(
                    hashlib.sha256(pixels).hexdigest(), "unknown"
                )
                row["samples"].append(
                    [stamp - zero, state if stamp - t <= 4 else "unknown"]
                )
            now = native.ms() - zero
            if children and all(p.poll() is not None for p in children):
                for row, proc in zip(rows, children, strict=True):
                    native.must(proc.returncode == 0, "sender exited")
                    row["initial" if stage == 1 else "recovery"] = json.loads(
                        proc.stdout.read()
                    )
                children = []
            if stage < 2 and now >= (40, CHECK)[stage]:
                native.must(not children, "senders overlapped")
                for screen, row in zip(screens, rows, strict=True):
                    case = row["case"]
                    operation = (
                        None if case in SKIP else 1000 if case == "active" else 200
                    )
                    proc = stack.enter_context(
                        launch(
                            screen,
                            zero,
                            nonces[case],
                            operation if stage == 0 else "recover",
                        )
                    )
                    if stage == 0:
                        first_pids.add(proc.pid)
                    else:
                        native.must(proc.pid not in first_pids, "sender reused")
                    children.append(proc)
                stage += 1
            if now >= 490 and "control" not in rows[0]:
                for screen, cmd, row in zip(screens, controls, rows, strict=True):
                    case = row["case"]
                    props = screen.properties.GetAll(native.COMMANDS, timeout=2)
                    row["control"] = [
                        native.ms() - zero,
                        int(props["displayedLength"]),
                        int(props["waitingLength"]),
                        int(props["historyLength"]),
                    ]
                    change(screen, cmd, case, nonces[case])
            if now >= RELEASE and "release" not in rows[0]:
                for screen, row in zip(screens, rows, strict=True):
                    if row["case"] in {"queued", "removed"}:
                        screen.pause(False)
                    row["release"] = native.ms() - zero
            time.sleep(0.010)
        native.must(not children and stage == 2, "incomplete run")
    for row, screen in zip(rows, screens, strict=True):
        row["score"] = score(row)
        native.must(screen.state() == "blank", "uncleared display")
    return rows


def measure():
    rows = []
    with ExitStack() as stack:
        screens = []
        for i, limit in enumerate(LIMITS):
            config = native.CONFIG.replace(
                "history_length = 0", f"history_length = {limit}"
            )
            if BATCHES[0][i] == "disabled":
                config += '\n[ignore_offerwatch]\n    appname = "OfferWatch"\n    history_ignore = true\n'
            with patch.object(native, "CONFIG", config):
                screen = stack.enter_context(native.desktop())
            screen.calibrate()
            screens.append(screen)
        server, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        for repeat in range(ROUND_COUNT):
            lanes = screens[repeat:4] + screens[:repeat] + screens[4:]
            for cases in BATCHES:
                batch = trial(lanes, cases)
                rows.extend(batch)
                print(
                    [
                        (
                            r["case"],
                            r["recovery"]["action"],
                            r["score"]["episodes"],
                            r["score"]["covered"],
                        )
                        for r in batch
                    ],
                    flush=True,
                )
    return {"server": str(server), "version": str(version), "trials": rows}


def verify(report):
    if report["server"] != "dunst" or not report["version"]:
        raise ValueError("Unexpected renderer")
    cases = [
        (case, LIMITS[i]) for batch in BATCHES for i, case in enumerate(batch)
    ] * ROUND_COUNT
    if [(r["case"], r["history_length"]) for r in report["trials"]] != cases:
        raise ValueError("Incomplete scenarios")
    for r in report["trials"]:
        a, b = r["initial"], r["recovery"]
        if (
            not 40
            <= a["at"]
            < r["control"][0]
            < CHECK
            <= b["at"]
            < RELEASE
            <= r["release"]
        ):
            raise ValueError("Unexpected recovery timing")
        if (a["sent"] is None) != (r["case"] in SKIP):
            raise ValueError("Incorrect first submission")
        for event, stop in ((a, r["control"][0]), (b, r["release"])):
            if event["sent"] is not None and not event["at"] <= event["sent"] < stop:
                raise ValueError("Unexpected submission time")
        if not (
            0 <= b["exact"] <= min(b["same_tag"], b["same_terms"])
            and b["same_tag"] + b["same_terms"] - b["exact"] <= b["records"] <= 1
            and (b["displayed"], b["waiting"]) in ((0, 0), (0, 1), (1, 0))
        ):
            raise ValueError("Inconsistent private history")
        expected = (
            "suppress"
            if b["exact"]
            else "defer"
            if b["displayed"] or b["waiting"]
            else "retry"
        )
        if expected != b["action"] or (b["sent"] is not None) != (expected == "retry"):
            raise ValueError("Unexpected history decision")
        if score(r) != r["score"] or any(s == "wrong" for _, s in r["samples"]):
            raise ValueError("Inconsistent frame evidence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--save", action="store_true")
    choice.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = measure() if args.save else json.loads(REPORT.read_bytes())
    verify(data)
    if args.save:
        REPORT.write_text(
            json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n"
        )
    print(
        len(data["trials"]),
        "trials,",
        sum(r["score"]["covered"] for r in data["trials"]),
        "covered",
    )


if __name__ == "__main__":
    main()
