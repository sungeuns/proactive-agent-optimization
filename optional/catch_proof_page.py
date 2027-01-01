"""Build or verify the standalone seller exercise from the same modules as Node."""

import base64
import hashlib
import json
import sys
from pathlib import Path

from . import catch_proof_age

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
PAGE = ROOT / "docs/catch-proof.ko.html"
MODULES = (
    "twin",
    "patience",
    "catch-proof-naver",
    "catch-proof",
    "catch-proof-clock",
    "catch-proof-view",
)


def page():
    template = (TOOLS / "catch-proof.html").read_text(encoding="utf-8")
    if template.count("@HASH@") != 1 or template.count("@SCRIPT@") != 1:
        raise ValueError("Missing page marker")
    prefix, suffix = template.split("@SCRIPT@")
    trials = {}
    for hours, panel in catch_proof_age.read()["hours"].items():
        for n, budget in panel["budgets"].items():
            for cap, cases in budget["caps"].items():
                trials[f"{hours}/{n}/{cap}"] = [
                    [cases[arm][key] for key in ("tp", "fp", "fn", "tn")]
                    for arm in ("file", "changed", "previous", "conservative", "delta")
                ]
    if len(trials) != 16:
        raise ValueError("Missing age trial")
    js = "\n".join(
        (TOOLS / f"{name}.js").read_text(encoding="utf-8") for name in MODULES
    )
    js = (
        "const observedTrials = "
        + json.dumps(trials, separators=(",", ":"))
        + ";\n"
        + js
    )
    if "</script" in js.lower():
        raise ValueError("Unsafe script delimiter")
    source = prefix.split("<script>")[1] + js + suffix.split("</script>")[0]
    digest = base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()
    return (prefix.replace("@HASH@", digest) + js + suffix).encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        PAGE.write_bytes(page())
    if sys.argv[1:] not in ([], ["--write"]) or PAGE.read_bytes() != page():
        raise SystemExit("Rebuild with python3 -B -m optional.catch_proof_page --write")
    print("Verified standalone price replay and inline source hash")
