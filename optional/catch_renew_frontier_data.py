"""Add the frontier experiment to the portable CC0 archive."""

import argparse
import io
import zipfile

from . import catch_renew_frontier as flags
from . import catch_renew_partition_data as history

base = history.base
OUT = history.OUT.with_name("OfferWatch-FrontierData.zip")
INTRO = """# 기기 안에서 배송비와 쿠폰을 더해 고르기

[가격만으로 고를 때 놓치는 후보 비교](docs/renew-frontier.ko.html)을 기기 안에서 열어 보세요. 압축을 푼 폴더에서 Python 3.14로 아래 명령을 실행하면 포함된 자료로 분석을 반복합니다. Python 3.12에서는 --replay 없이 저장본을 검사합니다.

```sh
python3 -B -S -m optional.catch_renew_frontier --replay
```

배송 조건과 쿠폰, 관심 목록은 합성입니다. 공개 가격 기록만으로 실제 주문 가능 여부는 알 수 없습니다.

"""


def build():
    flags.verify()
    with zipfile.ZipFile(io.BytesIO(history.build())) as prev:
        data = {k: prev.read(k) for k in prev.namelist()}
    for k in (
        "optional/catch_renew_frontier.py",
        "research/catch-renew-frontier-plan.ko.md",
        "results/measured/catch-renew-frontier.json",
        "docs/renew-frontier.ko.html",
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
