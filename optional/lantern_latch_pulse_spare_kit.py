"""Build or check a standalone, local OfferWatch-Spare retailer trial."""

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

from tools import lantern_latch_pulse_spare_cli as cli

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Spare.pyz"
FILE = ROOT / "artifacts" / NAME
MODULES = (
    "lantern_flash",
    *(
        "lantern_latch_pulse" + suffix
        for suffix in (
            "",
            "_csv",
            "_wire",
            "_gate",
            "_time",
            "_local",
            "_spare",
            "_spare_policy",
            "_spare_cli",
        )
    ),
)
GUIDE = """# 비서가 다음 확인 전에 사라질 가격 기회를 찾을 수 있을까?

Linux와 Python 3.11 이상에서 실행합니다. 모델과 예제가 포함돼 있어 별도 설치나 네트워크 연결이 필요 없습니다.

## 예제와 내 파일 비교

```sh
python3 -I -B OfferWatch-Spare.pyz demo
python3 -I -B OfferWatch-Spare.pyz demo --budget 4 --blocked 8,12
```

예제는 가상 상품 10개의 가격표 25장입니다. 20개 구간 중 기본 확인으로 5개를 발견합니다. 9번째에는 가격이 내려가도 새로 한도에 들어온 상품이 없고 12번째에는 세 상품이 한꺼번에 조건을 충족합니다. 추가 확인 4회로 미래를 아는 경우의 상한은 14개입니다. 두 번째 명령에서 8·12번째 연결이 실패하면 같은 상한은 13개로 내려갑니다.

실행 파일을 ZIP으로 열어 `example/` 폴더에 든 예제를 꺼내면 아래 명령으로 직접 재생할 수 있습니다. 실제 파일은 날짜순으로 정렬되는 이름을 쓰거나 25개 경로를 차례로 적으세요.

```sh
python3 -I -B OfferWatch-Spare.pyz compare --budget 4 --blocked 8,12 example/day*.csv
```

- UTF-8 CSV 또는 TSV 파일을 오래된 순서로 25개 준비하세요. 각 파일은 같은 매장의 재고가 있는 상품 10종을 한 행씩 포함해야 합니다. 행 순서는 달라도 됩니다. ID와 상품 식별 정보가 유지돼야 합니다. 파일당 4 MiB, 전체 16 MiB 이내입니다.
- 아래는 한 상품의 예시입니다. 한 파일 안의 모든 관측 시각은 같아야 합니다. 다음 파일은 더 늦은 시각이어야 하며 미래 시각은 사용할 수 없습니다. 시각에서 경과 시간을 추정하지 않고 관측 순번만 비교합니다.

```csv
id,price,shipping,availability,observed_at
ITEM01,98000 KRW,KR:::3000 KRW,in_stock,2025-01-01T09:00:00+09:00
```

- 각 상품의 첫 배송비 포함 총액에서 95%를 원 단위로 내린 가상 상한을 사용합니다. 0원이 되면 실행하지 않습니다. 5번째에 등록하며 6번째부터 상한 초과에서 이하로 들어온 구간을 셉니다. 한도를 벗어났다가 다시 들어오면 새 기회입니다. 이미 끝난 구간을 뒤늦게 찾았다고 세거나 같은 구간을 두 번 세지 않습니다. **확인 전에 끝난 구간도 전체 기회 수에 남기고 놓친 구간으로 셉니다.**
- 기본 확인은 7·17·18·22·25번째이며 항상 연결됩니다. 나머지 6·8~16·19~21·23·24번째에 보조 경로로 추가 시도할 수 있습니다. `--budget`은 모든 상품을 합친 추가 시도 상한입니다. 1·2·4·6·8·15 중 고르며 기본 4회입니다.
- `--blocked`는 추가 시도가 실패할 관측 번호입니다. 쉼표로 구분하고 중복 없이 입력합니다. 기본은 실패 없음입니다. 정책은 시도한 뒤에 실패를 알게 됩니다. 실패해도 시도 횟수를 쓰며 새 가격을 확인한 것으로 처리하지 않습니다.

## 결과 읽기

`episodes`는 전체 기회 수, `primary_found`는 기본 일정으로 확인한 수입니다. `oracle_found`는 미래 가격과 연결 장애를 모두 알 때 가능한 최대치입니다. 실제 정책의 성과로 해석할 수 없습니다.

| arms | 추가 확인 방식 |
|---|---|
| primary | 기본 일정만 사용 |
| spread | 남은 관측을 균등하게 나눠 중간 시점 선택 |
| fixed | 훈련 자료에서 유효한 구간을 많이 만난 공통 시점 |
| bell | 어떤 상품이라도 하락하면 먼저 시도 |
| first | 새로 한도에 들어오면 먼저 시도 |
| learned | 다음 기본 확인 전에 끝날 가능성과 나중에 쓸 기회의 가치를 비교 |
| retry | 새 진입에서 실패하면 가능한 다음 시점에 한 번 더 시도 |

`found`와 `missed`는 구간을 유지하는 동안 발견한 수와 놓친 수입니다. `trials`는 추가 확인을 시도한 관측 번호입니다. `attempts`와 `failures`는 추가 시도와 그중 실패한 수입니다. `early`는 진입한 관측에서 바로 찾은 수이고 `delay_sum`은 발견한 구간에 대해 진입에서 발견까지 지난 관측 수의 합입니다. 같은 시점에 여러 상품을 함께 확인할 수 있습니다. 반응형 방식은 별도 비서가 가격 신호를 계속 받고 있다고 가정합니다. 일정을 바꾸거나 신호가 누락되면 결과가 달라질 수 있습니다.

## 이용 범위

가격표 사용 권한이 있는 경우에만 실험하세요. 실제 기기를 깨우거나 알림을 전달하려면 사용자에게 대상 상품과 조건에 대한 명시적인 동의를 받아야 하며, 보조 기기와 경로도 별도 동의가 필요합니다. 동의 철회와 중복 방지, 현재 가격·재고·기한 재확인은 별도 절차입니다. 이 도구는 파일과 예제를 메모리에서만 비교하고 사용자 식별자를 저장하거나 메시지를 보내지 않습니다. 추가 확인으로 모든 기회를 찾는다는 보장은 없습니다. 결과는 관측된 가격의 모의실험입니다. 실제 행사 기간, 알림 수신, 구매 가능성이나 매출은 측정하지 않습니다.

모델은 말레이시아 KPDN·DOSM [PriceCatcher](https://data.gov.my/data-catalogue/pricecatcher) [2025년 8월](https://storage.data.gov.my/pricecatcher/pricecatcher_2025-08.csv)과 [2026년 1월](https://storage.data.gov.my/pricecatcher/pricecatcher_2026-01.csv) 자료를 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)에 따라 선별하고 가격 구간별 통계와 선택 기준으로 변환한 것입니다. 개별 주문·사람의 정보는 포함하지 않습니다. 이 자료로 학습한 일정이 내 매장에도 최적이라는 보장은 없습니다.
"""


