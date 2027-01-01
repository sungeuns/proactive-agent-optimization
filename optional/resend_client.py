"""Withdraw a visible synthetic coupon on a private Dunst display; no user bus."""

import argparse
import hashlib
import inspect
import json
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from itertools import pairwise

from .native_display import PANEL, ROOT, SERVICE, desktop, ms, must
from .receipt_deadline import queue

OUT = ROOT / "results/resend-client.json"
MODES = (
    "ttl",
    "close",
    "restart",
    "forgot",
    "replace",
    "new",
    "blind",
    "committed",
    "pending",
    "restart_replace",
    "sweep",
)
ROUNDS = 3
TIMES = (0, 130, 280)
END = 960
LABELS = [PANEL["hold_exact"], ("OfferWatch   /   OW-42", "행사가 철회됐습니다")]
LEASES = [550, 230]


def action(mode, version, incoming, pending, has_ref):
    if version == 0 and incoming == 1:
        return "offer"
    if mode == "blind":
        return "replace" if incoming == 2 else "replay"
    if pending and incoming == 2:
        return "close"
    if incoming <= version:
        return "skip"
    if mode in ("committed", "pending", "sweep"):
        return "interrupt"
    if mode == "ttl":
        return "expire"
    if mode == "new":
        return "correction"
    if not has_ref:
        return "no_id"
    return "replace" if mode in ("replace", "restart_replace") else "close"


def post(api, labels, leases, i, ref):
    import dbus

    title, body = labels[i]
    return int(
        api.Notify(
            "OfferWatch",
            dbus.UInt32(ref),
            "",
            title,
            body,
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(leases[i]),
            timeout=2,
        )
    )


def worker():
    import json
    import os
    import sys
    import time
    from pathlib import Path

    import dbus

    mode, labels, leases, service, pid = json.loads(sys.argv[1])
    addr = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    if addr != "unix:path=" + os.environ["HOME"] + "/bus" or not addr.startswith(
        "unix:path=/tmp/offer-screen-"
    ):
        raise RuntimeError("Expected the private lab bus")
    bus = dbus.bus.BusConnection(addr)
    owner = str(bus.get_name_owner(service))
    manager = dbus.Interface(
        bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
        "org.freedesktop.DBus",
    )
    if int(manager.GetConnectionUnixProcessID(owner)) != pid:
        raise RuntimeError("Not the isolated notification server")
    api = dbus.Interface(
        bus.get_object(owner, "/org/freedesktop/Notifications"), service
    )
    path = Path("receipt.json")

    def save():
        path.with_suffix(".tmp").write_text(json.dumps(state))
        path.with_suffix(".tmp").replace(path)

    state = (
        json.loads(path.read_text())
        if path.exists()
        else {"owner": owner, "version": 0, "ref": 0, "pending": False}
    )
    if state["owner"] != owner:
        raise RuntimeError("Different notification owner")

    def now():
        return time.monotonic_ns() // 1000000

    for line in sys.stdin:
        event = int(line)
        started = now()
        ref = state["ref"]
        cmd = action(mode, state["version"], event, state["pending"], bool(ref))
        if cmd == "interrupt":
            state.update(version=2, pending=mode in ("pending", "sweep"))
            save()
            os._exit(42)
        result = None
        if cmd == "close":
            api.CloseNotification(dbus.UInt32(ref), timeout=2)
        elif cmd in ("offer", "replace", "replay", "correction"):
            target = ref if cmd in ("replace", "replay") else 0
            result = post(api, labels, leases, event - 1, target)
            state["ref"] = 0 if mode in ("forgot", "new") else result
        state.update(version=max(event, state["version"]), pending=False)
        save()
        print(json.dumps([cmd, started, now(), ref, result]), flush=True)
    bus.close()


