"""Repeat the same study, parallelizing only the post-display negative controls."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from . import lantern_flare_run as first

PLAN = "research/lantern-flare-repeat-plan.ko.md"
dependencies = first.sources


def sources():
    return dependencies() | {
        name: first.e.sha(name)
        for name in (PLAN, "optional/lantern_flare_repeat_run.py")
    }


def foil(screens, blank, caption, code, total, gold):
    run = first.d.run
    with (
        patch.object(run, "SKU", caption),
        patch.dict(run.native.PANEL, {"foil": run.badge(code, total)}),
        ThreadPoolExecutor(len(screens)) as pool,
    ):
        tickets = {k: screen.send("foil") for k, screen in screens.items()}
        frames = {
            k: pool.submit(screen.stable, blank[k]) for k, screen in screens.items()
        }
        for k, job in frames.items():
            first.require(job.result() != gold[k], "Indistinguishable product")
        for k, ticket in tickets.items():
            screens[k].close(ticket)
        removed = {
            k: pool.submit(screen.stable, frames[k].result())
            for k, screen in screens.items()
        }
        for k, job in removed.items():
            first.require(job.result() == blank[k], "Foil remained visible")


def measure():
    with (
        patch.object(first, "sources", sources),
        patch.object(first.d, "check_foil", foil),
    ):
        return dict(first.measure(), writer="flare-repeat")


if __name__ == "__main__":
    first.e.prior.res.exp.clock.keep(measure())
