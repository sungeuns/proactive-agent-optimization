"""Replay actual page slices against the anonymous rank model, including deletions."""

import json
import unittest
from itertools import product

from optional import lantern_folio_history as f


def pages(rows, q, overlap=0):
    """Straight page requests through the end, including the first empty response."""
    output = []
    start = 0
    while True:
        output.append(rows[start : start + q])
        if start + q >= len(rows):
            return output
        start += q - overlap


def actual(events, q, overlap=0):
    # Explicit list assembly rather than offset arithmetic on occurrence counts.
    old = [i for i, ch in enumerate(events) if ch != "B"]
    new = [i for i, ch in enumerate(events) if ch != "A"]
    keep = {i for i, ch in enumerate(events) if ch == "C"}
    added = set(new) - set(old)
    gone = set(old) - set(new)
    left, right = pages(old, q, overlap), pages(new, q, overlap)

    def cost(reads, rows):
        seen = set(rows)
        return reads, len(keep - seen), len(added - seen), len(gone & seen)

    for i in range(1, len(left)):
        prefix = [k for row in left[:i] for k in row]
        suffix = pages(new[i * (q - overlap) :], q, overlap)
        mixed = prefix + [k for row in suffix for k in row]
        requests = i + len(suffix)
        results = {"offset": cost(requests, mixed)}
        if overlap:
            mismatch = left[i - 1][-overlap:] != suffix[0][:overlap]
            results["restart"] = (
                cost(i + 1 + len(right), new) if mismatch else results["offset"]
            )
            offset = i * (q - overlap)
            front = suffix[0]
            while offset and (not front or front[0] > prefix[-1]):
                offset = max(0, offset - q)
                front = new[offset : offset + q]
                requests += 1
                mixed += front
            results["backfill"] = cost(requests, mixed)
            yield {
                "stable": len(keep),
                "new": len(added),
                "mismatch": mismatch,
                "rules": results,
            }
            continue
        if len(old) != len(new):
            more = right[i - 1] if i <= len(right) else []
            results["repair"] = cost(requests + 1, mixed + more)
            results["restart"] = cost(i + 1 + len(right), new)
        else:
            results["repair"] = results["restart"] = results["offset"]
        cursor = pages([e for e in new if e > prefix[-1]], q)
        results["cursor"] = cost(
            i + len(cursor), prefix + [k for row in cursor for k in row]
        )
        results["pinned"] = cost(len(left), old)
        fixed = [k for p in left[i:] for k in p if k in new]
        results["fixed_ids"] = cost(len(left), prefix + fixed)
        yield {
            "after": i,
            "stable": len(keep),
            "new": len(added),
            "same_pages": len(left) == len(right),
            "same_total": len(old) == len(new),
            "duplicates": len(mixed) - len(set(mixed)),
            "rules": results,
        }


