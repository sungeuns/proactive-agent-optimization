"""Public revisions and local approvals stay separate across price and rule changes."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import rule_notice as notice
from tools.rule_watch import compare

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "examples/rules"
LOCAL = json.loads((FILES / "local.json").read_bytes())
OLD = notice.snapshot(FILES / "before.json")
NEW = notice.snapshot(FILES / "next.json")
CHANGE = (FILES / "change.html").read_text().rstrip("\n")
REFRESH = {"status": "refresh"}
EXPECTED = {
    "status": "updated",
    "from_rev": 1,
    "to_rev": 2,
    "candidates": ["W1", "W2", "W3"],
    "entered": ["W1", "W2"],
    "left": [],
}


def reprice(doc, price):
    return doc | {"rev": doc["rev"] + 1, "prices": doc["prices"] | {"UTC": price}}


def command(local, previous, body):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "tools.rule_watch", local, previous, body],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    return result.returncode, json.loads(result.stdout), result.stderr


class RuleWatch(unittest.TestCase):
    def test_identity_survives_order_and_duplicate_amounts(self):
        self.assertEqual(compare(LOCAL, OLD, CHANGE), EXPECTED)
        reversed_rows = dict(reversed(list(LOCAL["watches"].items())))
        local = LOCAL | {"watches": reversed_rows, "scope": LOCAL["scope"][::-1]}
        self.assertEqual(compare(local, OLD, notice.render(NEW)), EXPECTED)
        reversed_rows["W5"] = reversed_rows["W2"]
        self.assertEqual(compare(local, OLD, CHANGE)["entered"], ["W1", "W2", "W5"])

    def test_price_rise_can_enter_and_fall_can_leave(self):
        # After the coupon, KRW 90,000 + 15,000 exceeds cap. At a higher
        # item price, KRW 100,000 qualifies for free shipping at the cap.
        old = reprice(OLD, 100000)
        raised = reprice(old, 110000)
        up = compare(LOCAL, old, notice.render(raised, old))
        self.assertEqual(up["entered"], ["W2"])
        self.assertEqual(up["candidates"], ["W2", "W3"])
        down = compare(LOCAL, raised, notice.render(reprice(raised, 100000), raised))
        self.assertEqual(down["left"], ["W2"])
        self.assertEqual(down["candidates"], ["W3"])
        self.assertEqual(down["entered"], [])

    def test_gap_old_duplicate_corrupt_or_wrong_group(self):
        third = NEW | {"rev": 3}
        self.assertEqual(compare(LOCAL, NEW, CHANGE), {"status": "unchanged"})
        self.assertEqual(compare(LOCAL, third, CHANGE), {"status": "unchanged"})
        for body in (
            notice.render(third),
            notice.render(third, NEW),
            notice.render(NEW | {"group": "OTHER"}),
            CHANGE.replace("100000", "110000"),
            CHANGE + "<p>private</p>",
            "",
        ):
            self.assertEqual(compare(LOCAL, OLD, body), REFRESH)
        self.assertEqual(compare(LOCAL | {"group": "OTHER"}, OLD, CHANGE), REFRESH)
        self.assertEqual(
            compare(LOCAL, OLD | {"prices": NEW["prices"]}, CHANGE), REFRESH
        )

    def test_membership_cannot_widen_or_shrink_even_for_unwatched_items(self):
        local = LOCAL | {"watches": {"W1": LOCAL["watches"]["W1"]}}
        for prices in (NEW["prices"] | {"EXTRA": 100}, {"UTC": 100000}):
            body = notice.render(NEW | {"prices": prices})
            self.assertEqual(compare(local, OLD, body), {"status": "reconfirm"})
        self.assertEqual(
            compare(local | {"scope": ["UTC"]}, OLD, CHANGE), {"status": "reconfirm"}
        )

    def test_one_invalid_row_or_price_blocks_every_candidate(self):
        for invalid in (
            {"synthetic_approved": False},
            {"active_rule": 1},
            {"scope": ["UTC", "UTC"]},
            {"scope": [None]},
            {"watches": {}},
            {"url": "example"},
        ):
            self.assertEqual(compare(LOCAL | invalid, OLD, CHANGE), REFRESH)
        for key, patch in (
            ("W5", {"sku": "OTHER"}),
            ("W5", {"discount": 100000}),
            ("W5", {"cap": True}),
            ("W5", {"price": 110000}),
            ("W5", {"approved": False}),
            ("PRIVATE", {}),
        ):
            rows = LOCAL["watches"]
            local = LOCAL | {"watches": rows | {key: rows["W1"] | patch}}
            self.assertEqual(compare(local, OLD, CHANGE), REFRESH)
        toosmall = NEW | {"prices": NEW["prices"] | {"UTC": 9999}}
        self.assertEqual(compare(LOCAL, OLD, notice.render(toosmall, OLD)), REFRESH)

    def test_cli_rejects_mixed_roles_and_ambiguous_json(self):
        local, old, html = (
            FILES / name for name in ("local.json", "before.json", "change.html")
        )
        self.assertEqual(command(local, old, html), (0, EXPECTED, b""))
        self.assertEqual(command(old, local, html), (2, REFRESH, b""))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            for content in (
                b'{"scope":[],' + local.read_bytes()[1:],
                b'{"private": "SECRET"}',
                b" " * (notice.LIMIT + 1),
            ):
                path.write_bytes(content)
                self.assertEqual(command(path, old, html), (2, REFRESH, b""))
            path.write_text(notice.render(NEW | {"prices": {"UTC": 10000}}))
            self.assertEqual(
                command(local, old, path), (2, {"status": "reconfirm"}, b"")
            )


if __name__ == "__main__":
    unittest.main()
