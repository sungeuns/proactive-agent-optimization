"""FirstBasket gzip replay and CLI checks with one local watch."""

import json
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tools import offerwatch_renew_firstbasket_link as link

book, codec, watch = link.book, link.codec, link.watch


class Transfer(TestCase):
    def setUp(self):
        self.doc = link.confirm.cli.demo()
        self.doc["frames"][1][3] += 1
        self.doc["frames"][2][3] -= 1
        self.old = book.cut(self.doc, 2)

    def test_all_cursors_and_overlap(self):
        for after in range(5):
            raw = link.positions(self.doc, after)
            tag, base, thresholds, changes, digest = codec.decompress(raw)
            adaptive = link.write(self.doc, after)
            self.assertLessEqual(len(adaptive), len(raw))
            self.assertEqual(tag, link.TAG)
            self.assertEqual(base, book.packet(self.doc, after).get("base"))
            self.assertEqual(thresholds, [f[3] for f in self.doc["frames"][after:]])
            self.assertEqual(
                changes,
                codec.decompress(codec.write(book.basic(self.doc), after, "changes")),
            )
            self.assertEqual(digest, book.checkpoint(self.doc))
            for n in range(5):
                previous = book.cut(self.doc, n) if n else None
                if n < after:
                    with self.assertRaises(ValueError):
                        link.read(raw, previous)
                else:
                    self.assertEqual(link.read(raw, previous), self.doc)
                    self.assertEqual(link.read(adaptive, previous), self.doc)

    def test_threshold_forks(self):
        for i in range(2):
            fork = deepcopy(self.doc)
            fork["frames"][i][3] += 1
            self.assertEqual(book.basic(fork), book.basic(self.doc))
            for cursor in range(3):
                with self.assertRaises(ValueError):
                    link.read(link.write(fork, cursor), self.old)

    def test_no_rollback_or_switch(self):
        for after in (0, 1):
            for other in (
                book.cut(self.old, 1),
                self.doc | {"shop": "other"},
                self.doc | {"series": "other"},
                self.doc | {"until": self.doc["until"] + 1},
            ):
                with self.assertRaises(ValueError):
                    link.read(link.write(other, after), self.old)

    def test_schema_and_checkpoints(self):
        msg = codec.decompress(link.positions(self.doc, 2))
        for field, value in (
            (0, "wrong"),
            (1, None),
            (2, None),
            (2, [1]),
            (2, [1, False]),
            (2, [0, 1]),
            (2, [110000, 110000]),
            (3, []),
            (4, "wrong"),
        ):
            bad = deepcopy(msg)
            bad[field] = value
            with self.assertRaises(ValueError):
                link.read(codec.compress(bad), self.old)
        full = codec.decompress(link.positions(self.doc))
        full[1] = book.checkpoint(self.old)
        with self.assertRaises(ValueError):
            link.read(codec.compress(full), self.old)

    def test_invalid_relay_changes(self):
        for pos, value in ((0, 1), (999, 0), (1, -1), (1, False), (1, 59999)):
            msg = codec.decompress(link.positions(self.doc, 2))
            msg[3][7][0][-1][:2] = [pos, value]
            with self.assertRaises(ValueError):
                link.read(codec.compress(msg), self.old)
        for cursor in (-1, True, 5):
            with self.assertRaises(ValueError):
                link.write(self.doc, cursor)

    def test_threshold_range_even_if_checkpoint_matches(self):
        for threshold in (False, 0, -1, 10**10, "110000", None):
            forged = deepcopy(self.doc)
            forged["frames"][2][3] = threshold
            msg = codec.decompress(link.positions(self.doc, 2))
            msg[2][0] = threshold
            msg[-1] = book.checkpoint(forged)
            with self.assertRaises(ValueError):
                link.read(codec.compress(msg), self.old)

    def test_new_lower_id_and_return_after_absence(self):
        doc = deepcopy(self.doc)
        doc["frames"][1][4].insert(0, [7, "NEW", 5000])
        doc["frames"][2][4].insert(0, [7, "NEW", None])
        doc["frames"][3][4].insert(0, [7, "NEW", 0])
        for after in range(1, 5):
            self.assertEqual(
                link.read(link.write(doc, after), book.cut(doc, after)), doc
            )

    def test_direct_rejects_forks(self):
        small = link.write(self.doc, 1)
        record = codec.decompress(small)
        self.assertEqual(record[0], link.DIRECT)
        for field, replacement in [(1, "no"), (2, True), (3, []), (4, "no")]:
            damaged = deepcopy(record)
            damaged[field] = replacement
            with self.assertRaises(ValueError):
                link.read(codec.compress(damaged), self.old)
        with self.assertRaises(ValueError):
            link.read(small)
        altered = deepcopy(self.doc)
        altered["frames"][1][3] += 1
        with self.assertRaises(ValueError):
            link.read(link.write(altered, 1), self.old)

    def test_large_suffix_uses_positions(self):
        d = deepcopy(self.doc)
        for j in range(60):
            d["frames"].append(
                [
                    j + 5,
                    1900000030,
                    5000,
                    110000,
                    [[i + 100, "ITEM-" + str(i), 10000 + j + i] for i in range(10)],
                ]
            )
        d["to"] = 64
        raw = link.write(d, 2)
        self.assertEqual(codec.decompress(raw)[0], link.TAG)
        self.assertEqual(link.read(raw, self.old), d)

    def test_maximum_editions(self):
        doc = deepcopy(self.doc)
        for i in range(5, 129):
            doc["frames"].append(
                [i, 1900000030, 5000 + i, 110000 - i, [[100, "ITEM-0", 60000 + i]]]
            )
        doc["to"] = 128
        self.assertEqual(link.read(link.write(doc)), doc)
        prior = book.cut(doc, 127)
        self.assertEqual(link.read(link.write(doc, 127), prior), doc)

    def test_other_commands_delegate(self):
        for command in ("confirm", "mcp", "follow", "start"):
            with (
                patch.object(sys, "argv", ["basket", command]),
                patch.object(link.confirm, "main", return_value=17) as fn,
            ):
                self.assertEqual(link.main(), 17)
                fn.assert_called_once_with()


