"""Trusted publisher, untrusted transport and private Pocket decisions."""

import copy
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import catch_renew_coverage as lab
from tools import offerwatch_renew_coverage as cover
from tools import offerwatch_renew_show as display

watch = cover.watch
KEY = ["shop-kr", "WX-101", "63122"]
OTHER = ["shop-kr", "WX-101", "04524"]
T = 1798500000000


def row(i, amount, ok=True):
    return [i, T + i * 10, amount - 1, 1, ok, T + 300000]


def one(rows, scope=KEY, **kwargs):
    return cover.publish([(scope, rows, 1, rows[-1][0])], **kwargs)


def panel(rows, **kwargs):
    return cover.decode(one(rows, **kwargs))[tuple(KEY)]


def canonical(entries):
    return cover._seal(entries)


class Public(unittest.TestCase):
    def test_equal_prices_and_recent_peak_are_strict(self):
        rows = [row(1, 91), row(2, 110), row(3, 110), row(4, 105), row(5, 90)]
        x = panel(rows)
        self.assertEqual(x.peaks, ((4, 105), (3, 110)))
        for anchor in range(1, 6):
            for budget in range(87, 114):
                result = cover.decide(x, anchor, budget, T + 51)
                self.assertEqual(result["status"], lab.truth(rows, anchor, budget))

    def test_unavailable_and_unknown_are_different(self):
        rows = [row(1, 99), row(3, 500, False), row(4, 99)]
        detail = panel(rows)
        small = panel(rows, blocked_positions=False)
        self.assertEqual(
            (detail.missing, detail.blocked, detail.blocked_count), (2, 4, 1)
        )
        self.assertEqual(
            (small.missing, small.blocked, small.blocked_count), (2, None, 1)
        )
        for case in (detail, small):
            self.assertEqual(
                cover.decide(case, 1, 100, T + 42),
                {"status": "incomplete", "next": 2, "missing": 1},
            )
            self.assertEqual(cover.decide(case, 3, 100, T + 42), {"status": "skip"})
            self.assertEqual(
                cover.decide(case, 1, 100, T + 42, [row(2, 100)]), {"status": "skip"}
            )
            self.assertEqual(
                cover.decide(case, 1, 100, T + 42, [row(2, 101)])["status"], "ask"
            )

    def test_open_gap_does_not_hide_positive_evidence(self):
        x = panel([row(2, 112), row(5, 90)])
        self.assertEqual(
            cover.decide(x, 1, 111, T + 51), {"status": "ask", "revision": 5}
        )
        self.assertEqual(
            cover.decide(x, 1, 112, T + 51),
            {"status": "incomplete", "missing": 3, "next": 1},
        )
        self.assertEqual(
            cover.decide(x, 3, 111, T + 51),
            {"status": "incomplete", "missing": 2, "next": 3},
        )
        self.assertEqual(cover.decide(x, 1, 89, T + 51), {"status": "skip"})

    def test_missing_prefix_and_private_anchor(self):
        x = cover.decode(cover.publish([(KEY, [row(3, 95), row(4, 90)], 3, 4)]))[
            tuple(KEY)
        ]
        self.assertEqual(cover.decide(x, 1, 100, T + 50, [row(1, 98)])["next"], 2)
        self.assertEqual(
            cover.decide(x, 2, 100, T + 50, [row(2, 98)]), {"status": "skip"}
        )
        self.assertEqual(
            cover.decide(x, 1, 100, T + 50, [row(1, 101)])["status"], "ask"
        )

    def test_catalog_order_does_not_depend_on_watch(self):
        a, b = (KEY, [row(1, 10)], 1, 1), (OTHER, [row(1, 11)], 1, 1)
        packet = cover.publish([a, b])
        self.assertEqual(packet, cover.publish([b, a]))
        self.assertEqual(set(cover.decode(packet + "\n")), {tuple(KEY), tuple(OTHER)})
        for private in ("anchor", "budget", "consent", "owner", "ticket", "device"):
            self.assertNotIn(private, packet)
        for groups in (
            [],
            [a, a],
            [(KEY, [], 1, 2)],
            [(KEY, [row(1, 90)], 1, 2)],
            [(KEY, [row(1, 90)] * 2, 1, 1)],
            [(KEY, [row(1, 90)], True, 1)],
        ):
            with self.assertRaises(ValueError):
                cover.publish(groups)

    def test_type_range_and_timestamps(self):
        for i, value in ((0, True), (1, 0), (2, 0), (3, -1), (4, 1), (5, T + 10)):
            original = row(1, 100)
            original[i] = value
            with self.assertRaises(ValueError):
                one([original])
        too_early = row(5, 100)
        too_early[1] = T + 11
        with self.assertRaises(ValueError):
            one([row(1, 99), too_early])
        with self.assertRaises(ValueError):
            one([row(20001, 100)])
        with self.assertRaises(ValueError):
            cover.decide(panel([row(1, 99)]), 1, True, T + 100)

    def test_bad_masks_counts_and_padding_even_with_recomputed_crc(self):
        original = json.loads(one([row(1, 110), row(3, 90)]))[1]
        for index, value in (
            (3, "AA=="),
            (3, "AQ=="),
            (4, "Ag=="),
            (4, True),
            (4, 2),
            (5, False),
            (5, 3),
            (6, "!!!"),
            (6, "AA=="),
            (6, "////"),
            (6, ""),
        ):
            entries = copy.deepcopy(original)
            entries[0][index] = value
            with self.subTest(index=index, value=value), self.assertRaises(ValueError):
                cover.decode(canonical(entries))
        with self.assertRaises(ValueError):
            cover.decode(canonical(original * 2))

    def test_crc_whitespace_and_truncation(self):
        original = one([row(1, 110), row(3, 90)])
        for value in (
            original[:-1],
            original + " ",
            original + "\n\n",
            original.replace("WX-101", "WX-102"),
            "[]",
            "{}",
        ):
            with self.assertRaises(ValueError):
                cover.decode(value)

    def test_multi_block_split_amount_and_sparse_revisions(self):
        rows = [row(1, 110), row(19998, 105), row(20000, 90)]
        x = panel(rows)
        self.assertEqual(x.missing.bit_count(), 19997)
        self.assertEqual(x.peaks, ((19998, 105), (1, 110)))
        for n in (64, 65, 66, 129, 10080):
            original = lab.series(n, "split_fall", 2)
            packet = panel(original)
            self.assertEqual(len(packet.peaks), n - 1)
            self.assertEqual(packet.peaks[-1], (1, 139999))
            self.assertEqual(packet.peaks[0], (n - 1, 140001 - n))

    def test_max_price_split(self):
        high = [1, T, 10**10 - 1, 10**10 - 1, True, T + 50000]
        x = panel([high, row(2, 5)])
        self.assertEqual(x.peaks, ((1, 2 * 10**10 - 2),))


