"""Build a deterministic offline same-store reentry archive with its CC0 source prefixes."""

import argparse
import io
import zipfile

from . import catch_renew_gaps_data as source
from . import catch_renew_natural as n

OUT = n.g.ROOT / "artifacts/OfferWatch-NaturalData.zip"
FILES = (
    "optional/catch_renew_natural.py",
    "optional/catch_renew_natural_data.py",
    "tests/test_catch_renew_natural.py",
    "research/catch-renew-natural-plan.ko.md",
    "research/catch-renew-natural.ko.md",
    "results/measured/catch-renew-natural.json",
)
README = """# 같은 지점에서 실제 관측한 단가의 재진입

[보고서](research/catch-renew-natural.ko.md) · [계획과 추가 검증](research/catch-renew-natural-plan.ko.md) · [집계](results/measured/catch-renew-natural.json)

압축을 풀고 이 파일이 있는 폴더에서 실행하세요. 표준 Python 3.12와 3.14가 저장본 검산을 지원하고 원자료 재생은 Python 3.14를 사용합니다. 아래 500은 호주 달러 5.00에 해당하는 센트 값이며 다른 정수 한도로 바꿔도 됩니다.

```sh
python3 -B -S -m optional.catch_renew_natural --cents 500
python3 -B -S -m unittest tests.test_catch_renew_natural
python3.14 -B -S -m optional.catch_renew_natural --replay
```

기존 [공개 원본](https://pub.libre.net.au/datasets/woolworths-raw-prices/)은 [libre.net.au](https://libre.net.au/)의 CC0 Woolworths 가격 기록입니다. 27판 각 첫 512 KiB, 이전 실험의 입력 검산에 필요한 코드와 기록을 함께 넣었습니다. 이 실험의 가격은 단품 공개 관측값이며 등록과 한도는 실험 조건입니다. 이전 실험의 모의 배송비는 새 판정에 포함하지 않습니다. 외부 요청과 발송은 없습니다.
"""


def build():
    n.verify()
    content = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source.build())) as parent:
        names = parent.namelist()
        files = {name: parent.read(name) for name in names if name != "시작.ko.md"}
    for name in FILES:
        n.check(name not in files)
        files[name] = source.local(n.g.ROOT / name)
    files["시작.ko.md"] = README.encode()
    with zipfile.ZipFile(content, "w") as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2026, 12, 29, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_STORED)
    with zipfile.ZipFile(content) as archive:
        n.check(archive.testzip() is None and archive.namelist() == sorted(files))
    return content.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    blob = build()
    if args.write:
        n.check(OUT.resolve() == OUT)
        OUT.write_bytes(blob)
    print(OUT.name, len(blob), n.sha(blob))
