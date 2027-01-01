"""Follow-up on disputes. Computes decisions only, not notification delivery."""

import json
import sys
from hashlib import sha256
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_stitch as stitch
from tools import offerwatch_renew_stitch_agreement as guarded

from . import catch_renew_stitch_cases as plan
from .catch_renew_dispatch import need

a = stitch.a
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-stitch-agreement.json"
PLAN = ROOT / "research/catch-renew-stitch-agreement-plan.ko.md"
PIN = "e7519f0e0cc18d10c4ccd1bd367d900e63c73a1770ba2a0766c433c4c21eadb3"
OPTIONS = ("single", "union", "vote", "guard")
H, L = 105000, 100000


def count_variants():
    """Exact one-day corruptions and missing quotes in all two-price weeks."""
    groups = ("intact", "honestPresent", "noHonest", "twoAgainstOne", "twoAgainstGap")
    counts = {k: {m: [0, 0, 0, 0] for m in OPTIONS} for k in groups}
    for week in product((L, H), repeat=7):
        truth = week[-1] == H and week.count(H) >= 5
        for i, column in product(range(7), product((None, L, H), repeat=3)):
            value = week[i]
            bad = column.count(H if value == L else L)
            true = column.count(value)
            labels = ["honestPresent" if true else "noHonest"]
            if true == 3:
                labels.append("intact")
            if bad == 2:
                labels.append("twoAgainstOne" if true else "twoAgainstGap")
            rows = [[*week[:i], p, *week[i + 1 :]] for p in column]
            for m in OPTIONS:
                values = (
                    guarded.consistent(rows) if m == "guard" else stitch.choose(rows, m)
                )
                selected = values[-1] == H and values.count(H) >= 5
                for name in labels:
                    counts[name][m][(0 if truth else 2) + (0 if selected else 1)] += 1
    need(
        sum(counts["honestPresent"]["vote"]) + sum(counts["noHonest"]["vote"])
        == 128 * 7 * 27
    )
    need(not counts["honestPresent"]["guard"][2])
    return counts


def cases():
    results = []
    for scene, sku in [*plan.CASES, ("no_dissent", "RP-01")]:
        origin = "wrong_ab" if scene == "no_dissent" else scene
        history = [100000 + x for x in plan.FEES[origin]]
        current = 1800000000000
        body, archives = plan.inputs(
            origin, sku, history, [history] * 3, current, current + 4000, "html", "vote"
        )
        key = ["Demo", sku, plan.ZONE]
        if scene == "no_dissent":
            absent = history.copy()
            absent[1] = None
            archives[2] = a.history(key, absent, current // a.DAY, compact=False)
        decision = {}
        for label in OPTIONS:
            summary = (
                guarded.combine(body, archives)
                if label == "guard"
                else stitch.combine(body, archives, label)
            )
            verdict = a.compare(
                a.decode(body),
                a.archive(summary),
                key,
                L,
                5000,
                consent=scene != "withdraw",
                final=L + int(scene == "late"),
            )
            decision[label] = "pending" if scene == "retract" else verdict
        truth = (
            history[-1] > L
            and sum(x >= H for x in history) >= 5
            and scene not in ("withdraw", "late", "retract")
        )
        results.append({"scene": scene, "eligible": truth, "decisions": decision})
    return results


def payload():
    return {
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "cases": cases(),
        "counts": count_variants(),
        "order": ["correct", "miss", "false", "quiet"],
    }


def main():
    d = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(d, indent=2) + "\n")
        print(sha256(OUT.read_bytes()).hexdigest())
    raw = OUT.read_bytes()
    if sys.argv[1:] != ["--write"]:
        need(sha256(raw).hexdigest() == PIN)
    need(d == json.loads(raw))
    print("one-day disagreements", 128 * 7 * 27)


if __name__ == "__main__":
    main()
