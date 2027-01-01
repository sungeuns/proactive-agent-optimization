"""Build the standalone offline price analysis from only the pinned public samples."""

import argparse
import hashlib
import io
import re
import zipfile
from pathlib import Path

from . import catch_renew_baskets_gaps as gaps
from .catch_renew_delivery_kit import _zip

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/OfferWatch-BellData.zip"
MODULES = (
    "calendar",
    "serbia",
    "budget",
    "reads",
    "spacing",
    "holdout",
    "cadence",
    "prompt",
    "external",
    "notice",
    "minimum",
    "baskets",
    "baskets_gaps",
)
REPORTS = (
    "external",
    "external-holdout",
    "notice",
    "notice-supplement",
    "minimum",
    "baskets",
    "baskets-gaps",
)
FILES = [
    "tools/offerwatch_renew_calendar.py",
    "optional/store_prices.py",
    "optional/receipt_browser.py",
    "optional/catch_renew_notice.cjs",
    "docs/renew-minimum.ko.html",
    *[f"optional/catch_renew_{k}.py" for k in MODULES],
    *[f"research/catch-renew-{k}-plan.ko.md" for k in REPORTS],
    *[
        f"results/measured/catch-renew-{k}.json"
        for k in (
            "external-inputs",
            "external",
            "notice",
            "minimum",
            "baskets",
            "baskets-gaps",
        )
    ],
]
INTRO = """# 84판의 기록에서 재할인을 확인하는 비용

먼저 [간격과 조회 비용 비교](docs/renew-minimum.ko.html)를 브라우저에서 열어 보세요. 인터넷 연결을 쓰지 않습니다.

16개씩 묶은 가상 관심 목록의 결과는 `results/measured/catch-renew-baskets.json`에 있습니다. 가장 최근에 확인한 정상가 뒤에 공백이 있다면 다른 상품을 고르는 분석은 `results/measured/catch-renew-baskets-gaps.json`입니다. 공통 근거는 등록 후 마지막으로 관측한 정상가보다 최종 단가가 낮은 경우입니다. 공개 가격표의 적합 선택을 기기 표시나 실제 주문으로 해석하지 마세요.

압축을 푼 최상위 폴더에서 Python 3.14와 표준 라이브러리로 다음을 실행할 수 있습니다. 각 줄은 네트워크 없이 원자료에서 집계를 다시 계산하고 저장본과 바이트까지 비교합니다. 3.12에서는 --replay를 생략하면 저장본을 확인합니다.

```sh
python3 -B -S -m optional.catch_renew_minimum --replay
python3 -B -S -m optional.catch_renew_baskets --replay
python3 -B -S -m optional.catch_renew_baskets_gaps --replay
```

가격 입력은 [libre.net.au](https://libre.net.au/)가 CC0로 공개한 [Coles](https://pub.libre.net.au/datasets/coles-raw-prices/) 56판과 [Woolworths](https://pub.libre.net.au/datasets/woolworths-raw-prices/) 28판의 압축 파일별 앞 최대 512 KiB입니다. Coles 5월 21일은 13바이트의 빈 판입니다. 두 업체의 기간과 매장 구분은 같지 않습니다. 불완전한 zstd 조각은 분석기가 읽은 완전한 행만 사용합니다. 구체적인 입력과 선택 기준은 results/measured 안의 external-inputs와 notice 파일, research 폴더의 계획에 있습니다. 계획의 관련 연구 링크는 전체 연구 저장소를 기준으로 합니다.
"""


def local(name):
    p = ROOT / name
    gaps.check(p.resolve() == p and p.is_file())
    return p.read_bytes()


def build():
    gaps.read()
    contents = {"시작.ko.md": INTRO.encode(), **{s: local(s) for s in FILES}}
    names = set()
    for directory, files, _ in gaps.b.m.inputs().values():
        for record in files:
            item = record["file"]
            gaps.check(re.fullmatch(r"(?:coles-)?2024-\d\d-\d\d\.zst\.part", item))
            name = (directory / item).relative_to(ROOT).as_posix()
            data = local(name)
            gaps.check(name not in names and len(data) <= 524288)
            gaps.check(gaps.b.m.sha(data) == record["sha256"])
            contents[name] = data
            names.add(name)
    gaps.check(len(names) == 84)
    return _zip(contents)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    data = build()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        gaps.check(z.testzip() is None)
    if args.write:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(data)
    print(OUT.name, len(data), hashlib.sha256(data).hexdigest())
