"""No WordPress, downloads, system services or customer data required."""

import json
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_shelfstart_batch as lab
from tools import offerwatch_renew_roster as roster
from tools import offerwatch_renew_shelfstart_batch as seller

APPROVAL = b"shop,sku,zone,id\nLab,AA,04524,1\nLab,B2,04524,5\n"


def packet(rev, at, fee=4000, second=1):
    rows = [
        seller.HEADER,
        f"Lab,AA,04524,{rev},{at},96000,{fee},1,{at + 30000}",
        f"Lab,B2,04524,{rev},{at + 1},96000,{fee},{second},{at + 30001}",
    ]
    return ("\n".join(rows) + "\n").encode()


class Approval(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "optional local Node.js runtime")
    def test_bulk_approval_reproduces_lab_inputs(self):
        # Only the ID/SKU pair is varied in this synthetic file. The live
        # reader obtains the amount and availability from WooCommerce.
        js = r"""
        const fs = require('node:fs');
        const intake = require('./tools/offerwatch_renew_shelfstart.js');
        const ids = JSON.parse(fs.readFileSync(0,'utf8'));
        const [header, template] = fs.readFileSync(
            'examples/renew-shelfstart/woo/current.csv', 'utf8'
        ).split(/\r?\n/);
        const rows = ids.map(([sku, id]) => {
            const fields = template.split(',');
            fields[0] = id;
            fields[2] = sku;
            return fields.join(',');
        });
        const items = intake.ingest([[header, ...rows, ''].join('\n')]);
        const selected = new Set(items.map(item => item.id));
        process.stdout.write(intake.approval(items, selected, 'CartLab', '63122'));
        """
        for source in (lab.OUT, lab.SCALE):
            data = json.loads(source.read_bytes())
            ids = data["ids"]
            p = subprocess.run(
                ["node", "-e", js],
                cwd=lab.ROOT,
                check=True,
                input=json.dumps(ids).encode(),
                capture_output=True,
                timeout=10,
            )
            expected = (
                seller.APPROVAL
                + "\n"
                + "".join(f"CartLab,{sku},63122,{pk}\n" for sku, pk in ids)
            )
            self.assertEqual(p.stdout, expected.encode())
            self.assertEqual(seller.approval(p.stdout), lab.keys(data, len(ids)))

    def test_group(self):
        keys = seller.approval(APPROVAL)
        self.assertEqual(keys, [("Lab", "AA", "04524"), ("Lab", "B2", "04524")])
        self.assertEqual(keys, seller.approval(APPROVAL.replace(b"\n", b"\r\n")))
        valid = (
            seller.APPROVAL
            + "\n"
            + "".join(f"M,I{i},00000,{i + 1}\n" for i in range(128))
        ).encode()
        self.assertEqual(len(seller.approval(valid)), 128)
        with self.assertRaises(ValueError):
            seller.approval(valid + b"M,extra,00000,129\n")

    def test_bad_identity_or_shape(self):
        for change in [
            b"Lab,aa,04524,2",
            b"Lab,B2,04524,1",
            b"Lab,B2,04524,05",
            b"Lab,B2,04525,5",
            b"Lab,B2,4524,5",
            b"LAB,B2,04524,5",
            b"Lab,=x,04524,5",
            b"Lab,B2,04524,5,extra",
            b"Lab,B2,04524,0",
            b"Lab,B2,04524,10000000000",
            b"",
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                seller.approval(APPROVAL.replace(b"Lab,B2,04524,5", change))
        for raw in [
            APPROVAL[:-1],
            b"",
            b"\xef\xbb\xbf" + APPROVAL,
            APPROVAL * 2,
            b"shop,sku,zone,id\n",
        ]:
            with self.assertRaises(ValueError):
                seller.approval(raw)


class Publication(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.allow = self.home / "list.csv"
        self.allow.write_bytes(APPROVAL)
        self.path = self.home / "series"
        self.out = self.path / "current.csv"
        self.clock = seller.now() - 9000

    def run_cli(self, action, raw, ok):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                seller.__file__,
                action,
                self.allow,
                self.path,
            ],
            input=raw,
            capture_output=True,
            timeout=5,
            check=False,
        )
        if ok:
            self.assertEqual(result.returncode, 0)
            self.assertEqual(int(result.stdout), self.out.stat().st_size)
            self.assertEqual(result.stderr, b"")
        else:
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr), (2, b"", b"hold\n")
            )

    def test_actual_device_and_revocation(self):
        path = self.home / "consent.csv"
        path.write_text("sku,budget_krw\nAA,100000\nB2,100000\n")
        path.chmod(0o600)
        db = self.home / "private.db"
        self.run_cli("start", packet(1, self.clock), True)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o600)
        self.assertNotIn(b"budget", self.out.read_bytes())
        self.assertEqual(roster.enroll(db, self.out, path, True)["count"], 2)
        # Both go up by KRW 1, but B2 is not purchasable at the higher total.
        self.run_cli("next", packet(2, self.clock + 1000, 4001, 0), True)
        self.run_cli("next", packet(3, self.clock + 2000), True)
        self.assertEqual(len(seller.lines(self.out.read_bytes())), 6)
        self.assertEqual(
            roster.inspect(db, self.out),
            {
                "status": "check",
                "items": [
                    {
                        "revision": 3,
                        "sku": "AA",
                        "total": 100000,
                        "until": self.clock + 32000,
                    }
                ],
            },
        )
        roster.revoke(db, "AA")
        self.assertEqual(roster.inspect(db, self.out), {"status": "empty", "items": []})

    def test_no_reuse_on_collector_failure(self):
        self.run_cli("start", packet(1, self.clock), True)
        self.run_cli("next", b"", False)
        self.assertEqual(self.out.read_bytes(), b"hold\n")
        self.run_cli("next", packet(2, self.clock + 1000), False)
        self.run_cli("start", packet(1, self.clock + 1000), False)
        self.assertEqual(self.out.read_bytes(), b"hold\n")

    def test_reassigned_product(self):
        self.run_cli("start", packet(1, self.clock), True)
        self.allow.write_bytes(APPROVAL.replace(b",5\n", b",9\n"))
        self.run_cli("next", packet(2, self.clock + 1000), False)
        self.assertEqual(self.out.read_bytes(), b"hold\n")

    def test_reject_link_and_unsafe_mode(self):
        dest = self.home / "target"
        dest.write_bytes(APPROVAL)
        link = self.home / "link"
        link.symlink_to(dest)
        with self.assertRaises(ValueError):
            seller.publish("start", link, self.path, packet(1, self.clock))
        self.assertEqual(self.out.read_bytes(), b"hold\n")
        self.path.chmod(0o755)
        with self.assertRaises(ValueError):
            seller.publish("next", self.allow, self.path, packet(2, self.clock + 1000))

    def test_incomplete_or_inconsistent_packet(self):
        keys = seller.approval(APPROVAL)
        at = self.clock
        raw = packet(1, at)
        first, aa, b2 = raw.splitlines(keepends=True)
        for bad in [
            raw[:-1],
            raw + aa,
            first + b2 + aa,
            first + aa,
            first + aa + aa,
            packet(2, at),
            packet(1, at, second=2),
            first + aa + b2.replace(b"4000,", b"4001,"),
            raw.replace(b"96000,", b"096000,"),
            raw.replace(b"96000,", b"10000000000,"),
            raw.replace(b"04524", b"99999"),
            raw.replace(str(at + 1).encode(), str(at + 1001).encode()),
            raw.replace(str(at + 30000).encode(), str(at + 30001).encode()),
        ]:
            with self.subTest(packet=bad), self.assertRaises(ValueError):
                seller.combine(keys, None, bad, at + 1200)

    def test_time_and_count_bounds(self):
        keys = seller.approval(APPROVAL)
        t = self.clock
        a = packet(1, t)
        self.assertEqual(a, seller.combine(keys, None, a, t + 28999))
        for at in [t - 1, t, t + 29000]:
            with self.assertRaises(ValueError):
                seller.combine(keys, None, a, at)
        for bad in [a, packet(2, t + 1), packet(2, t - 100), packet(3, t + 1000)]:
            with self.assertRaises(ValueError):
                seller.combine(keys, a, bad, t + 5000)
        with patch.object(seller, "MAX_ROWS", 3), self.assertRaises(ValueError):
            seller.combine(keys, a, packet(2, t + 1000), t + 2000)

    def test_expiry_during_save(self):
        with (
            patch.object(
                seller, "now", side_effect=[self.clock + 1000, self.clock + 29000]
            ),
            self.assertRaises(ValueError),
        ):
            seller.publish("start", self.allow, self.path, packet(1, self.clock))
        self.assertEqual(self.out.read_bytes(), b"hold\n")


