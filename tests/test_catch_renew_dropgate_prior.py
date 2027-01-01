"""Independent checks of a stale multi-item offer and its public signals."""

import itertools
import json
import unittest
from hashlib import sha256

from optional import catch_renew_dropgate_prior as study

GOOD = study.Cell(1, 100, 2, True)
OFF = study.Cell(-1, 100)
GONE = study.Cell(-1, 0)
NOLIMIT = study.Cell(1, 100, 0, True)
ONE = study.Cell(1, 100, 1, True)
TERMS = study.Cell(1, 100)
CHANGED = study.Cell(1, 90, 2, True)
AMBIGUOUS = study.Cell(0, 100)


class DropGatePriorTest(unittest.TestCase):
    def test_all_two_stage_actions(self):
        states = (
            GOOD,
            OFF,
            GONE,
            CHANGED,
            ONE,
            TERMS,
            NOLIMIT,
            AMBIGUOUS,
            study.ABSENT,
        )
        for ai, bi, a, b in itertools.product(states, repeat=4):
            middle = {"a": ai, "b": bi}
            latest = {"a": a, "b": b}
            out = study.bucket()
            study.simulate(
                [{"a": GOOD, "b": GOOD}, middle, latest], 0, ("a", "b"), (2, 1), out
            )
            z = out["wakes"]["2"]
            old_ok = ai == GOOD and bi in (GOOD, ONE)
            now_ok = a == GOOD and b in (GOOD, ONE)
            same_price = a.price == b.price == 100
            masked = tuple(x.price if x.status == 1 else 0 for x in (a, b))
            expected = {
                "always": True,
                "ttl2": False,
                "ttl4": True,
                "leadPrice": a.price == 100,
                "leadExact": a == GOOD,
                "bothPrice": same_price,
                "bothPriceOn": masked == (100, 100),
                "bothExact": now_ok,
                "revoke": old_ok and now_ok,
                "late": old_ok,
                "latePrice": old_ok and same_price,
                "fresh": False,
            }
            for k, reuse in expected.items():
                item = z["policies"][k]
                self.assertEqual(item["check"], int(not reuse))
                self.assertEqual(item["same"], int(reuse and now_ok))

    def test_early_gap_costs_a_check_without_breaking_current_proof(self):
        d = {"a": GOOD, "b": GOOD}
        out = study.bucket()
        study.simulate([d, {}, d], 0, ("a", "b"), (2, 1), out)
        unknown = out["wakes"]["1"]["policies"]
        self.assertEqual(unknown["always"]["unknown"], 1)
        self.assertEqual(unknown["always"]["off"], 0)
        z = out["wakes"]["2"]["policies"]
        self.assertEqual(z["bothExact"]["same"], 1)
        self.assertEqual(z["revoke"]["check"], 1)
        self.assertEqual(out["wakes"]["3"]["outside"], 1)

    def test_partner_excludes_other_pack_same_id(self):
        a, b, c, d = (1, "m"), (1, "n"), (2, "p"), (3, "j")
        old = {a: GOOD, b: GOOD, c: GOOD, d: GOOD}
        now = {a: GOOD, b: OFF, c: GOOD, d: AMBIGUOUS}
        out = study.analyze([old], False)["allPairs"]["1"]
        study.combinations(old, now, sorted(old), [a, c], False, out)
        self.assertEqual(out["pairs"], 5)
        self.assertEqual(out["same"], 2)
        self.assertEqual(out["fixedoff"], 1)
        self.assertEqual(out["fixedunknown"], 2)

    def test_multiple_observations_are_not_independent_demand(self):
        a, b = (1, "s"), (2, "m")
        high = study.Cell(1, 200, 2, True)
        day = {a: GOOD, b: GOOD}
        prior = {a: high, b: GOOD}
        out = study.analyze([prior, day, day, prior, day], False)["tables"]
        for group in out.values():
            self.assertEqual(group["starts"], 2)
            self.assertEqual(group["wakes"]["1"]["outside"], 1)
            self.assertEqual(group["wakes"]["1"]["policies"]["always"]["same"], 1)

    def test_qualification_and_cap_have_different_meanings(self):
        for bad, key in ((TERMS, "terms"), (ONE, "limit"), (NOLIMIT, "zero")):
            out = study.bucket()
            study.simulate([{0: GOOD}, {0: bad}], 0, (0,), (2,), out)
            z = out["wakes"]["1"]
            self.assertEqual(z["scopeReasons"][key], 1)
            self.assertEqual(z["policies"]["bothPriceOn"]["scope"], 1)

    def test_frozen_panel_counts_and_corruption(self):
        raw = study.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), study.PIN)
        data = json.loads(raw)
        study.verify(data)
        au = data["groups"]["colesDaily"]["stores"]["0"]
        d = au["tables"]["pair"]["wakes"]["1"]
        self.assertEqual(d["policies"]["bothPrice"]["off"], 173)
        self.assertEqual(d["onlyBoff"], 109)
        self.assertEqual(au["allPairs"]["1"]["fixedoff"], 1988280)
        wakes = au["tables"]["pair"]["wakes"].values()
        for policy, checks, unsupported in (
            ("bothPrice", 12978, 1229),
            ("bothPriceOn", 14207, 0),
            ("latePrice", 13979, 841),
            ("revoke", 14820, 0),
            ("fresh", 56890, 0),
        ):
            counts = [z["policies"][policy] for z in wakes]
            self.assertEqual(sum(row["check"] for row in counts), checks)
            self.assertEqual(sum(row["off"] for row in counts), unsupported)
        self.assertEqual(au["signal"]["maskedChanges"], 88736)
        self.assertEqual(
            au["tables"]["strict"]["wakes"]["1"]["scopeReasons"],
            {"terms": 12, "zero": 0, "limit": 0},
        )
        self.assertEqual(
            data["groups"]["wool"]["stores"]["1002"]["allPairs"]["1"]["fixedoff"], 0
        )
        d["policies"]["bothPrice"]["off"] -= 1
        with self.assertRaises(ValueError):
            study.verify(data)
        with self.assertRaises(ValueError):
            study.main(["--bad"])


if __name__ == "__main__":
    unittest.main()
