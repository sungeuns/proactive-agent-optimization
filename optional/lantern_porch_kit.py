"""Small offline compatibility exercise for implementers, with portable JSON cases."""

import argparse
import json

from tools.bookmark_kit import ROOT, archive, read

from . import lantern_porch as p
from . import lantern_porch_page as view

NAME = "OfferWatch-Porch"
TARGET = ROOT / "artifacts" / (NAME + ".zip")
FILES = (
    "tools/lantern_porch.cjs",
    "examples/lantern/porch.cjs",
    "tests/lantern-porch-reader.test.cjs",
)
START = """# 결제 화면 실습과 에이전트 호환성 확인

[이 파일을 브라우저에서 열어 보세요](docs/lantern-porch.ko.html). 인터넷 없이 상황을 고르고 시간과 전송량을 바꿔 볼 수 있습니다.

## 내 에이전트와 비교하기

1. `inputs.json`은 판정 함수에 넘길 입력 배열입니다. 아래의 11개 가상 예제와 별개입니다. 실제 매장이나 사용자에게 연결하지 않습니다.
2. 원하는 언어로 각 입력을 판정해 같은 순서의 문자열 배열을 만드세요. `expected.json`은 결과를 대조할 때만 사용합니다. 카트를 열어서는 안 되는 철회 입력에는 동의 여부만 있습니다.
3. 제공한 판독기를 검사하려면 Node.js 20 이상에서 아래 명령을 실행하세요. 값 전체를 비교하므로 불일치가 있으면 실패합니다.

```sh
node replay.cjs
```

기본 움직임 설정에서 측정한 결제 문서 24개의 두 화면 너비별 기록 48건과 동의 철회 4건을 사용합니다. 화면 크기에 따른 결과가 같은 사례가 있습니다. 시각은 매번 페이지 요청 시작을 0으로 맞춘 상대 밀리초이고 실험 쿠폰은 모두 같은 가명으로 바꿨습니다. 실시간 판정에서 현재 시계와 섞지 마세요. 하나의 격리 매장과 고정된 두 상품의 반복 사례입니다. 같은 결과를 재현해도 실제 고객에 대한 예측 정확도를 뜻하지 않습니다.

예산 이내가 아닌 경우를 잘못 확인하거나 유효한 안내를 놓치는지도 따로 확인하세요. 이 입력은 결제 블록이 계산을 마칠 때 얻은 값입니다. 최초 DOM 숫자가 0인 프레임은 시간 재생에서 볼 수 있습니다.

"""
REPLAY = """'use strict';
const assert = require('node:assert/strict');
const { decide } = require('./tools/lantern_porch.cjs');
const inputs = require('./inputs.json');
const expected = require('./expected.json');
const actual = inputs.map(row => decide(row));
assert.equal(actual.length, 52);
assert.deepEqual(actual, expected);
console.log(actual.length + '건 일치');
"""


def cases(doc):
    p.check(doc)
    inputs, outputs = [], []
    for row in doc["rows"]:
        for mode in p.MODES:
            entry = row["opened"][mode]
            if "withdrawn" in entry:
                inputs.append({"permitted": False})
                outputs.append("withdrawn")
                continue
            origin = entry["page"]["start"]
            for report in entry["reports"]:
                if report["reduced"]:
                    continue
                trace = report["trace"]
                inputs.append(
                    {
                        "permitted": True,
                        "start": 0,
                        "now": report["at"] - origin,
                        "until": row["before"]["end"] * 1000 - origin,
                        "expected": "sample",
                        "budget": 297700,
                        "same": mode.endswith("_same"),
                        "total": trace["readyPrice"],
                        "data": dict(trace["data"], code="sample"),
                    }
                )
                outputs.append(report["verdict"])
    return inputs, outputs


def encode(values):
    return (json.dumps(values, sort_keys=True, indent=2) + "\n").encode()


def package():
    inputs, outputs = cases(p.load())
    files = {f: read(f) for f in FILES}
    files["docs/lantern-porch.ko.html"] = view.build()
    files["START.ko.md"] = START.encode() + read("pilot/lantern-porch.ko.md").replace(
        b"](../", b"]("
    )
    files["inputs.json"] = encode(inputs)
    files["expected.json"] = encode(outputs)
    files["replay.cjs"] = REPLAY.encode()
    return archive(files, NAME)


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    flags = arg.add_mutually_exclusive_group()
    flags.add_argument("--write", action="store_true")
    flags.add_argument("--check", action="store_true")
    args = arg.parse_args()
    out = package()
    if args.write:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        TARGET.write_bytes(out)
    if args.check and TARGET.read_bytes() != out:
        raise SystemExit("Offline exercise differs from the measured inputs")
    print(TARGET.name, len(out), "bytes")