class CapturedStore(unittest.TestCase):
    def test_replay(self):
        result = lab.verify()
        self.assertEqual(
            result["small"]["candidates"], {"history": 9, "latest": 3, "direct": 9}
        )
        self.assertEqual(result["scale"]["serial"]["usable"], 43)
        self.assertEqual(
            [r["usable"] for r in result["scale"]["hidden"].values()], [0, 96, 112]
        )

    def test_cart_disagreement(self):
        d = json.loads(lab.OUT.read_bytes())
        d["frames"][1]["carts"][0]["cart"] = [201, 100000, 4001, 104001]
        with self.assertRaises(ValueError):
            lab.audit(d)

    def test_changed_producer_and_receiver(self):
        for mutation in ("size", "timing", "fee", "output"):
            d = json.loads(lab.OUT.read_bytes())
            f = d["frames"][2]
            if mutation == "size":
                f["batch"][0]["sizes"][0] -= 1
            elif mutation == "timing":
                f["one"][1]["ns"] *= 2
            elif mutation == "fee":
                f["batch"][2]["samples"][-1][2] += 1
            else:
                del f["device"]["results"]["history"][0]["items"][0]
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                lab.audit(d)

    def test_failed_group_must_be_unreadable(self):
        d = json.loads(lab.SCALE.read_bytes())
        d["hidden"][1]["rows"][-1]["status"] = 0
        with self.assertRaises(ValueError):
            lab.scale(d)
