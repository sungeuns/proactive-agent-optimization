"""Observe the isolated Android lab. No ADB connection or personal device."""

import hashlib
import json
import re
import time
from pathlib import Path
from xml.etree.ElementTree import fromstring

from optional.mobile_runtime import APP, LAB, Device

PACKAGE = "org.offerwatch.lab"
START = f"am start -n {PACKAGE}/.MainActivity"
EXPAND = "cmd statusbar expand-notifications"
CLOSE = "cmd statusbar collapse"
HOME = "input keyevent 3"
KILL = f"am kill {PACKAGE}"
LOG = LAB / "samples"
PREFS = f"/data/data/{PACKAGE}/shared_prefs/local_trial.xml"
SAFE = {"state", "start", "end", "free", "wake", "send", "answer"}


def read_state(xml):
    data = {}
    for item in fromstring(xml):
        key = item.get("name")
        if key in SAFE:
            if item.tag == "long":
                data[key] = int(item.get("value"))
            if item.tag == "string" and re.fullmatch("[a-z]+", item.text or ""):
                data[key] = item.text
            if item.tag == "boolean":
                data[key] = item.get("value") == "true"
    return data


def state(d):
    raw = d.shell(f"if [ -s {PREFS} ]; then grep -vE 'marker|key' {PREFS}; fi")
    return read_state(raw) if raw else {}


def clock(d):
    t = d.shell("cat /proc/uptime").split()[0]
    whole, sub = t.split(".")
    return int(whole) * 1000 + int(sub.ljust(3, "0")[:3])


def snapshot(d, label):
    if not re.fullmatch("[a-z][a-z0-9-]{0,45}", label):
        raise ValueError("Choose a short description")
    LOG.mkdir(mode=0o700, exist_ok=True)
    out = LOG / f"{label}.png"
    if out.exists() or out.is_symlink() or LOG.resolve() != LOG:
        raise ValueError("Use a new label and a private directory")
    before = state(d)
    running = bool(d.shell(f"pidof {PACKAGE}"))
    first = clock(d)
    d.capture(out)
    last = clock(d)
    after = state(d)
    if before != after:
        print("State changed while capturing. Both states retained.")
    start = before.get("start", 0)
    row = {
        "label": label,
        "app_running_before": running,
        "before": before,
        "after": after,
        "sample_ms": [first - start, last - start + 10] if start else None,
        "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    }
    with out.with_suffix(".json").open("x") as file:
        json.dump(row, file, indent=2)
    print(json.dumps(row), flush=True)
    return row


def wait_for(d, offset):
    info = state(d)
    if "start" not in info:
        raise RuntimeError("No recorded approval. Check the current guest screen.")
    start = info["start"]
    while True:
        left = start + offset - clock(d)
        if left <= 0:
            return
        time.sleep(min(left / 1000, 1))


def tap(x, y):
    if type(x) != int or type(y) != int or not (0 <= x < 640 and 0 <= y < 480):
        raise ValueError("Tap outside the lab screen")
    return f"input tap {x} {y}"


def run(*steps):
    with Device() as d:
        for step in steps:
            if type(step) in (int, float):
                time.sleep(step)
            elif step.startswith("#"):
                snapshot(d, step[1:])
            elif step == "ensure_armed":
                if state(d).get("state") != "armed":
                    raise RuntimeError("No new approval detected. Stop this trial.")
            elif step == "ensure_posted":
                if state(d).get("state") != "posted":
                    raise RuntimeError("No notification was requested. Stop this trial.")
            elif step.startswith("@"):
                wait_for(d, int(step[1:]))
            else:
                reply = d.shell(step, timeout=90)
                if reply:
                    print(reply[:400], flush=True)


def export(sessions, path):
    """Combine the samples in the supplied capture order and identify separate boots."""
    rows = []
    seen = set()
    for source, label in sessions:
        if (
            source not in ("full", "reduced")
            or not re.fullmatch("[a-z][a-z0-9-]{0,45}", label)
            or label in seen
        ):
            raise ValueError("Unexpected sample identifier")
        seen.add(label)
        file = LOG / f"{label}.json"
        row = json.loads(file.read_text())
        if (
            row["label"] != label
            or row["sha256"]
            != hashlib.sha256(file.with_suffix(".png").read_bytes()).hexdigest()
        ):
            raise ValueError("Sample mismatch")
        rows.append({"session": source, **row})
    evidence = {
        "apk_sha256": hashlib.sha256(APP.read_bytes()).hexdigest(),
        "platform": "Android-x86 9.0-r2, 640x480, QEMU without network",
        "observations": rows,
    }
    with Path(path).open("x") as file:
        json.dump(evidence, file, indent=2)
        file.write("\n")
