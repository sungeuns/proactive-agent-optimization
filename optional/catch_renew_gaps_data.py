"""Build a deterministic standalone archive of the 27 public price prefixes."""

import argparse
import io
import zipfile

from . import catch_renew_gaps as g

OUT = g.ROOT / "artifacts/OfferWatch-GapsData.zip"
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
    "gaps",
    "gaps_data",
)
FILES = (
    "tools/offerwatch_renew_calendar.py",
    "optional/store_prices.py",
    *[f"optional/catch_renew_{m}.py" for m in MODULES],
    "tests/test_catch_renew_gaps.py",
    "research/catch-renew-gaps-plan.ko.md",
    "research/catch-renew-gaps.ko.md",
    "results/measured/catch-renew-gaps.json",
)
INTRO = """# 배송 이력에 공백이 생길 때

[결과와 한계](research/catch-renew-gaps.ko.md) · [처음 고정한 조건과 추가 민감도](research/catch-renew-gaps-plan.ko.md)

압축을 풀고 이 문서가 있는 폴더에서 실행하세요. 인터넷 연결이나 별도 패키지가 필요하지 않습니다. Python 3.12와 3.14로 저장본을 검사할 수 있습니다. 마지막 명령은 Python 3.14 표준 압축 모듈을 이용해 보관된 공개 원본에서 재생합니다.

```sh
python3 -B -S -m optional.catch_renew_gaps
python3 -B -S -m unittest tests.test_catch_renew_gaps
python3.14 -B -S -m optional.catch_renew_gaps --replay
```

실제 기록은 [libre.net.au](https://libre.net.au/)가 CC0로 공개한 [Woolworths 가격 자료](https://pub.libre.net.au/datasets/woolworths-raw-prices/)입니다. artifacts/renew-gaps에는 날짜별 첫 512 KiB씩 27개가 들어 있습니다. 파일 끝의 불완전한 행은 버립니다. 입력 지문은 results/measured/catch-renew-gaps.json에 있습니다. 배송비와 한도, 알림 조건은 실험용 가정입니다.
"""


def local(path):
    g.check(path.resolve() == path and path.is_file())
    return path.read_bytes()


def build():
    doc = g.verify()
    files = {name: local(g.ROOT / name) for name in FILES}
    files["시작.ko.md"] = INTRO.encode()
    for batch in doc["samples"].values():
        for row in batch["inputs"]:
            path = g.DATA / g.filename(row["day"])
            blob = local(path)
            name = path.relative_to(g.ROOT).as_posix()
            g.check(
                name not in files
                and len(blob) == g.UNITS
                and g.sha(blob) == row["sha256"]
            )
            files[name] = blob
    g.check(len(files) == len(FILES) + 28)
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        for key, body in sorted(files.items()):
            entry = zipfile.ZipInfo(key, (2026, 12, 29, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, body, compress_type=zipfile.ZIP_STORED)
    with zipfile.ZipFile(result) as archive:
        g.check(archive.testzip() is None and archive.namelist() == sorted(files))
    return result.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    options = parser.parse_args()
    blob = build()
    if options.write:
        g.check(OUT.resolve() == OUT)
        OUT.write_bytes(blob)
    print(OUT.name, len(blob), g.sha(blob))
