"""Check public Push downloads and recorded receipts without running a store."""

import json
import os
import re
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile

from tools import offerwatch_push as push

NODE = "downloads/OfferWatch-Push-0.1.0.zip"
WOO = "downloads/offerwatch-push-woo-0.1.0.zip"
RESULTS = "results/offerwatch-push.json"
NODE_FILES = [
    "LICENSE",
    "OPENCLAW.md",
    "README.md",
    "agent.cjs",
    "binding.cjs",
    "config.example",
    "demo.cjs",
    "lab-server.cjs",
    "openclaw.cjs",
    "package-lock.json",
    "package.json",
    "resource.cjs",
    "resource/README.md",
    "server.cjs",
    "shopify.cjs",
    "shopify/README.md",
    "shopify/shopify.app.toml.example",
    "shopify/shopify.test.cjs",
    "state.cjs",
    "test/openclaw.test.cjs",
    "test/policy.test.cjs",
    "test/resource.test.cjs",
    "test/state.test.cjs",
    "watch.cjs",
    "woocommerce.cjs",
]
WOO_FILES = ["offerwatch-push.php", "readme.txt"]


class PushRelease(unittest.TestCase):
    def test_openapi_binding(self):
        api = json.loads((push.DOCS / "push.openapi.json").read_bytes())
        self.assertEqual(api["info"]["version"], push.VERSION)
        mcp = api["x-mcp"]
        self.assertEqual(mcp["delivery"], "push")
        hook = api["webhooks"][mcp["event"]]["post"]
        read = next(iter(api["paths"].values()))["get"]
        self.assertEqual(hook["security"], [{"signature": []}])
        self.assertEqual(read["security"], [{"readToken": []}])
        for body, field in (
            (hook["requestBody"], "timestamp"),
            (read["responses"]["200"], "status"),
        ):
            raw = body["content"]["application/json"]
            keys = {"subject", "revision", field}
            self.assertEqual(set(raw["example"]), keys)
            self.assertEqual(set(raw["schema"]["properties"]), keys)
            self.assertEqual(set(raw["schema"]["required"]), keys)
            self.assertFalse(raw["schema"]["additionalProperties"])
            self.assertEqual(raw["example"]["subject"], mcp["arguments"]["subject"])

    def test_public_files_and_checksums(self):
        self.assertEqual(push.PAGES, (NODE, WOO, "push.json"))
        push.verify()
        manifest = json.loads((push.DOCS / "push.json").read_bytes())
        self.assertEqual(set(manifest), {"version", "node", "woocommerce", "trials"})
        self.assertEqual(manifest["version"], "0.1.0")
        for key, path, source, files in (
            ("node", NODE, "integrations/push", NODE_FILES),
            ("woocommerce", WOO, "woocommerce/offerwatch-push", WOO_FILES),
        ):
            data = (push.DOCS / path).read_bytes()
            self.assertEqual(
                manifest[key],
                {"href": path, "bytes": len(data), "sha256": sha256(data).hexdigest()},
            )
            with ZipFile(push.DOCS / path) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(archive.comment, b"")
                self.assertEqual(
                    archive.namelist(),
                    ["offerwatch-push/" + name for name in sorted(files)],
                )
                for member in archive.infolist():
                    name = member.filename.removeprefix("offerwatch-push/")
                    self.assertEqual(member.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(member.compress_type, ZIP_STORED)
                    self.assertEqual(member.external_attr >> 16, 0o100644)
                    self.assertEqual(member.extra + member.comment, b"")
                    content = archive.read(member)
                    self.assertTrue(
                        content == (push.ROOT / source / name).read_bytes(), name
                    )
                    # Report only the path if a credential was pasted into an example.
                    if re.search(
                        rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|shp(?:at|ca|pa|ss)_[A-Za-z0-9]{16,}"
                        rb"|^\s*(?:#\s*)?(?:export )?OW_\w+_(?:SECRET|TOKEN)\s*=(?!REPLACE$)",
                        content,
                        re.MULTILINE,
                    ):
                        self.fail(f"Possible credential in {name}")

    def test_rebuild_from_extracted_files_and_detect_tampering(self):
        expected = push.build()
        with TemporaryDirectory(dir=os.getenv("TMPDIR")) as folder:
            root = Path(folder)
            docs = root / "docs"
            for path, source, names in (
                (NODE, "integrations/push", NODE_FILES),
                (WOO, "woocommerce/offerwatch-push", WOO_FILES),
            ):
                with ZipFile(push.DOCS / path) as archive:
                    for name in names:
                        file = root / source / name
                        file.parent.mkdir(parents=True, exist_ok=True)
                        file.write_bytes(archive.read("offerwatch-push/" + name))
            (root / RESULTS).parent.mkdir()
            (root / RESULTS).write_bytes((push.ROOT / RESULTS).read_bytes())
            for private in (
                "integrations/push/.env",
                "integrations/push/node_modules/local/index.cjs",
                "integrations/push/shopify/shopify.app.toml",
                "woocommerce/offerwatch-push/wp-config.php",
            ):
                file = root / private
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b"private fixture, never distribute")
            with patch.object(push, "ROOT", root):
                push.write(docs)
                push.verify(docs)
                for name, data in expected.items():
                    file = docs / name
                    self.assertTrue(file.read_bytes() == data, name)
                    file.write_bytes(b"corrupt")
                    with self.assertRaises(ValueError):
                        push.verify(docs)
                    push.write(docs)
                    self.assertTrue(file.read_bytes() == data, name)
                push.verify(docs)

    def test_four_recorded_push_deliveries(self):
        trials = json.loads((push.ROOT / RESULTS).read_bytes())
        manifest = json.loads((push.DOCS / "push.json").read_bytes())
        self.assertEqual(manifest["trials"], trials)
        price = {
            "merchant": "demo",
            "sku": "Q",
            "currency": "KRW",
            "version": 3,
            "total": 700000,
        }
        alerts = {
            ("woocommerce", "price"): price,
            ("shopify", "price"): price,
            ("woocommerce", "restock"): price | {"kind": "restock", "total": 700001},
            ("resource", "state"): {
                "kind": "state",
                "subject": "build-42",
                "status": "succeeded",
                "version": 3,
            },
        }
        self.assertCountEqual(
            [(row["proof"]["source"], row["proof"]["rule"]) for row in trials],
            alerts.keys(),
        )
        for row in trials:
            self.assertEqual(set(row), {"proof", "receipt"})
            source, rule = row["proof"]["source"], row["proof"]["rule"]
            received = alerts[source, rule]
            emitted = received | {"kind": "alert"}
            if rule != "price":
                emitted["rule"] = rule
            self.assertEqual(
                row["proof"],
                {
                    "source": source,
                    "rule": rule,
                    "fixture": source != "woocommerce",
                    "delivery": "push",
                    "idle_ms": 10000,
                    "idle_reads": 0,
                    "baseline_reads": 1,
                    "change_reads": 2,
                    "streams": 1,
                    "polls": 0,
                    "reads": 3,
                    "alerts": 1,
                    "alert": emitted,
                },
            )
            version = row["receipt"]["version"]
            self.assertRegex(version, r"^\d{4}\.\d{1,2}\.\d{1,2}$")
            self.assertEqual(
                row["receipt"],
                {
                    "received": True,
                    "host": "OpenClaw",
                    "version": version,
                    "model": "loopback fixture",
                    "alert": received,
                },
            )
