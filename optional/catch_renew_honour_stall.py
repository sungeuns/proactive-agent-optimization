"""Score only isolated framebuffer sightings. JS and tab logs audit the schedule."""

import base64
import hashlib
import json
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "results/measured/catch-renew-honour-stall.json"
PLAN = ROOT / "research/catch-renew-honour-stall-plan.ko.md"
PIN = "95de8bbc01e1d7ce8f33fb8e47f9e84adbc17438c628fc409880d8365ac92221"
PLAN_PIN = "738be17130ed88e6991f63bbfdbc2fd18f99ee77fbe858652b0535a88557761d"
FAST = PATH.with_name("catch-renew-honour-stall-fast.json")
FAST_PIN = "1093aa15e10656926da51a8dd19692327947eb307a95c69496c28d50e509a627"
METHODS = ("timer", "fixed", "early", "pulse")
SCENES = (
    "long",
    "long-busy",
    "short",
    "short-busy",
    "withdraw",
    "withdraw-busy",
    "background",
)


def sha(x):
    return hashlib.sha256(x).hexdigest()


def need(ok):
    if not ok:
        raise ValueError("unexpected frame trace")


def templates(doc):
    controls = doc["controls"]
    need(set(controls) == {"correct", "wrong", "blank", "background", "again", "clear"})
    need(
        len(set(controls.values())) == 4
        and controls["correct"] == controls["again"]
        and controls["blank"] == controls["clear"]
    )
    images = {}
    for key, blob in doc["images"].items():
        image = zlib.decompress(base64.b64decode(blob, validate=True))
        need(len(image) == 520 * 68 and sha(image) == key)
        images[key] = image
    need(set(controls.values()) <= images.keys())
    need(
        set(images[controls["blank"]]) == {0}
        and set(images[controls["background"]]) == {68}
    )
    a, b = (images[controls[k]] for k in ["correct", "wrong"])
    need(100 < sum(v > 128 for v in a) < 6000)
    need(10 < sum(x != y for x, y in zip(a, b, strict=True)) < 500)
    return controls


def timing(row, rep, scene, fast=False):
    d = row["config"]
    need(row["rep"] == rep and row["scene"] == scene)
    withdraw = scene.startswith("withdraw")
    expiry = 1270 if scene.startswith("short") else 1640
    busy = (1140 if withdraw else expiry - 340) if scene.endswith("busy") else 0
    index = (rep + (SCENES[2:6] if fast else SCENES).index(scene)) % 4
    need(tuple(d["order"]) == METHODS[index:] + METHODS[:index])
    need(
        d["expiry"] == expiry
        and d["block"] == busy
        and d["withdraw"] is withdraw
        and d["background"] is (scene == "background")
    )
    r = row["log"]
    need(abs(r["shown"]) < 50)
    if busy:
        i, j = r["busy"]
        need(busy - 2 <= i < busy + 50 and 708 <= j - i < 800)
    else:
        need(not r["busy"])
    if withdraw:
        start, received = r["change"]
        need(1258 <= start < 1300 and start <= received < expiry + 480)
        if busy:
            need(received >= r["busy"][1])
    else:
        need(r["change"] is None)
        start = expiry
    if scene == "background":
        lo, hi = row["tab"]
        need(expiry - 320 < lo < expiry - 150 and expiry + 150 < hi < expiry + 300)
        (a, x), (b, y) = r["hidden"]
        need(x == "hidden" and y == "visible" and abs(a - lo) < 70 and abs(b - hi) < 70)
    else:
        need(not r["hidden"] and not row["tab"])
    prev = -1
    for t, until in r["wake"]:
        need(t >= prev and until == min(t + (100 if fast else 280), expiry - 110))
        prev = t
    need(len(r["wake"]) > 5)
    need(set(r["closed"]) == set(METHODS))
    for k, (t, why) in r["closed"].items():
        need(0 < t < expiry + 500)
        if why == "withdraw":
            need(withdraw and t >= received)
        elif why == "hidden":
            need(scene == "background" and t >= a)
        elif why == "time":
            need(t >= expiry - (500 if k == "early" else 110) - 2)
        else:
            need(k == "pulse" and why == "gap" and t >= r["wake"][-1][1])
    return start


