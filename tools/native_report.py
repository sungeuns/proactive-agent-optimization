"""Refresh the local Korean evidence viewer using the published virtual run."""

import argparse
import base64
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs" / "native.ko.html"


def records():
    data = json.loads((ROOT / "results/native-calendar.json").read_bytes())
    rows = []
    for b in data["blocks"]:
        for c in b["cases"]:
            if not c["evidence"]["coverage"] or c["evidence"]["flags"]:
                raise ValueError("Revisit the narrative and show incomplete evidence")
            br = c["evidence"]["brackets"]
            row = {
                k: b[k]
                for k in (
                    "block",
                    "announced",
                    "activated",
                    "deadline",
                    "lag",
                    "offset",
                )
            }
            row.update(
                {
                    k: c[k]
                    for k in ("arm", "reader", "read", "due", "revision", "scheduled")
                }
            )
            row.update(
                ack=c.get("accepted"),
                after=br[0]["after"] if br else None,
                by=br[0]["by"] if br else None,
                last=br[0]["last"] if br else None,
            )
            rows.append(row)
    return rows


def rates():
    sweep = json.loads((ROOT / "results/native-phase-calendar.json").read_bytes())
    out = []
    for reader in ("limited", "strong"):
        summary = sweep["paired"][reader]["summary"]
        for arm in "AB":
            counts = summary["arms"][arm]["single_timely"]
            if counts["unknown"] or summary["eligible_pairs"] != 32:
                raise ValueError("Revisit the mixture assumptions")
            out.append(counts["hit"])
    return out


def render(content):
    content, n = re.subn(
        r"^const rates = .*;$",
        "const rates = " + json.dumps(rates()) + ";",
        content,
        flags=re.MULTILINE,
    )
    if n != 1:
        raise ValueError("Expected one rate vector")
    data = json.dumps(records(), separators=(",", ":"), sort_keys=True).replace(
        "<", r"\u003c"
    )
    content, n = re.subn(
        r"^const rows = .*;$",
        lambda _: "const rows = " + data + ";",
        content,
        flags=re.MULTILINE,
    )
    if n != 1:
        raise ValueError("Expected one data block")
    for tag in ("script", "style"):
        (body,) = re.findall(f"<{tag}>(.*?)</{tag}>", content, flags=re.DOTALL)
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        content, n = re.subn(
            tag + r"-src 'sha256-[^']+'", f"{tag}-src 'sha256-{digest}'", content
        )
        if n != 1:
            raise ValueError("Missing local content policy")
    return content


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    source = REPORT.read_text(encoding="utf8")
    output = render(source)
    if args.check:
        if source != output:
            raise SystemExit("Update the native report with tools/native_report.py")
    else:
        REPORT.write_text(output, encoding="utf8")
