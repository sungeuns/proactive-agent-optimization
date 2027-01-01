"""Lost Notify replies with separate disposable Dunst desktops and fresh senders."""

import argparse
import hashlib
import inspect
import json
import subprocess
import sys
import time
from contextlib import ExitStack

from optional.native_display import COMMANDS, PANEL, ROOT, desktop, ms, must
from pilot.display import grade

REPORT = ROOT / "results/receipt-native.json"
POLICIES = ("new_full", "new_left", "tag_full", "tag_left", "hold")
SCENARIOS = ("active", "gone", "paused", "absent", "expired")
ROUNDS = 3
END, GUARD, LEASE = 900, 120, 680
RETRY, LATE = 400, 1020


def timeout(policy, scenario, phase, at):
    if phase == 0:
        if scenario == "absent":
            return None
        return 150 if scenario == "gone" else LEASE
    if policy == "hold":
        return None
    if policy.endswith("_left"):
        remaining = END - GUARD - at
        return min(LEASE, remaining) if remaining > 0 else None
    return LEASE


def sender():
    # This function runs in a new interpreter. No previous notification id or
    # observer state is available. Only the private bus set up by desktop() is used.
    import json
    import os
    import sys
    import time

    import dbus

    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    if address != "unix:path=" + os.environ["HOME"] + "/bus" or not address.startswith(
        "unix:path=/tmp/offer-screen-"
    ):
        raise RuntimeError("Expected a disposable lab session")
    origin, phase, policy, scenario, title, body = json.loads(sys.argv[1])
    connection = dbus.bus.BusConnection(address)
    hints = {"transient": dbus.Boolean(True)}
    if policy.startswith("tag_"):
        hints["x-dunst-stack-tag"] = dbus.String("offerwatch-synthetic-grant")
    call = dbus.lowlevel.MethodCallMessage(
        "org.freedesktop.Notifications",
        "/org/freedesktop/Notifications",
        "org.freedesktop.Notifications",
        "Notify",
    )
    call.set_no_reply(False)
    at = time.monotonic_ns() // 1000000 - origin
    duration = timeout(policy, scenario, phase, at)
    flushed = None
    if duration is not None:
        call.append(
            "OfferWatch",
            0,
            "",
            title,
            body,
            [],
            hints,
            duration,
            signature="susssasa{sv}i",
        )
        # send_message does not wait for a method result. Never dispatch the reply.
        connection.send_message(call)
        connection.flush()
        flushed = time.monotonic_ns() // 1000000 - origin
        time.sleep(0.035)
    connection.close()
    print(json.dumps({"at": at, "timeout": duration, "flushed": flushed}))


def launch(screen, origin, phase, policy, scenario):
    code = (
        f"END,GUARD,LEASE={END},{GUARD},{LEASE}\n"
        + inspect.getsource(timeout)
        + inspect.getsource(sender)
        + "\nsender()\n"
    )
    record = [origin, phase, policy, scenario, *PANEL["exact"]]
    return subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", code, json.dumps(record)],
        env=screen.env,
        cwd=screen.env["HOME"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
    )


def queue(screen):
    values = screen.properties.GetAll(COMMANDS, timeout=2)
    return [int(values[k]) for k in ("displayedLength", "waitingLength")]


def score(row):
    evidence = grade(samples=row["samples"], start=0, end=END, max_gap=80)
    exact = [t for t, state in row["samples"] if state == "exact"]
    return {
        "coverage": evidence["coverage"],
        "episodes": len(evidence["brackets"]),
        "on_time": any(0 <= t < END for t in exact),
        "past_end": any(t >= END for t in exact),
        "queued_pair": sum(row["after"][1:]) > 1,
        "last_exact": max(exact, default=None),
    }


def block(screens, scenario, rotation, refined):
    rows = [{"policy": p, "samples": [], "attempts": []} for p in POLICIES]
    for screen in screens:
        must(screen.state() == "blank" and queue(screen) == [0, 0], "dirty desktop")
        if scenario == "paused":
            screen.pause(True)
    origin = ms() + 90
    retry = LATE if scenario == "expired" else RETRY
    finish = 2580 if scenario == "paused" else 1950
    phase = 0
    children = []
    resumed = None
    first_pids = set()
    with ExitStack() as processes:
        while ms() - origin < finish:
            for screen, row in zip(screens, rows, strict=True):
                before = ms()
                if refined:
                    pixels = screen.pixels()
                    after = ms()
                    state = screen.templates.get(
                        hashlib.sha256(pixels).hexdigest(), "unknown"
                    )
                else:
                    state = screen.state()
                    after = ms()
                if after - before > 4:
                    state = "unknown"
                row["samples"].append([after - origin, state])
            now = ms() - origin
            if children and all(child.poll() is not None for child in children):
                for child, row in zip(children, rows, strict=True):
                    must(child.returncode == 0, "sender failed")
                    row["attempts"].append(json.loads(child.stdout.read()))
                children = []
            if phase < 2 and now >= (0, retry)[phase]:
                must(not children, "prior sender still running")
                for screen, row in zip(screens, rows, strict=True):
                    child = processes.enter_context(
                        launch(screen, origin, phase, row["policy"], scenario)
                    )
                    if phase == 0:
                        first_pids.add(child.pid)
                    else:
                        must(child.pid not in first_pids, "sender process reused")
                    children.append(child)
                phase += 1
            for key, when in (("before", 300), ("after", retry + 165)):
                if now >= when and key not in rows[0]:
                    for screen, row in zip(screens, rows, strict=True):
                        row[key] = [ms() - origin, *queue(screen)]
            if now >= LATE and scenario == "paused" and resumed is None:
                resumed = ms() - origin
                for screen in screens:
                    screen.pause(False)
            time.sleep(0.012)
        must(phase == 2 and not children, "missing sender")
    for screen, row in zip(screens, rows, strict=True):
        must(queue(screen) == [0, 0] and screen.state() == "blank", "uncleared desktop")
        row["score"] = score(row)
    return {
        "scenario": scenario,
        "rotation": rotation,
        "resumed": resumed,
        "rows": rows,
    }


