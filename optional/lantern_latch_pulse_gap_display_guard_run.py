"""Cancel one synthetic panel before an edit, with a bounded best-effort wait."""

import sys
import time
from unittest.mock import patch

from . import lantern_latch_pulse_gap_display_adaptive_run as previous
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, lab = previous.base, previous.testbed
CASES = (("guard", "surprise"), ("lost", "surprise"), ("control", "long"))
STEM = "lantern-latch-pulse-gap-display-guard"
PLAN = f"research/{STEM}-plan.ko.md"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "79e0d0f0a59af129bb1b44cc204076c03a7e4c957e5b4c0cfb59a0c857e6bc53"


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    path = "optional/lantern_latch_pulse_gap_display_guard_run.py"
    return previous.sources() | {
        path: digest((ROOT / path).read_bytes()),
        PLAN: PLAN_SHA,
    }


def cancel(screen, ident):
    samples = []
    blank = 0
    stop = time.monotonic() + 0.150
    try:
        screen.notify.CloseNotification(ident, timeout=0.080)
        while time.monotonic() < stop:
            sample = lab.old.recorded(screen.state)
            samples.append(sample)
            blank = blank + 1 if sample[1] == "blank" else 0
            if blank == 3 and time.monotonic() <= stop:
                return {"id": ident, "ack": True, "samples": samples}
            left = stop - time.monotonic()
            if left < 0.005:
                break
            time.sleep(0.005)
    except Exception:  # noqa: BLE001 - the optional screen may be unavailable
        # An unavailable renderer cannot stop a merchant's independent edit.
        return {"id": ident, "ack": False, "samples": samples, "error": True}
    return {"id": ident, "ack": False, "samples": samples}


def trial(site, workers, screens, index, variant, name):
    rec = lab.rec
    extra = {"variant": variant}
    submissions = []

    def recorded(fn, *args):
        if (
            fn is base.call
            and name == "surprise"
            and len(submissions) == 4
            and "prepare" not in extra
        ):
            time.sleep(0.600)
            extra["prepare"] = lab.old.now()
            if variant == "guard":
                extra["guard"] = rec(cancel, screens[(index + 1) % 2], submissions[1])
        result = rec(fn, *args)
        if fn is lab.submit:
            logs = args[2]
            submissions.append(logs[0]["id"] if logs else None)
        return result

    with patch.object(lab, "rec", recorded):
        row = previous.trial(site, workers, screens, index, name, base.A)
    return row | extra


def measure():
    with patch.multiple(
        base, ARMS=previous.ARMS, CASES=CASES, sources=sources, run_case=trial
    ):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
