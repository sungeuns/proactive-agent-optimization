"""Paired length, recovery and cost controls for a shared public change list."""

import argparse
import copy
import hashlib
import json
import subprocess
from pathlib import Path

from tools import pulse
from tools.sale_times import require

from . import pulse_replay as old

OUT = old.OUT.with_name("trail-replay.json")
JS = Path(__file__).with_suffix(".cjs")
CASES = (
    "sparse",
    "churn",
    "wave4",
    "wave5",
    "wave16",
    "wave17",
    "rush",
    "storm",
    "broad",
    "shipping",
    "lost_short",
    "lost_long",
    "dead",
    "stale",
)
ARMS = ("direct", "board", "old", "frequent", "changes")


def sources():
    return old.sources() | {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (Path(__file__), JS, old.OUT, Path(pulse.publish_board.__file__))
    }


def prepare():
    phases = old.prepare()
    for count in (4, 5, 16, 17):
        values = phases["wave" + str(count)] = copy.deepcopy(phases["base"])
        for p in values["products"][:count]:
            d = p["extensions"]["offerwatch-delivery"]
            d["unit"] += 1
            d["total"] += 1
            p["prices"]["price"] = str(d["unit"])
            values["carts"][p["id"]] += 1
            next(r for r in values["board"]["rows"] if r[0] == p["id"])[2] += 1
    return phases


def stage(case, t):
    if t < 3538:
        if case.startswith("wave"):
            return case if (t + 2) // 60 % 2 else "base"
        if case == "storm":
            return "alternate" if (t + 2) // 20 % 2 else "base"
        if case == "rush":
            return "alternate" if (t + 2) // 30 % 2 else "base"
    return old.stage(case, t)


def tags(t):
    # High-entropy-looking fixed placeholders to avoid compressing 24 leading zeros.
    return hashlib.sha256(f"lab-replay-{t}".encode()).hexdigest()[:32]


def exposure(duration, audit, elapsed=1):
    """Integer-second phase grid, missing hook, one poll/min, no prior knowledge of end."""
    distances = []
    for wait in range(1, audit + 1):
        for first in range(1, 61):
            due = first
            while due < wait:
                due += 60
            distances.append(due + elapsed)
    return {
        "cases": len(distances),
        "visible": sum(d < duration for d in distances),
        "margin": sum(d <= duration - 60 for d in distances),
        "worst": max(distances),
    }


def grid():
    return {
        str(length): {str(a): exposure(length, a) for a in (1, 60, 90, 120, 300)}
        for length in (60, 90, 120, 150, 180, 240, 360)
    }


def measure():
    phases = prepare()
    runs = phases["scenarios"] = {}
    counts = {}
    for case in CASES:
        runs[case] = {}
        counts[case] = {"direct": 0, "board": 360}
        for name in ("old", "frequent", "changes"):
            frames, n = old.scenario(
                phases,
                case,
                changes=name == "changes",
                period=90 if name == "frequent" else None,
                timeline=stage,
                tag=tags,
            )
            runs[case][name] = frames
            counts[case][name] = n["reads"]
        for fast, updated in zip(
            runs[case]["frequent"], runs[case]["changes"], strict=True
        ):
            require(fast["sheet"] == updated["sheet"])
            require(
                all(
                    fast["pulse"][k] == updated["pulse"][k]
                    for k in ("origin", "read", "at", "tag")
                )
            )
    js = subprocess.run(
        ["node", JS],
        input=json.dumps(phases).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=300,
    )
    results = json.loads(js.stdout)
    without_via = results.pop("without_via")
    return {
        "source": sources(),
        "without_via": without_via,
        "counts": counts,
        "results": results,
        "phase": grid(),
    }


def summary(report, case, width=1):
    rows = {}
    for arm, r in report["results"][case][str(width)].items():
        builds = report["counts"][case][arm]
        rows[arm] = r | {
            "dynamic": 200 + builds + r["api"],
            "client": 200 + r["pulses"] + r["static"] + r["api"],
            "builds": builds,
        }
        if width == 1:
            extra = int(arm in ("old", "frequent", "changes"))
            rows[arm]["sql"] = builds * (759 + extra) + r["api"] * (66 + extra)
    return rows


def verify(report):
    require(report["source"] == sources() and report["phase"] == grid())
    reference = json.loads(old.OUT.read_bytes())
    require(tuple(report["results"]) == tuple(report["counts"]) == CASES)
    for case in CASES:
        counts = report["counts"][case]
        require(
            counts["direct"] == 0
            and counts["board"] == 360
            and counts["frequent"] == counts["changes"]
        )
        widths = (1, 5, 20) if case == "churn" else (1,)
        require(list(report["results"][case]) == list(map(str, widths)))
        for width in widths:
            arms = summary(report, case, width)
            require(tuple(arms) == ARMS)
            for name, r in arms.items():
                require(all(type(i) is int and i >= 0 for i in r.values()))
                require(
                    r["unknown"] == r["wrong"] == 0
                    and 0 < r["compressed"] <= r["bytes"]
                )
                target = width * {"broad": 31, "shipping": 62}.get(case, 2)
                require(r["hits"] + r["missed"] == target)
                require(
                    r["missed"]
                    == (target if case == "lost_short" and name == "old" else 0)
                )
                require(
                    r["delay"] == (180 if case == "lost_long" and name == "old" else 0)
                )
                if (
                    case in old.CASES
                    and width == 1
                    and name in ("direct", "board", "old")
                ):
                    prev = old.totals(reference, case)[
                        "pulse" if name == "old" else name
                    ]
                    require(
                        all(
                            r["builds" if k == "publisher" else k] == value
                            for k, value in prev.items()
                        )
                    )
            now = arms["changes"]
            control = arms["frequent"]
            require(
                all(
                    now[k] == control[k]
                    for k in ("hits", "missed", "late", "api", "sql", "builds")
                    if k in now
                )
            )
            if case in ("churn", "wave4", "wave5", "wave16"):
                require(now["static"] == 100 and control["static"] == 5900)
            if case == "rush":
                require(
                    now["static"] == 100 and report["without_via"]["static"] == 5900
                )
            if case in ("storm", "wave17"):
                require(now["static"] >= 5800)
    return {
        case: [
            (r["dynamic"], r["static"], r["bytes"], r["compressed"])
            for r in summary(report, case).values()
        ]
        for case in CASES
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = measure() if args.measure else json.loads(OUT.read_bytes())
    if args.measure:
        (old.benchmark.ROOT / "artifacts/trail-replay-pending.json").write_text(
            json.dumps(report)
        )
    print(verify(report))
    if args.measure:
        OUT.write_text(json.dumps(report, separators=(",", ":")) + "\n")
