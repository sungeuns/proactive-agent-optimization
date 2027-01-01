import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "renew-handoff" / "try.py"
FILES = {
    "try.py": DEMO,
    "relay.py": ROOT / "tools" / "offerwatch_renew_handoff_relay.py",
    "merge.py": ROOT / "tools" / "offerwatch_renew_postmark_merge.py",
}


class HandoffDemo(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.bundle = self.home / "할인 공지"
        self.scratch = self.home / "scratch"
        self.scratch.mkdir()
        archive = self.home / "demo.zip"
        with zipfile.ZipFile(archive, "w") as output:
            for name, path in FILES.items():
                output.write(path, name)
        with zipfile.ZipFile(archive) as source:
            source.extractall(self.bundle)

    def invoke(self, script, *args):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", script, *args],
            cwd=self.bundle,
            env=os.environ | {"TMPDIR": str(self.scratch)},
            check=False,
            capture_output=True,
            encoding="utf-8",
            timeout=25,
        )
        self.assertEqual(list(self.scratch.iterdir()), [])
        return result

    def test_extracted_zip_and_checkout_match(self):
        expected = self.invoke(DEMO)
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for _ in range(2):
            result = self.invoke("try.py")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, expected.stdout)
            self.assertEqual(result.stderr, "")
            lines = result.stdout.splitlines()
            self.assertIn("실제 발송 없음", lines[0])
            self.assertIn("저장 직후 수신기 종료", lines[1])
            self.assertIn(
                "순번 2 복구 · 배송 포함 100,000원 · 마감까지 2,450ms", lines[2]
            )
            self.assertIn("중복 제거", lines[3])
            self.assertIn("총 1건", lines[3])
            self.assertIn("만료 차단", lines[4])
            self.assertIn("0건", lines[4])
            self.assertIn("검증 완료", lines[5])
            self.assertEqual({p.name for p in self.bundle.iterdir()}, set(FILES))

    def test_missing_sibling_and_user_database_are_rejected(self):
        result = self.invoke("try.py", "user.sqlite")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.bundle / "user.sqlite").exists())
        (self.bundle / "merge.py").rename(self.bundle / "hidden.py")
        missing = self.invoke("try.py")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("ZIP 전체", missing.stderr)
        self.assertNotIn("검증 완료", missing.stdout)

    def test_failed_expiry_check_cannot_report_success(self):
        with (self.bundle / "merge.py").open("a", encoding="utf-8") as file:
            file.write(
                "\nclass Stream(Stream):\n"
                "    def observe(self, **kwargs):\n"
                "        result = super().observe(**kwargs)\n"
                "        return 'new' if result == 'expired' else result\n"
            )
        result = self.invoke("try.py")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("중복 제거", result.stdout)
        self.assertIn("마감 시각에 공지를 차단하지 못했습니다.", result.stderr)
        self.assertNotIn("검증 완료", result.stdout)
