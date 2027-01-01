"""Adversarial private-window checks. No live store, source calls or delivery."""

import json
import tempfile
import unittest
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from tools import offerwatch_renew_warmquote as guard

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/measured/catch-renew-warmquote-schedule.json"
SAMPLES = {r["name"]: r for r in json.loads(SOURCE.read_bytes())["rows"]}
T = 1735689600000
CONFIG = {
    "series": "Seoul1",
    "terms": "guest-KRW-no-coupon-no-tax-no-shipping-v1",
    "shop": "Lab",
    "skus": ["OW-Q", "OW-S"],
    "watches": [
        {"id": key, "cap": cap, "fee": 0, "repeat": True}
        for key, cap in (
            ("equal", 269800),
            ("below", 269799),
            ("main", 280000),
            ("already", 289000),
        )
    ],
}


def event(
    rev, start, sampled, at, stop, *, low=False, origin=T, now=None, expires=None
):
    amount = 269800 if low else 289000
    stamp = origin + at
    quote = {
        "day": datetime.fromtimestamp(stamp // 1000, timezone.utc).date().isoformat(),
        "shop": "Lab",
        "skus": ["OW-Q", "OW-S"],
        "price_minor": [96000, 97000],
        "lines": [["OW-Q", 2, amount - 97000], ["OW-S", 1, 97000]],
        "basket_minor": amount,
    }
    frame = {
        "series": "Seoul1",
        "terms": CONFIG["terms"],
        "rev": rev,
        "at": stamp,
        "until": stamp + 60000 if expires is None else origin + expires,
        "quote": quote,
    }
    return {
        "now": origin + (at if now is None else now),
        "window": {
            "start": origin + start,
            "sampled": origin + sampled,
            "stop": origin + stop,
            "frame": frame,
        },
    }


def recorded(name, rev):
    r = SAMPLES[name]
    # Rule selection is the start of the read. Round completion towards expiry.
    sampled = r["sql"][0][0] // 1000
    at = (r["finish"] + 999) // 1000
    now = (r["end"] + 999) // 1000
    begin = (r["stored"][2] - 32400) * 1000
    stop = (r["stored"][3] + 1 - 32400) * 1000
    if name == "prior":
        begin, stop = r["target"] * 1000, begin
    value = event(rev, begin, sampled, at, stop, origin=0, now=now)
    quote = value["window"]["frame"]["quote"]
    quote["price_minor"] = list(r["quote"]["units"])
    quote["basket_minor"] = r["quote"]["cart"]["total"]
    quote["lines"] = [
        [sku, n, total]
        for sku, (n, _, total) in zip(
            CONFIG["skus"], r["quote"]["cart"]["lines"], strict=True
        )
    ]
    return value


def high(rev=1):
    return event(rev, 0, 10, 20, 1000)


def low(rev=2):
    return event(rev, 1000, 1010, 1020, 2000, low=True)


def step(state, row):
    return guard.step(state, json.dumps(row).encode())


class WarmGuard(unittest.TestCase):
    def test_actual_schedule_restart_and_expiry(self):
        prior = recorded("prior", 1)
        sale = recorded("first", 2)
        start = sale["window"]["start"]
        cut = sale["window"]["stop"] - 100
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "private.db"
            guard.init(db, CONFIG, 100)

            def apply(row):
                with closing(guard.qp.connect(db)) as connection:
                    return guard.apply(connection, json.dumps(row).encode())

            def saved():
                with closing(guard.qp.connect(db)) as connection:
                    (body,) = connection.execute(
                        "SELECT body FROM warm WHERE id=1"
                    ).fetchone()
                    return json.loads(body)

            self.assertEqual(apply(prior)["status"], "baseline")
            for t in [start - 100, start]:
                self.assertEqual(apply({"now": t})["inbox"], {})
                self.assertIsNone(saved()["agent"]["total"])
                self.assertEqual(set(saved()["above"]), {"equal", "main", "below"})
            active = apply(sale)
            self.assertEqual(active["status"], "scheduled")
            self.assertEqual(active["entered"], ["equal", "main"])
            self.assertEqual(
                active["inbox"],
                {k: {"basket_minor": 269800, "until": cut} for k in ("main", "equal")},
            )
            duplicate = apply(sale)
            self.assertEqual(duplicate["entered"], [])
            self.assertEqual(duplicate["inbox"], active["inbox"])
            self.assertEqual(apply({"now": cut - 1})["inbox"], active["inbox"])
            expired = apply({"now": cut})
            self.assertEqual(expired["inbox"], {})
            self.assertEqual(expired["withdrawn"], ["equal", "main"])
            self.assertIsNone(saved()["agent"]["total"])
            self.assertEqual(apply({**sale, "now": cut})["inbox"], {})
            self.assertEqual(apply(sale)["inbox"], {})

    def test_schedule_after_reentry_and_old_message(self):
        state = guard.initialize(CONFIG, 0)
        step(state, high())
        first = step(state, low())
        self.assertEqual(first["entered"], ["equal", "main"])
        still_low = event(3, 2000, 2010, 2020, 3000, low=True)
        self.assertFalse(step(state, still_low)["entered"])
        above = event(4, 3000, 3010, 3020, 4000)
        self.assertFalse(step(state, above)["inbox"])
        new = event(5, 4000, 4010, 4020, 5000, low=True)
        self.assertEqual(step(state, new)["entered"], ["equal", "main"])
        self.assertFalse(step(state, {**still_low, "now": T + 4021})["inbox"])
        self.assertFalse(step(state, {**new, "now": T + 4022})["inbox"])

    def test_wrong_scope_drops_private_evidence(self):
        for key in ("shop", "series", "terms"):
            state = guard.initialize(CONFIG, 0)
            step(state, high())
            altered = low()
            frame = altered["window"]["frame"]
            target = frame["quote"] if key == "shop" else frame
            target[key] = "Outside"
            out = step(state, altered)
            self.assertEqual(out["status"], "hold")
            self.assertEqual(out["inbox"], {})
            self.assertFalse(
                step(state, event(2, 1000, 1030, 1040, 2000, low=True))["inbox"]
            )

    def test_same_clipped_frame_cannot_extend_window_on_repeat(self):
        state = guard.initialize(CONFIG, 0)
        a = event(1, 0, 10, 20, 1000, expires=1000)
        b = deepcopy(a)
        b["window"]["stop"] += 1
        self.assertEqual(
            guard.bounded(a["window"], a["now"], 0),
            guard.bounded(b["window"], b["now"], 0),
        )
        step(state, a)
        self.assertEqual(step(state, b)["status"], "hold")
        self.assertFalse(step(state, low())["inbox"])

    def test_actual_overrun_even_with_fresh_frame(self):
        sample = recorded("overrun", 2)
        window = sample["window"]
        self.assertLess(window["sampled"], window["stop"])
        self.assertGreater(window["frame"]["at"], window["stop"])
        self.assertLess(sample["now"], window["frame"]["until"])
        with self.assertRaises(ValueError):
            guard.bounded(window, sample["now"], 0)
        state = guard.initialize(CONFIG, 0)
        step(state, recorded("prior", 1))
        self.assertEqual(step(state, sample)["status"], "hold")
        self.assertFalse(step(state, {"now": sample["now"] + 1})["inbox"])

    def test_earliest_deadline_and_private_margin(self):
        for stop, expires, end in [
            (2000, 60020, 2000),
            (80000, 3010, 3010),
            (80000, 60020, 60010),
            (60010, 60010, 60010),
        ]:
            for margin in (0, 1, 500):
                with self.subTest(stop=stop, expires=expires, margin=margin):
                    win = event(1, 0, 10, 20, stop, expires=expires)["window"]
                    before = deepcopy(win)
                    bound = T + end - margin
                    clipped = guard.bounded(win, bound - 1, margin)
                    self.assertEqual(clipped["until"], bound)
                    with self.assertRaises(ValueError):
                        guard.bounded(win, bound, margin)
                    self.assertEqual(win, before)
        for margin in (True, -1, 60000, 60001):
            with self.assertRaises(ValueError):
                guard.bounded(high()["window"], T + 20, margin)

    def test_sampling_order_and_types(self):
        for key, value in [
            ("sampled", T - 1),
            ("sampled", T + 21),
            ("sampled", True),
            ("start", T + 11),
            ("stop", T + 20),
            ("stop", None),
            ("extra", 1),
        ]:
            with self.subTest(key=key, value=value):
                bad = high()
                bad["window"][key] = value
                state = guard.initialize(CONFIG, 0)
                self.assertEqual(step(state, bad)["status"], "hold")
                self.assertFalse(step(state, low())["entered"])
        for row in [
            {"now": T + 19, "window": high()["window"]},
            {"now": T + 20, "frame": high()["window"]["frame"]},
            {"now": T + 20, "dirty": "rule", "window": high()["window"]},
        ]:
            self.assertEqual(step(guard.initialize(CONFIG, 0), row)["status"], "hold")

    def test_only_proven_adjacent_boundaries(self):
        for delta in (-1, 0, 1):
            for rev in (2, 3):
                for expires in (999, 1000, 1001):
                    with self.subTest(delta=delta, rev=rev, expires=expires):
                        state = guard.initialize(CONFIG, 50)
                        step(state, event(1, 0, 10, 20, 1000, expires=expires))
                        step(state, {"now": T + 1000})
                        out = step(
                            state, event(rev, 1000 + delta, 1010, 1020, 2000, low=True)
                        )
                        self.assertEqual(
                            bool(out["inbox"]),
                            rev == 2 and delta == 0 and expires >= 1000,
                        )
        for edge in (60010, 60011):
            state = guard.initialize(CONFIG, 0)
            step(state, event(1, 0, 10, 20, edge))
            out = step(state, event(2, edge, edge, edge + 1, edge + 100, low=True))
            self.assertEqual(bool(out["entered"]), edge == 60010)

    def test_revocation_and_dirty_at_edge(self):
        for op in (
            {"dirty": "rule"},
            {"dirty": "product"},
            {"retire": True},
            {"unknown": 0},
        ):
            for t in (990, 1000, 1005):
                state = guard.initialize(CONFIG, 0)
                step(state, high())
                step(state, {"now": T + t, **op})
                self.assertEqual(step(state, low())["inbox"], {})
        state = guard.initialize(CONFIG, 0)
        step(state, high())
        step(state, {"now": T + 1000, "cancel": "main"})
        self.assertEqual(step(state, low())["entered"], ["equal"])
        self.assertFalse(step(state, {"now": T + 5, "cancel": "equal"})["inbox"])
        self.assertFalse(step(state, low())["inbox"])

    def test_dirty_during_sampling(self):
        for kind in ("product", "rule"):
            for sampled in (30, 40, 41):
                with self.subTest(kind=kind, sampled=sampled):
                    state = guard.initialize(CONFIG, 0)
                    step(state, high())
                    step(state, {"now": T + 40, "dirty": kind})
                    out = step(state, event(2, 0, sampled, 60, 1000, low=True))
                    self.assertEqual(bool(out["entered"]), sampled > 40)
                    if sampled <= 40:
                        self.assertEqual(out["status"], "hold")
                        self.assertFalse(out["inbox"])

    def test_stale_selection_cannot_be_laundered_by_later_generation(self):
        for sampled in (5, 10):
            state = guard.initialize(CONFIG, 0)
            step(state, high())
            out = step(state, event(2, 0, sampled, 60, 1000, low=True))
            self.assertEqual(out["status"], "hold")
            self.assertEqual(out["inbox"], {})

    def test_window_is_immutable_on_repeat(self):
        for field, value in (
            ("sampled", T + 11),
            ("start", T + 1),
            ("until", T + 5000),
        ):
            with self.subTest(field=field):
                state = guard.initialize(CONFIG, 0)
                step(state, high())
                altered = high()
                target = altered["window"]
                if field == "until":
                    target = target["frame"]
                target[field] = value
                self.assertEqual(step(state, altered)["status"], "hold")
                self.assertFalse(step(state, low())["entered"])

    def test_proof_age_independent_of_intermediate_poll(self):
        for dt in (59999, 60000, 60001):
            for poll in (False, True):
                with self.subTest(dt=dt, poll=poll):
                    state = guard.initialize(CONFIG, 0)
                    step(state, high())
                    t = 1000 + dt
                    if poll:
                        self.assertFalse(step(state, {"now": T + t})["inbox"])
                    after = step(state, event(2, 1000, t - 1, t, 120000, low=True))
                    self.assertEqual(bool(after["entered"]), dt < 60000)
                    self.assertEqual(bool(after["inbox"]), dt < 60000)
