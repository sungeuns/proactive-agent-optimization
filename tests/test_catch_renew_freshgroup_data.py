"""Independently enumerate public prices, frames, approval ages and request splits."""

import struct
from copy import deepcopy
from itertools import product
from unittest import TestCase

from optional import catch_renew_freshgroup_data as study


def price(value):
    if value is None:
        return study.data.UNKNOWN
    return struct.pack("<IIB", value, 200, 20)


def frames(values):
    return tuple(
        tuple([price(value)] + [price(101 + i) for i in range(63)]) for value in values
    )


RATES = {str(day): [day, 8] for day in study.DAYS}


class PublicReconstruction(TestCase):
    def test_revision_and_missing_positions_over_every_age(self):
        for values in product((None, 80, 100), repeat=4):
            seq = (100, 90, 100, None, *values)
            board = study.Board(frames(seq))
            for age in study.DAYS:
                tail = seq[7 - age :]
                expected = None in tail or len(set(tail)) > 1
                self.assertEqual(board.changed[age], int(expected))
                self.assertEqual(board.missing[age], int(tail[0] is None))
                self.assertEqual(board.unknown, int(tail[-1] is None))

    def test_forecast_has_no_access_to_last_plate(self):
        requests = {1: 255, 2: 256, 4: 8888, 7: study.ALL}
        choices = []
        for last in (100, 1, None):
            board = study.Board(frames((100, 50, 60, 70, 80, 90, 100, last)))
            choices.append(study.prefer_previous(board, requests))
            self.assertEqual(board.past.frames[-1], board.frames[-2])
        self.assertEqual(len(set(choices)), 1)

    def test_zero_and_total_change_prior(self):
        interests = {age: study.ALL for age in study.DAYS}
        low = {str(day): [0, 100] for day in study.DAYS}
        high = {str(day): [100, 100] for day in study.DAYS}
        self.assertFalse(study.choose(low, interests))
        self.assertTrue(study.choose(high, interests))

    def test_aggregate_public_and_private_have_same_price_truth(self):
        rows = frames((100, 80, 90, 100, 100, None, 100, 100))
        board = study.Board(rows)
        codec = study.Wire(rows, "us", 3)
        self.assertEqual(board.changed[2], 1)
        for watch in (1, 3, 2**63, study.ALL):
            for age in study.DAYS:
                start, whole, edited = codec.sizes_for(age, watch, True)
                self.assertGreater(min(start, whole, edited), study.H)
                self.assertEqual(
                    codec.sizes_for(age, watch, True), (start, whole, edited)
                )
        with self.assertRaises(ValueError):
            board.price("bridge", 0, 0)

    def test_unavailable_and_conditional_are_not_woolworths_totals(self):
        for bits in (0, 2, 16 | 2 | 4, 32 | 2 | 4):
            self.assertIsNone(study.amount(struct.pack("<IIB", 100, 130, bits), True))
        self.assertEqual(study.amount(struct.pack("<IIB", 100, 130, 2 | 4), True), 100)
        self.assertEqual(study.amount(struct.pack("<IIB", 100, 130, 2 | 8), True), 100)
        self.assertIsNone(study.amount(study.data.UNKNOWN, False))


