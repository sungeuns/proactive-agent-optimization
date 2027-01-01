"""Follow-up. Check fresh publications against the two same-edition Store API pages."""

import tempfile
from contextlib import contextmanager
from unittest.mock import patch

from . import lantern_catchup_run as run
from .lantern_catchup_run import base, mirror, normalize
from .lantern_forecast_trial import canonical

original_issue = run.issue
original_sources = run.sources


def sources():
    return original_sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-catchup-guard-plan.ko.md",
            "optional/lantern_catchup_guard.py",
        )
    }


def reconcile(raw, api):
    packet = mirror.decode(raw)
    full = normalize(api["one"]["rows"] + api["two"]["rows"])
    run.need(len(full) == api["one"]["total"] == api["two"]["total"])
    run.need(api["one"]["pages"] == api["two"]["pages"] == 2)
    return mirror.encode(packet | {"total": len(full), "hash": mirror.digest(full)})


def issue(history, stage, older):
    messages, seq = original_issue(history, stage, older)
    api = stage["catalog"][1]
    for k, raw in messages.items():
        # The publisher can check new editions only. A cached response passes through.
        if raw != older.get(k):
            messages[k] = reconcile(raw, api)
    return messages, seq


@contextmanager
def enabled():
    with patch.object(run, "issue", issue), patch.object(run, "sources", sources):
        yield


if __name__ == "__main__":
    with enabled():
        doc = run.run()
    with tempfile.NamedTemporaryFile(
        prefix="ow-guard-", suffix=".json", delete=False
    ) as dest:
        dest.write(canonical(doc))
        print(dest.name)
