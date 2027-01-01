"""Verify both public calendar encodings and recompute the native display outcomes."""

import json
import sys
from collections import defaultdict

from . import catch_renew_quietbell as study
from . import catch_renew_quietbell_expiry_capture as capture
from .catch_renew_quietbell import ROOT, exact, need, old

OUT = ROOT / "results/measured/catch-renew-quietbell-expiry.json"
PINS = {
    "first": "ff245f07a668b7e90640b001f3f68ec29cba9b0adcea0e020a9136a6a78df567",
    "repeat": "1af118ab21711aff33b811ae4dcba6a947858f23331627a9b8fe791312c74283",
}


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    exact(doc["sources"], capture.sources())
    return doc["trace"]


def verify(run, arm, until):
    exact(run["arm"], list(arm))
    trial = study.inspect({**run, "arm": run["arm"][:3]}, arm[:3], until)
    kind = arm[-1]
    bounds = {}
    for index, c in enumerate(run["cases"]):
        start, end = study.SCHEDULE[c["name"]]
        if c["name"] in ("A", "short") and kind == "early":
            end = 38
        publication = json.loads(c["frames"])[0][2]
        need(0 <= publication - c["wall"] <= 50)
        key = 33 * index + start + 1
        deadline = c["wall"] + 40 * end
        rows = [[sku, key, deadline] for sku in ["OW-A", "OW-B"]]
        html = (
            "<table>"
            + "".join(
                f"<tr><td>{s}</td><td>{n}</td><td>{d}</td></tr>" for s, n, d in rows
            )
            + "</table>"
        )
        expected = {"html": html, "blind": ""}.get(
            kind, json.dumps(rows, separators=(",", ":"))
        )
        exact(expected, c["body"])
        bounds[key] = deadline
    skipped = 0
    for rec in run["reviews"]:
        if "policy" not in rec:
            need(not rec["callback"])
            continue
        now, close, ttl = rec["policy"]
        need(0 < now < close <= until)
        room = min(close, bounds[rec["entry"]]) - now
        expect = 820 if kind == "blind" else min(room - 80, 820) if room >= 660 else 0
        exact(ttl, expect)
        exact(rec["callback"] is not None, ttl > 0)
        if ttl == 0:
            skipped += 1
        else:
            need(0 <= rec["callback"][3] - now < 50)
    rows = trial["rows"]
    return {
        "requests": trial["displayCalls"],
        "skipped": skipped,
        "timely": sum(r["timely"] for r in rows),
        "possible": sum(r["possible"] for r in rows),
        "eligible": sum(r["eligible"] for r in rows),
        "shortShown": sum(r["seen"] for r in rows if r["case"] == "short"),
        "late": sum(r["lateCall"] for r in rows),
        "residual": sum(r["residue"] for r in rows),
        "wrong": sum(r["wrong"] for r in rows),
        "unknown": sum(r["unknown"] for r in rows),
        "pixels": trial["pixels"],
        "calendarBytes": sum(len(c["body"]) for c in run["cases"]),
    }


def compute():
    groups = defaultdict(list)
    for mode in PINS:
        d = load(mode)
        exact(
            {k: v for k, v in d.items() if k not in ("until", "runs", "templates")},
            {**old.host.EXPECTED, "sessions": 4, "mode": mode},
        )
        need(len(d["templates"]) == 4)
        for x in d["templates"]:
            exact(sorted(x.values()), ["blank", "exact", "wrong"])
        arms = capture.CASES
        for arm, run in zip(
            arms if mode == "first" else reversed(arms), d["runs"], strict=True
        ):
            groups[arm[0] + "-" + arm[-1]].append(verify(run, arm, d["until"]))
    return {
        name: {k: sum(r[k] for r in rows) for k in rows[0]}
        for name, rows in groups.items()
    }


if __name__ == "__main__":
    doc = compute()
    raw = old.lab.canonical(doc)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    for k, r in doc.items():
        print(k, r["timely"], r["eligible"], r["shortShown"], r["residual"])
