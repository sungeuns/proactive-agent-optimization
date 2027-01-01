"""Second independent clock and isolated merchant, crossed server and wake policy."""

import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_signal_run as run
from . import catch_signal_stage as stage
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-signal-stage-plan.ko.md"
FILE = ROOT / "results/measured/catch-signal-stage.json"
GROUPS = {
    arm + "-" + kind: (arm, 10) for arm in ("poll", "echo") for kind in ("one", "ready")
}
LABELS = {f"{key}-{i}": (key, i) for key in GROUPS for i in range(10)}
ORIGINAL = run.sources


def sources():
    return {
        "base": digest(canonical(ORIGINAL())),
        "plan": digest(PLAN.read_bytes()),
        "stage": digest(Path(stage.__file__).read_bytes()),
        "collector": digest(Path(__file__).read_bytes()),
    }


@contextmanager
def layout():
    with patch.object(run, "GROUPS", GROUPS), patch.object(run, "LABELS", LABELS):
        yield


class Staged(run.Publisher):
    def save(self, prices, mode="normal"):
        if self.index == 0:
            for name, service in self.services.items():
                if name.endswith("-ready"):
                    app = stage.Stage(run.SERIES, self.path)
                    service.app = app
                    original = service.publish

                    def after_commit(rev, fault, prepare=app.refresh, send=original):
                        prepare()
                        send(rev, fault)

                    service.publish = after_commit
        return super().save(prices, mode)


def run_study(profile):
    observe = run.observe

    def record(pub, screens, root, mode, progress):
        report = observe(pub, screens, root, mode, progress)
        report["preparation"] = {
            key: {"rows": s.app.log, "hits": s.app.hits, "fallback": s.app.misses}
            for key, s in pub.services.items()
            if key.endswith("-ready")
        }
        return report

    with (
        layout(),
        patch.object(run, "Publisher", Staged),
        patch.object(run, "sources", sources),
        patch.object(run, "observe", record),
        patch.object(run, "FILE", FILE),
    ):
        run.run(profile)


if __name__ == "__main__":
    need(sys.argv[1:] in (["--hour"], ["--smoke"], ["--first"]))
    run_study(sys.argv[1][2:])
