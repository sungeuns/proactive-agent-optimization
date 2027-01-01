"""Rebuild the embedded local kit, measured outcomes and exact-content CSP."""

import argparse
import base64
import hashlib
import json
import re

from . import catch_cart as checkout
from . import catch_handoff as study
from . import catch_kit, catch_mount
from . import catch_preview as followup
from .lantern_latch_pulse_http import ROOT, digest, need

PAGE = ROOT / "docs/catch-inbox.ko.html"
NOTES = {
    ("ok",): "A 정상 수신",
    ("lost", "lost"): "A와 B 모두 유실",
    ("lost", "ok"): "A 유실 · B 수신",
    ("crash", "ok"): "A 저장 후 종료 · B 재수신",
}


def extract(doc):
    checked = study.grade(doc)
    rows = {}
    for item in doc["cases"]:
        key = item["case"]
        steps = []
        for step in item["steps"]:
            statuses = tuple(x[1]["status"] for x in step["visit"]["paths"])
            steps.append([step["carts"][study.SKU][1]["total"], NOTES[statuses]])
        outcomes = []
        for arm in study.ARMS:
            view = checked["cases"][key][arm]
            outcomes.append(
                {
                    "timely": bool(view["timely"]),
                    "tick": view["tick"],
                    "total": view["total"],
                    "eligible": view["crossing"] is not None
                    and key not in study.prior.study.HOLD,
                    "latency": view["from_entry_ms"],
                }
            )
        rows[key] = {"steps": steps, "outcomes": outcomes}
    methods = [checked["methods"][arm] for arm in study.ARMS]
    need(len(rows) == 15 and all(v["eligible"] == 11 for v in methods))
    return {
        "cases": rows,
        "tally": [{"first": v["entry_5s"], "timely": v["timely"]} for v in methods],
        "unwanted": sum(v["unwanted"] for v in methods),
    }


def review():
    doc = followup.read()
    audit = followup.grade(doc)
    methods = [audit["methods"][key] for key in followup.ARMS]
    need(len(audit["cases"]) == 12 and all(v["eligible"] == 8 for v in methods))
    rows = {}
    for row in doc["cases"]:
        name = row["case"]
        details = audit["cases"][name]
        rows[name] = {
            "prices": [step["carts"][study.SKU][1]["total"] for step in row["steps"]],
            "eligible": details[followup.ARMS[0]]["crossing"] is not None
            and name not in followup.prior.study.HOLD,
            "ms": [
                details[k]["ms"] if details[k]["timely"] else None
                for k in followup.ARMS
            ],
        }
    return {
        "rows": rows,
        "timely": [v["timely"] for v in methods],
        "eligible": methods[0]["eligible"],
        "unwanted": sum(v["unwanted"] for v in methods),
    }


def requests():
    samples = {}
    for year, panel in checkout.read()["panels"].items():
        for width in (1, 2):
            for route in ("a", "ab"):
                record = checkout.summary(panel, width, route, "active")
                samples[f"{year}-{width}-{route}"] = {
                    "active": panel["active"],
                    "entries": panel["target"],
                    "n": record["n"],
                    "calls": {k: record["totals"][k] for k in checkout.METHODS},
                }
    return samples


def once(page, pattern, replacement):
    need(len(re.findall(pattern, page)) == 1)
    return re.sub(pattern, lambda _: replacement, page)


def render():
    kit = catch_kit.build()
    measured = extract(study.read()) | {
        "sha": digest(kit),
        "review": review(),
        "requests": requests(),
        "cards": catch_mount.report(),
    }
    data = json.dumps(measured, separators=(",", ":"), ensure_ascii=False)
    need("<" not in data and ">" not in data)
    blob = base64.b64encode(kit).decode()
    page = PAGE.read_text()
    page = once(page, r"const experiment = [^\n]*;", f"const experiment = {data};")
    page = once(page, r'const kit = "[a-zA-Z0-9+/=]*";', f'const kit = "{blob}";')
    for part in ("script", "style"):
        (body,) = re.findall(f"<{part}>(.*?)</{part}>", page, re.DOTALL)
        fingerprint = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        page = once(
            page,
            part + r"-src 'sha256-[A-Za-z0-9+/=]+'",
            f"{part}-src 'sha256-{fingerprint}'",
        )
    return page.encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--refresh", action="store_true")
    output = render()
    if cli.parse_args().refresh:
        need(PAGE.resolve() == PAGE)
        PAGE.write_bytes(output)
    need(output == PAGE.read_bytes())
    print(len(output), digest(output))
