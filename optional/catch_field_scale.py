"""Cross every permitted quote budget with every local rank. No screen or network."""

import json
import sys

from tools import offerwatch_catch_field_probe as probe

from . import catch_field_run as run

FILE = run.ROOT / "results/measured/catch-field-scale.json"
PLAN = run.ROOT / "research/catch-field-scale-plan.ko.md"


def sources():
    return dict(
        run.sources(),
        **{
            str(f.relative_to(run.ROOT)): run.digest(f.read_bytes())
            for f in (PLAN, run.Path(__file__), run.Path(probe.__file__))
        },
    )


def design():
    for n in probe.COUNTS:
        for b in probe.BUDGETS:
            if b <= n:
                for case in probe.PATTERNS:
                    yield n, b, case


def measure():
    return {
        "sources": sources(),
        "trials": [
            [n, b, name, {k: probe.simulate(n, b, name, k) for k in probe.STRATEGIES}]
            for n, b, name in design()
        ],
    }


def verify(data):
    run.need(data["sources"] == sources())
    for raw, (n, b, name) in zip(data["trials"], design(), strict=True):
        run.need(raw[:3] == [n, b, name] and set(raw[3]) == set(probe.STRATEGIES))
        for policy, result in raw[3].items():
            if policy != "html" and name == "rank1":
                found, calls = n, n
            elif policy == "jsonld_id":
                found, calls = 0, 0
            elif name in ("shared_old", "resume"):
                found, calls = 0, n * b
            else:
                found, calls = b, b * (b + 1) // 2 + (n - b) * b
            run.need(result == {"cards": found, "calls": calls})
    return True


if __name__ == "__main__":
    run.need(sys.argv[1:] in ([], ["--write"], ["--replay"]))
    if sys.argv[1:]:
        current = measure()
        verify(current)
        if "--write" in sys.argv:
            FILE.write_text(json.dumps(current, sort_keys=True, indent=2) + "\n")
        run.need(json.loads(FILE.read_bytes()) == current)
    data = json.loads(FILE.read_bytes())
    verify(data)
    print(
        len(data["trials"]),
        "conditions",
        sum(n * len(rows) for n, b, k, rows in data["trials"]),
        "ranked replays",
    )
