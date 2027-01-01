"""Prepare a byte-stable standalone CC0 replay archive from verified local data."""

import argparse
import io
import zipfile

from . import catch_renew_unseen as u

f = u.source
ZIP = f.ROOT / "artifacts/OfferWatch-UnseenData.zip"
FILES = (
    "optional/catch_renew_unseen.py",
    "optional/catch_renew_unseen_data.py",
    "optional/catch_renew_unseen_fetch.py",
    "research/catch-renew-unseen.ko.md",
    "research/catch-renew-unseen-plan.ko.md",
    "tests/test_catch_renew_unseen.py",
    "results/measured/catch-renew-unseen.json",
)
README = """# 과거 확인 일정과 판매자 이력 비교

[실험 결과](research/catch-renew-unseen.ko.md) · [먼저 정한 조건과 후속 분석](research/catch-renew-unseen-plan.ko.md) · [지문과 집계](results/measured/catch-renew-unseen.json)

압축을 풀고 이 파일이 있는 폴더에서 실행하세요. 첫 두 명령은 Python 3.12와 3.14에서 동작합니다. 마지막은 포함된 압축 원본을 Python 3.14로 읽고 전부 다시 계산합니다. 인터넷이나 별도 패키지가 필요하지 않습니다.

```sh
python3 -B -S -m optional.catch_renew_unseen
python3 -B -S -m unittest tests.test_catch_renew_unseen
python3.14 -B -S -m optional.catch_renew_unseen --replay
```

가격 기록은 [libre.net.au](https://libre.net.au/)가 공개한 [Coles 이력](https://pub.libre.net.au/datasets/coles-raw-prices/)의 2024년 5월 16일~6월 27일 격일 22개 파일 앞 512 KiB씩입니다. 해당 원자료에 관한 [CC0 1.0 Universal 원문](artifacts/renew-unseen/LICENSE)을 동봉했습니다. 구독, 한도, 부재·조회와 기록 단절은 모의 조건입니다. 외부 재다운로드는 명시적으로 별도 수집기에서 --fetch를 선택할 경우에만 가능합니다.
"""


def local(path):
    f.check(path.resolve() == path and path.is_file())
    return path.read_bytes()


def files():
    doc = u.verify()
    entries = {name: local(f.ROOT / name) for name in FILES}
    entries["시작.ko.md"] = README.encode()
    license_path = f.DATA / "LICENSE"
    content = local(license_path)
    f.check(f.sha(content) == doc["license"] and b"CC0 1.0 Universal" in content)
    entries[license_path.relative_to(f.ROOT).as_posix()] = content
    for item in doc["inputs"]:
        url, path = f.source(item["day"])
        data = local(path)
        f.check(
            url == item["url"]
            and len(data) == f.LIMIT
            and f.sha(data) == item["sha256"]
        )
        entries[path.relative_to(f.ROOT).as_posix()] = data
    f.check(len(entries) == len(FILES) + 24)
    return entries


def build():
    entries = files()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, body in sorted(entries.items()):
            info = zipfile.ZipInfo(name, (2026, 12, 29, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, body, compress_type=zipfile.ZIP_STORED)
    with zipfile.ZipFile(out) as packed:
        f.check(packed.testzip() is None and packed.namelist() == sorted(entries))
    return out.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    blob = build()
    if args.write:
        f.check(ZIP.resolve() == ZIP)
        ZIP.write_bytes(blob)
    print(ZIP.name, len(blob), f.sha(blob))
