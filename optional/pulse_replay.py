"""Replay exact Woo amounts against the publisher and the shipped extension's inspect()."""

import argparse
import copy
import hashlib
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from tools import board, pulse
from tools.sale_times import require

from . import board_replay as benchmark

OUT = benchmark.OUT.with_name("pulse-replay.json")
JS = Path(__file__).with_suffix(".cjs")
ZERO = 1800000000
CASES = (
    "sparse",
    "broad",
    "shipping",
    "churn",
    "lost_short",
    "lost_long",
    "dead",
    "stale",
)
WIDTHS = (1, 5, 20)


def sources():
    return benchmark.sources() | {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (JS, Path(__file__), Path(pulse.__file__), benchmark.OUT)
    }


def prepare():
    # Keep observations paired, align validity to the simulated hour. Never
    # claim a 59th-minute hit with only 60 seconds left to declaration expiry.
    phases = {}
    for key, value in benchmark.prepare().items():
        if key not in ("base", "sparse", "broad", "shipping"):
            continue
        for p in value["products"]:
            d = p["extensions"]["offerwatch-delivery"]
            d["until"] = ZERO + 7200
            if d["sale_from"]:
                d["sale_from"] = ZERO
            if d["sale_end"]:
                d["sale_end"] = ZERO + 7200
        for row in value["board"]["rows"]:
            row[-1] = ZERO + 7200
        phases[key] = {k: value[k] for k in ("board", "products", "carts")}
    # An unrelated above-limit change on one SKU every minute.
    alternative = phases["alternate"] = copy.deepcopy(phases["base"])
    p = alternative["products"][0]
    d = p["extensions"]["offerwatch-delivery"]
    d["unit"] += 1
    d["total"] += 1
    p["prices"]["price"] = str(d["unit"])
    alternative["carts"][p["id"]] += 1
    next(r for r in alternative["board"]["rows"] if r[0] == p["id"])[2] += 1
    return phases


def stage(case, t):
    if case.startswith("lost"):
        return "sparse" if 62 <= t and (case == "lost_long" or t < 242) else "base"
    if t >= 3538:
        return case if case in ("broad", "shipping") else "sparse"
    if case == "churn" and (t + 2) // 60 % 2:
        return "alternate"
    return "base"


def scenario(phases, case, *, changes=False, period=None, timeline=stage, tag=None):
    frames = []
    counts = Counter()

    def source(ids):
        require(ids == ",".join(map(str, range(10, 110))))
        counts["reads"] += 1
        return phases[key]["board"] | {"read": now}

    with (
        tempfile.TemporaryDirectory() as folder,
        patch.object(pulse.time, "time", lambda: now),
        patch.object(
            pulse.secrets, "token_hex", lambda n: tag(now) if tag else f"{now:032x}"
        ),
    ):
        private = Path(folder) / "private"
        public = Path(folder) / "public"
        private.mkdir(mode=0o700)
        public.mkdir()
        private_file = private / "pulse.json"
        pub = pulse.Publisher(private, public, source, changes=changes)
        if period:
            pub.period = period
        prev = None
        for t in range(0, 3600, pulse.INTERVAL):
            now = ZERO + t
            key = timeline(case, t)
            if prev is None or (key != prev and not case.startswith("lost")):
                private_file.write_bytes(
                    board.encode(
                        {
                            "version": "ow-pulse-1",
                            "tag": f"{now + 1:032x}",
                            "at": now,
                            "until": ZERO + 7200,
                            "ids": list(range(10, 110)),
                            "next": 0,
                        }
                    )
                )
                private_file.chmod(0o600)
                counts["hooks"] += 1
            prev = key
            if case != "dead" or t < 3500:
                counts[pub.tick()] += 1
            if t and t % 60 == 0:
                ping = json.loads((public / pulse.NAME).read_bytes())
                if case == "stale":
                    ping["at"] -= 6
                frames.append(
                    {
                        "t": now,
                        "pulse": ping,
                        "key": key,
                        "sheet": json.loads((public / board.NAME).read_bytes()),
                    }
                )
    counts["writes"] = counts["quiet"] + 5 * counts["reads"]
    return frames, dict(counts)


def measure():
    phases = prepare()
    counts = {}
    phases["scenarios"] = {}
    for case in CASES:
        phases["scenarios"][case], counts[case] = scenario(phases, case)
    proc = subprocess.run(
        ["node", JS],
        input=json.dumps(phases).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=180,
    )
    return {"source": sources(), "seller": counts, "results": json.loads(proc.stdout)}


def totals(report, case="sparse", width=1):
    seller = report["seller"][case]
    result = {}
    for mode, values in report["results"][case][str(width)].items():
        reads = {"direct": 0, "board": 360, "pulse": seller["reads"]}[mode]
        result[mode] = values | {
            "dynamic": values["api"] + 200 + reads,
            "client": values["static"] + values["pulses"] + values["api"] + 200,
            "publisher": reads,
        }
    return result


def verify(data):
    require(
        data["source"] == sources()
        and tuple(data["results"]) == tuple(data["seller"]) == CASES
    )
    previous = json.loads(benchmark.OUT.read_bytes())
    for case in CASES:
        counts = data["seller"][case]
        require(counts["reads"] == counts["refresh"] + counts.get("audit", 0))
        require(counts["quiet"] + counts["reads"] == (1750 if case == "dead" else 1800))
        require(counts["writes"] == counts["quiet"] + counts["reads"] * 5)
        require(
            counts["reads"]
            == (
                60
                if case == "churn"
                else 12
                if case.startswith("lost") or case == "dead"
                else 13
            )
        )
        for width in WIDTHS if case == "sparse" else (1,):
            rows = totals(data, case, width)
            target = width * {"broad": 31, "shipping": 62}.get(case, 2)
            for key, r in rows.items():
                require(all(type(i) is int and i >= 0 for i in r.values()))
                require(
                    r["hits"] + r["missed"] == target
                    and r["wrong"] == r["unknown"] == 0
                )
                require(
                    r["missed"]
                    == (target if key == "pulse" and case == "lost_short" else 0)
                )
                lag = case == "lost_long" and key == "pulse"
                require(
                    r["delay"] == (180 if lag else 0) and r["late"] == (2 if lag else 0)
                )
                require(r["pulses"] == (5900 - r["skipped"] if key == "pulse" else 0))
                if case in ("sparse", "broad", "shipping") and key != "pulse":
                    expected = benchmark.hour(previous, width, case)[key]
                    require(
                        all(
                            r[k] == expected[k]
                            for k in (
                                "api",
                                "dynamic",
                                "bytes",
                                "screened",
                                "client",
                                "productRows",
                                "hits",
                            )
                        )
                    )
            p = rows["pulse"]
            if case in ("sparse", "broad", "shipping"):
                require(
                    p["static"] == 200
                    and p["reused"] == 5700
                    and p["api"] == rows["board"]["api"]
                )
            if case == "churn":
                require(p["static"] == 5900 and p["reused"] == 0)
            if case == "stale":
                require(p["api"] == rows["direct"]["api"] and p["static"] == 0)
            if case == "dead":
                require(p["api"] == 102 and p["static"] == 100)
    return {case: totals(data, case)["pulse"]["dynamic"] for case in CASES}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = measure() if args.measure else json.loads(OUT.read_bytes())
    if args.measure:
        (benchmark.ROOT / "artifacts/pulse-replay-pending.json").write_text(
            json.dumps(report)
        )
    print(verify(report))
    if args.measure:
        OUT.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    for w in WIDTHS:
        print(w, totals(report, width=w)["pulse"])
