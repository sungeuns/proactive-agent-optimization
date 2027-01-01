"""Add the stock signal experiment to the portable CC0 archive."""

import argparse
import io
import zipfile

from . import catch_renew_branch_data as history
from . import catch_renew_stockflags as flags

base = history.base
OUT = history.OUT.with_name("OfferWatch-StockData.zip")
INTRO = """# 재고 표시가 서로 다른 가격표

[네 지점의 공개 재고와 할인 관측](docs/renew-stockflags.ko.html)을 기기 안에서 열어 보세요. 압축을 푼 폴더에서 Python 3.14로 아래 명령을 실행하면 포함된 자료로 분석을 반복합니다. Python 3.12에서는 --replay 없이 저장본을 검사합니다.

```sh
python3 -B -S -m optional.catch_renew_stockflags --replay
```

공개 기록의 불일치로 실제 주문 가능 여부를 판정할 수는 없습니다.

"""


def build():
    flags.verify()
    with zipfile.ZipFile(io.BytesIO(history.build())) as prev:
        data = {k: prev.read(k) for k in prev.namelist()}
    for k in (
        "optional/catch_renew_stockflags.py",
        "research/catch-renew-stockflags-plan.ko.md",
        "results/measured/catch-renew-stockflags.json",
        "docs/renew-stockflags.ko.html",
    ):
        data[k] = base.local(k)
    data["시작.ko.md"] = INTRO.encode() + data["시작.ko.md"]
    return base._zip(data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    raw = build()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        flags.check(archive.testzip() is None)
    if cli.parse_args().write:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(raw)
    print(OUT.name, len(raw), flags.sha(raw))
