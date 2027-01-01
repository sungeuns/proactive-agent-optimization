"""Compare equivalent checks in separate processes and a single foreground watch."""

import argparse
import io
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.offerwatch.scripts import watch
from tools import skill_kit

REPORT = skill_kit.ROOT / "results/skill-window.json"
SIZES = (1, 10, 100)
STEPS = (1, 10, 100)


def expect(ok):
    if not ok:
        raise ValueError("Inconsistent local watch trace")


def setup(root, now, n):
    watch.sample(root, now)
    public = watch.read(root, "prices")
    public["items"] = [
        [k + 100, f"OTHER-{k:04}", 135000, 1] for k in range(n - 1)
    ] + public["items"]
    watch.write(root, "prices", public)
    watch.run("start", root, True, lambda: now)


def cli(script, root, action):
    return [sys.executable, "-I", "-B", str(script), action, "--dir", str(root)]


def live():
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        with zipfile.ZipFile(io.BytesIO(skill_kit.package())) as z:
            z.extractall(base)
        script = base / "offerwatch/scripts/watch.py"
        single, window = base / "one", base / "window"
        now = watch.tick()
        for folder in (single, window):
            setup(folder, now, 100)
        start = time.monotonic()

        def ms():
            return int((time.monotonic() - start) * 1000)

        calls = []
        with subprocess.Popen(
            cli(script, window, "follow") + ["--seconds", "110"],
            cwd=base,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as p:
            for i in range(100):
                time.sleep(max(0, start + i - time.monotonic()))
                if i == 99:
                    swap = ms()
                    for folder in (window, single):
                        (folder / "second.json").replace(folder / "cart.json")
                at = ms()
                result = subprocess.run(
                    cli(script, single, "check"),
                    capture_output=True,
                    check=True,
                    cwd=base,
                    timeout=5,
                )
                expect(not result.stderr)
                calls.append([at, ms(), json.loads(result.stdout)])
            out, err = p.communicate(timeout=15)
            expect(p.returncode == 0 and not err)
            # An upper bound, since stdout was read after the single-step run.
            bound = ms()
        replay = subprocess.check_output(
            cli(script, window, "check"), cwd=base, timeout=5
        )
        return {
            "start": now,
            "separate": calls,
            "changed_ms": swap,
            "follow": json.loads(out),
            "read_by_ms": bound,
            "after": json.loads(replay),
        }


def decision(now):
    return {"status": "candidate", "total_krw": 90000, "until": now + 120}


def virtual(n, steps, case):
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "exercise"
        now = 1900000000
        setup(root, now, n)
        public = watch.read(root, "prices")
        projected = dict(public, items=public["items"][-1:])
        elapsed = 0

        def change():
            if case == "match":
                (root / "second.json").replace(root / "cart.json")
            elif case == "stop":
                watch.run("stop", root)

        def sleep(delay):
            nonlocal elapsed
            expect(delay == 1)
            elapsed += 1
            if elapsed == steps - 1:
                change()

        if steps == 1:
            change()
        response = watch.follow(
            root,
            steps,
            monotonic=lambda: elapsed,
            sleep=sleep,
            clock=lambda: now + elapsed,
        )
        expected = {
            "match": decision(now),
            "stop": {"status": "stopped"},
            "quiet": {"status": "timeout", "last": "above_limit"},
        }[case]
        expect(response == expected and elapsed == steps - int(case != "quiet"))
        separate = [{"status": "above_limit"}] * steps
        if case != "quiet":
            separate[-1] = response
        return {
            "size": n,
            "steps": steps,
            "case": case,
            "public_bytes": len(watch.encode(public)),
            "one_item_bytes": len(watch.encode(projected)),
            "separate_bytes": sum(len(watch.encode(x)) + 1 for x in separate),
            "window_bytes": len(watch.encode(response)) + 1,
            "result": response,
        }


def matrix():
    return [
        virtual(n, steps, case)
        for n in SIZES
        for steps in STEPS
        for case in ("match", "quiet", "stop")
    ]


def verify(data):
    expect(data["virtual"] == matrix())
    raw = data["live"]
    now = raw["start"]
    expect(watch.integer(now) and len(raw["separate"]) == 100)
    for i, (at, done, out) in enumerate(raw["separate"]):
        expect(i * 1000 - 1 <= at <= done < (i + 1) * 1000)
        expect(out == (decision(now) if i == 99 else {"status": "above_limit"}))
    expect(98999 <= raw["changed_ms"] <= raw["separate"][-1][0])
    expect(raw["separate"][-1][1] <= raw["read_by_ms"] < 110000)
    expect(raw["follow"] == decision(now) and raw["after"] == {"status": "repeat"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group(required=True)
    args.add_argument("--save", action="store_true")
    args.add_argument("--check", action="store_true")
    save = parser.parse_args().save
    data = (
        {"virtual": matrix(), "live": live()}
        if save
        else json.loads(REPORT.read_bytes())
    )
    verify(data)
    if save:
        REPORT.write_bytes(watch.encode(data) + b"\n")
    print(data["virtual"][-3], data["live"]["read_by_ms"] - data["live"]["changed_ms"])


if __name__ == "__main__":
    main()
