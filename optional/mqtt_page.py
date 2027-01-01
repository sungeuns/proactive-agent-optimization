"""Embed verified measurements and the small Python / Node-RED lab offline."""

import json

from tools import mqtt_kit

from . import mqtt_evidence, mqtt_group
from .mqtt_panel import ROOT
from .perk_page import fill
from .sub_page import attach
from .woo import quote_audit, quote_groups, quote_native_groups

PAGE = ROOT / "docs/mqtt.ko.html"
SAMPLE = ROOT / "examples/mqtt/measured.json"


def evidence():
    data = {"batch": mqtt_group.rows(), "wire": quote_audit.costs(), "private": {}}
    native = quote_native_groups.verify(
        json.loads(quote_native_groups.OUT.read_bytes())
    )
    for label, target in (
        ("base", quote_groups.RESULT),
        ("compact", quote_groups.SECOND),
    ):
        measured = json.loads(target.read_bytes())
        records = quote_groups.verify(measured, label == "compact")
        rows = [row[:7] for row in records + native]
        for key in (*quote_groups.ARMS, "native_all", "native_scope"):
            matches = [r for r in rows if r[1] == key and r[0] != "overall"]
            if len(matches) != 4:
                raise ValueError("Missing cohort")
            rows.append(
                ["overall", key, *(sum(v[k] for v in matches) for k in range(2, 7))]
            )
        data["private"][label] = rows
    raw = json.loads(mqtt_group.RESULT.read_bytes())
    for r, trace in zip(data["batch"], raw, strict=True):
        r["marks"] = [
            "ok"
            if i in trace["shortlist"]
            else "off"
            if trace["messages"][0 if r["mode"] == "local" else i]
            else ""
            for i in range(r["size"])
        ]
    for key, fix in (("base", False), ("extra", True)):
        rows = mqtt_evidence.load(fix)
        data[key] = {
            "total": sum(r["eligible"] for r in rows),
            "methods": mqtt_evidence.summary(rows),
            "events": [
                {
                    "release": r["release"],
                    "kind": r["kind"],
                    "eligible": r["eligible"],
                    "display": {
                        k: [v["confirmed"], v["unknown"], v["checks"], v["delay"]]
                        for k, v in r["by"].items()
                    },
                }
                for r in rows
            ],
        }
    return data


def page():
    return attach(fill(PAGE.read_text(), "data", SAMPLE), mqtt_kit.package())


if __name__ == "__main__":
    SAMPLE.parent.mkdir(exist_ok=True)
    SAMPLE.write_text(json.dumps(evidence(), separators=(",", ":")) + "\n")
    PAGE.write_text(page())
