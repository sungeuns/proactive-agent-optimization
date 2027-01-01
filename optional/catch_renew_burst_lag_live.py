"""Follow-up. Introduce real wait at each end of a private HTTP request."""

from statistics import median
from unittest.mock import patch

from . import catch_renew_burst_live as trial

original_wave = trial.wave
dispatch = trial.select
quote = trial.lab.run_one


def wave(ctx, rep, scene, arm):
    observed = []

    def check(active, source, sku, zone, lag):
        trial.need(lag == 0 and source == "one")
        row = quote(active, source, sku, zone, 60)
        observed.append(row["ns"])
        return row

    def choose(waiting, arrived, now, policy):
        if policy != "adaptive" or not observed:
            return dispatch(waiting, arrived, now, policy)
        expected = median(observed)
        ready = [
            (arrived[i]["hint"], i)
            for i in waiting
            if now + expected < arrived[i]["hint"]
        ]
        return min(ready)[1] if ready else None

    with (
        patch.object(trial.lab, "run_one", check),
        patch.object(trial, "select", choose),
    ):
        return original_wave(ctx, rep, scene, arm)


if __name__ == "__main__":
    with (
        patch.object(trial, "ARMS", ("fifo", "edf", "adaptive")),
        patch.object(trial, "wave", wave),
    ):
        trial.main()
