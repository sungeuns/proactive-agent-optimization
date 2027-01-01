"""Check observed receipt order independently from the date hint selection code."""

import json
import sys

from . import catch_renew_usual as study
from . import catch_renew_usual_guard_capture as capture
from . import catch_renew_usual_guard_cases as plan
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "3f8fbf460211bfdf5eaf8c7e9f4eba700ec9ad4546d8682b0a8c43e5c4efbbbc",
    "repeat": "d9afe0c0787fabf72705828ca293772ab1849fe5ddf2d70e838f6e2bd008892d",
}
OUT = capture.path("first").with_name("catch-renew-usual-guard.json")


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    data = json.loads(raw)
    need(data["sources"] == capture.sources() and data["mode"] == mode)
    return data["shop"]


def review(lane, local, past, verdict, start):
    m = lane["method"]
    if m == "third" or verdict != "candidate" or not lane["woke"] or not lane["items"]:
        need(lane["read"] == [])
        return verdict
    if lane["at"] // study.MS >= start + 2550:
        need(not lane["read"] and not lane["issued"])
        return verdict
    order = list(reversed(range(6)))
    if m.startswith("hint"):
        high = sorted(range(7), key=lambda i: (past[i], i), reverse=True)[:5]
        order.sort(key=lambda i: i not in high)
    need(local[-1] == past[-1])
    qualified = int(local[-1] >= 105000)
    observed = []
    for i in order[: int(m[-1])]:
        observed.append(i)
        qualified += local[i] >= 105000
        if qualified >= 5:
            break
    same(lane["read"], observed, "historical dates")
    if qualified < 5:
        need(not lane["cart"] and not lane["issued"])
        return "unverified"
    return verdict


def audit(shop, reverse):
    return study.audit(shop, reverse, guard=sys.modules[__name__])


def payload():
    runs = [
        {"store": key, **r} for key in PINS for r in audit(read(key), key == "repeat")
    ]
    groups = {}
    for category in ("ordinary", "misstated", "control"):
        groups[category] = {}
        for method in plan.METHODS:
            selected = [
                r for r in runs if r["category"] == category and r["method"] == method
            ]
            groups[category][method] = study.recap(selected) | {
                "reads": sum(r["reads"] for r in selected)
            }
    return {"sources": PINS, "total": study.recap(runs), "groups": groups, "runs": runs}


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), result, "independent quotes")
    print("guard", result["total"])


if __name__ == "__main__":
    main()
