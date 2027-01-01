"""Repeat all unchanged-rule wording pairs in the opposite direction."""

from unittest.mock import patch

from . import lantern_limit_run as run

PLAN = "research/lantern-limit-reverse-plan.ko.md"
BASE_SOURCES = run.sources


def cases():
    return [("rewrite", n, i + 8, n, i, i % 2) for n in (0, 2) for i in range(8)]


def sources():
    return BASE_SOURCES() | {
        k: run.e.sha(k) for k in (PLAN, "optional/lantern_limit_reverse_run.py")
    }


def measure():
    with patch.object(run, "cases", cases), patch.object(run, "sources", sources):
        data = run.measure()
    # The main study samples one 2 -> 0 pair per text for the offline
    # sensitivity analysis. No such fill-in is used in this new test.
    data.pop("withheld")
    data["writer"] = "limit-reverse"
    return data


if __name__ == "__main__":
    run.e.prior.res.exp.clock.keep(measure())
