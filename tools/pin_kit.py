"""Embed the allowlisted pilot extension in a fully local ZIP generator."""

import argparse
import base64
import json
import re
from pathlib import Path

from . import card_kit, delivery_check, pack_woo

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/pin.ko.html"
SRC = ROOT / "examples/pin-extension"
FILES = ("worker.js", "proof.js", "popup.css", "popup.js", "popup.html")


def examples():
    """Expose only integer amounts and verdicts for two synthetic test locations."""
    case = json.loads((ROOT / "results/parcel-audit.json").read_bytes())["tests"][
        "at_budget"
    ]
    result = []
    for row in (case, case["later"]):
        offer = row["product"][0]["extensions"]["offerwatch-delivery"]
        samples = [
            {
                "total": int(cart["totals"]["total_price"]),
                "agrees": delivery_check.verdict(
                    row["product"], cart, row["marker"], row["at"]
                )
                == "sample_matches",
            }
            for cart in row["sample"]
        ]
        if type(offer["total"]) is not int or len(samples) != 2:
            raise ValueError("Check the two guest cart observations")
        result.append({"offered": offer["total"], "samples": samples})
    return json.dumps(result, separators=(",", ":"))


def costs():
    """Only expose totals for the single-item cohorts, never raw shopper data."""
    replay = json.loads((ROOT / "results/board-replay.json").read_bytes())["results"]
    raw = json.loads((ROOT / "results/board-woo.json").read_bytes())["phases"]
    result = {}
    for key in ("base", "sparse", "broad", "shipping"):
        scans = raw[key]["scans"]
        if {x[4] for x in scans["include1"]["calls"]} != {28} or scans["include100"][
            "calls"
        ][0][4] != 721:
            raise ValueError("Check SQL weights")
        arms = replay[key]["1"]
        pair = [arms[name] for name in ("direct", "board")]
        if any(
            p["hits"] != pair[0]["hits"]
            or p["wrongAmount"]
            or p["missed"]
            or p["false"]
            for p in pair
        ):
            raise ValueError("Check eligible products")
        result[key] = [[r["api"], r["bytes"], r["hits"]] for r in pair]
    return json.dumps(result, separators=(",", ":"))


def signals():
    data = json.loads((ROOT / "results/pulse-replay.json").read_bytes())
    summary = {}
    for name, sub in data["results"].items():
        reads = data["seller"][name]["reads"]
        for width, arms in sub.items():
            rows = []
            for mode, extra in (("direct", 0), ("board", 360), ("pulse", reads)):
                arm = arms[mode]
                if (
                    arm["wrong"]
                    or arm["unknown"]
                    or arm["hits"] + arm["missed"] != arms["direct"]["hits"]
                ):
                    raise ValueError("Unexpected replay outcome")
                rows.append(
                    [
                        arm["hits"],
                        200 + arm["api"] + extra,
                        200 + arm["api"] + arm["static"] + arm["pulses"],
                        arm["bytes"],
                        extra,
                        arm["delay"],
                    ]
                )
            summary[name + width] = rows
    return json.dumps(summary, separators=(",", ":"))


def trail():
    data = json.loads((ROOT / "results/trail-replay.json").read_bytes())
    cases = {}
    for key, widths in data["results"].items():
        for width, arms in widths.items():
            row = cases[key + width] = {}
            for mode in ("direct", "old", "frequent", "changes"):
                r = arms[mode]
                if (
                    r["wrong"]
                    or r["unknown"]
                    or r["hits"] + r["missed"] != arms["direct"]["hits"]
                ):
                    raise ValueError("Check change list result")
                reads = data["counts"][key][mode]
                row[mode] = {
                    k: r[k] for k in ("bytes", "compressed", "hits", "static")
                } | {
                    "builds": reads,
                    "dynamic": 200 + r["api"] + reads,
                    "client": 200 + r["api"] + r["static"] + r["pulses"],
                }
    return json.dumps(
        {
            "cases": cases,
            "phase": data["phase"],
            "single": data["without_via"]["static"],
        },
        separators=(",", ":"),
    )


def build():
    payload = {}
    for name in FILES:
        path = SRC / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("Missing plain add-on source")
        payload[name] = base64.b64encode(path.read_bytes()).decode()
    blob = json.dumps(payload, separators=(",", ":"))
    current = PAGE.read_text(encoding="utf-8")
    page, n = re.subn(
        r'(<script type="application/json" id="files">).*?(</script>)',
        lambda m: m[1] + blob + m[2],
        current,
    )
    if n != 1 or PAGE.resolve() != PAGE:
        raise ValueError("Check extension template")
    plugin = base64.b64encode(pack_woo.delivery_package()).decode()
    page, n = re.subn(
        r'(<script type="application/octet-stream" id="plugin">).*?(</script>)',
        lambda m: m[1] + plugin + m[2],
        page,
    )
    if n != 1:
        raise ValueError("Check merchant package")
    page, n = re.subn(
        r'(<script type="application/json" id="audit">).*?(</script>)',
        lambda m: m[1] + examples() + m[2],
        page,
    )
    if n != 1:
        raise ValueError("Check guest cart example")
    page, n = re.subn(
        r'(<script type="application/json" id="costs">).*?(</script>)',
        lambda m: m[1] + costs() + m[2],
        page,
    )
    if n != 1:
        raise ValueError("Check board model")
    for name, data in (
        ("signalDemo", signals()),
        ("trailDemo", trail()),
        ("pulsePlugin", base64.b64encode(pack_woo.pulse_package()).decode()),
        ("pulseTool", base64.b64encode(card_kit.package()).decode()),
    ):
        page, n = re.subn(
            r'(<script type="application/(?:json|octet-stream)" id="'
            + name
            + r'">).*?(</script>)',
            lambda m, data=data: m[1] + data + m[2],
            page,
        )
        if n != 1:
            raise ValueError("Check pulse trial data")
    return page


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    content = build()
    if cli.parse_args().check:
        if PAGE.read_text(encoding="utf-8") != content:
            raise SystemExit("Stale embedded extension")
    else:
        PAGE.write_text(content, encoding="utf-8")
