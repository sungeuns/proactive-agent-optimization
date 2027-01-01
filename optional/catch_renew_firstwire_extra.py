"""Extra attempts with an unrelated catalog and a 150-second poll cadence."""

import json
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstwire as wire

SOURCE = wire.ROOT / "optional/catch_renew_firstwire_extra.cpp"
SOURCE_PIN = "75c0eb835e170f14cffa920d66bc9e17791502cb494ea47a932ac37e877d3bf8"
OUT = wire.ROOT / "results/catch-renew-firstwire-extra.json"
PIN = "b15af91cc8ac511fedbb89c51c23bd0c4e0ddeeccb10a882d335e7135c76b82a"
MODES = ["cursor150s"] + [
    when + "-" + k
    for when in ("clustered", "dispersed")
    for k in ("cursor5", "public", "shared")
]


def parse(text):
    lines = text.splitlines()
    times = []
    for line in lines[:3]:
        tag, seconds, cost = line.split()
        wire.need(tag == "floor" and int(seconds) == 2102240 and int(cost) > 0)
        times.append(int(cost))
    return {
        "brackets": 2102240,
        "floorNs": times,
        "runs": wire.read("\n".join(lines[3:]), MODES),
    }


def summarize(data):
    samples = wire.frozen()
    original = samples["calculator"]
    table = {}
    for row in data["runs"]:
        mode = row["mode"]
        k = mode.split("-")[-1]
        direct = row["sent"] + row["returned"]
        wire.need(row["eligible"] == 104517)
        wire.need(
            row["sent"]
            == 16 * row["requestFrames"]
            + 4 * (row["products"] + row["begins"] + row["ends"])
        )
        wire.need(
            row["returned"]
            == 16 * row["responseFrames"]
            + 8 * row["products"]
            + (8 if k.startswith("cursor") else 4) * row["events"]
        )
        if k == "cursor150s":
            wire.need((row["short"], row["long"]) == (98355, 104299))
        else:
            wire.need(all(row[m] == original[k][m] for m in ("short", "long")))
            if k == "shared":
                wire.need(direct == original[k]["bytes"])
            if k == "public":
                wire.need(row["events"] == 2010102)
        table[mode] = direct
    wire.need(
        table["clustered-public"]
        < original["shared"]["bytes"]
        < table["dispersed-public"]
    )
    wire.need(table["dispersed-public"] - original["public"]["bytes"] == 1990200 * 20)
    return table


def frozen():
    raw = OUT.read_bytes()
    wire.need(
        sha256(raw).hexdigest() == PIN
        and sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_PIN
    )
    data = json.loads(raw)
    summarize(data)
    return data


if __name__ == "__main__":
    wire.need(sys.argv[1:] in ([], ["--local"]))
    data = frozen()
    if sys.argv[1:]:
        wire.need(
            sha256(wire.trace.TRACE.read_bytes()).hexdigest()
            == wire.trace.frozen()["sha256"]
        )
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "replay"
            subprocess.run(
                ["g++", "-std=c++17", "-O3", str(SOURCE), "-o", str(exe)], check=True
            )
            other = parse(
                subprocess.check_output([str(exe), str(wire.trace.TRACE)], text=True)
            )
            wire.need(wire.fingerprint(other["runs"]) == wire.fingerprint(data["runs"]))
    print(json.dumps(summarize(data)))
