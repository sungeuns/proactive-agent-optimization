"""Verify local Node-RED evidence, independent truth and the one-shot transaction."""

import copy
import json
import shutil
import subprocess
import unittest
from hashlib import sha256

from optional import still_host as host

FIRST = "442207562915a0a72bae3be134c388fee7eabfa24a5217fa6a86d0a05d73afca"
PIN = "f890ba6e4c929a1841ccefd2aeb445437e3abf55eef3d35738c0bff905a47a91"


class StillHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(host.OUT.read_bytes())
        cls.logs = cls.data["logs"]
        cls.branches = {b["case"]: b for b in cls.logs["branches"]}

    def test_full_restart_and_all_previous_branches(self):
        first = host.OUT.with_name("still-host-first.json").read_bytes()
        self.assertEqual(sha256(first).hexdigest(), FIRST)
        self.assertEqual(sha256(host.OUT.read_bytes()).hexdigest(), PIN)
        self.assertEqual(host.hashes(), self.data["hashes"])
        self.assertEqual(host.grade(self.logs), self.data["summary"])
        initial = json.loads(first)["summary"]
        self.assertEqual(
            {k: v for k, v in self.data["summary"].items() if k != "behind"}, initial
        )
        self.assertEqual(len(initial), 14)
        trial = self.logs["trial"]
        first, sale = trial["logs"]
        self.assertEqual(first["flags"], "10000" * 128)
        self.assertEqual(sale["code"], 71)
        self.assertEqual(len(trial["receipts"]), 48)
        self.assertEqual(
            {r[0] for r in sale["carts"]},
            {i for i in range(128) if i % 8 in (0, 1, 2, 3, 7)},
        )
        self.assertEqual(len(sale["carts"]), 80)
        boots = trial["logs"] + self.logs["branches"]
        self.assertEqual((len(boots), sum(b["reads"] for b in boots)), (17, 17))
        self.assertTrue(all(b["calls"] == 1 for b in boots))

    def test_no_second_cart_and_no_replay_write(self):
        cart_hashes = set()
        for b in self.branches.values():
            for method, db in b["db"].items():
                self.assertEqual(db["pending"], 0)
                self.assertEqual(db["carts"][0], 80)
                cart_hashes.add(db["carts"][1])
                if b["case"] in ("again", "supersede", "past", "current"):
                    self.assertEqual(
                        db["inbox"], self.branches["changed"]["db"][method]["inbox"]
                    )
                    self.assertEqual(b["results"][method]["added"], 0)
        self.assertEqual(len(cart_hashes), 1)
        self.assertEqual(len(self.branches["changed"]["db"]["continuous"]["inbox"]), 32)
        self.assertEqual(
            self.branches["current"]["results"]["continuous"]["visible"],
            [f"A{i:03}" for i in range(15, 128, 16)],
        )

    def test_exact_amount_and_continuity_are_distinct(self):
        def scores(case, method):
            b = self.branches[case]
            stored = {r[0]: r[2] for r in b["db"][method]["inbox"]}
            exact = {
                sku: (None if p is None else p + fee, last)
                for sku, p, fee, last in b["reference"]
            }
            visible = b["results"][method]["visible"]
            wrong = broken = 0
            for key in visible:
                total, last = exact[f"P{int(key[1:]) + 1}"]
                wrong += stored[key] != total
                broken += total == stored[key] and last > 3
            return len(visible), wrong, broken

        for name in ("changed", "oneWon", "stock", "return"):
            self.assertEqual(scores(name, "continuous"), (32, 0, 0))
            self.assertEqual(scores(name, "whole"), (0, 0, 0))
        self.assertEqual(scores("oneWon", "rounded"), (48, 16, 0))
        self.assertEqual(scores("return", "rounded"), (48, 0, 16))
        self.assertEqual(scores("supersede", "rounded"), (24, 16, 0))
        self.assertEqual(scores("supersede", "continuous"), (8, 0, 0))
        self.assertEqual(scores("revoked", "continuous"), (40, 0, 0))
        self.assertEqual(scores("bindings", "continuous"), (44, 0, 0))
        self.assertEqual(scores("omitted", "continuous"), (48, 16, 0))
        for case in ("missing", "other", "past", "behind", "expired"):
            self.assertEqual(scores(case, "continuous"), (0, 0, 0))

    def test_reject_forged_trace_or_mutated_authority(self):
        mutations = [
            ("changed", "db", "continuous", "carts", 0),
            ("again", "results", "rounded", "added"),
            ("oneWon", "reference", 1, 2),
            ("stock", "db", "rounded", "inbox", 0, 2),
            ("supersede", "db", "continuous", "revoked", 0),
            ("behind", "db", "continuous", "live"),
            ("bindings", "results", "continuous", "visible", 0),
            ("expired", "issued"),
            ("past", "body"),
            ("current", "results", "continuous", "readAt"),
        ]
        for name, *path in mutations:
            with self.subTest(name=name, path=path), self.assertRaises(ValueError):
                logs = copy.deepcopy(self.logs)
                obj = next(b for b in logs["branches"] if b["case"] == name)
                for part in path[:-1]:
                    obj = obj[part]
                obj[path[-1]] = 0 if obj[path[-1]] else 1
                host.grade(logs)

    def test_recovery_deadline_is_never_extended(self):
        due = self.logs["trial"]["sale"] + 15000
        self.assertGreaterEqual(self.branches["expired"]["issued"], due)
        for b in self.branches.values():
            for db in b["db"].values():
                self.assertTrue(all(r[3] < r[4] == due for r in db["inbox"]))

    def test_checkpoint_origin_and_extra_cart_corruption(self):
        for fault in ("nonce", "receipt", "policy", "saved", "cart"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                logs = copy.deepcopy(self.logs)
                trial = logs["trial"]
                if fault == "cart":
                    carts = trial["logs"][1]["carts"]
                    carts.append(carts[0])
                else:
                    idx = {"nonce": 1, "receipt": 2, "policy": 3, "saved": 4}[fault]
                    trial["receipts"][0][idx] = False
                host.grade(logs)

    def test_transaction_failure_rolls_back_and_retry_is_idempotent(self):
        node = shutil.which("node")
        if (
            not node
            or int(
                subprocess.check_output(
                    [node, "-p", "process.versions.node.split('.')[0]"]
                )
            )
            < 24
        ):
            self.skipTest("Optional live node:sqlite test requires Node 24")
        subprocess.run(
            [
                node,
                "--disable-warning=ExperimentalWarning",
                "optional/still_host/rollback.cjs",
            ],
            cwd=host.ROOT,
            input=host.original.DDL + host.DDL,
            text=True,
            check=True,
            timeout=5,
        )
