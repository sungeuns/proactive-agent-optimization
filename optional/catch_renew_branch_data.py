"""Build only from verified local CC0 fragments. Keep separate from the application."""

import argparse
import io
import zipfile

from . import catch_renew_bell_data as base
from . import catch_renew_branch as branch

ROOT = base.ROOT
OUT = ROOT / "artifacts/OfferWatch-BranchData.zip"
KEYS = ("week", "deeper", "branch")
INTRO = """# 할인 요일 학습과 지점별 재할인 검산

[방문 횟수와 날짜](docs/renew-week.ko.html)와 [다른 지점에 적용할 때](docs/renew-broadcast.ko.html)를 오프라인에서 확인할 수 있습니다.

압축을 푼 폴더에서 Python 3.14 표준 라이브러리로 실행합니다. 앞에서부터 순서대로 실행하면 원자료와 집계, 저장된 훈련 일정, 지점별 결과를 검산합니다. --replay를 생략하면 3.12에서도 저장된 집계를 확인합니다.

```sh
python3 -B -S -m optional.catch_renew_week --replay
python3 -B -S -m optional.catch_renew_deeper --replay
python3 -B -S -m optional.catch_renew_branch --replay
```

[공개 자료 출처](https://libre.net.au/)의 CC0 압축 파일 84개에서 앞부분을 사용했습니다. Woolworths 파일 22개는 이어지는 1,048,576바이트씩도 포함합니다. 추가 조각은 독립 zstd 파일이 아닙니다. catch-renew-deeper.json의 inputs에 구간별 파일 이름과 URL, SHA-256이 있습니다. 매장 구분은 자료의 store 필드입니다. 표시된 숫자는 실제 고객이나 실시간 전송 실적이 아닙니다. 연구 계획의 관련 연구 링크는 전체 프로젝트 기준입니다.
"""


def build():
    branch.verify()
    suffixes = branch.d.verify()["inputs"]
    with zipfile.ZipFile(io.BytesIO(base.build())) as z:
        contents = {k: z.read(k) for k in z.namelist()}
    contents["시작.ko.md"] = INTRO.encode()
    for k in KEYS:
        for name in (
            f"optional/catch_renew_{k}.py",
            f"research/catch-renew-{k}-plan.ko.md",
            f"results/measured/catch-renew-{k}.json",
        ):
            contents[name] = base.local(name)
    for k in ("week", "broadcast", "guard-live", "planned"):
        name = f"docs/renew-{k}.ko.html"
        contents[name] = base.local(name)
    for r in suffixes:
        name = "artifacts/renew-deeper/" + r["file"]
        block = base.local(name)
        branch.check(branch.sha(block) == r["sha256"] and len(block) == 1048576)
        contents[name] = block
    return base._zip(contents)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    buf = build()
    with zipfile.ZipFile(io.BytesIO(buf)) as z:
        branch.check(z.testzip() is None)
    if cli.parse_args().write:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(buf)
    print(OUT.name, len(buf), branch.sha(buf))
