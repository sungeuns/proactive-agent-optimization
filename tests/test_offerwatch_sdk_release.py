"""Check both SDK archives against their sources without installing packages."""

import base64
import csv
import json
import shutil
import tarfile
import unittest
from email.parser import BytesParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tools import offerwatch_sdk as sdk

DOCS = sdk.ROOT / "docs"
PROFILE = DOCS / "spec/0.2"
WHEEL = "downloads/offerwatch_sdk-0.2.0-py3-none-any.whl"
NPM = "downloads/offerwatch-0.2.0.tgz"


class SDKRelease(unittest.TestCase):
    def test_rebuild_and_detect_drift(self):
        outputs = {WHEEL, NPM, "sdk.json", "sdk-examples.js"}
        self.assertCountEqual(sdk.PAGES, outputs)
        with TemporaryDirectory() as folder:
            docs = Path(folder)
            shutil.copytree(PROFILE, docs / "spec/0.2")
            sdk.profile.write(docs)
            sdk.write(docs)
            sdk.verify(docs)
            for name in outputs:
                self.assertEqual((docs / name).read_bytes(), (DOCS / name).read_bytes())
            manifest = json.loads((docs / "sdk.json").read_bytes())
            self.assertEqual(manifest["profile"], "pao-offer-watch/0.2")
            self.assertEqual(manifest["version"], "0.2.0")
            self.assertEqual(manifest["license"], "Apache-2.0")
            for runtime, name in (("python", WHEEL), ("node", NPM)):
                data = (docs / name).read_bytes()
                self.assertEqual(
                    manifest[runtime],
                    {
                        "href": name,
                        "bytes": len(data),
                        "sha256": sha256(data).hexdigest(),
                    },
                )
            (docs / NPM).write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                sdk.verify(docs)
            sdk.write(docs)
            self.assertEqual((docs / NPM).read_bytes(), (DOCS / NPM).read_bytes())

    def test_wheel_files_and_record(self):
        info = "offerwatch_sdk-0.2.0.dist-info/"
        record = info + "RECORD"
        with ZipFile(DOCS / WHEEL) as wheel:
            self.assertCountEqual(
                wheel.namelist(),
                [
                    "offerwatch_sdk/__init__.py",
                    "offerwatch_sdk/_core.py",
                    "offerwatch_sdk/example.json",
                    "offerwatch_sdk/py.typed",
                    info + "licenses/LICENSE",
                    info + "WHEEL",
                    info + "METADATA",
                    record,
                ],
            )
            metadata = BytesParser().parsebytes(wheel.read(info + "METADATA"))
            self.assertEqual(metadata["Name"], "offerwatch-sdk")
            self.assertEqual(metadata["Version"], "0.2.0")
            self.assertNotIn("Requires-Dist", metadata)
            for name, source in (
                ("offerwatch_sdk/_core.py", "offerwatch.py"),
                ("offerwatch_sdk/example.json", "example.json"),
                (info + "licenses/LICENSE", "LICENSE"),
            ):
                self.assertEqual(wheel.read(name), (PROFILE / source).read_bytes())
            rows = list(csv.reader(wheel.read(record).decode().splitlines()))
            self.assertCountEqual((row[0] for row in rows), wheel.namelist())
            self.assertIn([record, "", ""], rows)
            for name, digest, size in rows:
                if name == record:
                    continue
                data = wheel.read(name)
                encoded = base64.urlsafe_b64encode(sha256(data).digest()).decode()
                self.assertEqual(digest, "sha256=" + encoded.rstrip("="))
                self.assertEqual(size, str(len(data)))

    def test_node_files_and_manifest(self):
        names = [
            "LICENSE",
            "README.md",
            "core.cjs",
            "example.json",
            "index.cjs",
            "index.mjs",
            "index.d.ts",
            "package.json",
        ]
        with tarfile.open(DOCS / NPM, "r:gz") as archive:
            self.assertCountEqual(
                archive.getnames(), ["package/" + name for name in names]
            )
            self.assertTrue(all(item.isfile() for item in archive))
            files = {
                name: archive.extractfile("package/" + name).read() for name in names
            }
        package = json.loads(files["package.json"])
        self.assertEqual(package["name"], "@sungeuns/offerwatch")
        self.assertEqual(package["version"], "0.2.0")
        self.assertTrue(
            {
                "scripts",
                "dependencies",
                "optionalDependencies",
                "devDependencies",
                "peerDependencies",
                "bundledDependencies",
                "bundleDependencies",
            }.isdisjoint(package)
        )
        for name in ("LICENSE", "example.json", "offerwatch.js"):
            key = "core.cjs" if name == "offerwatch.js" else name
            self.assertEqual(files[key], (PROFILE / name).read_bytes())
