"""Rebuild or verify the small self-contained Twin exercise ZIP."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Twin"
ZIP = ROOT / "artifacts" / (NAME + ".zip")
TESTS = (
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
)
FILES = (
    "examples/twin/after.csv",
    "examples/twin/before.csv",
    "examples/twin/merchant.csv",
    "examples/twin/postage.tsv",
    "examples/twin/relaytime.tsv",
    "examples/twin/clearwin.json",
    "examples/twin/pricewindow-first.csv",
    "examples/twin/pricewindow-second.csv",
    "examples/twin/pricewindow-third.csv",
    "examples/twin/pricewindow.json",
    "tools/launch.js",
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
    "tools/twin.js",
    "tools/twin_agent.cjs",
    "tools/windowcap.js",
    *TESTS,
)


def source(name):
    path = ROOT / name
    if path.resolve(strict=True) != path:
        raise ValueError("Expected a local Twin source")
    return path.read_bytes()


def guide():
    text = source("pilot/twin.ko.md").decode("utf-8")
    text = (
        text.replace("../docs/twin.ko.html", "twin.ko.html")
        .replace("../examples/twin/", "examples/twin/")
        .replace(
            "[기존 실습으로 돌아가기](../docs/launch.ko.html)",
            "[배송비를 포함한 내 한도](twin.ko.html#personal)",
        )
    )
    if "](../" in text:
        raise ValueError("Check links in the standalone Twin guide")
    return (
        text.rstrip()
        + f"""

## 이 압축 파일만으로 검사하기

Node.js 20 이상에서 다음 명령을 실행합니다. 예시는 가상 상품이며 개인 파일을 읽지 않습니다.

```sh
node --test {" ".join(TESTS)}
```

하루 한도 표는 말레이시아 정부의 [PriceCatcher](https://data.gov.my/data-catalogue/pricecatcher) 가격 자료를 재가공한 모의 비교입니다. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)을 적용합니다. 실제 사용자의 알림 수신과 구매는 측정하지 않았습니다.
"""
    ).encode("utf-8")


def package():
    files = {key: source(key) for key in FILES}
    files["START.ko.md"] = guide()
    files["twin.ko.html"] = source("docs/twin.ko.html")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, content in sorted(files.items()):
            if not content.strip():
                raise ValueError(f"Empty Twin input: {name}")
            item = zipfile.ZipInfo(f"{NAME}/{name}", (2026, 12, 27, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            item.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(item, content)
    return buf.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    data = package()
    if args.check:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) != 2 + len(FILES) or archive.testzip() is not None:
                parser.exit(1, "Invalid Twin archive\n")
        for path in (ZIP, ROOT / ZIP.name):
            if path.exists() and path.read_bytes() != data:
                parser.exit(1, "Rebuild with python3 -B -m tools.twin_kit\n")
    else:
        if ZIP.resolve() != ZIP:
            parser.exit(1, "Check the Twin output path\n")
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name)


if __name__ == "__main__":
    main()
