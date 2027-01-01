"""Pack the three offline decision screens and their merchant worksheet."""

import argparse
import hashlib
import io
import json
import tempfile
import zipfile
from pathlib import Path

from .catch_renew_delivery_kit import ROOT, _zip

OUT = ROOT / "artifacts/OfferWatch-Alarm.zip"
GUIDE = "pilot/renew-alarm.ko.md"
PAGES = tuple(f"docs/renew-{k}.ko.html" for k in ("prompt", "cost", "alarm"))
INTRO = """# OfferWatch

압축을 푼 뒤 [신호 비교](docs/renew-prompt.ko.html), [수신 비용](docs/renew-cost.ko.html),
[예약과 화면](docs/renew-alarm.ko.html)을 각각 브라우저로 여세요.
[도입 기록표](pilot/renew-alarm.ko.md)에서 내 매장에 적용하는 순서를 확인하세요.
설치와 계정 연결은 필요 없습니다. 화면에서 입력한 값은 외부로 전송되지 않습니다.
"""


def files():
    return {
        "시작.md": INTRO.encode(),
        **{p: (ROOT / p).read_bytes() for p in (*PAGES, GUIDE)},
    }


def package():
    return _zip(files())


def check(data):
    expected = files()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sorted(z.namelist()) != sorted(expected) or any(
            z.read(name) != raw for name, raw in expected.items()
        ):
            raise ValueError("Unexpected package contents")
    return {
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "files": sorted(expected),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true")
    group.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    data = OUT.read_bytes() if args.verify else package()
    report = check(data)
    if args.write:
        if OUT.resolve() != OUT:
            raise ValueError("Unexpected path")
        OUT.parent.mkdir(exist_ok=True)
        if not OUT.is_file() or OUT.read_bytes() != data:
            with tempfile.TemporaryDirectory(dir=OUT.parent) as temp:
                staged = Path(temp) / OUT.name
                staged.write_bytes(data)
                staged.replace(OUT)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
