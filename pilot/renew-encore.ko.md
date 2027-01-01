# 이미 본 할인을 다음 행사에서 다시 알려 줄 때

압축을 풀어 `실습.html`을 열면 됩니다. 별도 설치나 인터넷 연결 없이 동작합니다. 격리 매장의 과거 원화 단품 기록을 씁니다. 실제 발송, 고객 정보 입력, 주문은 없습니다.

1. **실험 매장 16개 상품**에서 두 번째 판을 이미 봤다고 가정합니다. 10만 원이던 16개 중 8개만 10만 2천 원을 거쳐 다시 10만 원으로 돌아왔습니다. 예산을 102000으로 올리면 초과가 사라집니다.
2. **하루와 이틀 인상 비교**에서 한 판과 두 판 연속을 바꿉니다. Bag은 하루만 비쌌고 Cup은 두 번째 날에 품절이었습니다. Mug만 이틀 연속 구매 가능한 가격이 예산을 넘었습니다. 현장에서는 각 판의 간격이 다릅니다.
3. **내 매장 가격 이력으로 바꾸기**로 비식별 CSV를 여세요. 예산과 이미 본 판을 바꿔도 공개 파일은 같습니다. 개인 비서용 검토 결과는 기기 안에서만 봅니다. 이력 일부가 들어간 JSON과 HTML은 매장 공개 범위를 확인하고 사용하세요.

## 매장과 기기를 따로 시험하기

Linux, Node.js 24, Bash를 사용합니다. 새로 푼 폴더에서 `node check.cjs`로 예시를 한 번에 검산합니다. 아래는 단계를 나눠 실행하는 법입니다. 같은 이름으로 덮어쓰지 말고 새 비공개 폴더를 쓰세요. 입력은 신뢰하는 로컬 실습 자료에 한정합니다.

```bash
set -euo pipefail
umask 077
D=$(mktemp -d)
node agent.cjs publish current.csv 2 json > "$D/first.json"
node agent.cjs publish current.csv latest html > "$D/next.html"
node agent.cjs publish current.csv latest json > "$D/next.json"
```

여기까지는 예산이나 마지막 표시 시점을 매장이 몰라도 됩니다. `current.csv`는 기존 ShelfStart 일괄 수집기의 누적 형식입니다. 한 매장·다섯 자리 배송 구역 하나·공개 단품 원화 정수 가격만 씁니다. 같은 상품의 기록은 1판부터 연속이어야 하고 판마다 모든 상품이 있어야 합니다. SKU별 관측 시각은 증가해야 합니다. 최대 128개 상품, 합계 2만 행, 4 MiB입니다. 영문·숫자로 시작해 영문, 숫자, 점, 하이픈, 밑줄을 포함한 48자 이하의 식별자를 씁니다. 대소문자만 다른 SKU는 피하세요. 마지막 두 금액은 합산합니다. `available`은 당시 구매 가능하면 1, 불가능하면 0입니다. UTC 밀리초로 관측 시각과 1초 초과 30초 이하인 검산 기한을 기록합니다.

```csv
shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms
CartLab,CL-101,63122,1,1798598986102,98000,4000,1,1798599016102
```

아래는 **개인 비서** 역할입니다. `sku,budget_krw` 두 열의 가상 예산 파일과 과거 표시 기록은 비서 소유 폴더와 0600 권한으로 관리합니다. 예시의 `--shown`은 사용자가 앞서 확인했다고 실험자가 가정하는 입력입니다. 실제 수신을 증명하지 않습니다.

```bash
install -m 600 limits.csv "$D/local.csv"
node agent.cjs remember "$D/first.json" "$D/local.csv" --shown > "$D/book.json"
node agent.cjs review "$D/next.html" "$D/book.json" > "$D/a"
node agent.cjs review "$D/next.json" "$D/book.json" > "$D/b"
cmp "$D/a" "$D/b"
cat "$D/a"
node agent.cjs confirm "$D/next.json" "$D/book.json" CL-101 1 --shown > "$D/updated.json"
node agent.cjs review "$D/next.json" "$D/updated.json"
```

- `one`은 한 번 이상, `two`는 두 판 연속 예산 초과에 해당합니다. 예를 들어 `[3,102000]`은 3판부터 해당 구간의 최저 합계가 102,000원이라는 뜻입니다. `null`이면 근거가 없습니다. `within`도 이 근거가 없으면 같은 행사를 다시 알리지 않습니다.
- 검토 명령은 기록을 바꾸지 않습니다. 별도로 확인을 가정한 한 상품만 다음 파일로 넘기면 8개가 7개로 줄어듭니다. 계정이나 관심 상품을 자동으로 추가하지 않습니다. 한 상품만 남기려면 처음부터 그 상품 한 줄만 한도에 넣으세요. 동의가 끝난 기록은 쓰지 마세요.
- `hold`나 오류가 뜨면 출력을 사용하지 마세요. 매장·구역, 첫 관측 시각, 판의 순서, 공개된 근거와 기기 기록의 직접적인 모순을 확인합니다. 같은 이력의 누락이나 위조를 모두 찾을 수는 없습니다. 주문 직전의 실시간 검산, 수신과 동의 취소 처리, 중복 발송 차단은 실습 범위에 없습니다.

## 판매 상품을 바꿀 때

격리 실험 매장의 승인표 두 장과 그에 일치하는 누적 관측 파일이 있을 때만 진행하세요. Linux에서 Python 3.12 또는 3.14로 실행합니다. 아래는 ZIP에 넣은 매장 예시입니다.

```bash
for file in before.csv after.csv current.csv
do
  install -m 600 "$file" "$D/$file"
done
python3 -I -B -S split.pyz "$D/before.csv" "$D/after.csv" "$D/current.csv" "$D/projected"
```

기존 순서로 유지한 승인 15개가 `kept.csv`, 이전 이력 60행이 `history.csv`, 새로 시작할 승인 한 개가 `fresh.csv`입니다. 해당 행이 없는 파일은 만들지 않습니다. 매장 별칭·SKU·구역·내부 상품 번호 네 값이 같아야 이력을 이어 갑니다. 상품 번호가 바뀌면 새 관측과 새 동의로 시작합니다. 승인표 원본의 내부 번호는 공개 자료에 없습니다. 동일 시점의 올바른 승인표와 이력을 짝지을 책임은 매장에 있습니다. 실패 시 만든 폴더는 폐기 대상으로 간주하세요. 기존 프로그램이나 운영 매장의 파일을 덮어쓰지 않습니다.