@contextmanager
def agent(screen, mode):
    code = (
        "\n".join(inspect.getsource(f) for f in (action, post, worker)) + "\nworker()"
    )
    config = [mode, LABELS, LEASES, SERVICE, screen.processes[2].pid]
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", code, json.dumps(config)],
        env=screen.env,
        cwd=screen.env["HOME"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:

        def submit(event):
            process.stdin.write(str(event) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
            if not line:
                must(process.wait(timeout=2) == 42, "private sender failed")
                return ["interrupt", None, ms(), None, None]
            return json.loads(line)

        try:
            yield submit
        finally:
            process.stdin.close()
            process.wait(timeout=2)


def calibrate(screen):
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    ref = post(screen.notify, LABELS, [4000, 4000], 0, 0)
    live = screen.stable(blank)
    screen.templates[live] = "offer"
    queued = post(screen.notify, LABELS, [4000, 4000], 1, 0)
    time.sleep(0.04)
    must(queue(screen) == [1, 1], "correction did not queue")
    screen.templates[screen.stable()] = "offer"
    screen.close(ref)
    time.sleep(0.04)
    cancel = screen.stable(blank)
    must(cancel not in screen.templates, "ambiguous correction")
    screen.templates[cancel] = "cancel"
    screen.close(queued)
    must(screen.stable(cancel) == blank, "not cleared")


def trial(screen, mode):
    from pathlib import Path

    receipt = Path(screen.env["HOME"]) / "receipt.json"
    receipt.unlink(missing_ok=True)
    must(screen.state() == "blank" and queue(screen) == [0, 0], "dirty screen")
    samples = []
    log = []
    queues = []

    def observe():
        while ms() - zero < END:
            start = ms()
            pixels = screen.pixels()
            stop = ms()
            name = screen.templates.get(hashlib.sha256(pixels).hexdigest(), "unknown")
            samples.append([stop - zero, name if stop - start <= 4 else "unknown"])
            time.sleep(0.007)

    def send(submit, i):
        time.sleep(max(0, TIMES[i] - (ms() - zero)) / 1000)
        entry = submit((2, 2, 1)[i])
        log.append(entry)
        queues.append(queue(screen))

    with agent(screen, mode) as initial:
        log.append(initial(1))
        limit = ms() + 180
        while screen.state() != "offer":
            must(ms() < limit, "not visible")
            time.sleep(0.003)
        zero = ms() + 70
        reader = threading.Thread(target=observe)
        reader.start()
        time.sleep(max(0, zero - ms()) / 1000)
        if mode not in ("restart", "forgot", "new", "restart_replace"):
            send(initial, 0)
            if mode not in ("committed", "pending", "sweep"):
                send(initial, 1)
                send(initial, 2)
    if mode in (
        "restart",
        "forgot",
        "new",
        "restart_replace",
        "committed",
        "pending",
        "sweep",
    ):
        with agent(screen, mode) as resumed:
            if len(log) == 1:
                send(resumed, 0)
            if mode == "sweep":
                log.append(resumed(2))
                queues.append(queue(screen))
            send(resumed, 1)
            send(resumed, 2)
    reader.join()
    for e in log:
        if e[1] is not None:
            e[1] -= zero
        e[2] -= zero
    must(queue(screen) == [0, 0] and screen.state() == "blank", "uncleared screen")
    return {"mode": mode, "trace": log, "queues": queues, "samples": samples}


def measure(smoke):
    rows = []
    with desktop() as screen:
        server = list(map(str, screen.notify.GetServerInformation()))
        calibrate(screen)
        for r in range(1 if smoke else ROUNDS):
            for mode in MODES[r:] + MODES[:r]:
                row = trial(screen, mode)
                rows.append(row)
                print(mode, row["trace"], score(row), flush=True)
    return {"server": server, "runs": rows}


def score(row):
    samples = row["samples"]
    known = [(t, s) for t, s in samples if s != "unknown"]
    seen = [t for t, s in known if s == "offer"]
    gone = [t for t, s in known if s != "offer" and t >= 0]
    cancel = [t for t, s in known if s == "cancel"]
    gap = max(t - u for (u, _), (t, _) in pairwise(samples))
    return {
        "covered": len(known) == len(samples)
        and gap <= 50
        and samples[0][0] <= -40
        and samples[-1][0] >= END - 50,
        "gap": gap,
        "unknown": len(samples) - len(known),
        "last_offer": max(seen),
        "first_clear": min(gone, default=None),
        "first_cancel": min(cancel, default=None),
        "returned": bool(gone and max(seen) > min(gone)),
        "notify_calls": sum(e[-1] is not None for e in row["trace"]),
    }


def check(ok):
    if not ok:
        raise ValueError("Inconsistent isolated desktop observations")


def verify(raw):
    check(set(raw) == {"server", "runs"} and raw["server"][0].lower() == "dunst")
    order = [mode for r in range(ROUNDS) for mode in MODES[r:] + MODES[:r]]
    check([r["mode"] for r in raw["runs"]] == order)
    grouped = {mode: [] for mode in MODES}
    for r in raw["runs"]:
        check(set(r) == {"mode", "trace", "queues", "samples"})
        mode = r["mode"]
        samples = r["samples"]
        check(
            len(samples) > 1
            and all(
                type(t) is int and s in ("unknown", "blank", "offer", "cancel")
                for t, s in samples
            )
        )
        check(all(a[0] < b[0] for a, b in pairwise(samples)))
        check(any(t < 0 and s == "offer" for t, s in samples))
        check(samples[-1][1] == "blank")
        events = [1, 2, 2, 1] if mode != "sweep" else [1, 2, 2, 2, 1]
        planned = [-10000, 0, 130, 280] if mode != "sweep" else [-10000, 0, 0, 130, 280]
        check(len(r["trace"]) == len(events) == 1 + len(r["queues"]))
        for q in r["queues"]:
            check(len(q) == 2 and all(type(z) is int and z in (0, 1) for z in q))
        version = ref = 0
        pending = False
        prev = -10000
        for (cmd, start, done, ref_in, result), event, earliest in zip(
            r["trace"], events, planned, strict=True
        ):
            check(
                cmd == action(mode, version, event, pending, bool(ref))
                and type(done) is int
            )
            if cmd == "interrupt":
                check(
                    start is None
                    and ref_in is None
                    and result is None
                    and done >= max(prev, earliest)
                )
            else:
                check(type(start) is int and max(prev, earliest) <= start <= done)
                check(type(ref_in) is int and ref_in == ref)
                if cmd in ("offer", "replace", "correction", "replay"):
                    check(type(result) is int and result > 0)
                    if cmd in ("replace", "replay"):
                        check(result == ref)
                    if cmd == "correction":
                        check(result != r["trace"][0][-1])
                    ref = 0 if mode in ("forgot", "new") else result
                else:
                    check(result is None)
            version = max(version, event)
            pending = cmd == "interrupt" and mode in ("pending", "sweep")
            prev = done
        check(r["trace"][0][2] <= -70)
        grouped[mode].append(score(r))
    return grouped


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group(required=True)
    for option in ("smoke", "measure", "check"):
        flags.add_argument("--" + option, action="store_true")
    args = parser.parse_args()
    if args.measure and OUT.exists():
        parser.error(
            "Use --check to verify the saved observations or --smoke for a fresh pass"
        )
    raw = json.loads(OUT.read_bytes()) if args.check else measure(args.smoke)
    if args.measure:
        with OUT.open("x") as f:
            f.write(json.dumps(raw, sort_keys=True, separators=(",", ":")) + "\n")
    if not args.smoke:
        print(json.dumps(verify(raw), indent=2))
