"""Single offline replay with the exact enrolled and returning device records."""

import base64
import hashlib
import json
import sys
from pathlib import Path

from . import catch_span as trial
from . import catch_span_dwell as dwell
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import ROOT, need

P = trial.P
TARGET = ROOT / "docs/catch-span.ko.html"


def record(log, kind, mode, cap):
    if "last" not in log:
        return None
    example = {
        k: P.decode(log[k]["body"].encode(), kind, mode, log[k]["end"])
        for k in ("first", "last")
    }
    example.update(cap=cap, now=log["last"]["end"])
    exact(P.review(**example), log["review"])
    return example


def data():
    doc = trial.read()
    scores = trial.audit(doc)
    overview = trial.summary(scores)
    rows = [r for w in scores for r in w.values()]
    quality = {k: sum(r[k] for r in rows) for k in ("samples", "unknown")}
    quality["gap"] = max(r["gap"] for r in rows)
    waves = []
    for w, report in zip(doc["waves"], scores, strict=True):
        cases = {}
        for key, (kind, mode, cap) in trial.run.LANES.items():
            log = w["logs"][key]
            entry = record(log, kind, mode, cap)
            result = report[key]
            need(
                result["runs"] <= 1 and not result["wrong"] and not result["unresolved"]
            )
            other = report["html-" + mode + "-" + str(cap)]
            exact(
                [result[f] for f in ("eligible", "timely", "shown", "false")],
                [other[f] for f in ("eligible", "timely", "shown", "false")],
            )
            cases[key] = {
                k: result[k]
                for k in (
                    "eligible",
                    "timely",
                    "shown",
                    "false",
                    "origin",
                    "cutoff",
                    "delay",
                    "ms",
                    "unresolved",
                )
            }
            cases[key].update(input=entry, review=log.get("review"))
        waves.append(
            {
                "case": w["case"],
                "t": w["t"],
                "lag": w["lag"],
                "scores": cases,
                "prices": [r["unit"] + r["fee"] for r in w["edits"]],
            }
        )
    return {
        "waves": waves,
        "summary": overview,
        "quality": quality,
        "delays": sorted(
            [
                [
                    w["left"],
                    w["fixed"]["ms"],
                    w["adaptive"]["ms"],
                    w["adaptive"]["margin"],
                ]
                for w in dwell.audit(dwell.read())
            ]
        ),
        "reader": base64.b64encode(Path(P.__file__).read_bytes()).decode(),
    }


def page():
    template = (ROOT / "tools/catch-span.html").read_text(encoding="utf-8")
    app = (ROOT / "tools/catch-span.js").read_text(encoding="utf-8")
    js = (
        "const experiment="
        + json.dumps(data(), separators=(",", ":"), allow_nan=False)
        + ";\n"
        + app
    )
    need("</script" not in js.lower() and template.count("@SCRIPT@") == 1)
    html = template.replace("@SCRIPT@", js)
    source = html.split("<script>")[1].split("</script>")[0]
    pin = base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()
    return html.replace("@HASH@", pin).encode()


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--write"]))
    raw = page()
    if sys.argv[1:]:
        TARGET.write_bytes(raw)
    need(TARGET.read_bytes() == raw)
    print("Verified all paired display outcomes and downloadable review examples")
