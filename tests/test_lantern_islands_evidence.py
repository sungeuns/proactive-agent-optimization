"""Check paired eligibility, scope, expiry and pre-deadline display evidence."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_islands as replay

exp = replay.exp
content = replay.r.content
WARNING = replay.agent.WARNING
MARKER = replay.r.MARKER


class IslandsEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.pages = [replay.d.b.Page(**entry) for entry in cls.doc["pages"]]
        cls.ids = cls.doc["setup"]["ids"]
        cls.bg = cls.doc["background"]
        cls.cases = list(exp.cases())
        cls.rows = cls.doc["rows"]
        cls.index = {
            row["kind"]: i for i, row in enumerate(cls.rows) if row["kind"] != "clean"
        }

    def test_recorded_comparison_and_denominators(self):
        scores = replay.check(self.doc)
        self.assertEqual(
            scores, {"old": 8, "bulk": 13, "static": 13, "recheck": 13, "plain": 13}
        )
        self.assertEqual(len(self.rows), 18)
        self.assertEqual((self.doc["requests"], self.doc["orders"]), (274, 0))
        targets = [
            r
            for r in self.rows
            if r["reference"]["total"] is None and r["truth"]["total"] == 94200
        ]
        self.assertEqual(len(targets), 16)
        self.assertEqual(
            sorted(r["kind"] for r in targets if r["quote"] is None),
            ["bridge", "overlap", "unknown"],
        )
        for r in self.rows:
            self.assertEqual(set(r["observed"]), {"old", "bulk", "static", "recheck"})
            self.assertEqual(
                content(r["observed"]["bulk"]), content(r["observed"]["recheck"])
            )
            self.assertEqual(
                r["lanes"]["bulk"]["choice"], r["lanes"]["plain"]["choice"]
            )
            if r["kind"] in ("bridge", "overlap", "unknown", "existing", "denied"):
                self.assertTrue(
                    all(lane["send"] is None for lane in r["lanes"].values())
                )

    def test_complete_enrollment_and_unrelated_offers(self):
        for n in (1, 10, 100, 151):
            rows = [r for r in self.rows if r["n"] == n and r["kind"] == "clean"]
            self.assertEqual([r["reverse"] for r in rows], [False, True])
            for r in rows:
                baseline = replay.d.parse(content(r["baseline"]))
                now = replay.d.parse(content(r["observed"]["bulk"]))
                self.assertEqual((len(now.offers), len(baseline.offers)), (n, n))
                self.assertEqual(now.validate(), baseline.validate() + 1)
                self.assertEqual(now.offers[:-1], baseline.offers[:-1])
                self.assertEqual(now.offers[-1].code, baseline.offers[-1].code)
                self.assertEqual(now.offers[-1].items[-1], (self.ids[220], "BEAM-17"))
                self.assertEqual(r["build"]["rows"], 442 + n)
        for k in ("email", "collision", "hidden", "amount", "private"):
            row = self.rows[self.index[k]]
            public = content(row["observed"]["bulk"])
            self.assertTrue(public.startswith(WARNING))
            self.assertEqual(content(row["observed"]["old"]), MARKER)
            self.assertEqual(content(row["observed"]["static"]), public + "\n")
            self.assertEqual(
                len(replay.d.parse(public.removeprefix(WARNING)).offers), 143
            )
            with self.assertRaises(ValueError):
                replay.d.parse(public)
            self.assertNotIn(self.bg["rows"][0]["code"], public)
            self.assertEqual(len(replay.d.parse(content(row["restored"])).offers), 151)

    def test_no_product_split_across_visible_and_withheld_offers(self):
        # Walk the archived product edges directly, without the renderer oracle.
        for kind in (
            "email",
            "collision",
            "hidden",
            "amount",
            "private",
            "bridge",
            "overlap",
            "denied",
        ):
            row = self.rows[self.index[kind]]
            source = self.bg["rows"].copy() + row["current"]["rows"]
            if kind == "overlap":
                source[0] = row["overlap"]["rows"][0]
            offers = replay.d.parse(
                content(row["observed"]["bulk"]).removeprefix(WARNING)
            ).offers
            visible = {offer.code for offer in offers}
            self.assertNotIn(source[-1 if kind == "denied" else 0]["code"], visible)
            products = {i for offer in offers for i, _ in offer.items}
            for event in source:
                if event["code"] not in visible:
                    self.assertTrue(products.isdisjoint(event["members"]))

    def test_uncertain_or_connected_scope(self):
        for k, n in (("bridge", 142), ("overlap", 148), ("denied", 149)):
            row = self.rows[self.index[k]]
            html = content(row["observed"]["bulk"])
            self.assertTrue(html.startswith(WARNING))
            self.assertEqual(len(replay.d.parse(html.removeprefix(WARNING)).offers), n)
            self.assertNotIn(row["current"]["rows"][0]["code"], html)
            if k != "denied":
                naive = exp.oracle(
                    self.ids, self.bg, 151, k, row["current"], skip_only=True
                )
                self.assertIn(row["current"]["rows"][0]["code"], naive)
        unknown = self.rows[self.index["unknown"]]["observed"]
        self.assertEqual(
            [content(unknown[k]) for k in exp.ROUTES], ["", MARKER, MARKER, MARKER]
        )

    def test_pinned_archive_sources_and_identity(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        sources = self.doc["sources"].copy()
        for k in (
            exp.PLAN,
            exp.PHP,
            "optional/lantern_islands_run.py",
            "tools/lantern_islands.py",
            "tools/lantern_islands_plugin.py",
            "woocommerce/offerwatch-islands/offerwatch-islands.php",
        ):
            self.assertIn(k, sources)
        sources[exp.PHP] = "0" * 64
        pages = deepcopy(self.doc["pages"])
        pages[2]["slug"] = "ow-return"
        for change in (
            {"sources": sources},
            {"writer": "return"},
            {"orders": 1},
            {"pages": pages},
            {"versions": {**self.doc["versions"], "timezone": "UTC"}},
        ):
            with (
                self.subTest(field=next(iter(change))),
                self.assertRaises(RuntimeError),
            ):
                replay.check({**self.doc, **change})

    def trial_args(self):
        return (
            self.ids,
            self.bg,
            self.pages,
            self.bg["finish"],
            {r["code"] for r in self.bg["rows"]},
        )

    def reject(self, source, edits, verify):
        for path, value in edits:
            with self.subTest(path=path):
                data = deepcopy(source)
                node = data
                for key in path[:-1]:
                    node = node[key]
                original = node[path[-1]]
                self.assertNotEqual((type(original), original), (type(value), value))
                node[path[-1]] = value
                with self.assertRaises((RuntimeError, ValueError)):
                    verify(data)

    def challenge(self, index, edits):
        if isinstance(index, str):
            index = self.index[index]
        self.reject(
            self.rows[index],
            edits,
            lambda row: replay.trial(row, self.cases[index], *self.trial_args()),
        )

    def test_scope_and_preparation_tampering(self):
        row = self.rows[0]
        self.challenge(
            0,
            [
                (("n",), True),
                (("reverse",), True),
                (("initial", "path"), self.pages[0].path()),
                (("approved", "approved"), True),
                (("approved", "page"), self.pages[0].page),
                (("build", "rows"), 442),
                (("build", "rows"), 443.0),
                (("build", "bytes"), 65536),
                (("build", "bytes"), True),
                (("build", "action"), "clear"),
                (("build", "start"), row["initial"]["start"]),
                (
                    ("baseline", "data", "content", "rendered"),
                    WARNING + content(row["baseline"]),
                ),
                (("current", "rows", 0, "members"), [self.ids[220]]),
                (("current", "rows", 0, "end"), 1),
                (("saved", "page"), self.pages[1].page),
                (("observed", "bulk", "path"), self.pages[1].path()),
                (("observed", "bulk", "cache"), None),
                (("observed", "bulk", "wire"), False),
                (("observed", "recheck", "data", "content", "protected"), True),
                (("observed", "recheck", "n"), 2),
                (("observed", "static", "cpu"), 0),
                (("observed", "old", "us"), 0),
                (("lanes", "plain", "choice"), None),
                (("observed",), {"bulk": row["observed"]["bulk"]}),
            ],
        )

    def test_faults_and_repairs_cannot_be_swapped(self):
        row = self.rows[self.index["email"]]
        bulk = content(row["observed"]["bulk"])
        good = content(row["restored"])
        self.challenge(
            "email",
            [
                (("fault", "case"), "hidden"),
                (("repair", "case"), "visible"),
                (
                    ("observed", "bulk", "data", "content", "rendered"),
                    bulk.removeprefix(WARNING),
                ),
                (("observed", "bulk", "data", "content", "rendered"), good),
                (("observed", "old", "data", "content", "rendered"), bulk),
                (("restored", "data", "content", "rendered"), bulk),
            ],
        )
        self.challenge(
            "overlap",
            [
                (("overlap", "rows", 0, "members"), [self.ids[0]]),
                (("reset", "rows", 0, "members"), [self.ids[220]]),
            ],
        )
        self.challenge(
            "unknown", [(("observed", "bulk", "data", "content", "rendered"), good)]
        )

    def test_guest_and_display_clocks(self):
        row = self.rows[0]
        end = row["previous"]["rows"][0]["end"] * 1000
        self.challenge(
            0,
            [
                (("reference", "total"), 94200),
                (("truth", "total"), None),
                (("quote",), None),
                (
                    ("quote", "code"),
                    "XXXX0000" if row["quote"]["code"] != "XXXX0000" else "YYYY0000",
                ),
                (("quote", "total"), 94201),
                (("quote", "http"), [200, 201, 400]),
                (("quote", "start"), end - 599),
                (("quote", "finish"), end),
                (("lanes", "bulk", "send"), row["quote"]["finish"] - 1),
                (("lanes", "plain", "send"), end - 599),
                (("lanes", "bulk", "at"), row["initial"]["start"]),
                (("lanes", "bulk", "first"), float(row["lanes"]["bulk"]["first"])),
                (("lanes", "bulk", "first"), end - row["lanes"]["bulk"]["ms"]),
            ],
        )
        self.challenge("denied", [(("truth", "total"), 94200)])
        self.challenge("existing", [(("reference", "total"), None)])
        self.challenge("bridge", [(("lanes", "bulk", "ms"), 500)])
        self.assertFalse(replay.success({"different": True, "ms": 500}))
        self.assertFalse(replay.success({"different": False, "ms": 499}))
        self.assertTrue(replay.success({"different": False, "ms": 500}))

    def test_retirement_and_revocation(self):
        control = self.doc["controls"]
        full = content(control["full"])
        retired = content(control["retired"])
        self.assertEqual(len(replay.d.parse(full).offers), 151)
        self.assertEqual(len(replay.d.parse(retired).offers), 150)
        self.assertNotIn(control["extra"]["rows"][0]["code"], retired)
        for k in ("unprepared", "rejected", "prior", "withdrawn", "lost"):
            self.assertEqual(content(control[k]), MARKER)
        end = control["extra"]["rows"][0]["end"] * 1000
        self.reject(
            control,
            [
                (("retired", "start"), end - 1),
                (("retired", "data", "content", "rendered"), full),
                (("revoke", "case"), "expired"),
                (("clear", "action"), "build"),
                (("renewed", "approved"), 151),
                *(
                    ((k, "data", "content", "rendered"), retired)
                    for k in ("unprepared", "rejected", "prior", "withdrawn", "lost")
                ),
            ],
            lambda edits: replay.controls(edits, *self.trial_args()),
        )

    def test_independent_short_windows(self):
        rows = self.doc["sprints"]
        self.assertEqual(
            [r["mode"] for r in rows],
            ["static", "old", "bulk", "bulk", "old", "static"],
        )
        self.assertEqual(len({r["previous"]["rows"][0]["code"] for r in rows}), 6)
        self.assertEqual(
            [replay.success(r["lane"]) for r in rows],
            [True, False, True, True, False, True],
        )
        for row in rows:
            remaining = row["previous"]["rows"][0]["end"] * 1000 - row["log"]["start"]
            self.assertTrue(1000 <= remaining <= 1100)
        row = rows[2]
        end = row["previous"]["rows"][0]["end"] * 1000
        self.reject(
            row,
            [
                (("mode",), "old"),
                (("log", "start"), end - 1101),
                (("log", "start"), end - 999),
                (("log", "path"), self.pages[1].path()),
                (("lane", "at"), row["log"]["start"] - 1),
            ],
            lambda changed: replay.sprint(changed, "bulk", *self.trial_args()),
        )


if __name__ == "__main__":
    unittest.main()
