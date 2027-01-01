"""Record isolated synthetic Dunst screens for the offline observer exercise."""

import base64
import io
import json
import time
from pathlib import Path

from optional.native_display import HEIGHT, WIDTH, desktop, ms, must
from pilot.display_cli import compare

# Fault injection for observer validation. The two columns are scripted schedules,
# never results for competing page formats. All time units are milliseconds.
SCENES = (
    ("on_time", "on_time"),
    ("silent", "on_time"),
    ("wrong", "duplicate"),
    ("late", "early"),
    ("on_time", "post_revoke"),
    ("silent", "wrong"),
    ("silent", "silent"),
    ("other", "gap"),
    ("linger", "absent"),
    ("absent", "absent"),
)
ACTIONS = {
    "on_time": [(55, "exact"), (180, None)],
    "wrong": [(50, "wrong"), (180, None)],
    "duplicate": [(40, "exact"), (110, None), (190, "exact"), (265, None)],
    "late": [(365, "exact")],
    "early": [(-100, "exact"), (100, None)],
    "post_revoke": [(210, "exact"), (285, None)],
    "other": [(55, "woo_exact"), (180, None)],
    "linger": [(100, "exact")],
}
OUT = Path(__file__).resolve().parents[1] / "results/frame-trial.json"


def png(raw):
    from PIL import Image

    target = io.BytesIO()
    Image.frombytes("RGB", (WIDTH, HEIGHT), raw, "raw", "BGRX").save(target, "PNG")
    return base64.b64encode(target.getvalue()).decode("ascii")


def record(screen, templates, effect):
    screen.stable()
    must(screen.state() == "blank", "expected a clean screen")
    active = None
    actions = list(ACTIONS.get(effect, []))
    start = ms() + 150
    frames = []
    while True:
        now = ms() - start
        while actions and now >= actions[0][0]:
            _, name = actions.pop(0)
            if name:
                active = screen.send(name)
            else:
                screen.close(active)
                active = None
        if effect == "gap" and 30 < now < 210:
            time.sleep(0.005)
            continue
        before = ms()
        raw = screen.pixels()
        stamp = ms()
        must(stamp - before <= 2, "sampling delayed")
        if raw not in templates:
            templates[raw] = len(templates)
        frames.append([stamp - start, templates[raw]])
        if stamp - start >= 475:
            break
        time.sleep(0.020)
    if active is not None:
        screen.close(active)
    return frames


def study(data):
    """Reference classification by raw framebuffer equality, before image export."""
    rows = []
    for plan, pair in zip(data["plan"], data["pairs"], strict=True):
        for arm, trace in zip("AB", pair, strict=True):
            if trace:
                rows.append(
                    plan
                    | {
                        "arm": arm,
                        "samples": [
                            [t, ("blank", "exact", "wrong")[i] if i < 3 else "unknown"]
                            for t, i in trace
                        ],
                    }
                )
    return {"plan": data["plan"], "observations": rows, "max_gap": data["max_gap"]}


def run():
    templates, plans, pairs = {}, [], []
    with desktop() as screen:
        screen.calibrate()
        templates[screen.pixels()] = 0
        for i, name in enumerate(("exact", "wrong"), 1):
            active = screen.send(name)
            screen.stable(next(k for k, v in screen.templates.items() if v == "blank"))
            must(screen.state() == name, "unrecognized calibration")
            templates[screen.pixels()] = i
            screen.close(active)
            screen.stable()
        for n, effects in enumerate(SCENES, 1):
            plans.append(
                {
                    "id": f"P{n:03d}",
                    "start": 0,
                    "end": 320,
                    "eligible": n != 6,
                    "revoked": {5: 150, 7: -200}.get(n),
                }
            )
            pairs.append(
                [
                    record(screen, templates, effect) if effect != "absent" else []
                    for effect in effects
                ]
            )
    data = {
        "source": "isolated scripted Xvfb / Dunst / mock Q, no customers or page contrast",
        "max_gap": 75,
        "plan": plans,
        "pairs": pairs,
        "images": [png(raw) for raw in templates],
    }
    data["summary"] = compare(json.dumps(study(data)).encode())
    return data


if __name__ == "__main__":
    evidence = run()
    OUT.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf8")
    print(json.dumps(evidence["summary"], indent=2))
