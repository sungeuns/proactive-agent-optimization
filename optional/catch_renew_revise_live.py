"""Real isolated Dunst mutations. The only SKU, prices and scripts are constants."""

import hashlib
import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from optional import native_display as nd
from optional.catch_renew_clear_live import ROOT, get_queue, require, sample

OUT = ROOT / "results/measured/catch-renew-revise.json"
RULES = ("arrival", "newer", "fenced", "refresh")
METHODS = ("replace", "repost")
POLICIES = tuple(a + "_" + b for a in RULES for b in METHODS)
SCENES = (
    "plain",
    "callback",
    "parked",
    "replay",
    "removed",
    "stock",
    "stock_wait",
    "lost",
)
PAUSED = ("parked", "removed", "stock_wait")
SOLD = ("stock", "stock_wait")
CHANGE, LATER, CLOSE, END, STOP = 800, 1350, 2900, 3100, 3250
QUEUE_AT = (50, 350, 710, 990, 1480, 1790, 2650, 3000, 3190)
TEXT = {"old": "90,000원", "new": "85,000원", "wrong": "85,001원"}


def view(scene, rev):
    sold = rev == 0 or (scene in SOLD and rev == 2)
    return [
        "OW-42",
        rev,
        0 if sold else 1,
        100000,
        10000 if rev == 1 else 15000,
        None if sold else 90000 if rev == 1 else 85000,
    ]


def verify_terms(terms):
    sku, rev, stock, regular, saving, total = terms
    require(sku == "OW-42" and type(rev) is int and rev in (0, 1, 2))
    require(type(stock) is int and stock in (0, 1))
    require(all(type(x) is int for x in (regular, saving)) and 0 < saving < regular)
    if not stock:
        require(total is None)
        return None
    require(
        type(total) is int and total in (90000, 85000) and regular - saving == total
    )
    return "new" if total == 85000 else "old"


def notify(s, label, original, ttl):
    import dbus

    require(label in TEXT and ttl > 0)
    s.check()
    return int(
        s.notify.Notify(
            "OfferWatch",
            dbus.UInt32(original),
            "",
            "OfferWatch   /   OW-42",
            "행사 상품  ·  쿠폰과 배송비 적용 " + TEXT[label],
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(ttl),
            timeout=2,
        )
    )


def calibrate(s):
    blank = s.stable()
    s.templates = {blank: "blank"}
    for label in ("old", "new", "wrong", "new", "old"):
        ref = notify(s, label, 0, 8000)
        key = s.stable(blank)
        if label in s.templates.values():
            require(s.templates.get(key) == label)
        else:
            require(key not in s.templates)
            s.templates[key] = label
        s.close(ref)
        require(s.stable(key) == blank)


def plan(scene):
    events = [(100, 1)]
    if scene != "lost":
        events.append((CHANGE, 2))
    if scene != "plain":
        events.append(
            (
                LATER,
                "close"
                if scene in ("callback", "parked")
                else 0
                if scene == "removed"
                else 1,
            )
        )
    events.append((CLOSE, "end"))
    return events


def apply(s, r, scene, kind, now):
    rule, method = r["policy"].split("_")
    events = r["events"]
    prior = events[-1]["state"] if events else [-1, 0]
    version, active = prior
    begin = now()
    event = {"at": begin, "kind": kind, "read": None, "signal": None, "calls": []}

    def close(ref):
        start = now()
        s.close(ref)
        event["calls"].append(["close", start, now(), ref])

    if kind == "end":
        if active:
            close(active)
        active = 0
    elif kind == "close":
        ref = events[0]["state"][1]
        if rule not in ("fenced", "refresh") or (version == 1 and active == ref):
            close(ref)
            if active == ref:
                active = 0
    else:
        terms = view(scene, kind)
        event["signal"] = terms
        if rule == "refresh":
            tick = now()
            terms = view(scene, 2 if tick >= CHANGE else 1)
            event["read"] = [tick, terms]
        label = verify_terms(terms)
        if rule == "arrival" or terms[1] > version:
            version = terms[1]
            if active and (method == "repost" or label is None):
                close(active)
                active = 0
            if label:
                start = now()
                replacement = notify(s, label, active, END - start)
                event["calls"].append(
                    ["show", start, now(), active, replacement, label, END - start]
                )
                active = replacement
    event["state"] = [version, active]
    event["done"] = now()
    events.append(event)


