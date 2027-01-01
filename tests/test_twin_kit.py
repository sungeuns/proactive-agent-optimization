import io
import re
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tools import twin_kit as kit

MEMBERS = {
    "START.ko.md",
    "twin.ko.html",
    "examples/twin/before.csv",
    "examples/twin/after.csv",
    "examples/twin/merchant.csv",
    "examples/twin/postage.tsv",
    "examples/twin/relaytime.tsv",
    "examples/twin/clearwin.json",
    "examples/twin/pricewindow-first.csv",
    "examples/twin/pricewindow-second.csv",
    "examples/twin/pricewindow-third.csv",
    "examples/twin/pricewindow.json",
    "tools/launch.js",
    "tools/twin.js",
    "tools/windowcap.js",
    "tools/patience.js",
    "tools/postage.js",
    "tools/voucher.js",
    "tools/relaytime.js",
    "tools/splitfare.js",
    "tools/clearwin.js",
    "tools/pricewindow.js",
    "tools/relaytime_agent.cjs",
    "tools/splitfare_agent.cjs",
    "tools/clearwin_agent.cjs",
    "tools/pricewindow_agent.cjs",
    "tools/twin_agent.cjs",
    "tests/patience.test.cjs",
    "tests/twin-session.test.cjs",
    "tests/windowcap-merchant.test.cjs",
    "tests/postage.test.cjs",
    "tests/postage-session.test.cjs",
    "tests/voucher.test.cjs",
    "tests/relaytime.test.cjs",
    "tests/splitfare.test.cjs",
    "tests/clearwin.test.cjs",
    "tests/pricewindow.test.cjs",
}


class TwinKitTest(TestCase):
    def test_manifest_and_bytes(self):
        data = kit.package()
        self.assertEqual(data, kit.package())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(
                archive.namelist(), ["OfferWatch-Twin/" + p for p in sorted(MEMBERS)]
            )
            for entry in archive.infolist():
                self.assertEqual(entry.external_attr >> 16, 0o100644)
                self.assertEqual(entry.date_time, (2026, 12, 27, 0, 0, 0))
                member = entry.filename.split("/", 1)[1]
                if member == "START.ko.md":
                    expected = kit.guide()
                else:
                    relative = (
                        "docs/twin.ko.html" if member == "twin.ko.html" else member
                    )
                    expected = (kit.ROOT / relative).read_bytes()
                self.assertEqual(archive.read(entry), expected)

    def test_guide_has_local_destinations_and_all_test_commands(self):
        guide = kit.guide().decode()
        self.assertIn("## 이 압축 파일만으로 검사하기", guide)
        self.assertIn(
            "[PriceCatcher](https://data.gov.my/data-catalogue/pricecatcher)", guide
        )
        self.assertIn(
            "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)", guide
        )
        self.assertNotIn("launch.ko.html", guide)
        self.assertNotIn("../", guide)
        self.assertIn("(twin.ko.html#personal)", guide)
        page = (kit.ROOT / "docs/twin.ko.html").read_text(encoding="utf-8")
        for link in re.findall(r"\]\(([^)]+)\)", guide):
            if link.startswith("https://"):
                continue
            name, _, fragment = link.partition("#")
            self.assertIn(name, MEMBERS)
            if fragment:
                self.assertEqual(name, "twin.ko.html")
                self.assertIn(f'id="{fragment}"', page)
        (command,) = re.findall(r"^node --test (.+)$", guide, re.MULTILINE)
        self.assertCountEqual(
            command.split(), [p for p in MEMBERS if p.startswith("tests/")]
        )

    def test_check_in_source_only_and_packed_trees_never_writes(self):
        data = kit.package()
        for path in (None, kit.ZIP, kit.ROOT / kit.ZIP.name):
            with (
                self.subTest(path=path),
                patch.object(kit, "package", return_value=data),
                patch.object(
                    Path,
                    "write_bytes",
                    side_effect=AssertionError("check wrote a file"),
                ),
                patch.object(
                    Path,
                    "exists",
                    autospec=True,
                    side_effect=lambda p, expected=path: p == expected,
                ),
                patch.object(Path, "read_bytes", return_value=data) as saved,
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                kit.main(["--check"])
                self.assertEqual(saved.call_count, int(path is not None))
                if path is not None:
                    saved.return_value = b"old"
                    with self.assertRaises(SystemExit) as failure:
                        kit.main(["--check"])
                    self.assertEqual(failure.exception.code, 1)

    def test_bad_input_is_not_silently_omitted(self):
        read = kit.source
        with (
            patch.object(
                kit,
                "source",
                side_effect=lambda key: (
                    b"" if key == "examples/twin/postage.tsv" else read(key)
                ),
            ),
            self.assertRaisesRegex(ValueError, "postage.tsv"),
        ):
            kit.package()
