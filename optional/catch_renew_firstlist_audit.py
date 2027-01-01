"""Validate the extra cost of onboarding and audits for one shared schedule."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstlist_audit_replay as model
from . import catch_renew_firstlist_cost as cost

need = cost.need
RESULT = cost.ROOT / "results/catch-renew-firstlist-audit.json"
PIN = "cbe3bfc765cbae837a135162b9b0c6eda9134b48f18609bf598a74ba8d33c42a"


def validate(data):
    baseline = cost.frozen()["model"]["300"]["pooled"]
    need(set(data) == {"none", "list", "both"})
    for fault, doc in data.items():
        a = doc["audit"]
        need(a["changes"] == 37929 and a["initial"] == 357746)
        need(a.get("dropped", 0) == (0 if fault == "none" else a["changes"] // 10))
        need(bool(a["mismatchedGroups"]) == (fault == "list"))
        m = doc["methods"]
        need(set(m) == set(model.METHODS))
        for key, row in m.items():
            need(
                row["requests"]
                == row["signalRequests"] + row["pageRequests"] + row["priceRequests"]
            )
            need(
                row["signalRequests"]
                == 41760 + (3480 if key in ("backup", "counts") else 0)
            )
            for size in (32, 256, 1024):
                need(
                    row[f"bytesAt{size}"]
                    == row["requests"] * size
                    + row["productReads"] * 12
                    + row["markerAndPageBytes"]
                )
            for label, ceiling in (("short", 97769), ("long", 104222)):
                total = row[label + "First"] + row[label + "Later"]
                need(0 < total <= ceiling)
                if fault == "none":
                    need(row[label + "First"] == ceiling)
                if key == "counts":
                    if fault == "list":
                        need(
                            total
                            == m["hour"][label + "First"] + m["hour"][label + "Later"]
                        )
                    elif fault == "both":
                        need(total == m["head"][label + "First"])
        if fault == "none":
            for name, prev in (("buckets", "mod64"), ("head", "headPages")):
                before = baseline[prev]["productReads"]
                need(before <= m[name]["productReads"] <= before + a["initial"])
            need(m["counts"]["productReads"] == m["head"]["productReads"])
            need(m["counts"]["bytesAt32"] * 10 < m["buckets"]["bytesAt32"])
            need(m["hour"]["productReads"] > m["buckets"]["productReads"])
    return data


def check():
    root = cost.ROOT
    for path, digest in (
        (RESULT, PIN),
        (
            Path(model.__file__),
            "ed03fd9d6b610d7dc8ea5a536ba3185181a9ddec3691a8cc57363ae3628efe66",
        ),
        (
            root / "research/catch-renew-firstlist-audit-plan.ko.md",
            "5da37db7878c5688884194f868d77e20969b731310a27a097e211bf909cfaaf1",
        ),
    ):
        need(sha256(path.read_bytes()).hexdigest() == digest)
    return validate(json.loads(RESULT.read_bytes()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true")
    args = parser.parse_args()
    data = check()
    if args.local:
        p = cost.prior.sim
        events = p.cosmetics(p.source.TRACE)[0]
        for fault, row in data.items():
            need(model.simulate(events, fault, p.END // 300) == row)
    for k in ("none", "list", "both"):
        row = data[k]["methods"]["counts"]
        print(
            k,
            row["productReads"],
            row["requests"],
            row["shortFirst"] + row["shortLater"],
        )


if __name__ == "__main__":
    main()