class FolioTests(unittest.TestCase):
    def test_exhaustive_switches_by_list_assembly(self):
        for symbols in product("ABCD", repeat=6):
            trace = "".join(symbols)
            for q, overlap in ((2, 0), (3, 0), (3, 1), (3, 2)):
                self.assertEqual(
                    list(f.boundaries(trace, q, overlap)),
                    list(actual(trace, q, overlap)),
                    (trace, q, overlap),
                )

    def test_gaps_larger_than_pages_and_out_of_range(self):
        for pattern in (
            "A" * 264 + "C" * 251 + "B" * 264,
            "A" * 510,
            "C" * 10 + "B" * 202 + "C" * 403,
        ):
            for overlap in (0, 1, 20):
                self.assertEqual(
                    list(f.boundaries(pattern, 100, overlap)),
                    list(actual(pattern, 100, overlap)),
                )
        with self.assertRaises(ValueError):
            list(f.boundaries("CCC", 2, 2))

    def test_cap_only_includes_keys_in_both_displays(self):
        self.assertEqual(f.limited("ABCDBC", 3), "ABCD")
        self.assertEqual(f.limited("ABCADC", 4), "ABCADB")
        self.assertEqual(f.limited("AAABBC", 4), "")

    def test_replay_misses_new_offer_before_boundary(self):
        s = next(f.boundaries("BCCCCCC", 3, 1))
        self.assertEqual(s["rules"]["backfill"][1:3], (0, 1))
        self.assertEqual(s["rules"]["restart"][1:3], (0, 0))

    def test_real_hidden_case_preserves_total_order_and_uniqueness(self):
        raw = json.loads(f.OUT.read_bytes())
        _, _, branches = next(row for row in raw["series"]["city_oct"] if row[0] == 682)
        ordered = f.decode(branches[15])
        before = [i for i, k in enumerate(ordered) if k != "B"]
        after = [i for i, k in enumerate(ordered) if k != "A"]
        mixed = before[:100] + after[100:]
        self.assertEqual((len(before), len(after), len(mixed)), (177, 177, 177))
        self.assertEqual(sorted(set(mixed)), mixed)
        active = {i for i, k in enumerate(ordered) if k == "C"}
        self.assertEqual((len(active), len(active - set(mixed))), (148, 9))
        self.assertEqual(list(actual(ordered, 100)), list(f.boundaries(ordered, 100)))

    def test_limits_digest_and_canonical_encoding(self):
        self.assertEqual(f.decode("1A4C2D"), "ACCCCDD")
        for bad in ("", "01A", "1A1A", "1X", "0B", "2A9", "999999C"):
            with self.assertRaises(ValueError):
                f.decode(bad)
        report = json.loads(f.OUT.read_bytes())
        report["series"]["city_oct"][0][2] = ["1C"]
        with self.assertRaises(ValueError):
            f.evaluate(report)

    def test_both_chains_both_orders_and_remaining_discovery_gap(self):
        data = f.verify()
        expected = {
            "city_oct": (1319, 271, 4),
            "city_dec": (767, 297, 5),
            "bareket_dec": (1453, 376, 56),
        }
        self.assertEqual(len(f.provenance()), 3)
        for name, (n, affected, hidden) in expected.items():
            r = data["metrics"][name]
            a = r["all_100_asc"]
            self.assertEqual(a["totals"]["boundaries"], n)
            self.assertEqual(a["rules"]["offset"]["affected"], affected)
            self.assertEqual(r["branch_100_asc"]["totals"]["header_blind"], hidden)
            for label, summary in r.items():
                rules = summary["rules"]
                if "overlap" in label:
                    self.assertGreater(rules["offset"]["omissions"], 0)
                    self.assertGreater(rules["backfill"]["unseen_new"], 0)
                    self.assertEqual(rules["backfill"]["omissions"], 0)
                    self.assertEqual(rules["restart"]["omissions"], 0)
                else:
                    for key in ("pinned", "cursor", "fixed_ids"):
                        self.assertEqual(rules[key]["omissions"], 0)
                    self.assertEqual(
                        rules["fixed_ids"]["unseen_new"], summary["totals"]["new"]
                    )

    def test_one_row_overlap_with_limited_extra_requests(self):
        evidence = json.loads(f.OUT.read_bytes())
        expected = {
            "city_oct": (46, 14, 121, 106, 30),
            "city_dec": (6, 6, 198, 43, 0),
            "bareket_dec": (4, 4, 76, 0, 0),
        }
        for name, limits in expected.items():
            rows = []
            calls = []
            for _, _, stores in evidence["series"][name]:
                events = "".join(f.decode(t) for t in stores)
                old = [i for i, c in enumerate(events) if c != "B"]
                new = [i for i, c in enumerate(events) if c != "A"]
                for b, scan in zip(
                    range(100, len(old), 99), f.boundaries(events, 100, 1), strict=True
                ):
                    start = b - 1
                    missed = [
                        r
                        for r, i in enumerate(new[:start])
                        if i > old[b - 1] and events[i] == "C"
                    ]
                    self.assertEqual(len(missed), scan["rules"]["offset"][1])
                    rows.append(0 if not missed else (start - min(missed) + 99) // 100)
                    calls.append(
                        scan["rules"]["backfill"][0] - scan["rules"]["offset"][0]
                    )
                    self.assertLessEqual(rows[-1], calls[-1])
            self.assertEqual(
                (
                    max(calls),
                    max(rows),
                    *(sum(n > k for n in rows) for k in (1, 5, 10)),
                ),
                limits,
            )
