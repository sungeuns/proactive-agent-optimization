"""Verify and replay the local buyer/merchant TCP measurement. No external destination."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median

from . import catch_renew_firstlook_cache as shared
from . import catch_renew_firstwire_trace as trace

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools/offerwatch_renew_firstwire.cpp"
PLAN = ROOT / "research/catch-renew-firstwire-plan.ko.md"
EXAMPLE = ROOT / "examples/firstwire.tsv"
OUT = ROOT / "results/catch-renew-firstwire.json"
INPUTS = {
    SOURCE: "57b3a2d2c4d82dcb3ae45307032e159ed69b4fbf17ecb3afa89dbde3fa86470a",
    PLAN: "a443cbb60c607303bf64c06a6a55c042885032deec8ef82492c1d5c89c9dc201",
    EXAMPLE: "8e00d34ed99a9be6bf0b8e97f14705b6e755de4295e44e5405ef37ee0377f227",
}
ORDERS = [
    "public cursor1 cursor5 shared hour poll5",
    "poll5 hour shared cursor5 cursor1 public",
    "shared poll5 public hour cursor1 cursor5",
]
FIELDS = [
    "sent",
    "returned",
    "requestFrames",
    "responseFrames",
    "requestWrites",
    "responseWrites",
    "products",
    "events",
    "rechecks",
    "begins",
    "ends",
    "eligible",
    "short",
    "long",
    "notRead",
    "different",
    "exhausted",
    "shopNs",
    "ingestNs",
    "processNs",
    "wallNs",
]
PIN = "cb47138bbe8098622f2172a304cc0ad406723ae5ecf78bde1c8aef42818810f0"


def need(value):
    if not value:
        raise ValueError("unexpected wire measurement")


def read(text, order):
    rows = []
    for line in text.splitlines():
        k, *values = line.split()
        need(len(values) == len(FIELDS))
        rows.append({"mode": k} | dict(zip(FIELDS, map(int, values), strict=True)))
    need([r["mode"] for r in rows] == order)
    return rows


def fingerprint(rows):
    return [{k: v for k, v in r.items() if not k.endswith("Ns")} for r in rows]


def summary(rows):
    baseline = trace.frozen()
    cache = shared.frozen()
    need([q["mode"] for q in rows] == " ".join(ORDERS).split())
    cal = {}
    for mode in ORDERS[0].split():
        subset = [q for q in rows if q["mode"] == mode]
        a = subset[0]
        need(fingerprint(subset) == fingerprint([a]) * 3)
        for r in subset:
            need(set(r) == set(FIELDS) | {"mode"})
            need(all(type(r[k]) is int and r[k] >= 0 for k in FIELDS))
            need(
                r["wallNs"] > 0
                and r["processNs"] >= r["shopNs"] + r["ingestNs"]
                and min(r["shopNs"], r["ingestNs"]) > 0
            )
        need(
            a["eligible"] == baseline["kinds"]["W"]
            and a["short"]
            <= a["long"]
            <= a["eligible"] - sum(a[k] for k in ("notRead", "different", "exhausted"))
        )
        need(
            a["begins"]
            == a["ends"]
            == (baseline["kinds"]["+"] if mode == "shared" else 0)
        )
        need(0 < a["requestWrites"] <= a["requestFrames"] <= a["requestWrites"] * 16)
        need(0 < a["responseWrites"] <= a["responseFrames"] <= a["responseWrites"] * 16)
        need(
            a["sent"]
            == a["requestFrames"] * 16 + 4 * (a["products"] + a["begins"] + a["ends"])
        )
        width = 8 if mode.startswith("cursor") else 4
        need(
            a["returned"]
            == a["responseFrames"] * 16 + 8 * a["products"] + width * a["events"]
        )
        if mode in ("poll5", "hour"):
            period = "300" if mode == "poll5" else "3600"
            need(a["events"] == a["rechecks"] == 0)
            need(
                a["requestFrames"]
                == a["responseFrames"]
                == cache["batch"][period]["hundred"]
            )
            need(a["products"] == cache["all"][period])
            need(
                [a["short"], a["long"]]
                == [cache["hits"][period + s] for s in ("Short", "Long")]
            )
        else:
            need(
                a["products"] == a["rechecks"] <= a["events"] <= baseline["kinds"]["D"]
            )
            if mode.startswith("cursor"):
                need(a["requestFrames"] == a["responseFrames"])
            else:
                need(
                    a["events"]
                    == (
                        baseline["pressure"]["broadcasts"]
                        if mode == "shared"
                        else baseline["kinds"]["D"]
                    )
                )
                need(
                    a["short"] == baseline["hits"]["signalShort"]
                    and a["long"] == baseline["hits"]["signalLong"]
                )
        cal[mode] = {
            "bytes": a["sent"] + a["returned"],
            "cpu_us": median(r["shopNs"] + r["ingestNs"] for r in subset) // 1000,
            "frames": a["requestFrames"] + a["responseFrames"],
            "short": a["short"],
            "long": a["long"],
        }
    for k in ("short", "long"):
        need(cal["cursor5"][k] == cal["poll5"][k] <= cal["cursor1"][k])
    return cal


def result(rows):
    return {
        "inputs": {str(p.relative_to(ROOT)): pin for p, pin in INPUTS.items()},
        "trace": trace.frozen()["sha256"],
        "compiler": "g++ 15.2.0 -O3 -std=c++17",
        "runs": rows,
        "calculator": summary(rows),
    }


def frozen():
    raw = OUT.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    for p, pin in INPUTS.items():
        need(hashlib.sha256(p.read_bytes()).hexdigest() == pin)
    doc = json.loads(raw)
    need(doc == result(doc["runs"]))
    return doc


def live(full):
    data = frozen()
    if full:
        need(hashlib.sha256(trace.TRACE.read_bytes()).hexdigest() == data["trace"])
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "local"
        subprocess.run(
            [
                "g++",
                "-O3",
                "-std=c++17",
                "-Wall",
                "-Wextra",
                "-Werror",
                str(SOURCE),
                "-o",
                str(exe),
            ],
            check=True,
        )
        small = ["poll5", "hour", "shared", "public", "cursor5", "cursor1"]
        demo = read(
            subprocess.check_output([str(exe), str(EXAMPLE), "900", *small], text=True),
            small,
        )
        need([r["short"] for r in demo] == [1, 0, 2, 2, 1, 2])
        need([r["sent"] + r["returned"] for r in demo] == [132, 44, 264, 212, 216, 644])
        if not full:
            return [x["short"] for x in demo]
        order = " ".join(ORDERS).split()
        rows = read(
            subprocess.check_output(
                [str(exe), str(trace.TRACE), str(trace.END - trace.T), *order],
                text=True,
            ),
            order,
        )
        need(fingerprint(rows) == fingerprint(data["runs"]))
        return summary(rows)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--small"], ["--local"]))
    print(
        json.dumps(
            frozen()["calculator"]
            if len(sys.argv) == 1
            else live(sys.argv[1] == "--local")
        )
    )