def score(points, cut):
    best = 0
    last = first = None
    stale = []
    good = []
    for a, b, view in points:
        if view and a >= cut:
            stale.append(a - cut)
        if view and a >= 0 and b < cut:
            if first is None or b - last > 100:
                first = b
            best = max(best, a - first)
            good.append(a)
            last = a
        else:
            first = None
    return {
        "ok": int(best >= 1000),
        "duration": best,
        "first": good[0] if good else None,
        "last": good[-1] if good else None,
        "late": int(bool(stale)),
        "extra": max(stale, default=0),
        "samples": len(stale),
    }


def audit(doc, fast=False):
    need(doc["chrome"] == "153.0.8010.12")
    width, height, scale = doc["size"]
    x, y = doc["origin"]
    need(
        width >= 520
        and height >= 286
        and scale == 1
        and 0 <= x <= 504
        and 0 <= y <= 482
    )
    expected = (
        "native_display.py",
        "catch_renew_honour_stall_live.cjs",
        "catch_renew_honour_stall_live.py",
        "catch_renew_honour_stall_run.sh",
    )
    sources = {k: (ROOT / "optional" / k).read_bytes() for k in expected}
    if fast:
        js = "catch_renew_honour_stall_live.cjs"
        sources[js] = (
            sources[js]
            .replace(b"now + 280", b"now + 100")
            .replace(b"renew, 75", b"renew, 30")
        )
    need(doc["hashes"] == {k: sha(blob) for k, blob in sources.items()})
    ctrl = templates(doc)
    frames = prev = unknown = slow = gap = 0
    records = []
    scenes = SCENES[2:6] if fast else SCENES
    specs = [(r, s) for r in range(3) for s in scenes[:: -1 if r == 1 else 1]]
    for row, (rep, scene) in zip(doc["runs"], specs, strict=True):
        d = row["config"]
        need(d["start"] > prev)
        prev = d["start"] + d["expiry"] + 495
        cut = timing(row, rep, scene, fast)
        lanes = {k: [] for k in METHODS}
        last = -500
        background = 0
        for sight, times in row["raw"]:
            need(len(sight) == 4 and all(h in doc["images"] for h in sight))
            need(times)
            for a, b, c in times:
                need(last <= a <= b and abs(b - c) <= 4)
                if last != -500:
                    gap = max(gap, a - last)
                last = b
                frames += 1
                slow += int(b - a > 5)
                background += int(sight == [ctrl["background"]] * 4)
                for name, h in zip(d["order"], sight, strict=True):
                    unknown += int(h not in ctrl.values())
                    lanes[name].append((a, b, b - a <= 5 and h == ctrl["correct"]))
        need(last >= d["expiry"] + 450 and len(lanes["timer"]) > 80)
        need((background > 10) == d["background"])
        for name, pts in lanes.items():
            records.append(
                {"rep": rep, "scene": scene, "method": name, **score(pts, cut)}
            )
    return {
        "frames": frames,
        "unknown": unknown,
        "slow": slow,
        "gap": gap,
        "records": records,
    }


def verified(fast=False):
    if fast:
        raw = FAST.read_bytes()
        need(sha(raw) == FAST_PIN)
        need(
            sha(PLAN.with_name("catch-renew-honour-stall-fast-plan.ko.md").read_bytes())
            == "5cf0706f2d9f6fe5accbc6c0b85f683f5b4f0b5d4aff4e9b30376976317f58f4"
        )
        need(
            sha((ROOT / "optional/catch_renew_honour_stall_fast_live.py").read_bytes())
            == "a530505dbd65cab1d90e2d991c4c0bf2e8b9215229f80c0e0f0b9b71f9c08953"
        )
        need(
            sha((ROOT / "optional/catch_renew_honour_stall_fast_run.sh").read_bytes())
            == "c29479f52184b960a5f4bf6faf97d7e27bd5d2f7f8b0b7d1c47ea9a080c92883"
        )
        return audit(json.loads(raw), True)
    raw = PATH.read_bytes()
    need(sha(raw) == PIN and sha(PLAN.read_bytes()) == PLAN_PIN)
    return audit(json.loads(raw))


def summary(a):
    out = {}
    for method in METHODS:
        rows = [r for r in a["records"] if r["method"] == method]
        out[method] = {
            "ok": sum(r["ok"] for r in rows),
            "late": sum(r["late"] for r in rows),
            "max": max(r["extra"] for r in rows),
            "both": sum(r["ok"] and not r["late"] for r in rows),
            "samples": sum(r["samples"] for r in rows),
        }
    return out


if __name__ == "__main__":
    print(
        json.dumps(
            {"primary": summary(verified()), "fast": summary(verified(True))}, indent=2
        )
    )