class ConcurrentScopes(TestCase):
    def setUp(self):
        self.rows = frames((100, 100, 100, 100, 100, 100, 90, 100))

    def evaluate(self, scene, size):
        board = study.Board(self.rows)
        codec = study.Wire(self.rows, "us", 0)
        report = study.blank()
        report["counts"]["windows"] = 1
        for users in study.partition(study.clients("train", 0, scene), size):
            study.scope(report, board, users, RATES)
            study.wire(report["wire"], codec, users)
        study.verify_case(report, scene, size, 1)
        return report

    def test_four_approval_ages_can_receive_one_current_board(self):
        result = self.evaluate("bases", 64)
        wire = result["wire"]
        self.assertEqual(wire["board"]["originCalls"], 1)
        self.assertEqual(wire["auto"]["originCalls"], 4)
        self.assertEqual(wire["relay"]["originCalls"], 1)
        self.assertEqual(wire["relay"]["deviceBytes"], wire["auto"]["deviceBytes"])
        self.assertEqual(wire["individual"]["originCalls"], 64)

    def test_cache_sharing_is_permitted_for_identical_public_interests(self):
        same = self.evaluate("same", 64)
        self.assertEqual(same["wire"]["cached"]["originCalls"], 1)
        self.assertEqual(same["wire"]["cachedInitial"]["originCalls"], 1)
        self.assertEqual(same["methods"]["cache"]["originCalls"], 1)
        self.assertEqual(self.evaluate("hot", 64)["wire"]["cached"]["originCalls"], 64)

    def test_clock_boundaries_and_sparse_approvals(self):
        for size, span in product(study.GROUPS, (4, 16, 64)):
            people = study.clients("train", 0, f"wake{span}")
            cohorts = list(study.partition(people, size))
            self.assertEqual(len(cohorts), min(64, 64 // size * span))
            self.assertTrue(all(len({c.tick for c in group}) == 1 for group in cohorts))
        for scene in ("mixed", "areas", "boards", "rush"):
            clients = study.clients("regions", 3, scene)
            self.assertEqual(len({c.region for c in clients}) > 1, scene != "boards")
            for group in study.partition(clients, 64):
                self.assertEqual(len({(c.region, c.block, c.tick) for c in group}), 1)

    def test_stored_data_loss_includes_real_recovery(self):
        common = self.evaluate("common", 64)
        damaged = self.evaluate("loss", 64)
        self.assertEqual(damaged["counts"]["lost"], 16)
        self.assertEqual(damaged["methods"]["private"]["retries"], 16)
        self.assertEqual(damaged["wire"]["edits"]["retries"], 16)
        self.assertGreater(
            damaged["wire"]["edits"]["deviceBytes"],
            common["wire"]["edits"]["deviceBytes"],
        )
        self.assertEqual(
            damaged["wire"]["relay"]["originBytes"],
            common["wire"]["board"]["originBytes"],
        )

    def test_changing_group_width_never_changes_each_device_answer(self):
        for scene in ("one", "all", "loss"):
            alone = self.evaluate(scene, 1)
            together = self.evaluate(scene, 64)
            for key in study.PLANS:
                left = alone["methods"][key]
                right = together["methods"][key]
                self.assertEqual(left["deviceBytes"], right["deviceBytes"])
                self.assertEqual(left["deviceCalls"], right["deviceCalls"])


class Replay(TestCase):
    def test_offline_guards(self):
        doc = study.read()
        for path in (
            ("sources", "extension"),
            ("rates", "1", 1),
            ("panels", "regions", "areas", "4", "counts", "unknown"),
            ("panels", "later", "common", "64", "methods", "forecast", "originBytes"),
            ("panels", "wool", "common", "64", "wire", "relay", "deviceBytes"),
        ):
            altered = deepcopy(doc)
            section = altered
            for item in path[:-1]:
                section = section[item]
            section[path[-1]] = 10**12
            with self.subTest(path=path), self.assertRaises(ValueError):
                study.verify(altered)

    def test_arithmetic_and_published_tables(self):
        from itertools import groupby

        doc = study.read()
        path = study.PLAN.with_name("catch-renew-freshgroup-data.ko.md")
        lines = path.read_text(encoding="utf-8").splitlines()
        first, fragmented, routing = [
            list(rows)[2:]
            for present, rows in groupby(lines, key=lambda row: row.startswith("|"))
            if present
        ]

        def numbers(line):
            return [
                int(cell.replace(",", "").strip()) for cell in line.split("|")[2:-1]
            ]

        def total(row, key, leg="originBytes"):
            wire = row["wire"]
            starter = {
                "individual": "individualInitial",
                "cached": "cachedInitial",
            }.get(key, "initial")
            return wire[starter][leg] + wire[key][leg]

        def sample(market, scene, group=64):
            return doc["panels"][market][scene][str(group)]

        for line, group in zip(first, study.GROUPS, strict=True):
            row = sample("later", "common", group)
            self.assertEqual(
                numbers(line),
                [total(row, key) for key in ("board", "edits", "auto", "individual")]
                + [total(row, key, "deviceBytes") for key in ("auto", "individual")],
            )
        markets = (
            [
                ("later", key)
                for key in ("one", "same", "hot", "all", "bases", "wake16", "wake64")
            ]
            + [("regions", key) for key in ("areas", "rush", "mixed")]
            + [("wool", key) for key in ("bases", "mixed")]
        )
        for line, (market, scenario) in zip(fragmented, markets, strict=True):
            row = sample(market, scenario)
            self.assertEqual(
                numbers(line),
                [row["counts"]["scopes"], row["counts"]["anchors"]]
                + [total(row, key) for key in ("board", "auto", "cached")],
            )
        alternatives = (
            ("later", "common"),
            ("later", "bases"),
            ("regions", "mixed"),
            ("wool", "bases"),
            ("wool", "mixed"),
            ("later", "loss"),
        )
        for line, (market, scenario) in zip(routing, alternatives, strict=True):
            row = sample(market, scenario)
            self.assertEqual(
                numbers(line),
                [
                    row["methods"][key]["originBytes"]
                    for key in ("merge", "bridge", "forecast", "previous", "oracle")
                ],
            )
        loss = sample("later", "loss")
        self.assertEqual(loss["wire"]["auto"]["retries"], 400)
        self.assertEqual(total(loss, "auto"), 17370)
        self.assertEqual(total(loss, "auto", "deviceBytes"), 878640)
        common = sample("later", "common")
        self.assertEqual(
            common["wire"]["initial"]["deviceBytes"]
            + common["wire"]["auto"]["originBytes"],
            536171,
        )