def build(model=None):
    """Return deterministic bytes without staging files or copying research data."""
    frozen = cli.load_model() if model is None else model
    members = {
        "__main__.py": b"from tools.lantern_latch_pulse_spare_cli import main\nmain()\n",
        "tools/__init__.py": b"",
        "START.ko.md": GUIDE.encode(),
        "tools/" + cli.MODEL: (
            json.dumps(frozen, sort_keys=True, separators=(",", ":"), allow_nan=False)
            + "\n"
        ).encode(),
    }
    for module in MODULES:
        path = ROOT / "tools" / (module + ".py")
        cli.p.need(path.resolve() == path)
        members["tools/" + path.name] = path.read_bytes()
    for i, raw in enumerate(cli.examples(), 1):
        members[f"example/day{i:02}.csv"] = raw
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in sorted(members.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def verify(blob):
    cli.p.need(blob == build())
    with zipfile.ZipFile(io.BytesIO(blob)) as package:
        cli.p.need(package.testzip() is None)
    for path in (FILE, ROOT / NAME):
        if path.exists():
            cli.p.need(path.resolve() == path and path.read_bytes() == blob)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--build",
        action="store_true",
        help="Write the executable archive to artifacts/",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Require an existing archive and verify reproducibility",
    )
    args = parser.parse_args()
    blob = build()
    if args.build:
        cli.p.need(FILE.resolve() == FILE)
        FILE.parent.mkdir(exist_ok=True)
        FILE.write_bytes(blob)
    if args.check:
        cli.p.need(FILE.is_file())
    verify(blob)
    print(NAME, len(blob), hashlib.sha256(blob).hexdigest())