class Private(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())).resolve() / "db"
        self.time = self.enterContext(patch.object(watch, "now", return_value=T + 100))
        self.rows = [row(1, 90), row(2, 110), row(3, 90)]
        watch.start(self.path, lab.csv([(KEY, self.rows[:1])]), 100, True)

    def confirm(self, result):
        return watch.confirm(
            self.path,
            {
                "scope": KEY,
                "ticket": result["ticket"],
                "revision": 3,
                "checked": T + 100,
                "until": T + 30000,
                "unit": 89,
                "fee": 1,
                "available": True,
            },
        )

    def test_same_claim_multiple_readers_and_existing_display(self):
        packet = one(self.rows)
        with ThreadPoolExecutor(4) as pool:
            results = list(
                pool.map(lambda _: cover.sync(self.path, packet, 3), range(8))
            )
        self.assertEqual(len({x["ticket"] for x in results}), 1)
        self.assertEqual(self.confirm(results[0])["status"], "ready")
        self.assertEqual(cover.sync(self.path, packet, 3)["status"], "queued")
        self.assertEqual(display.claim(self.path)["status"], "claimed")
        watch.revoke(self.path)
        self.assertEqual(cover.sync(self.path, packet, 3)["status"], "revoked")
        self.assertEqual(watch.inbox(self.path), watch.EMPTY)

    def test_late_supplement_and_single_consumption(self):
        self.assertEqual(
            cover.sync(self.path, one(self.rows[::2]), 3)["status"], "incomplete"
        )
        packet = one(self.rows, blocked_positions=False)
        ask = cover.sync(self.path, packet, 3)
        self.assertEqual(ask["status"], "ask")
        ready = self.confirm(ask)
        self.assertEqual(watch.take(self.path), ready)
        self.assertEqual(watch.take(self.path), watch.EMPTY)
        self.assertEqual(cover.sync(self.path, packet, 3), {"status": "skip"})
        with watch.local(self.path, readonly=True) as db:
            self.assertEqual(db["rows"], self.rows[-1:])

    def test_scope_head_freshness_and_invalid_data_clear_ticket(self):
        packet = one(self.rows)
        ask = cover.sync(self.path, packet, 3)
        for text, head in (
            (one(self.rows, OTHER), 3),
            (packet[:-1], 3),
            (packet, True),
            (packet, 4),
        ):
            self.assertEqual(cover.sync(self.path, text, head), {"status": "hold"})
        with self.assertRaises(ValueError):
            self.confirm(ask)
        for t in (T + 29, T + 29031):
            self.time.return_value = t
            self.assertEqual(cover.sync(self.path, packet, 3), {"status": "hold"})

    def test_conflicting_local_facts_cannot_trigger(self):
        for rows in ([row(1, 200), row(2, 90)], [row(1, 90, False), row(2, 90)]):
            for detail in (True, False):
                packet = one(rows, blocked_positions=detail)
                self.assertEqual(cover.sync(self.path, packet, 2), {"status": "hold"})

    def test_omitted_history_is_not_reused_after_price_change(self):
        initial = [*self.rows[:2], row(3, 200, False)]
        self.assertEqual(cover.sync(self.path, one(initial), 3), {"status": "skip"})
        self.assertEqual(
            cover.sync(self.path, one([row(4, 90)]), 4),
            {"status": "incomplete", "next": 2, "missing": 1},
        )
        self.assertEqual(
            cover.sync(self.path, one([*initial, row(4, 90)]), 4)["status"], "ask"
        )

    def test_incorrect_seller_sequence_is_not_fixed_by_crc(self):
        renamed = one([row(1, 90), row(2, 90)])
        self.assertEqual(cover.sync(self.path, renamed, 3), {"status": "hold"})
        self.assertEqual(cover.sync(self.path, renamed, 2), {"status": "skip"})


