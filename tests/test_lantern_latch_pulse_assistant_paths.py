"""Compare the assistant's preview with a complete history, including exact limits."""

import itertools
import unittest
from collections import Counter
from unittest.mock import patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_assistant as app
from tools import lantern_latch_pulse_continuous as live

START = 1800000000000
CAP = 100000
END = START + 10000


def catalog(path):
    series = "Cafe"
    seq = len(path)
    at = START + 1000 * seq
    prices = {"A": path[-1]}
    track = live.audit.Peaks(live.LIMIT)
    for index, price in enumerate(path, 1):
        track.push(price, index)
    # The fee component changes on every observation even if the total is flat.
    fee = 3990 + seq
    state = {
        "uid": "test",
        "identity": "fixed",
        "series": series,
        "seen": at,
        "head": p.checkpoint(series, seq, at, prices),
        "prices": prices,
        "terms": {"A": [path[-1] - fee, fee, END]},
        "history": {"A": [track.cut, track.pairs]},
    }
    state["stamp"] = live._stamp(state)
    live._renew(state)
    return p.parse(p.encode(state))


def registered(state):
    return {
        "series": "Cafe",
        "head": state["head"],
        "prices": state["prices"],
        "caps": {"A": CAP},
        "continuous": live._binding(state),
        "pending": {},
        "unknown": [],
    }


def crossed(path):
    return path[-1] <= CAP and any(
        prev > CAP and cur <= CAP for prev, cur in itertools.pairwise(path)
    )


class PreviewPaths(unittest.TestCase):
    def test_complete_seven_step_paths_including_prior_consumption(self):
        counts = Counter()
        with patch.object(p.f, "now", return_value=END - 1) as clock:
            for path in itertools.product((CAP - 1, CAP, CAP + 1), repeat=7):
                current = catalog(path)
                first = catalog(path[:1])
                anchor = catalog(path[:4])
                wanted = crossed(path)
                clock.return_value = END - 1
                self.assertEqual(
                    app.status(registered(first), current, "Cafe"),
                    "needs_verification" if wanted else "no_match",
                    path,
                )
                # Device already consumed all candidates at the fourth observation.
                self.assertEqual(
                    app.status(registered(anchor), current, "Cafe"),
                    "needs_verification" if crossed(path[3:]) else "no_match",
                    path,
                )
                clock.return_value = END
                self.assertEqual(
                    app.status(registered(first), current, "Cafe"),
                    "uncertain" if wanted else "no_match",
                    path,
                )
                counts["paths"] += 1
                counts["new"] += wanted
                counts["endpoint"] += path[0] > CAP >= path[-1]
                counts["after_consumption"] += crossed(path[3:])
        self.assertEqual(
            counts,
            {"paths": 2187, "new": 1330, "endpoint": 486, "after_consumption": 1026},
        )
