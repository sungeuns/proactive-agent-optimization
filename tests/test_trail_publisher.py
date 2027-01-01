"""Offline publication checks with real file replacement and a simulated shop clock."""

import html
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, call, patch

from tools import board, publish_board, pulse
from tools.woo_watch import Invalid

NOW = 1800000000
SITE = "https://shop.invalid"
RESET = {"from": None, "rows": []}


class TrailPublisher(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.source = root / "private"
        self.public = root / "published"
        self.source.mkdir(mode=0o700)
        self.public.mkdir()
        self.now = NOW
        self.until = NOW + 7200
        self.ids = list(range(10, 110))
        self.rows = [[i, f"PRODUCT-{i}", 97000, 4000, self.until] for i in self.ids]
        self.marker = {
            "version": "ow-pulse-1",
            "at": NOW - 1,
            "until": self.until,
            "next": 0,
            "ids": self.ids,
        }
        self.step = 0
        self.change()
        clock = patch.object(pulse.time, "time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.reader = Mock(side_effect=self.read)
        self.worker = self.publisher()

    def change(self, **overrides):
        self.step += 1
        self.marker.update({"tag": f"e{self.step:031x}"}, **overrides)
        path = self.source / "pulse.json"
        path.write_bytes(board.encode(self.marker))
        path.chmod(0o600)

    def read(self, ids):
        self.assertEqual(ids, ",".join(map(str, self.marker["ids"])))
        return {
            "origin": SITE,
            "format": board.VERSION,
            "rows": deepcopy(self.rows),
            "read": self.now,
        }

    def publisher(self):
        return pulse.Publisher(self.source, self.public, self.reader, changes=True)

    def file(self, name=pulse.NAME):
        return json.loads((self.public / name).read_bytes())

    def tick(self, expected="refresh"):
        self.assertEqual(self.worker.tick(), expected)
        value = self.file()
        if expected in {"edge", "retry"}:
            self.assertEqual(value, {})
            return value
        self.assertEqual(
            set(value) - {"via"},
            {"format", "origin", "read", "at", "tag", "from", "rows"},
        )
        self.assertEqual(value["format"], "ow-trail-1")
        self.assertEqual(value["origin"], SITE)
        self.assertEqual(value["at"], self.now)
        self.assertLess(self.now - value["read"], 90)
        self.assertRegex(value["tag"], r"^[0-9a-f]{32}$")
        sheet = self.file(board.NAME)
        self.assertEqual((value["read"], value["tag"]), (sheet["read"], sheet["tag"]))
        self.assertEqual({f.name for f in self.public.iterdir()}, pulse.FILES)
        for f in self.public.iterdir():
            self.assertNotIn(self.marker["tag"], f.read_text())
        return value

    def assert_reset(self, value):
        self.assertIsNone(value["from"])
        self.assertEqual(value["rows"], [])

    def assert_visible(self, priority):
        sheet = self.file(board.NAME)
        self.assertEqual(sheet["rows"], self.rows)
        self.assertEqual([r[0] for r in self.rows], sorted(r[0] for r in self.rows))
        text = (self.public / "offerwatch-board.txt").read_text().rstrip("\n")
        page = (self.public / "offerwatch-board.html").read_text()
        self.assertEqual(html.unescape(page.split("<pre>")[1].split("</pre>")[0]), text)
        expected = [
            row
            for group in (True, False)
            for row in self.rows
            if (row[0] in priority) == group
        ]
        self.assertEqual(
            text.splitlines()[2:], ["\t".join(map(str, r)) for r in expected]
        )

    def test_exact_predecessor_same_value_audit_and_expiry(self):
        first = self.tick()
        self.assert_reset(first)
        self.assert_visible(set())
        self.rows[-1][3] -= 1000
        self.rows[51][4] -= 30
        self.change()
        self.now += 1
        second = self.tick()
        self.assertNotEqual(first["tag"], second["tag"])
        self.assertEqual(second["from"], first["tag"])
        self.assertEqual(second["rows"], [self.rows[51], self.rows[-1]])
        self.assert_visible({61, 109})
        self.now += 89
        self.assertEqual(self.tick("quiet"), dict(second, at=self.now))
        self.assertEqual(self.reader.call_count, 2)
        self.now += 1
        audited = self.tick("audit")
        self.assertEqual(audited, dict(second, at=self.now, read=self.now))
        self.assert_visible({61, 109})
        self.change()
        self.assertEqual(self.tick("audit"), audited)
        self.rows[72][2] += 200
        self.change()
        third = self.tick()
        self.assertEqual(third["from"], second["tag"])
        self.assertEqual(third["rows"], [self.rows[72]])
        self.assert_visible({82})

    def test_two_updates_same_and_different_products_keep_only_latest_rows(self):
        first = self.tick()
        self.rows[1][3] = 2500
        self.change()
        self.now += 28
        middle = self.tick()
        self.rows[1][3] = 2000
        self.rows[4][3] = 3000
        self.change()
        self.now += 30
        last = self.tick()
        self.assertEqual(last["from"], middle["tag"])
        self.assertEqual(last["via"], first["tag"])
        self.assertEqual(last["rows"], [self.rows[1], self.rows[4]])
        self.change()
        self.now += 30
        self.rows[7][2] += 1
        newest = self.tick()
        self.assertEqual(newest["via"], middle["tag"])
        self.assertEqual(newest["rows"], [self.rows[i] for i in (1, 4, 7)])
        self.assert_visible({17})
        self.now += 30
        self.change()
        self.rows[12][2] += 1
        self.assertEqual(self.tick()["rows"], [self.rows[i] for i in (7, 12)])

    def test_combined_size_or_time_limit_keeps_only_the_immediate_step(self):
        self.tick()
        for group, gap in ((range(12), 20), (range(12, 17), 30), (range(1), 60)):
            for i in group:
                self.rows[i][3] += 100
            self.now += gap
            self.change()
            fresh = self.tick()
            self.assertNotIn("via", fresh)
            self.assertEqual(fresh["rows"], [self.rows[i] for i in group])

    def test_exact_sixteen_and_seventeen_row_boundaries(self):
        old = self.tick()
        for r in self.rows[-16:]:
            r[2] += 1
        self.change()
        exact = self.tick()
        self.assertEqual(exact["from"], old["tag"])
        self.assertEqual(exact["rows"], self.rows[-16:])
        self.assert_visible(set(range(94, 110)))
        for r in self.rows[-17:]:
            r[3] = 0
        self.change()
        wide = self.tick()
        self.assert_reset(wide)
        self.assert_visible(set(range(93, 110)))
        self.rows[0][2] += 1
        self.change()
        self.assertEqual(self.tick()["from"], wide["tag"])

    def test_omitted_reintroduced_and_replaced_product_require_full_sheet(self):
        original = self.tick()
        missing = self.rows.pop(-3)
        self.rows[-1][2] += 1
        self.change()
        dropped = self.tick()
        self.assert_reset(dropped)
        self.assertNotIn(missing, self.file(board.NAME)["rows"])
        self.assert_visible({109})
        self.rows.insert(-2, missing)
        self.change()
        restored = self.tick()
        self.assert_reset(restored)
        self.assert_visible({107})
        self.assertEqual(len({original["tag"], dropped["tag"], restored["tag"]}), 3)
        self.rows[-1][:2] = [110, "OTHER-110"]
        self.change(ids=[r[0] for r in self.rows])
        self.assert_reset(self.tick())
        self.assert_visible({110})

    def test_changed_rows_requires_matching_origin_format_and_id_set(self):
        before = self.read(",".join(map(str, self.ids))) | {"tag": "1" * 32}
        for extra in (
            {"origin": "https://else.invalid"},
            {"format": "other"},
            {"rows": before["rows"][:-1]},
            {"read": NOW + 1},
        ):
            self.assertEqual(pulse.changed_rows(before, before | extra), RESET)
        for field, value in (
            (1, "NEW-CODE"),
            (2, 90000),
            (3, 3000),
            (4, self.until - 1),
        ):
            after = deepcopy(before)
            after["rows"][-1][field] = value
            self.assertEqual(
                pulse.changed_rows(before, after),
                {"from": before["tag"], "rows": [after["rows"][-1]]},
            )

    def test_restart_cannot_claim_continuity_across_processes(self):
        self.tick()
        self.rows[13][3] = 0
        self.change()
        prior = self.tick()
        self.worker = self.publisher()
        fresh = self.tick()
        self.assertNotEqual(prior["tag"], fresh["tag"])
        self.assert_reset(fresh)
        self.assert_visible(set())
        self.rows[13][3] = 4000
        self.change()
        self.assertEqual(self.tick()["from"], fresh["tag"])

    def test_lost_private_update_and_short_reversal(self):
        original = self.tick()
        self.rows[-1][2] -= 3000
        self.now += 5
        self.assertEqual(self.tick("quiet")["tag"], original["tag"])
        self.rows[-1][2] += 3000
        self.now = NOW + 90
        self.assert_reset(self.tick("audit"))
        self.rows[0][3] = 0
        self.now += 89
        self.assertEqual(self.tick("quiet")["tag"], original["tag"])
        self.now += 1
        observed = self.tick()
        self.assertEqual(observed["from"], original["tag"])
        self.assertEqual(observed["rows"], [self.rows[0]])

    def test_mid_replace_failure_blocks_signal_and_recovers_from_previous_sheet(self):
        before = self.tick()
        old_json = self.file(board.NAME)
        self.rows[-1][2] += 1
        self.change()
        replace = os.replace
        seen = []

        def interrupt(src, dst):
            dest = Path(dst).name
            if dest != pulse.NAME:
                self.assertEqual(self.file(), {})
                seen.append(dest)
            if dest == board.NAME:
                raise OSError("interrupted")
            replace(src, dst)

        with (
            patch.object(publish_board.os, "replace", side_effect=interrupt),
            self.assertRaises(OSError),
        ):
            self.worker.tick()
        self.assertEqual(
            seen, ["offerwatch-board.txt", "offerwatch-board.html", board.NAME]
        )
        self.assertEqual(self.file(), {})
        self.assertEqual(self.file(board.NAME), old_json)
        self.rows[41][2] += 1
        restored = self.tick()
        self.assertEqual(restored["from"], before["tag"])
        self.assertEqual(restored["rows"], [self.rows[41], self.rows[-1]])
        self.assert_visible({51, 109})

    def test_schedule_window_and_approval_boundaries(self):
        self.change(next=NOW + 91)
        old = self.tick()
        self.now += 1
        self.tick("edge")
        self.assertEqual(self.reader.call_count, 1)
        self.rows[-1][3] = 0
        self.change(next=0)
        self.assertEqual(self.tick()["from"], old["tag"])
        self.now = self.until - 65
        self.tick("audit")
        self.now += 1
        self.tick("edge")
        self.now = self.until
        with self.assertRaises(Invalid):
            self.worker.tick()
        self.assertEqual(self.file(), {})

    def test_replace_rejects_stale_source_unapproved_item_or_deadline(self):
        old = self.tick()
        good = self.read(",".join(map(str, self.ids)))
        for kind in ("stale", "future", "id", "expiry"):
            bad = deepcopy(good)
            if kind in ("stale", "future"):
                bad["read"] = self.now + (-16 if kind == "stale" else 1)
            elif kind == "id":
                bad["rows"][0][0] = 1
            else:
                bad["rows"][-1][4] += 1
            self.change()
            self.reader.side_effect = None
            self.reader.return_value = bad
            with self.subTest(kind=kind), self.assertRaises(Invalid):
                self.worker.tick()
            self.assertEqual(self.file(), {})
            self.assertEqual(self.file(board.NAME)["tag"], old["tag"])
        self.reader.side_effect = self.read
        self.assertEqual(self.tick("audit"), old)

    def test_marker_swaps_after_staging_never_expose_a_partial_transition(self):
        start = self.tick()
        original = publish_board.replace
        self.rows[44][2] += 1
        self.change()

        def during_commit(*args, **kwargs):
            original(*args, **kwargs)
            self.change()

        with patch.object(publish_board, "replace", side_effect=during_commit):
            self.tick("retry")
        unpublished = self.file(board.NAME)["tag"]
        self.rows[33][3] = 0
        self.change()
        final = self.tick()
        self.assertEqual(final["from"], unpublished)
        self.assertEqual(final["via"], start["tag"])
        self.assertEqual(final["rows"], [self.rows[33], self.rows[44]])
        self.assert_visible({43})

    def cli(self, *args, fail=False):
        out, err = io.StringIO(), io.StringIO()

        def advance(_delay):
            self.now += 2
            self.rows[-1][3] = 0
            self.change()

        def read(host, ids, port, ca):
            if fail:
                raise OSError(self.marker["tag"])
            return self.read(ids)

        code = 0
        with (
            patch.object(
                sys,
                "argv",
                ["pulse", "shop.invalid", str(self.source), str(self.public), *args],
            ),
            patch.object(publish_board, "read_once", side_effect=read) as source,
            patch.object(pulse.time, "sleep", side_effect=advance),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            try:
                pulse.main()
            except SystemExit as exc:
                code = exc.code
        for secret in (self.marker["tag"], str(self.source), "PRODUCT-", "Traceback"):
            self.assertNotIn(secret, out.getvalue() + err.getvalue())
        return (
            code,
            [json.loads(line) for line in out.getvalue().splitlines()],
            source.call_args_list,
        )

    def test_cli_changes_is_opt_in_and_recovers_without_exposing_error(self):
        self.assertEqual(self.cli("--cha")[:2], (2, []))
        code, states, calls = self.cli(
            "--changes", "--port", "9443", "--ca", "fixture.pem", "--rounds", "2"
        )
        self.assertEqual(
            (code, [r["state"] for r in states]), (0, ["refresh", "refresh"])
        )
        self.assertEqual(
            calls,
            [
                call(
                    "shop.invalid",
                    ",".join(map(str, self.ids)),
                    9443,
                    Path("fixture.pem"),
                )
            ]
            * 2,
        )
        self.assertEqual(self.file()["rows"], [self.rows[-1]])
        self.assert_visible({109})
        self.assertEqual(
            self.cli("--changes", fail=True)[:2],
            (1, [{"round": 1, "state": "unavailable"}]),
        )
        self.assertEqual(self.file(), {})
        self.assertEqual(self.cli()[0], 0)
        self.assertEqual(self.file()["format"], "ow-signal-1")
        self.assertFalse({"from", "rows"} & self.file().keys())
        self.assert_visible(set())

    def test_recorded_woo_transitions_map_to_independent_cart_totals(self):
        archive = Path(__file__).resolve().parents[1] / "results/board-woo.json"
        phases = json.loads(archive.read_bytes())["phases"]
        previous = None
        for name in ("base", "sparse", "broad", "shipping", "stock"):
            with self.subTest(phase=name):
                phase = phases[name]
                self.now = phase["end_ms"] // 1000
                for product in phase["products"]:
                    product["permalink"] = product["permalink"].replace(
                        "http://offerwatch.invalid/", "https://offerwatch.invalid/"
                    )
                current = board.build(phase["products"], phase["check"], self.now)
                self.change(at=self.now - 5, until=self.now + 7200)
                self.reader.side_effect = None
                self.reader.return_value = deepcopy(current)
                self.rows = current["rows"]
                self.assertEqual(self.worker.tick(), "refresh")
                signal = self.file()
                self.assertEqual(signal["origin"], current["origin"])
                carts = {
                    r["sku"]: r["total"]
                    for r in phase["carts"]
                    if r["status"] == "ready"
                }
                self.assertEqual(
                    {sku: unit + fee for _, sku, unit, fee, _ in self.rows}, carts
                )
                if name == "sparse":
                    self.assertEqual(signal["from"], previous["tag"])
                    diff = [row for row in self.rows if row not in previous["rows"]]
                    self.assertEqual(len(diff), 3)
                    self.assertEqual(signal["rows"], diff)
                else:
                    self.assert_reset(signal)
                changed = {
                    r[0] for r in self.rows if not previous or r not in previous["rows"]
                }
                self.assert_visible(changed)
                self.assertNotIn(phase["check"], (self.public / pulse.NAME).read_text())
                previous = self.file(board.NAME)

    def test_recovery_if_clock_crosses_trail_limit_before_emission(self):
        first = self.tick()
        original = pulse.marker
        self.now += 89

        def advance(folder, now):
            value = original(folder, now)
            self.now = NOW + 90
            return value

        with (
            patch.object(pulse, "marker", side_effect=advance),
            self.assertRaises(Invalid),
        ):
            self.worker.tick()
        self.assertEqual(self.file(), {})
        self.assertEqual(self.tick("audit")["tag"], first["tag"])

    def test_publish_signal_failure_then_republish_after_successful_sheet(self):
        initial = self.tick()
        self.rows[-1][2] -= 1
        self.change()
        actual = pulse.emit

        def interrupted(folder, data):
            if data:
                raise OSError("disk unavailable")
            actual(folder, data)

        with (
            patch.object(pulse, "emit", side_effect=interrupted),
            self.assertRaises(OSError),
        ):
            self.worker.tick()
        self.assertEqual(self.file(), {})
        staged = self.file(board.NAME)
        self.assertNotEqual(staged["tag"], initial["tag"])
        result = self.tick("audit")
        self.assertEqual(result["tag"], staged["tag"])
        self.assertEqual(result["from"], initial["tag"])
        self.assertEqual(result["rows"], [self.rows[-1]])
        self.assert_visible({109})
