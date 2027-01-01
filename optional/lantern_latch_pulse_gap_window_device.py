"""Offline verifier for requested expiry versus sampled virtual-screen pixels."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from tools.sale_times import require, unique

from . import native_display as native
from .lantern_latch_pulse_relay_host import canonical

STEM = "lantern-latch-pulse-gap-window-device"
PLAN = native.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = native.ROOT / "results/measured" / f"{STEM}.json"
WORKER = (
    Path(__file__).resolve().with_name("lantern_latch_pulse_gap_window_device_run.py")
)
PLAN_SHA = "2e04531e0ffff2ec929e532462c1443deed63a74bcd0b4ac484d6713510cda26"
PIN = "c38e08ca70c687acc62ad9568a11a2f8d028a47952086abfa002b620272758fb"
MODES = {
    "dunst": {"normal": 3, "queue": 2},
    "override": {"override": 2},
    "tk": {"owned": 3, "stall": 2},
}


def sources():
    return {
        k: hashlib.sha256(p.read_bytes()).hexdigest()
        for k, p in (
            ("plan", PLAN),
            ("worker", WORKER),
            ("display", Path(native.__file__)),
        )
    }


def classify(frames, deadline):
    """All times are elapsed microseconds. A frame spans the pixel copy."""
    visible = [i for i, f in enumerate(frames) if f[2] == "e"]
    if not visible:
        return "unknown"
    last = visible[-1]
    if frames[last][0] >= deadline:
        return "over"
    after = frames[last + 1 :]
    if after and all(f[2] == "b" for f in after) and after[0][1] < deadline:
        return "clear"
    return "unknown"


def analyze(row):
    require(set(row) == {"case", "requested", "ack", "resume", "frames", "cleanup"})
    d = row["requested"]
    require(type(d) is int and d in (570, 3500))
    require(any(row["case"] in policies for policies in MODES.values()))
    frames = row["frames"]
    require(type(frames) is list and 3 <= len(frames) <= 600)
    require(type(row["ack"]) is int and row["ack"] >= 0)
    prior = row["ack"]
    for begin, end, label in frames:
        require(type(begin) is int and type(end) is int and prior <= begin <= end)
        require(label in ("e", "b", "u"))
        prior = end
    require(frames[-2][0] < (d + 600) * 1000 <= frames[-1][0])
    require(row["cleanup"] is (frames[-1][2] != "b"))
    if row["case"] == "queue":
        start, stop = row["resume"]
        require(
            type(start) is int
            and type(stop) is int
            and 250000 <= start <= stop <= frames[-1][0]
        )
        require(all(end <= start or begin >= stop for begin, end, _ in frames))
    else:
        require(row["resume"] is None)
    visible = [f for f in frames if f[2] == "e"]
    deadline = (d + 131) * 1000
    last = visible[-1][0] if visible else None
    clear = next(
        (
            end
            for begin, end, label in frames
            if last is not None and begin > last and label == "b"
        ),
        None,
    )
    return {
        "case": row["case"],
        "requested": d,
        "samples": len(frames),
        "unknown_samples": sum(f[2] == "u" for f in frames),
        "first_us": visible[0][1] if visible else None,
        "last_us": last,
        "next_blank_us": clear,
        "over_us": max(0, last - deadline) if visible else None,
        "nominal": classify(frames, deadline),
        "ahead200": classify(frames, deadline - 200000),
        "censored": frames[-1][2] == "e",
    }


def totals(doc):
    return [analyze(row) for lane in doc["lanes"].values() for row in lane["rows"]]


def check(doc):
    require(
        set(doc) == {"sources", "lanes", "sent", "live_desktop"}
        and doc["sent"] is False
        and doc["live_desktop"] is False
    )
    require(doc["sources"] == sources() and doc["sources"]["plan"] == PLAN_SHA)
    require(doc["lanes"].keys() == MODES.keys())
    for key, lane in doc["lanes"].items():
        require(set(lane) == {"version", "templates", "rows"})
        require(re.fullmatch(r"[A-Za-z0-9+.~_() -]{1,50}", lane["version"]))
        hashes = lane["templates"]
        require(
            set(hashes)
            == ({"blank", "exact"} if key == "tk" else {"blank", "exact", "wrong"})
        )
        require(
            len(set(hashes.values())) == len(hashes)
            and all(re.fullmatch("[a-f0-9]{64}", v) for v in hashes.values())
        )
        require(
            [(r["case"], r["requested"]) for r in lane["rows"]]
            == [
                (kind, d)
                for kind, num in MODES[key].items()
                for _ in range(num)
                for d in (570, 3500)
            ]
        )
    require(doc["lanes"]["override"]["templates"] == doc["lanes"]["dunst"]["templates"])
    require(len(totals(doc)) == 24)
    return doc


def measure():
    sig = sources()
    require(sig["plan"] == PLAN_SHA)
    work = subprocess.run(
        ["/usr/bin/python3", "-B", "-m", "optional." + WORKER.stem],
        cwd=native.ROOT,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        check=True,
        timeout=100,
    )
    data = json.loads(work.stdout, object_pairs_hook=unique)
    return check({"sources": sig, "lanes": data, "sent": False, "live_desktop": False})


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        require(not FILE.exists())
        doc = measure()
        with FILE.open("xb") as stream:
            stream.write(canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
    for r in totals(doc):
        print(
            r["case"],
            r["requested"],
            r["first_us"],
            r["last_us"],
            r["over_us"],
            r["nominal"],
            r["ahead200"],
            r["censored"],
        )
