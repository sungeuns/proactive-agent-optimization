"""Exercise the local Bridge trial as a script and inside an extracted ZIP."""

import runpy
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools import offerwatch_renew_bridge_origin as merchant

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples/renew-bridge/try.py"
ASSETS = {
    "try.py": SCRIPT,
    "origin.py": ROOT / "tools/offerwatch_renew_bridge_origin.py",
    "origin.php": ROOT / "tools/offerwatch_renew_bridge_origin.php",
}
NOW = [2, 5000, 100000, 1]
BEFORE = [1, 3000, 105000, 1]
END = 8600


class PublicNoticeTrial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.folder = home / "비서 실습"
        with zipfile.ZipFile(home / "lab.zip", "w") as archive:
            for name, src in ASSETS.items():
                archive.write(src, name)
        with zipfile.ZipFile(home / "lab.zip") as archive:
            archive.extractall(self.folder)

    def invoke(self, *args, raw=b"", script="try.py", success=True):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-S", script, *args],
            cwd=self.folder,
            input=raw,
            capture_output=True,
            timeout=8,
            check=False,
        )
        if success:
            self.assertEqual(proc.returncode, 0, proc.stderr.decode())
            self.assertEqual(proc.stderr, b"")
            return proc.stdout.decode()
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b"")
        self.assertNotIn(b"Traceback", proc.stderr)
        return proc.stderr.decode()

    def test_checkout_and_packaged_demo(self):
        text = self.invoke()
        self.assertEqual(self.invoke(script=SCRIPT), text)
        self.assertEqual(text.count("후보 1건"), 1)
        self.assertEqual(text.count("후보 0건"), 4)
        for line in (
            "모의 시각 · 실제 발송과 주문 없음",
            "현재 가격만 수신 · 후보 0건",
            "직전 가격 복구 · 후보 1건 · 등록 후 1,660ms",
            "등록 후 1,060ms만 인정",
            "마감 시각에 도달해 차단",
            "동의 철회로 차단",
            "후보 판정만 합니다.",
        ):
            self.assertIn(line, text)
        lines = text.encode().splitlines()
        reports = []
        for fmt, start in (("html", b"<!doctype"), ("json", b"{")):
            (raw,) = (line for line in lines if line.startswith(start))
            reports.append(merchant.parse(raw, fmt))
            self.assertIn("1,660ms", self.invoke("inspect", raw=raw + b"\n"))
        self.assertEqual(reports[0], reports[1])
        self.assertEqual({p.name for p in self.folder.iterdir()}, set(ASSETS))

    def test_inspect_reads_both_formats_without_assuming_registration(self):
        for fmt in ("html", "json"):
            raw = merchant.render(NOW, BEFORE, END, fmt)
            text = self.invoke("inspect", raw=raw)
            self.assertEqual(
                self.invoke("inspect", fmt, raw=raw + b"\r\n", script=SCRIPT), text
            )
            self.assertIn("순번 2 · 배송 포함 100,000원", text)
            self.assertIn("적용 5000 · 마감 8600", text)
            self.assertIn("직전 105,000원", text)
            self.assertIn("2,000ms · 관심 등록 시각 미반영", text)
            self.assertIn("본문 판독만", text)
            self.assertNotIn("후보 1건", text)

    def test_inspect_cannot_reconstruct_unknown_price(self):
        raw = merchant.render(NOW, None, END, "json")
        text = self.invoke("inspect", "json", raw=raw)
        self.assertIn("직전 가격 없음", text)
        self.assertNotIn("105,000원", text)

    def test_bad_data_is_not_echoed(self):
        secret = "비공개표시"
        notice = merchant.render(NOW, BEFORE, END, "json")
        for data in (
            b"",
            b"\xfe",
            b"x" * 1027,
            notice + notice,
            notice + b"\n\n",
            notice.replace(b"Demo", secret.encode()),
            notice.replace(b"63122", b"63123"),
            notice.replace(b"100000", b"true"),
        ):
            message = self.invoke("inspect", raw=data, success=False)
            self.assertNotIn(secret, message)
            self.assertIn("판독 실패", message)
        self.assertIn(
            "판독 실패", self.invoke("inspect", "html", raw=notice, success=False)
        )

    def test_no_url_or_path_parameters_and_no_missing_sibling(self):
        for arg in ("https://example.invalid/", "offer.json", "../other.py"):
            self.assertIn("실행 방법", self.invoke("inspect", arg, success=False))
        self.assertIn("표준 입력", self.invoke("--help"))
        (self.folder / "origin.py").rename(self.folder / "elsewhere.py")
        self.assertIn("ZIP 전체", self.invoke(success=False))

    def test_local_condition_boundaries(self):
        assess = runpy.run_path(str(SCRIPT))["assess"]
        base = {"record": NOW, "prior": BEFORE, "end": END}
        for joined, at, consent, expected in (
            (3800, 5000, True, True),
            (3801, 5000, True, False),
            (0, 5000, True, True),
            (3800, 4999, True, False),
            (3800, 8600, True, False),
            (3800, 8599, False, False),
            (5000, 5001, True, False),
        ):
            self.assertIs(assess(base, joined, at, consent)[0], expected)
        for change in (
            {"prior": None},
            {"prior": [1, 3801, 105000, 1]},
            {"prior": [1, 3000, 100000, 1]},
            {"record": [2, 5000, 100001, 1]},
        ):
            self.assertFalse(assess(base | change, 0, 5001, True)[0])
