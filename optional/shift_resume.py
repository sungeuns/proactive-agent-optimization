"""Replay the actual Shift zip across isolated processes with a synthetic shop and clock."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "results/measured/shift-original.zip"
FIRST = ROOT / "results/shift-resume.json"
ORIGINAL_SHA = "af38002c9f46e7345393a8a95c9159ff8734471ed31028dd77174c5af598e823"
FIRST_SHA = "eb478f4b09404ab93c8cd113a1f11a7710ff76c4ac3d2b73818380217ae2684c"
REPORT = ROOT / "results/shift-resume-release.json"
ARCHIVE = ROOT / "artifacts/OfferWatch-Shift.zip"
if not ARCHIVE.exists():
    ARCHIVE = ROOT / "OfferWatch-Shift.zip"


def check(ok):
    if not ok:
        raise ValueError("Shift resume verification failed")


def child(archive, folder, case, phase):
    sys.path.insert(0, str(archive))
    from tools import shift as s
    from tools import shift_demo as demo
    from tools.agenda_demo import BASE, Local, offer, policy

    check(s.__file__ == str(archive) + "/tools/shift.py")
    home = folder / "watch"
    shop = folder / "store"
    t = 0
    actual = 6 if case.startswith("early") else 20
    end = actual + 12
    reads = []
    quotes = []
    edits = []
    stop = []
    file_reads = []

    def write(revision, when, start):
        demo.replace(shop, demo.snapshot(revision, BASE * 1000 + when, BASE + start))
        edits.append([revision, when, start])

    class Product(Local):
        def __call__(self, path):
            if case == "postcheck" and phase == "second":
                check(t == 11000 and s.a.state(home)["reads"] == 2 and not edits)
                write(2, t, 20)
            reads.append(t)
            if case == "drop" and phase == "second":
                raise OSError("synthetic interruption after debit")
            return super().__call__(path)

    def factory(_):
        return Product(
            offer(BASE + t // 1000, BASE + actual, BASE + end) | {"extensions": []}
        )

    def quote(fetch, p, active):
        active()
        quotes.append(t)
        if case == "stop":
            result = json.loads(
                subprocess.check_output(
                    [sys.executable, "-I", "-B", str(archive), "stop", str(home)],
                    timeout=4,
                )
            )
            check(result == {"state": "stopped", "alerts": [], "hide": [1]})
            stop.append(t)
        return (
            [97500, 2500, 0, 100000],
            {
                "product": 11,
                "sku": "LEAD-B",
                "start": BASE + actual,
                "end": BASE + end,
                "unit": 97500,
                "read": BASE + t // 1000,
            },
            BASE * 1000 + t,
        )

    class Timer:
        def __init__(self, source):
            check(source == shop)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def wait(self, timeout):
            nonlocal t
            if case == "early_poll":
                timeout = min(timeout, 0.25)
            t += round(1000 * timeout)
            if case.startswith("early") and t == 2000:
                write(2, t, 6)
                if case == "early_event":
                    return {11}
            if case == "early_poll":
                return None
            if case == "before" and t == 11000:
                write(2, t - 1, 20)
            return set()

    s.c.millis = lambda: BASE * 1000 + t
    s.a.quote = quote
    s.time.monotonic = lambda: t / 1000
    if case == "early_sweep":
        s.RESCAN = 5
    if phase == "first":
        shop.mkdir(mode=0o700)
        if case not in ("new", "no_moves"):
            write(
                1,
                0,
                30
                if case.startswith("early")
                else 10
                if case in ("before", "after", "postcheck", "restart")
                else 20,
            )
        s.begin(
            home,
            policy() | {"reads": 2, "cadence": 40},
            shop,
            0 if case == "no_moves" else 4,
        )
    if phase == "second" and case in ("new", "restart", "no_moves"):
        if case == "restart":
            write(2, 1000, 12)
        write(3 if case == "restart" else 1, 2000, 20)
        t = 5000
    read = s.read_local

    def edit_after_read(*args, **kwargs):
        file_reads.append(t)
        raw = read(*args, **kwargs)
        if phase == "second" and case == "after" and t == 11000 and not edits:
            write(2, t, 20)
        return raw

    s.read_local = edit_after_read
    if phase == "again":
        t = 44000
    try:
        result = s.serve(
            home, factory, once=phase != "second", watcher=Timer, trace=True
        )
        state = result["state"]
        alerts = len(result["alerts"])
        updates = [r["revision"] for r in result["changes"]]
    except OSError:
        check(case == "drop" and phase == "second" and s.a.state(home)["reads"] == 2)
        state = "interrupted"
        alerts = 0
        updates = []
    except ValueError:
        check(case == "stop" and s.mem.current(home) == {"stopped": True})
        state = "revoked"
        alerts = 0
        updates = []
    return {
        "state": state,
        "reads": reads,
        "file_reads": file_reads,
        "quotes": quotes,
        "alerts": alerts,
        "edits": edits,
        "revisions": updates,
        "stop": stop,
    }


BASE_CASES = (
    "new",
    "no_moves",
    "restart",
    "early_event",
    "early_lost",
    "early_poll",
    "early_sweep",
    "before",
    "after",
    "stop",
    "drop",
)


CASES = (*BASE_CASES, "postcheck")


def original():
    raw = FIRST.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == FIRST_SHA)
    data = json.loads(raw)
    check(
        hashlib.sha256(ORIGINAL.read_bytes()).hexdigest() == data["kit"] == ORIGINAL_SHA
    )
    check(tuple(data["cases"]) == BASE_CASES)
    return data


def run(first=False):
    archive = ORIGINAL if first else ARCHIVE
    body = archive.read_bytes()
    prior = original()
    check((hashlib.sha256(body).hexdigest() == prior["kit"]) == first)
    with zipfile.ZipFile(archive) as z:
        check(z.testzip() is None)
        for key in (
            "tools/shift.py",
            "tools/agenda.py",
            "tools/shift_demo.py",
            "tools/shift_watch.py",
            "tools/launch_agent.py",
        ):
            if not first:
                check(z.read(key) == (ROOT / key).read_bytes())
    cases = {}
    for name in BASE_CASES if first else CASES:
        with tempfile.TemporaryDirectory() as tmp:
            cases[name] = {
                phase: json.loads(
                    subprocess.check_output(
                        [
                            sys.executable,
                            "-I",
                            "-B",
                            __file__,
                            "--child",
                            str(archive),
                            str(Path(tmp).resolve()),
                            name,
                            phase,
                        ],
                        timeout=8,
                    )
                )
                for phase in ("first", "second", "again")
            }
    check(archive.read_bytes() == body)
    return {"kit": hashlib.sha256(body).hexdigest(), "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", nargs=4)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--original", action="store_true")
    args = parser.parse_args()
    if args.child:
        archive, folder, key, step = args.child
        print(json.dumps(child(Path(archive), Path(folder), key, step)))
    else:
        data = run(args.original)
        if args.measure:
            REPORT.write_text(json.dumps(data, indent=2) + "\n")
        check(
            data == (original() if args.original else json.loads(REPORT.read_bytes()))
        )
        for case, v in data["cases"].items():
            print(case, v["second"], v["again"]["state"])