class Command(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.board = Path(directory.name) / "public.json"
        self.db = self.board.with_name("private.db")
        self.file = self.board.with_name("suffix.gz")
        self.doc = link.confirm.cli.demo()
        now = watch.now() // 1000
        self.doc["until"] = now + 3600
        # Only the shipping threshold changes. No product edits are required.
        for j, frame in enumerate(self.doc["frames"]):
            frame[1] = now - 10 + j
            if j:
                frame[4] = []
        self.doc["frames"][1][3] += 1
        self.board.write_bytes(book.encode(self.doc))
        watch.start(
            self.db, book.cut(self.doc, 1), ["ITEM-0", "ITEM-1"], 110000, "discount"
        )

    def cli(self, *args, raw=b"", code=0):
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-m", link.__name__, *args],
            input=raw,
            capture_output=True,
            check=False,
            timeout=15,
            cwd=Path(__file__).resolve().parents[1],
        )
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            self.assertEqual(result.stdout, b"")
            self.assertEqual(json.loads(result.stderr)["action"], "hold")
        return result.stdout

    def test_shipping_only_stdin_and_file(self):
        raw = self.cli("pack", "--board", self.board, "--after", "1")
        self.assertEqual(raw, link.write(self.doc, 1))
        self.file.write_bytes(raw)
        via_file = self.cli("sync", "--db", self.db, "--file", self.file)
        replay = self.cli("sync", "--db", self.db, raw=raw)
        self.assertEqual(replay, via_file)
        self.assertEqual(json.loads(replay)["action"], "check_cart")
        self.assertEqual(json.loads(replay)["total"], 110000)
        self.assertEqual(watch.load(self.db)["board"], self.doc)

    def test_bad_sync_has_no_effect(self):
        baseline = watch.load(self.db)
        for raw in (b"bad gzip", link.write(self.doc, 1)[:-2], link.write(self.doc, 2)):
            self.cli("sync", "--db", self.db, raw=raw, code=2)
            self.assertEqual(watch.load(self.db), baseline)
        self.cli("pack", "--board", self.board, "--after", "5", code=2)

    def test_cancelled(self):
        watch.cancel(self.db)
        out = self.cli("sync", "--db", self.db, "--file", self.file)
        self.assertEqual(json.loads(out), {"action": "cancelled"})
        self.assertEqual(watch.load(self.db), {"active": False})
