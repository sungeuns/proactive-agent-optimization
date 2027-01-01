"""A pre-decision timeout policy on newly generated private Xvfb traces."""

import sys
from unittest.mock import patch

from . import lantern_latch_pulse_gap_display_dwell_run as testbed
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base = testbed.base
ARMS = ("A", "B")
CASES = tuple((name, base.A) for name in ("long", "short", "withdraw", "surprise"))
STEM = "lantern-latch-pulse-gap-display-adaptive"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "5cc9f9e78725892d32051f06dc831b610a3230728097ed134fa164123940ff07"


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    path = "optional/lantern_latch_pulse_gap_display_adaptive_run.py"
    return testbed.sources() | {
        PLAN: PLAN_SHA,
        path: digest((ROOT / path).read_bytes()),
    }


def choose(arm, remaining):
    if arm == "A" or remaining > 3630:
        return 3500
    return 570 if remaining > 700 else 0


def trial(site, workers, screens, index, name, values):
    submit = testbed.submit
    wait = testbed.old.until
    choices = []
    extra = {}

    def decide(db, screen, logs, request, arm):
        at = testbed.old.now()
        ms = choose(arm, request["deadline"] - at)
        choices.append([arm, at, ms])
        if not ms:
            return {"status": "hold", "through": request["through"], "cards": []}
        return submit(db, screen, logs, request, ms)

    def pause(until):
        # The shop acts independently after both original calls and retries.
        if len(choices) == 4 and name == "surprise" and not extra:
            with patch.object(base, "PHP", site.dir / "extended.php"):
                extra["early"] = testbed.rec(
                    base.call, site, "edit", "new", *base.H, *base.NORMAL
                )
            extra["early_carts"] = base.quotes(site, workers)
        wait(until)

    with (
        patch.multiple(testbed, submit=decide, TIMES={k: k for k in ARMS}),
        patch.object(testbed.old, "until", pause),
    ):
        row = testbed.trial(site, workers, screens, index, name, values)
    return row | extra | {"choices": choices}


def measure():
    with patch.multiple(base, ARMS=ARMS, CASES=CASES, sources=sources, run_case=trial):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