def calibrate_queue(screen):
    samples = []
    for kind in ("exact", "wrong", "exact"):
        visible = screen.send(kind)
        screen.stable()
        waiting = screen.send()
        value = screen.stable()
        must(queue(screen) == [1, 1], "missing control pair")
        screen.close(waiting)
        screen.close(visible)
        must(
            screen.templates.get(screen.stable(value)) == "blank",
            "calibration not cleared",
        )
        samples.append(value)
    if samples[0] == samples[2] and samples[0] != samples[1]:
        screen.templates[samples[0]] = "exact"
        screen.templates[samples[1]] = "wrong"
        return True
    return False


def measure(refined):
    with ExitStack() as stack:
        screens = [stack.enter_context(desktop()) for _ in POLICIES]
        for screen in screens:
            screen.calibrate()
        calibration = [calibrate_queue(screen) for screen in screens] if refined else []
        server, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        records = []
        for i, scenario in enumerate(SCENARIOS * ROUNDS):
            shift = i // len(SCENARIOS)
            result = block(screens[shift:] + screens[:shift], scenario, shift, refined)
            records.append(result)
            print(
                i + 1,
                scenario,
                [
                    (
                        r["score"]["episodes"],
                        int(r["score"]["past_end"]),
                        r["after"][1:],
                    )
                    for r in result["rows"]
                ],
                flush=True,
            )
    result = {
        "server": str(server),
        "version": str(version),
        "end": END,
        "guard": GUARD,
        "lease": LEASE,
        "rounds": ROUNDS,
        "blocks": records,
    }
    if refined:
        result["queue_calibration"] = calibration
    return result


def verify(report):
    if report["server"] != "dunst" or not report["version"]:
        raise ValueError("Unexpected backend")
    if (report["end"], report["guard"], report["lease"], report["rounds"]) != (
        END,
        GUARD,
        LEASE,
        ROUNDS,
    ):
        raise ValueError("Unexpected timing plan")
    if [b["scenario"] for b in report["blocks"]] != list(SCENARIOS) * ROUNDS:
        raise ValueError("Missing scenario")
    for index, block_data in enumerate(report["blocks"]):
        scenario = block_data["scenario"]
        retry = LATE if scenario == "expired" else RETRY
        if block_data["rotation"] != index // len(SCENARIOS) or [
            r["policy"] for r in block_data["rows"]
        ] != list(POLICIES):
            raise ValueError("Unexpected plan")
        if (block_data["resumed"] is not None) != (scenario == "paused") or (
            scenario == "paused" and block_data["resumed"] < LATE
        ):
            raise ValueError("Unexpected pause")
        for row in block_data["rows"]:
            first, second = row["attempts"]
            for sample in (row["before"], row["after"]):
                if (
                    len(sample) != 3
                    or sample[1] not in (0, 1)
                    or sample[2] not in (0, 1, 2)
                    or sum(sample[1:]) > 2
                ):
                    raise ValueError("Unexpected queue counts")
            if (
                not 0
                <= first["at"]
                < row["before"][0]
                < retry
                <= second["at"]
                < row["after"][0]
            ):
                raise ValueError("Unexpected sender timing")
            for phase, attempt in enumerate(row["attempts"]):
                duration = timeout(row["policy"], scenario, phase, attempt["at"])
                if duration != attempt["timeout"] or (duration is None) != (
                    attempt["flushed"] is None
                ):
                    raise ValueError("Unexpected submission")
                if (
                    duration is not None
                    and not attempt["at"]
                    <= attempt["flushed"]
                    < row[("before", "after")[phase]][0]
                ):
                    raise ValueError("Submission outside recorded interval")
            if (
                row["samples"][0][1] != "blank"
                or row["samples"][-1][1] != "blank"
                or row["samples"][-1][0] < END
            ):
                raise ValueError("Unbounded screen trace")
            if score(row) != row["score"] or any(
                s == "wrong" for _, s in row["samples"]
            ):
                raise ValueError("Invalid screen evidence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.save:
        original = measure(False)
        report = measure(True) | {"first_run": original}
    else:
        report = json.loads(REPORT.read_bytes())
    verify(report["first_run"])
    verify(report)
    if report["queue_calibration"] != [True] * len(POLICIES):
        raise ValueError("Ambiguous queued screen templates")
    if args.save:
        REPORT.write_text(
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n"
        )
    for trial in (report["first_run"], report):
        rows = [r for b in trial["blocks"] for r in b["rows"]]
        print(len(rows), "cases,", sum(r["score"]["coverage"] for r in rows), "covered")


if __name__ == "__main__":
    main()
