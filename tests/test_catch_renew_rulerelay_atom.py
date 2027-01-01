"""Check frozen Atom observations, private boundaries and merge decisions offline."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch
from xml.etree.ElementTree import fromstring

from optional import catch_renew_rulerelay_atom as atom


class RuleRelayAtomTest(unittest.TestCase):
    def test_default_never_invokes_reader(self):
        with patch.object(atom, "capture", side_effect=AssertionError("no PHP")):
            report = atom.compute()
        self.assertEqual(report["documents"], 8)
        self.assertEqual(report["grouped"], [7, 4, None, 0])
        cases = report["cases"]
        self.assertEqual(
            cases["missed"],
            {
                "matched": 1,
                "missing": ["R8"],
                "obsolete": ["R3", "R4", "R5", "R7"],
                "outdated": ["R2", "R6"],
            },
        )
        self.assertEqual(
            cases["replace"],
            {"matched": 3, "missing": ["R1"], "obsolete": [], "outdated": []},
        )
        self.assertEqual(cases["merge"]["matched"], 4)
        self.assertEqual(cases["merge"]["obsolete"], ["R3", "R4", "R5", "R7"])
        self.assertEqual(cases["merge_deletions"], cases["origin"])
        self.assertEqual(
            cases["origin"],
            {"matched": 4, "missing": [], "obsolete": [], "outdated": []},
        )

    def test_namespace_and_item_counts(self):
        docs, _ = atom.fixtures()
        self.assertEqual(
            list(map(len, docs)), [1783, 1192, 995, 1355, 903, 759, 404, 568]
        )
        for index, raw in enumerate(docs):
            root = fromstring(raw)
            self.assertEqual(root.tag, "{http://www.w3.org/2005/Atom}feed")
            self.assertEqual(
                len(root.findall("{http://purl.org/syndication/history/1.0}complete")),
                1,
            )
            entries = root.findall("{http://www.w3.org/2005/Atom}entry")
            self.assertEqual(len(entries), [7, 4, 3, 3, 1, 1, 0, 1][index])
            tombs = root.findall(
                "{http://purl.org/atompub/tombstones/1.0}deleted-entry"
            )
            self.assertEqual(
                [x.attrib["ref"].split("/")[-1] for x in tombs],
                ["R3", "R4", "R5", "R7"] if index == 3 else [],
            )
            self.assertNotRegex(
                raw.decode(),
                r"Local window|오전|wdr_|modified_by|conditions|percent|%|OW-Q",
            )

    def test_alias_change_and_inclusive_end(self):
        rows = json.loads(atom.DATA.read_bytes())["documents"]
        previous, current = [row["items"] for row in rows[:2]]
        self.assertEqual(
            current["R1"], ["1", "2032-01-01T00:00:00Z", "2032-01-01T00:10:01Z"]
        )
        self.assertEqual(previous["R2"][1:], current["R2"][1:])
        self.assertEqual((previous["R2"][0], current["R2"][0]), ("1", "2"))
        self.assertEqual(
            current["R6"], ["2", "2032-01-01T05:30:00Z", "2032-01-01T05:40:01Z"]
        )
        self.assertEqual(rows[-2]["items"], {})
        self.assertEqual(rows[-1]["items"], {"schedule": [3, []]})

    def test_tampered_result_fails_closed(self):
        source = json.loads(atom.DATA.read_bytes())
        for path, value in [
            (("simplepie",), "1.8.0"),
            (("php_sha256",), ""),
            (("inputs", 1, "sha256"), ""),
            (("documents", 1, "complete"), True),
            (("documents", 2, "items", "R1"), []),
            (("documents", 3, "removed"), ["R4", "R5", "R7"]),
            (("documents", 5, "items", "schedule", 0), 1),
            (("documents", 6, "items"), {"schedule": [3, []]}),
            (("documents", 7, "items"), {}),
        ]:
            changed = deepcopy(source)
            pointer = changed
            for key in path[:-1]:
                pointer = pointer[key]
            pointer[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                atom.audit(changed)
        with patch.object(atom, "PIN", ""), self.assertRaises(ValueError):
            atom.compute()