def trial(screens, scene, index):
    schedule = plan(scene)
    rows = []
    for lane, s in enumerate(screens):
        require(get_queue(s) == [0, 0, 0] and s.state() == "blank")
        policy = POLICIES[(lane + index) % len(POLICIES)]
        rows.append(
            {
                "policy": policy,
                "frames": [],
                "events": [],
                "queue": [],
                "pause": None,
                "resume": None,
            }
        )
    zero = nd.ms() + 80

    def now():
        return nd.ms() - zero

    while True:
        for s, r in zip(screens, rows, strict=True):
            sample(s, r, zero)
        if min(r["frames"][-1][1][-1] for r in rows) >= STOP:
            break
        for s, r in zip(screens, rows, strict=True):
            if scene in PAUSED:
                for key, target in (("pause", 600), ("resume", 1650)):
                    if not r[key] and now() >= target:
                        start = now()
                        s.pause(key == "pause")
                        r[key] = [start, now()]
            i = len(r["events"])
            if i < len(schedule) and now() >= schedule[i][0]:
                apply(s, r, scene, schedule[i][1], now)
            j = len(r["queue"])
            if j < len(QUEUE_AT) and now() >= QUEUE_AT[j]:
                start = now()
                r["queue"].append([start, *get_queue(s), now()])
        time.sleep(0.007)
    for s, r in zip(screens, rows, strict=True):
        r["final"] = get_queue(s)
        if r["final"] != [0, 0, 0] or s.state() != "blank":
            refs = {c[4] for e in r["events"] for c in e["calls"] if c[0] == "show"}
            for ref in refs:
                s.close(ref)
            require(
                s.stable() == next(k for k, v in s.templates.items() if v == "blank")
            )
    return {"scene": scene, "rotation": index, "rows": rows}


def record():
    require(ROOT == Path("/lab") and os.getcwd() == "/lab")
    require(
        os.environ.get("REVISE_PRIVATE") == "yes" and not Path("/run/user").exists()
    )
    require(
        not any(
            k in os.environ
            for k in ("DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY")
        )
    )
    require(
        Path("/proc/net/dev").read_text().splitlines()[2:][0].split(":")[0].strip()
        == "lo"
    )
    require(len(Path("/proc/net/dev").read_text().splitlines()) == 3)
    require(os.getpid() == 1 or os.getppid() == 1)
    with ExitStack() as stack:
        screens = [stack.enter_context(nd.desktop()) for _ in POLICIES]
        for s in screens:
            calibrate(s)
        name, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        report = {
            "renderer": str(name),
            "version": str(version),
            "templates": [s.templates for s in screens],
            "blocks": [],
        }
        for rotation in range(len(POLICIES)):
            for scene in SCENES:
                block = trial(screens, scene, rotation)
                report["blocks"].append(block)
                print(rotation, scene, flush=True, file=sys.stderr)
        return report


def capture():
    require(not OUT.exists())
    names = [
        "optional/catch_renew_revise_live.py",
        "optional/catch_renew_clear_live.py",
        "optional/native_display.py",
    ]
    t = "artifacts/native-tools/tool/usr/bin/"
    binaries = [t + "Xvfb", t + "dunst"]
    paths = names + binaries
    cmd = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/sbin",
        "/sbin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--ro-bind",
        "/etc",
        "/etc",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/tmp/.X11-unix",
        "--tmpfs",
        "/usr/share/glvnd/egl_vendor.d",
        "--ro-bind",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
    ]
    for name in paths:
        cmd.extend(["--ro-bind", str(ROOT / name), "/lab/" + name])
    cmd.extend(
        [
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "PATH",
            "/usr/bin:/bin",
            "--setenv",
            "REVISE_PRIVATE",
            "yes",
            "--chdir",
            "/lab",
            "/usr/bin/python3",
            "-B",
            "-m",
            "optional.catch_renew_revise_live",
            "--inside",
        ]
    )
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=335).stdout
    report = json.loads(raw)
    paths.append("research/catch-renew-revise-plan.ko.md")
    report["pins"] = {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in paths
    }
    blob = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    with OUT.open("xb") as f:
        f.write(blob)
    print(hashlib.sha256(blob).hexdigest(), len(blob))


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(record(), separators=(",", ":")))
    elif sys.argv[1:] == ["--capture"]:
        capture()
    else:
        raise SystemExit("Use --capture for an isolated private display")
