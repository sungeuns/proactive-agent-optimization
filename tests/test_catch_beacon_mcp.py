"""Exercise the preview with isolated stdio and synthetic public JSON only."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_beacon_mcp as m


def rpc(method, key=1, **params):
    msg = {"jsonrpc": "2.0", "method": method, "params": params}
    if key is not None:
        msg["id"] = key
    return json.dumps(msg).encode() + b"\n"


INIT = rpc(
    "initialize",
    clientInfo={"name": "test", "version": "1"},
    protocolVersion=m.VERSION,
    capabilities={},
)
READY = rpc("notifications/initialized", None)
CALL = rpc("tools/call", 4, name="offerwatch_preview", arguments={})


class Preview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.head = self.root / "head.json"
        self.offer = self.root / "offer.json"
        self.args = (self.head, self.offer, "2")
        self.data = {
            "store": "demo",
            "sku": "one",
            "currency": "KRW",
            "channel": "web",
            "revision": 1,
            "campaign": "private-marker",
            "code": "sample-secret",
            "active": True,
            "stock": True,
            "unit": 120000,
            "fee": 4000,
            "amount": 25000,
            "minimum": 0,
            "kind": "fixed_product",
            "limit": 0,
            "end_ms": m.beacon.now() + 120000,
        }
        self.write(self.data)

    def write(self, data):
        self.offer.write_text(json.dumps(data))
        self.head.write_text(json.dumps(m.beacon.head(data)))

    def session(self, *msgs, session=None):
        target = io.BytesIO()
        m.serve(session or m.Session(*self.args), io.BytesIO(b"".join(msgs)), target)
        return [json.loads(line) for line in target.getvalue().splitlines()]

    def test_isolated_zip_over_stdio(self):
        kit = self.root / "demo.zip"
        with zipfile.ZipFile(kit, "x") as f:
            f.writestr("tools/__init__.py", "")
            for module in (m, m.beacon, m.ledger):
                file = Path(module.__file__)
                f.write(file, "tools/" + file.name)
            f.writestr(
                "__main__.py",
                "import sys\nfrom tools import offerwatch_catch_beacon_mcp as m\nm.main(sys.argv[2:])\n",
            )
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        proc = subprocess.run(
            [sys.executable, "-I", "-B", kit, "mcp", *self.args],
            check=True,
            input=INIT + READY + rpc("tools/list", 3) + CALL,
            capture_output=True,
            cwd=self.root,
            timeout=8,
        )
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
        for hidden in (b"sample-secret", b"private-marker", b"offer.json", b"budget"):
            self.assertNotIn(hidden, proc.stdout)
        init, listing, reply = (
            json.loads(line)["result"] for line in proc.stdout.splitlines()
        )
        self.assertEqual(init["capabilities"], {"tools": {}})
        self.assertEqual(listing["tools"], [m.TOOL])
        expected = {
            "estimated_krw": 194000,
            "quantity": 2,
            "revision": 1,
            "checkout_verified": False,
        }
        self.assertEqual(reply["structuredContent"], expected)
        self.assertEqual(json.loads(reply["content"][0]["text"]), expected)

    def test_no_model_authority(self):
        before, _, again, *calls = self.session(
            CALL,
            INIT,
            READY,
            INIT,
            *(
                rpc("tools/call", name=op, arguments={})
                for op in ("cart", "receipt", "begin", "quote")
            ),
            *(
                rpc("tools/call", name="offerwatch_preview", arguments={k: 1})
                for k in ("path", "cap", "qty", "sku", "uri")
            ),
            rpc("resources/read", uri="file:///elsewhere"),
            rpc("tools/list", cursor="x"),
        )
        self.assertEqual(before["error"]["code"], -32002)
        self.assertIn("error", again)
        for reply in calls:
            self.assertIn("error", reply)

    def test_reject_changed_or_expired_offer(self):
        session = m.Session(*self.args)
        self.write(self.data | {"unit": 1000})
        self.assertTrue(
            self.session(INIT, READY, CALL, session=session)[-1]["result"]["isError"]
        )
        self.write(self.data | {"revision": 2})
        self.assertTrue(self.session(CALL, session=session)[0]["result"]["isError"])
        self.write(self.data)
        with patch.object(m.beacon, "now", return_value=self.data["end_ms"]):
            self.assertTrue(self.session(CALL, session=session)[0]["result"]["isError"])
        for edit in ({"stock": False}, {"minimum": 999999}):
            self.write(self.data | edit)
            self.assertTrue(self.session(INIT, READY, CALL)[-1]["result"]["isError"])

    def test_reject_files_and_frames(self):
        for edit in ({"revision": 2}, {"revision": True}, {"sku": "two"}, {"cap": 1}):
            self.head.write_text(json.dumps(m.beacon.head(self.data) | edit))
            with self.assertRaises(ValueError):
                m.Session(*self.args)
        self.write(self.data)
        link = self.root / "link"
        link.symlink_to(self.offer)
        with self.assertRaises(ValueError):
            m.Session(self.head, link, "1")
        for qty in ("0", "01", "5", "--path"):
            with self.assertRaises(ValueError):
                m.Session(self.head, self.offer, qty)
        outputs = self.session(b'{"id":1,"id":2}\n', b"x" * (m.LIMIT + 1) + b"\n", INIT)
        self.assertEqual([v["error"]["code"] for v in outputs], [-32700, -32700])
