"""Build the portable 24-decision cart replay from checked virtual-screen evidence."""

import argparse
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from . import lantern_latch_pulse_gap_window_overlap_shop as audit
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

run = audit.run
KIT = ROOT / "artifacts/OfferWatch-Trail-Check.zip"
BASE = ROOT / "tools" / run.STEM.replace("-", "_")
ARM = "trail_mcp"


def vectors(doc, report):
    challenge, expected, examples = [], [], {}
    for row in doc["cases"]:
        config = row["config"]
        visits, answers = [], []
        for i in (1, 2, 3, 5):
            step = row["steps"][i]
            visit = step["visit"]
            log = visit["readers"][ARM][1]
            packet = visit["public"][1]["body"][ARM]
            at = step["edit"][1]["at"] // 1000
            record = {"at": at, "packet": packet, "clocks": [a for a, _ in log["log"]]}
            visits.append(record)
            if i in (3, 5):
                decision = visit["decisions"][ARM]
                record["check"] = {
                    "quote": visit["carts"][run.SKU][1],
                    "sku": config["sku"],
                    "cap": config["cap"],
                    "observed": at,
                    "sale": step["edit"][1]["until"],
                    "firm": visit["firm"],
                    "now": decision["at"],
                    "consent": visit["consent"],
                }
                answers.append(
                    {
                        "over_at": (log["ticket"] or {}).get("over_at"),
                        "status": decision["status"],
                        "again": log["log"][3][1]["status"] == "review",
                    }
                )
        challenge.append({"config": config, "visits": visits})
        expected.append(answers)
        name = row["case"]
        info = visits[-1]["check"]
        quote = info["quote"]
        examples[name] = {
            "path": [s["carts"][run.SKU][1]["total"] for s in row["steps"][1:]],
            "cart": quote["total"],
            "fee": quote["fee"],
            "age": info["now"] - quote["at"],
            "left": info["sale"] - info["now"],
            "methods": report["cases"][name],
        }
    need(len(challenge) == 12 and sum(map(len, expected)) == 24)
    return challenge, expected, examples


def build():
    doc = audit.read()
    challenge, expected, examples = vectors(doc, audit.grade(doc))
    files = {
        "START.ko.md": (ROOT / "pilot" / (run.STEM + ".ko.md")).read_bytes(),
        "check.py": BASE.with_name(BASE.name + "_check.py").read_bytes(),
        "gate.py": run.SCRIPT.with_name(run.SCRIPT.stem + "_gate.py").read_bytes(),
        "challenge.json": canonical(challenge),
        "expected.json": canonical(expected),
    }
    with zipfile.ZipFile(io.BytesIO(run.kit.build())) as z:
        for name in ("watch.py", "merchant.py"):
            files[name] = z.read("agent/" + name)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, raw in sorted(files.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100600 << 16
            z.writestr(entry, raw)
    return data.getvalue(), examples


def verify(raw):
    success = {"passed": 24, "total": 24, "failed": [], "sent": False}
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(raw)) as z:
        z.extractall(tmp)

        def invoke(*args, code=0):
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-S", "check.py", *args],
                check=False,
                capture_output=True,
                cwd=tmp,
                timeout=15,
            )
            need(result.returncode == code and not result.stderr)
            return json.loads(result.stdout)

        exact(invoke(), success)
        answers = invoke("--sample")
        exact(answers, json.loads((Path(tmp) / "expected.json").read_bytes()))
        dest = Path(tmp) / "trial.json"
        dest.write_bytes(canonical(answers))
        exact(invoke(dest.name), success)
        answers[1][1]["again"] = True
        answers[9][1]["status"] = "ready"
        dest.write_bytes(canonical(answers))
        exact(
            invoke(dest.name, code=1),
            success | {"failed": [[2, 2], [10, 2]], "passed": 22},
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    raw, _ = build()
    verify(raw)
    need(KIT.resolve() == KIT)
    if args.build:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
    if KIT.exists():
        need(KIT.read_bytes() == raw)
    print(KIT.name, len(raw), digest(raw))
