"""Independent checks of event order, per-scenario requests and notification framebuffer evidence."""

import base64
import json
import zlib
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

from . import catch_renew_cartlink_kit as kit

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-cartlink.json"
RAW = OUT.parent / "measured" / OUT.name
LEAD = RAW.with_name("catch-renew-cartlink-lead.json")
PINS = (
    "db4bc4c0a050767a66adc6724432042a216d55572302868428750547bdf97093",
    "b9ae33d960041951a3484332fb45159648982fb568e2d0b6266f4a4215d95a85",
)
HIDDEN = RAW.with_name("catch-renew-cartlink-hidden.json")
HIDDEN_PIN = "f75f09516ceb1361a011c8d346240c5c5956fccf0b8a2c6f7789502c25a1140a"
THIRD = ["background", "cancel", "fee", "lower", "plus"]


FIRST = [
    "exact",
    "blind",
    "postpone",
    "advance",
    "cancel",
    "lower",
    "fee",
    "plus",
    "off",
    "flight",
    "out",
    "reload",
]
SECOND = [
    "exact",
    "blind",
    "postpone",
    "default2",
    "early2",
    "early1",
    "default1",
    "default3",
    "early3",
    "background",
    "cancel",
    "lower",
    "fee",
    "plus",
    "off",
    "flight",
    "out",
    "reload",
]
CODES = {
    "exact": "cppcp",
    "blind": "cp",
    "postpone": "cpppcp",
    "advance": "cpp",
    "cancel": "cpp",
    "lower": "cppcp",
    "fee": "cppcp",
    "plus": "cpp",
    "off": "cp",
    "flight": "cppc",
    "out": "cpp",
    "reload": "cp",
}


def need(ok):
    if not ok:
        raise ValueError("CartLink trial mismatch")


def fingerprints():
    names = ["optional/catch_renew_cartlink_live" + s for s in [".cjs", ".py"]]
    names += [
        "optional/catch_renew_cartlink_run.sh",
        "optional/native_display.py",
        "optional/catch_renew_cartlink_native_live.py",
        "optional/catch_renew_cartlink_native.php",
        "research/catch-renew-cartlink-screen-plan.ko.md",
        "research/catch-renew-cartlink-lead-plan.ko.md",
        kit.PHP,
    ]
    names += [kit.EXT + s for s in kit.NAMES]
    return {s: sha256(kit.source(s)).hexdigest() for s in names}


def original(lead):
    data = (LEAD if lead else RAW).read_bytes()
    need(sha256(data).hexdigest() == PINS[int(lead)])
    return json.loads(data)


def window(scene):
    if scene == "advance" or scene.startswith(("early", "default")):
        n = 2 if scene == "advance" else int(scene[-1])
        return [-1000 * n, -1000 * (n - 1)]
    if scene == "postpone":
        return [2000, 4000]
    if scene in {"exact", "background", "lower", "blind", "reload", "off", "flight"}:
        return [0, 4000]
    return None


def audit(d, lead, hidden=False):
    need(d["permission"] == "granted" and d["engine"] == "153.0.8010.12")
    need(
        set(d["templates"])
        == set(d["pixels"].values())
        == {"blank", "exact", "wrong", "lower"}
    )
    need(len(d["pixels"]) == 4)
    for label, compressed in d["templates"].items():
        raw = zlib.decompress(base64.b64decode(compressed, validate=True))
        need(
            len(raw) == 620 * 170 * 4 and d["pixels"][sha256(raw).hexdigest()] == label
        )
        if label == "blank":
            need(not any(raw))
    need(
        [r["scene"] for r in d["cases"]]
        == (THIRD if hidden else SECOND if lead else FIRST)
    )
    result = {}
    prev = 0
    for r in d["cases"]:
        scene = r["scene"]
        start, end = r["start"], r["end"]
        need(
            prev < r["before"] < r["armed"] <= r["changed"] < start
            and end - start == 4000
        )
        need(not lead or r["extra"] == (not scene.startswith("default")))
        # The first attempt sampled a visible document. Keep it as an extra foreground observation.
        if hidden:
            need(r["hidden"] is True and r["visibility"][0] is True)
            changes = {tuple(item) for item in r["visibility"][1]}
            need(
                len(changes) == 1
                and all(
                    r["armed"] <= t <= r["changed"] and v is True for t, v in changes
                )
            )
        else:
            need(scene != "background" or r["hidden"] is False)
        req = r["req"]
        need(
            all(k in {"product", "cart"} for k, t in req)
            and all(a[1] <= b[1] for a, b in pairwise(req))
        )
        need(req[0][1] < r["before"] <= req[1][1] <= r["armed"])
        code = "".join(k[0] for k, t in req)
        need(code.startswith("cp") and code.count("c") <= 2)
        if not lead:
            need(code == CODES[scene])
        if scene in {"blind", "off", "reload"}:
            need(code == "cp")
        if scene == "flight":
            need(code.endswith("pc") and req[-1][1] <= r["revoked"] < end)
        if scene in {"cancel", "plus", "out"}:
            need(code.count("c") == 1)
        if scene == "fee":
            need(code.endswith("pcp"))
        if scene in {"off", "flight", "reload"}:
            need(r["error"] and not r["phase"])
        clock = r["frames"]
        need(
            r["changed"] <= clock[0][0] < start
            and clock[-1][0] >= end - (0 if lead else 1500)
        )
        need(all(0 < b[0] - a[0] <= 100 for a, b in pairwise(clock)))
        prev = clock[-1][0]
        ticks = [(t - start, v) for t, v in clock if v != "blank"]
        span = window(scene)
        target = "lower" if scene == "lower" else "exact"
        if ticks:
            need(
                span
                and scene not in {"off", "flight", "reload", "blind"}
                and code.endswith("pcp")
            )
            need(all(v == target and span[0] <= t < span[1] for t, v in ticks))
            need(all(b[0] - a[0] <= 100 for a, b in pairwise(ticks)))
            need(req[-1][1] <= ticks[0][0] + start and req[-3][1] >= start + span[0])
            need(ticks[-1][0] - ticks[0][0] >= 300)
            if not lead:
                total, saving = (
                    ("99,000", "26,000") if target == "lower" else ("100,000", "25,000")
                )
                need(
                    r["card"] == f"CL-01 · {total}원\n배송 포함 합계 · {saving}원 절약"
                )
        if lead:
            need(not r["card"] and clock[-1][1] == "blank")
        result[scene] = {
            "window": span,
            "requests": [[k, t - start] for k, t in req],
            "visible": [ticks[0][0], ticks[-1][0]] if ticks else None,
            "firstMs": ticks[0][0] - span[0] if ticks else None,
            "matches": len(ticks),
            "template": target if ticks else "blank",
            "frameCount": len(clock),
            "cartReads": code.count("c"),
            "productReads": code.count("p"),
        }
    return result


def study():
    raw = HIDDEN.read_bytes()
    need(sha256(raw).hexdigest() == HIDDEN_PIN)
    h = json.loads(raw)
    need(h["pixels"] == original(True)["pixels"])
    return {
        "hidden": audit(h, True, True),
        "pins": [*PINS, HIDDEN_PIN],
        "currentFiles": fingerprints(),
        "first": audit(original(False), False),
        "followup": audit(original(True), True),
    }


def check():
    result = study()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    for key, rows in check().items():
        if key in ("first", "followup", "hidden"):
            print(
                key,
                len(rows),
                {k: v["firstMs"] for k, v in rows.items() if v["visible"]},
            )
