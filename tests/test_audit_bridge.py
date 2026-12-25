"""Pair two live loopback readers with a separate synthetic checkout ledger."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from pao.core import check_offer, require
from pao.demo import offer
from pao.http import Lab, _request

ROOT = Path(__file__).resolve().parents[1]
AT = 1800000000
END = AT + 300

# Static checkout records. Each pair holds delivered KRW and stock. The final
# row deliberately has no independent record, even though both feeds answer.
LEDGER = (
    (660000, True),
    (710000, True),
    (680000, False),
    (700000, True),
    (820000, True),
    (670000, True),
    (695000, True),
    (760000, True),
    (680000, True),
    (690000, True),
    (690000, True),
    None,
)

# Original and proposed public feeds are defined separately from checkout.
# Each feed commits one revision per comparison. The first original revision
# only publishes a sibling variant, so Q must be unavailable.
FEEDS = (
    ({"total": 660000, "sku": "S"}, {"total": 660000}),
    ({"total": 680000}, {"total": 710000}),
    ({"total": 680000}, {"total": 680000, "stock": False}),
    ({"total": 700000}, {"total": 700000}),
    ({"total": 610000}, {"total": 820000}),
    ({"total": 670000, "stock": False}, {"total": 670000}),
    ({"total": 680000}, {"total": 695000}),
    ({"total": 760000}, {"total": 760000}),
    ({"total": 680000}, {"total": 680000, "stock": False}),
    ({"total": 690000, "currency": "USD"}, {"total": 690000}),
    ({"total": 690000}, {"total": 690000, "until": AT}),
    ({"total": 690000}, {"total": 690000}),
)


def project(q):
    # Validate provenance before removing the merchant from the paired format.
    check_offer(q)
    require(q["sku"] == "Q" and q["currency"] == "KRW" and AT < q["valid_until"])
    return {k: v for k, v in q.items() if k != "merchant"}


def checkout(revision, record):
    if record is None:
        return None
    total, stock = record
    return {
        "sku": "Q",
        "currency": "KRW",
        "total": total,
        "stock": stock,
        "version": revision,
        "valid_until": END,
    }


class Bridge(unittest.TestCase):
    def read_public(self, lab, published, missing):
        lab.publish(published)
        status, body = _request(lab.store, "GET", "/offers/Q")
        mcp = lab.rpc(
            "tools/call", {"name": "get_offer", "arguments": {"sku": "Q"}}, modern=True
        )
        self.assertEqual(mcp["resultType"], "complete")
        self.assertEqual(status, 404 if missing else 200)
        self.assertIs(mcp["isError"], missing)
        if missing:
            self.assertNotIn("structuredContent", mcp)
            self.assertNotIn("total", body)
            return None
        self.assertEqual(body, published)
        self.assertEqual(body, mcp["structuredContent"])
        self.assertEqual(body, json.loads(mcp["content"][0]["text"]))
        return project(body)

    def run_cli(self, rows, expected):
        payload = json.dumps(rows)
        self.assertNotRegex(payload, r"merchant|://|/lab/|Bearer")
        proc = subprocess.run(
            ["node", "tools/audit.cjs", "--require-clean", "-"],
            input=payload,
            text=True,
            check=False,
            capture_output=True,
            cwd=ROOT,
            timeout=10,
        )
        self.assertEqual(proc.returncode, expected, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertNotRegex(proc.stdout, r"trial-|KRW|690000|ceiling|1800000000")
        return json.loads(proc.stdout)

    def test_get_and_mcp_into_node(self):
        rows = []
        with (
            tempfile.TemporaryDirectory() as tmp,
            Lab(Path(tmp) / "before", clock=lambda: AT, auto=False) as before,
            Lab(Path(tmp) / "after", clock=lambda: AT, auto=False) as after,
        ):
            for i, (record, pair) in enumerate(zip(LEDGER, FEEDS, strict=True), 1):
                old, new = [offer(i, **{"until": END, **p}) for p in pair]
                rows.append(
                    {
                        "id": f"trial-{i}",
                        "sku": "Q",
                        "currency": "KRW",
                        "at": AT,
                        "ceiling": 700000,
                        "checkout": checkout(i, record),
                        "before": self.read_public(before, old, i in (1, 10)),
                        "after": self.read_public(after, new, i == 11),
                    }
                )
        # Predefined clean panel, followed by a regression and missing-evidence controls.
        clean = self.run_cli(rows[1:8], 0)
        self.assertEqual(
            clean["after"], {"hit": 3, "miss": 0, "invalid": 0, "quiet": 4, "exact": 7}
        )
        self.assertEqual(self.run_cli(rows[1:9], 1)["lost"], 1)
        self.assertEqual(self.run_cli(rows[:8], 1)["unknown"], 1)
        result = self.run_cli(rows, 1)
        self.assertEqual(
            [
                result[k]
                for k in ("rows", "comparable", "eligible", "negative", "unknown")
            ],
            [12, 8, 4, 4, 4],
        )
        self.assertEqual(
            result["before"],
            {"hit": 2, "miss": 2, "invalid": 4, "quiet": 1, "exact": 3},
        )
        self.assertEqual(
            result["after"], {"hit": 3, "miss": 1, "invalid": 0, "quiet": 4, "exact": 7}
        )
        self.assertEqual(
            [result[k] for k in ("gained", "lost", "invalidFixed", "invalidCreated")],
            [2, 1, 4, 0],
        )
        self.assertEqual(
            [r["row"] for r in result["details"] if r["eligible"] is None],
            [1, 10, 11, 12],
        )
        self.assertEqual(result["details"][1]["before"]["issues"], ["amount"])
        self.assertEqual(result["details"][2]["before"]["issues"], ["stock"])
        self.assertEqual(result["details"][4]["after"]["outcome"], "quiet")
        self.assertEqual(result["details"][11]["after"]["issues"], ["truth"])

    def test_projection_rejects_unexpected_scope_before_stripping(self):
        valid = offer(1, until=END)
        for update in (
            {"merchant": "other"},
            {"sku": "S"},
            {"currency": "USD"},
            {"valid_until": AT},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                project({**valid, **update})
