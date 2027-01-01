"""Build an allow-listed offline demo and run a fresh interpreter from its archive."""

import argparse
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "ReturnWatch.pyz"
OUT = ROOT / "artifacts" / NAME
BUNDLE = OUT.with_name("OfferWatch-Return.zip")
FILES = (
    "docs/renew-calendar.ko.html",
    "examples/renew-calendar/brief.csv",
    "examples/renew-calendar/shift.csv",
    "pilot/renew-delivery.ko.md",
    "tools/offerwatch_catch_batch.py",
    "tools/offerwatch_catch_echo.py",
    "tools/offerwatch_catch_echo_private.py",
    "tools/offerwatch_catch_echo_scan.py",
    "tools/offerwatch_catch_fare.py",
    "tools/offerwatch_catch_gap_catalog.py",
    "tools/offerwatch_catch_notice.py",
    "tools/offerwatch_catch_renew.py",
    "tools/offerwatch_catch_seen.py",
    "tools/offerwatch_catch_window.py",
    "tools/offerwatch_renew_calendar.py",
    "tools/offerwatch_renew_delivery.py",
    "tools/offerwatch_renew_demo.py",
)


def package():
    files = {
        "__main__.py": b"from tools.offerwatch_renew_demo import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
    }
    for name in FILES:
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("Missing or unapproved demo input")
        files[name] = path.read_bytes()
    return _zip(files)


def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2026, 12, 29, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(
                info, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    return buf.getvalue()


def bundle(data):
    intro = """# 정상가로 돌아갔다가 다시 할인한 상품 찾기

압축을 푼 뒤 [실험 결과](renew-display.ko.html)를 브라우저로 여세요.
가격이 같은 두 매장 실험에서 8개 상품을 눌러 보세요.
[배송비 변경](renew-display.ko.html#fare)에서 오래된 합계의 보류와 새 검산을 볼 수 있습니다.
격리된 매장과 데스크톱에서 관측한 기록입니다. 고객 열람률은 측정하지 않았습니다.

[내 가격표 실습](renew-calendar.ko.html)은 예시와 CSV를 기기 안에서 비교합니다.
판매자용 예시 JSON을 내려받아 비서와 연결하려면 [비서 실습](guide.ko.md)을 보세요.
브라우저 화면 두 개는 Python 없이 쓸 수 있습니다.

Linux 또는 macOS에서 Python 3.11 이상과 SQLite가 있으면 이 폴더에서 실행하세요.

    python3 -I -B ReturnWatch.pyz demo

예상 순서는 [1, 0, 1, 0]입니다. 재시작은 실제로 하고 장바구니와 표시는 모의로 처리합니다.
외부 전송, 계정 로그인, 주문은 없습니다.
"""
    files = {NAME: data, "시작.ko.md": intro.encode()}
    with zipfile.ZipFile(io.BytesIO(data)) as app:
        files["guide.ko.md"] = app.read("pilot/renew-delivery.ko.md")
        files["renew-calendar.ko.html"] = app.read("docs/renew-calendar.ko.html")
    files["renew-display.ko.html"] = (ROOT / "docs/renew-display.ko.html").read_bytes()
    return _zip(files)


def verify(data):
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / NAME
        exe.write_bytes(data)
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(exe), "demo"],
            cwd=tmp,
            check=True,
            capture_output=True,
            timeout=65,
        )
    report = json.loads(result.stdout)
    if (
        report["simulation"] is not True
        or report["sequence"] != [1, 0, 1, 0]
        or report["processes"] != 4
        or report["sent"]
        or report["orders"]
    ):
        raise ValueError("Unexpected watch result")
    return {
        "archive": NAME,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "sequence": report["sequence"],
    }


def write(data, target=OUT):
    if target not in (OUT, BUNDLE) or target.resolve() != target:
        raise ValueError("Unexpected output path")
    target.parent.mkdir(exist_ok=True)
    if target.exists() and target.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as staged:
        staged.write(data)
    file = Path(staged.name)
    file.chmod(0o644)
    file.replace(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="Save the verified demo in artifacts."
    )
    parser.add_argument(
        "--bundle",
        action="store_true",
        help="Include the offline pages in a second ZIP.",
    )
    args = parser.parse_args()
    content = package()
    result = verify(content)
    if args.write:
        write(content)
    if args.bundle:
        zipped = bundle(content)
        if args.write:
            write(zipped, BUNDLE)
        result["bundle"] = {
            "name": BUNDLE.name,
            "bytes": len(zipped),
            "sha256": hashlib.sha256(zipped).hexdigest(),
        }
    print(json.dumps(result, sort_keys=True))