class Study(unittest.TestCase):
    def test_binary_controls_use_decoded_records(self):
        for n in (0, 1, 127, 128, 2**35 - 1):
            self.assertEqual(lab.unpack_unsigned(bytes(lab.unsigned(n))), [n])
        for payload in (b"\x80", b"\x80\x00", b"\x80" * 9):
            with self.assertRaises(ValueError):
                lab.unpack_unsigned(payload)
        rows = lab.series(168, "noisy_fall", 7)
        lean = lab.postage.lean(KEY, rows)
        binary = lab.span.binary(lean["past"], lean)
        rival = lab.lean_pair(KEY, rows, lean)
        self.assertEqual(lab.read_pairs(rival, KEY, 1, rows[-1]), panel(rows).peaks)
        self.assertEqual(lab.read_binary(binary, lean), lean["past"])
        with self.assertRaises(ValueError):
            lab.read_pairs(rival[:-1], KEY, 1, rows[-1])
        with self.assertRaises(ValueError):
            lab.read_binary(binary[:-1], lean)

    def test_stored_clerk_and_synthetic_cases(self):
        study = lab.verified()
        self.assertEqual(study["anchors"], 934800)
        self.assertEqual(sum(study["short"].values()), 20000)
        self.assertEqual(study["clerk"]["renumber"], ["hold", "skip"])
        cost = study["clerk"]["shared_cost"]
        self.assertEqual(cost["retry"], [13, 8466, 2929])
        self.assertEqual(cost["coverage"], [8, 1852, 1182])
        self.assertEqual(
            sum(row["paired"] == "incomplete" for row in study["clerk"]["paired"]), 2
        )

    def test_every_pattern_matches_smaller_replay(self):
        for pattern in lab.PATTERNS:
            bodies, retry, states, _ = lab.stress_case(lab.series(168, pattern, 3))
            self.assertEqual(len(states), 3)
            self.assertEqual(retry[0], 3 + sum(r[1] for r in states))
            self.assertGreater(bodies["coverage"][2], 0)
