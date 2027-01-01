"""Check the public directory, machine discovery and unzipped 0.2 starter kit."""

import json
import shutil
import subprocess
import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile

from tools import offerwatch_profile as release

DIRECTORY = "spec/0.2"
KIT = "OfferWatch-0.2.0"
ZIP = f"downloads/{KIT}.zip"
FILES = {
    "LICENSE",
    "README.md",
    "PROFILE.md",
    "offerwatch.py",
    "offerwatch.js",
    "hint.schema.json",
    "quote.schema.json",
    "openapi.json",
    "example.json",
    "cases.json",
    "check_suite.py",
    "index.html",
    "guide.js",
    "guide.css",
    "fixtures.js",
    "hint.json",
    "quote.json",
    "manifest.json",
}
IDENTITY = {
    "profile": "pao-offer-watch/0.2",
    "release": "0.2.0",
    "status": "proposed",
    "license": "Apache-2.0",
}


def copy_sources(root):
    dest = root / DIRECTORY
    dest.mkdir(parents=True)
    for name in release.SOURCES.values():
        shutil.copyfile(release.DOCS / DIRECTORY / name, dest / name)
    return dest


class ProfileRelease(unittest.TestCase):
    def assert_resource(self, info, body):
        self.assertEqual(info["sha256"], sha256(body).hexdigest())
        self.assertEqual(info["bytes"], len(body))
        self.assertIn("/", info["media_type"])

    def test_pages_and_discovery_match_the_versioned_release(self):
        release.verify()
        pages = {"offerwatch.json", ZIP, *(f"{DIRECTORY}/{name}" for name in FILES)}
        self.assertCountEqual(release.PAGES, pages)
        doc = json.loads((release.DOCS / "offerwatch.json").read_bytes())
        self.assertEqual({k: doc[k] for k in IDENTITY}, IDENTITY)
        self.assertEqual(doc["manifest"], f"{DIRECTORY}/manifest.json")
        self.assertEqual(doc["package"]["href"], ZIP)
        self.assert_resource(doc["package"], (release.DOCS / ZIP).read_bytes())
        for section in ("merchant", "agent", "check"):
            self.assertEqual(doc[section], f"{DIRECTORY}/index.html#{section}")
            html = (release.DOCS / DIRECTORY / "index.html").read_text(encoding="utf-8")
            self.assertEqual(html.count(f'id="{section}"'), 1)

    def test_only_allowlisted_files_survive_extraction(self):
        with ZipFile(release.DOCS / ZIP) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), [f"{KIT}/{f}" for f in sorted(FILES)])
            for entry in archive.infolist():
                self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(entry.compress_type, ZIP_STORED)
                self.assertEqual(entry.external_attr >> 16, 0o100644)
                name = entry.filename.removeprefix(KIT + "/")
                self.assertEqual(
                    archive.read(entry), (release.DOCS / DIRECTORY / name).read_bytes()
                )
            index = json.loads(archive.read(f"{KIT}/manifest.json"))
            self.assertEqual({k: index[k] for k in IDENTITY}, IDENTITY)
            resources = list(index["resources"].values())
            self.assertCountEqual(
                [r["href"] for r in resources], FILES - {"manifest.json"}
            )
            for r in resources:
                self.assert_resource(r, archive.read(f"{KIT}/" + r["href"]))
            cases = json.loads(archive.read(f"{KIT}/cases.json"))
            self.assertEqual(index["case_count"], len(cases))
            self.assertEqual(len(cases), 30)
            fixtures = archive.read(f"{KIT}/fixtures.js").decode()
            self.assertEqual(
                json.loads(
                    fixtures.removeprefix("window.OfferWatchCases = ").removesuffix(
                        ";\n"
                    )
                ),
                cases,
            )
            for key in ("hint", "quote"):
                self.assertEqual(
                    json.loads(archive.read(f"{KIT}/{key}.json")),
                    cases[0]["packet"][key],
                )

    def test_standalone_examples_and_comparator_detect_changed_verdict(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory) / KIT
            with ZipFile(release.DOCS / ZIP) as archive:
                self.assertCountEqual(archive.namelist(), [f"{KIT}/{f}" for f in FILES])
                archive.extractall(directory)
            py = [sys.executable, "-I", "-B", "-S"]
            example = (folder / "example.json").read_bytes()
            for program in ([*py, "offerwatch.py"], ["node", "offerwatch.js"]):
                output = subprocess.check_output(
                    program, input=example, cwd=folder, timeout=10
                )
                self.assertEqual(
                    json.loads(output), {"decision": "candidate", "reason": "eligible"}
                )
            command = [*py, "check_suite.py", *py, "offerwatch.py"]
            summary = json.loads(
                subprocess.check_output(command, cwd=folder, timeout=60)
            )
            self.assertEqual(
                summary,
                {
                    "profile": IDENTITY["profile"],
                    "release": "0.2.0",
                    "total": 30,
                    "passed": 30,
                    "failed": [],
                },
            )
            target = folder / "cases.json"
            vectors = json.loads(target.read_bytes())
            vectors[0]["expected"]["reason"] = "wrong"
            target.write_text(json.dumps(vectors), encoding="utf-8")
            result = subprocess.run(
                command, cwd=folder, capture_output=True, check=False, timeout=60
            )
            self.assertEqual(result.returncode, 1)
            self.assertEqual(
                json.loads(result.stdout),
                summary | {"passed": 29, "failed": ["eligible"]},
            )

    def test_rebuild_is_deterministic_and_verification_is_read_only(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = copy_sources(root)
            (folder / "local-only.txt").write_text("excluded", encoding="utf-8")
            release.write(root)
            release.verify(root)
            for name, original in release.build().items():
                target = root / name
                self.assertEqual(target.read_bytes(), original, name)
                target.write_bytes(original + b"\n")
                with self.assertRaisesRegex(ValueError, "Profile drift"):
                    release.verify(root)
                self.assertEqual(target.read_bytes(), original + b"\n")
                release.write(root)
                self.assertEqual(target.read_bytes(), original)
            (folder / "LICENSE").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "manifest.json"):
                release.verify(root)
            (folder / "example.json").write_bytes(b'{"hint":1,"hint":1}')
            with self.assertRaisesRegex(ValueError, "Duplicate field"):
                release.write(root)

    def test_never_replace_an_indirect_output(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            copy_sources(root)
            other = root / "keep.txt"
            other.write_bytes(b"unchanged")
            (root / "offerwatch.json").symlink_to(other)
            with self.assertRaisesRegex(ValueError, "Indirect path"):
                release.write(root)
            self.assertEqual(other.read_bytes(), b"unchanged")
            self.assertFalse((root / ZIP).exists())
