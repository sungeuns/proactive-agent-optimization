"""Independent replay of appointment and withdrawal revisions. No reader installs."""

import hashlib
import json
import unittest
import xml.etree.ElementTree as ET
from collections import Counter

from optional import amend_feed as lab


class AmendFeed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.REPORT.read_bytes())
        cls.cases = cls.report["cases"]
        cls.lookup = {(c["format"], c["policy"], c["name"]): c for c in cls.cases}

    def test_sources_and_evidence(self):
        self.assertEqual(self.report["module_sum"], lab.SUM)
        self.assertEqual(self.report["blogwatcher"], "0.0.4")
        self.assertEqual(self.report["newsboat"], "2.38.0")
        self.assertEqual(len(self.lookup), 34)
        total = 0
        for c, sample in zip(self.cases, lab.scenarios(), strict=True):
            fmt, policy, name, polls, truth = sample
            self.assertEqual(
                [c[k] for k in ("format", "policy", "name", "polls", "truth")],
                list(sample),
            )
            docs = [lab.fixture(fmt, policy, p, name == "tie") for p in polls]
            self.assertEqual(
                c["sha256"], [hashlib.sha256(x.encode()).hexdigest() for x in docs]
            )
            self.assertEqual(len(docs), len(truth))
            self.assertEqual(
                c["direct"], lab.reconcile(docs) if policy == "tombstone" else None
            )
            self.assertEqual(set(c["readers"]), set(lab.READERS))
            for reader, scans in c["readers"].items():
                previous = set()
                for xml, obs in zip(docs, scans, strict=True):
                    total += 1
                    self.assertTrue(set(obs["new"]) <= set(obs["saved"]))
                    self.assertLessEqual(len(obs["new"]), 1)
                    self.assertTrue(all(lab.title(i) in xml for i in obs["new"]))
                    self.assertTrue(
                        set(obs["saved"])
                        <= previous | {i for i in lab.DUE if lab.title(i) in xml}
                    )
                    if reader == "blogwatcher" or policy == "events":
                        self.assertEqual(set(obs["saved"]), previous | set(obs["new"]))
                    previous = set(obs["saved"])
        self.assertEqual(total, 510)

    def test_wire_identifiers_and_clocks(self):
        for fmt, policies in lab.CASES.items():
            for policy in policies:
                xml = [ET.fromstring(lab.fixture(fmt, policy, [n])) for n in lab.DUE]
                tuple_rows = []
                for step, doc in enumerate(xml, 1):
                    records = doc.findall(
                        "channel/item" if fmt == "rss" else "{*}entry"
                    )
                    if step == 3 and policy in ("tombstone", "omit"):
                        self.assertEqual(len(records), 1)
                        if policy == "tombstone":
                            self.assertEqual(
                                doc.find("{" + lab.DELETED + "}deleted-entry").attrib,
                                {"when": lab.iso(3), "ref": lab.KEY},
                            )
                        continue
                    self.assertEqual(len(records), 2)
                    item = records[-1]
                    if fmt == "rss":
                        record = (
                            item.findtext("guid"),
                            item.findtext("link"),
                            item.findtext("pubDate"),
                        )
                    else:
                        record = (
                            item.findtext("{*}id"),
                            item.find("{*}link").get("href"),
                            item.findtext("{*}updated"),
                        )
                    self.assertEqual(record[0], record[1])
                    self.assertEqual(lab.number(item.findtext("{*}title")), step)
                    tuple_rows.append(record)
                self.assertEqual(
                    len({r[0] for r in tuple_rows}), 4 if policy == "events" else 1
                )
                self.assertEqual(
                    len({r[2] for r in tuple_rows}),
                    1
                    if fmt == "rss" and policy in ("omit", "edit")
                    else len(tuple_rows),
                )

    def test_withdrawal_and_reissue(self):
        c = self.lookup["atom", "tombstone", "ordered"]
        for reader, scans in c["readers"].items():
            self.assertEqual(scans[2]["new"], [])
            self.assertEqual(scans[2]["saved"], [1] if reader == "blogwatcher" else [2])
        self.assertEqual(c["direct"], ["11:00", "10:00", None, "13:00"])
        for fmt in lab.CASES:
            explicit = self.lookup[fmt, "edit", "ordered"]["readers"]
            self.assertEqual(explicit["blogwatcher"][2], {"new": [], "saved": [1]})
            self.assertEqual(explicit["newsboat"][2], {"new": [], "saved": [3]})
            self.assertEqual(explicit["reset"][2], {"new": [3], "saved": [3]})
            for scans in self.lookup[fmt, "events", "ordered"]["readers"].values():
                self.assertEqual([s["new"] for s in scans], [[1], [2], [3], [4]])
                self.assertEqual(scans[-1]["saved"], [1, 2, 3, 4])

    def test_older_arrival_and_missing_cancel(self):
        for fmt in lab.CASES:
            for scans in self.lookup[fmt, "events", "late"]["readers"].values():
                self.assertEqual([s["new"] for s in scans], [[1], [3], [2], [], [4]])
                self.assertEqual(
                    lab.replay(scans, False), ["11:00", None, "10:00", "10:00", "13:00"]
                )
                self.assertEqual(
                    lab.replay(scans, True), ["11:00", None, None, None, "13:00"]
                )
            for scans in self.lookup[fmt, "events", "missed"]["readers"].values():
                self.assertEqual(lab.replay(scans, True)[2], "10:00")
        baseline = self.lookup["atom", "tombstone", "ordered"]["sha256"]
        gap = self.lookup["atom", "tombstone", "missed"]
        self.assertEqual(gap["sha256"][1:3], [baseline[1]] * 2)
        self.assertEqual(gap["direct"][2], "10:00")

    def test_tombstone_ties_reordering_and_wrong_feed(self):
        for name in ("mixed", "tie"):
            c = self.lookup["atom", "tombstone", name]
            self.assertEqual(c["direct"], ["11:00", "10:00", None, None, "13:00"])
        first = lab.fixture("atom", "tombstone", [2])
        withdrawn = lab.fixture("atom", "tombstone", [3])
        self.assertEqual(
            lab.reconcile([first, withdrawn.replace(lab.KEY, lab.ANCHOR)]),
            ["10:00", "10:00"],
        )
        self.assertEqual(
            lab.reconcile([first, withdrawn.replace(lab.iso(3), lab.iso(1))]),
            ["10:00", "10:00"],
        )
        with self.assertRaises(ValueError):
            lab.reconcile([first, withdrawn.replace(lab.FEED, lab.FEED + "2")])
        with self.assertRaises(ValueError):
            lab.number("OTHER v3 cancelled")

    def test_appointment_state_accuracy(self):
        for fmt, policies in lab.CASES.items():
            for policy in policies:
                for reader in lab.READERS:
                    matches = Counter()
                    for name in lab.TRACKS:
                        c = self.lookup[fmt, policy, name]
                        truth = [lab.DUE[n] for n in c["truth"]][1:]
                        matches["steps"] += len(truth)
                        for ordered in (True, False):
                            observed = lab.replay(c["readers"][reader], ordered)[1:]
                            matches[ordered] += sum(
                                a == b for a, b in zip(observed, truth, strict=True)
                            )
                        if c["direct"] is not None:
                            matches["direct"] += sum(
                                a == b
                                for a, b in zip(c["direct"][1:], truth, strict=True)
                            )
                    self.assertEqual(matches["steps"], 16)
                    if policy == "events":
                        expected = (13, 15)
                    elif reader != "reset":
                        expected = (1, 1)
                    elif policy in ("omit", "tombstone"):
                        expected = (9, 9)
                    else:
                        expected = (14, 15)
                    self.assertEqual((matches[False], matches[True]), expected)
                    if policy == "tombstone":
                        self.assertEqual(matches["direct"], 15)
