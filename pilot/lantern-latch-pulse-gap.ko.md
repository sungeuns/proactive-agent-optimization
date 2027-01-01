# 99,000원에서 다시 99,000원으로 돌아온 책

판매자가 보관한 연속 가격표에서 배송비 포함 최고가와 마지막 총액을 상품별로 남깁니다. 개인 비서는 **이전 관측 중 한 번이라도 한도를 초과했고 지금 한도 이내인 상품**만 새로 검산할 목록에 올립니다. 중간에 10만 원까지 올랐다면 10만 원 한도의 비서는 조용합니다. 11만 원까지 올랐다면 같은 책을 다시 확인합니다.

## 1분 실습

Linux와 Python 3.11 이상, SQLite와 로컬 파일 시스템이 필요합니다. 신뢰하는 배포본을 새 비공개 폴더에 놓고 터미널에서 실행하세요. 별도 설치나 계정은 필요 없습니다.

```sh
umask 077
python3 -I -B OfferWatch-Gap.pyz demo
python3 -I -B OfferWatch-Gap.pyz sync-demo
python3 -I -B OfferWatch-Gap.pyz compare-demo
```

모의 가격표 다섯 장을 사용합니다. 10만 원 한도의 비서는 처음과 끝만 보면 BAG과 MUG를 찾습니다. 요약으로 BOOK도 찾아 총 세 개가 됩니다. 11만 2천 원 한도에서는 전 상품이 계속 예산 이내라서 새 후보가 없습니다. TEA의 기회는 그사이에 끝났습니다.

## 판매자가 연속 가격표로 만들어 두는 파일

아래 예시는 역할을 한 폴더에서 연습합니다. 실제로는 판매자에게 예산, 관심 목록, 기기 파일, 처리 결과를 보내지 마세요. 수신자는 발행 주체와 파일의 최신 회차를 별도로 확인해야 합니다.

```sh
python3 -I -B -m zipfile -e OfferWatch-Gap.pyz sample
python3 -I -B OfferWatch-Gap.pyz build shop 1 sample/example/day{1,2,3}.csv > first.json
python3 -I -B OfferWatch-Gap.pyz build shop 3 sample/example/day{3,4,5}.csv > second.json
python3 -I -B OfferWatch-Gap.pyz merge first.json second.json > gap.json
```

위 명령은 Bash 기준입니다. 판매자는 첫 회차를 직접 정하고 다음부터 한 장에 1씩 늘립니다. 3회차 가격표는 두 구간에 공통입니다. 1회차에서 멈춘 기기에는 gap.json을, 3회차에서 멈춘 기기에는 second.json을 씁니다. 시작점이 일치하는 기기는 한도가 달라도 파일 한 개를 공유합니다. 2회차에서 멈춘 기기는 2회차에서 시작하는 조각이 필요합니다. 원본이나 조각을 남겨 두세요. 가격표가 빠진 채 번호를 다시 붙이면 누락 사실을 알아낼 수 없습니다.

- 같은 상품과 옵션 집합을 담은 UTF-8 CSV 또는 TSV를 시간순으로 두 장 이상 사용합니다. 관측 한 번에 최대 2,000개, 4 MiB, 한 번의 build에 합계 64 MiB, 요약당 2 MiB, 회차는 1부터 999999999999까지입니다. 긴 구간은 겹치는 파일 한 장을 두고 나눠 만드세요.
- 간단한 열 이름은 `id,price,shipping,availability,observed_at`입니다. 예시는 `BOOK,95000 KRW,KR:::4000 KRW,in_stock,2025-01-01T09:00:00+09:00`입니다. 시간대와 배송비를 명시하세요. 한 장의 시각은 모두 같아야 하며 다음 장은 적어도 1초 뒤여야 합니다. 미래 시각은 거부합니다.
- 한국 온라인 비회원 1개 총액 기준입니다. `sale_price` 및 `sale_price_effective_date`도 읽습니다. 품절, 옵션 변경, 불명확한 배송비, 할인 종료 시각과 정확히 같은 관측 등에서는 멈춥니다. 묶음, 회원가, 쿠폰과 주소별 요금은 지원하지 않습니다.
- 합치는 경계에서 회차, 시각, 상품 정보, 단가, 배송비, 적용 중인 종료 시각이 같아야 합니다. 체크섬은 착오를 찾습니다. 악의적 변경이나 판매자의 누락에 대비하려면 호스트에서 별도 검증해야 합니다. 요약에는 상품 ID와 가격 정보가 들어갑니다. 공개 가능한 가격만 쓰세요.

## 판매자가 바뀐 상품만 기록할 수 있다면

매장 전체 가격표를 처음과 마지막에 한 장씩 준비하세요. 두 시점 사이에 **배송비를 포함한 실제 총액**이 바뀔 때마다 해당 상품의 변경 전후 금액을 기록합니다. 아래 명령은 위에서 푼 예시 파일을 사용합니다. `cmp`가 아무것도 출력하지 않고 끝나면 다섯 장으로 만든 결과와 바이트까지 같습니다.

```sh
python3 -I -B OfferWatch-Gap.pyz events shop 1 6 sample/example/day1.csv sample/example/changes.csv sample/example/day5.csv > events.json
cmp gap.json events.json
```

`shop`은 이 매장의 고정 상품군, `1`은 시작 회차, `6`은 헤더를 뺀 원장 행 수입니다. 다음은 예시 원장의 첫 세 건입니다. 전체 파일은 실행 파일 안의 `example/changes.csv`에 있습니다.

```csv
row,observed_at,id,before_total,after_total
1,2025-01-02T09:00:00+09:00,BOOK,99000 KRW,110000 KRW
2,2025-01-02T09:00:00+09:00,TEA,110000 KRW,99000 KRW
3,2025-01-02T09:00:00+09:00,BAG,110000 KRW,99000 KRW
```

- 원래 매장 시스템에서 내보내기 전에 확정한 행 수를 따로 전달하세요. 도착한 파일의 행 수를 세어 넣으면 전송 중 사라진 마지막 행을 놓칠 수 있습니다. 변경이 없으면 헤더만 있는 파일과 0을 씁니다.
- 구간마다 1부터 행 번호를 붙입니다. 시작 시각은 제외하고 마지막 시각을 포함합니다. 한 상품이 같은 초에 두 번 바뀌면 합치지 말고 중단하세요. 같은 초에 여러 상품이 바뀌면 한 회차로 묶습니다. 단가와 배송비가 바뀌어도 총액이 같으면 행을 넣지 않습니다.
- **종료 회차**는 시작 회차에 양 끝 사이 실제 변화가 있었던 초의 개수와 마감 1회를 더합니다. 예시에서는 2·3·4일과 마감인 5일을 더해 5회차입니다. 마감 시각에 일어난 변경은 마감에 포함합니다. 조각을 나누면 변화가 없던 마감도 한 회차로 남습니다. 비서는 원장에서 별도로 확인한 종료 회차와 저장한 시작점을 사용해야 합니다.
- 변경 파일은 따옴표 없이 위 헤더와 쉼표를 사용한 ASCII 텍스트입니다. LF 또는 CRLF 줄바꿈을 쓰세요. 최대 50만 행, 64 MiB입니다. 금액은 양의 원 단위 정수이며 소수점이나 천 단위 쉼표를 넣지 않습니다.
- 할인 기간만으로 가격 복귀를 추정하지 마세요. 웹훅은 처리 순서가 바뀌거나 사라질 수 있습니다. 원천 원장이 한 차례 상승과 복귀를 모두 누락하면 양 끝 검산만으로는 알 수 없습니다. 연속성·재고·동일한 배송 조건을 확인할 수 없으면 요약 사용을 멈추세요.
- 명령이 실패했을 때는 출력 파일을 배포하지 마세요. 확인한 요약은 기존 `merge`, `review`, `listen` 명령과 같은 방식으로 사용합니다.

## 내 매장 기록으로 조회 시각을 고르려면

앞에서 푼 예시 파일을 사용합니다. 첫 번째 명령은 파일을 풀지 않아도 됩니다.

```sh
python3 -I -B OfferWatch-Gap.pyz hours-demo
python3 -I -B OfferWatch-Gap.pyz hours 1 6 sample/example/day1.csv sample/example/changes.csv sample/example/day5.csv
python3 -I -B OfferWatch-Gap.pyz hours 2 6 sample/example/day1.csv sample/example/changes.csv sample/example/day5.csv --budgets sample/example/budgets.json
```

`hours` 뒤에 **하루 조회 횟수** 1·2·4 중 하나, 변경 행 수, 처음 가격표, 변경 기록, 마지막 가격표를 넣습니다. `events`와 같은 형식입니다. 마지막 시각까지 최대 28일 동안의 가격 하락을 사용합니다. 개인 기기에서 `--budgets`를 추가하면 관심 상품이 한도 초과에서 이내로 내려온 경우만 셉니다. 예산 파일과 이 분석 결과를 판매자에게 보내지 마세요.

`daily_kst`는 한국 시간 기준입니다. 시간을 매시 30분으로 맞춰 같은 간격으로 나눕니다. 예시에서는 4일 동안 4번 내렸고 하루 한 번이라면 오전 9시 30분을 제안합니다. `past_within_3h`는 그 시각을 과거에 적용하면 하락 후 3시간 안에 조회할 수 있었던 횟수입니다. 하락이 없으면 중간 시각을 쓰고 `fallback`이 참이 됩니다. 행사 종료나 새 할인 발생 확률은 반영하지 않습니다. 자동 예약을 하지 않습니다.

## 신호를 받을 때 얼마나 자주 읽어야 할지 시험하려면

```sh
python3 -I -B OfferWatch-Gap.pyz compare-demo
python3 -I -B OfferWatch-Gap.pyz compare-demo --delay 3600
python3 -I -B OfferWatch-Gap.pyz compare-demo --bundle 0
python3 -I -B OfferWatch-Gap.pyz compare 20 sample/trial/opening.csv sample/trial/changes.csv sample/trial/closing.csv sample/trial/budgets.json --delay 600 --wait 600
```

직접 시험하려면 `20`을 실제 변경 행 수로 바꾸고 **한국 시간 자정에서 35일 뒤 자정까지**의 가격표 두 장, 변경 원장과 기기 내 예산 파일을 순서대로 지정합니다. 처음 28일만 조회 시각 선택에 씁니다. 마지막 7일의 한도 진입을 한 번씩 세고 모두 주간 마감 때 한 번 더 확인합니다. 시작 초는 제외하고 마감 초는 포함합니다. 실제로 할인했는지, 매장이 어떤 신호를 보냈는지는 별도로 확인하세요.

| 출력 이름 | 기기가 조회하는 때 |
| --- | --- |
| `fixed` · `public` | 매일 오전 10시 30분 또는 이전 하락으로 고른 시각 |
| `hourly` | 매시 30분 |
| `trigger` | 매일 첫 한도 진입 신호가 도착할 때, 없으면 하루가 끝나기 1초 전 |
| `reserve` | 위와 같고, 같은 날 이후 별도 시각에 도착한 신호에 주간 7회를 더 사용 |
| `weekly` | 하루 제한 없이 첫 신호부터 대기한 뒤 한꺼번에 확인합니다. 주 14회에 이르면 마감까지 기다립니다. |
| `packet` | 판매자가 공개할 하락을 모아서 보내고 비서는 수신 즉시 기기에서 한도 진입을 검사합니다. 주간 한도는 `weekly`와 같습니다. |

**짧은 할인에는 묶어 보내기가 불리할 수 있습니다.** `packet`의 판매자는 관심 상품과 무관하게 첫 하락부터 `--bundle`초 동안 발생한 하락을 모읍니다. 기본값은 3,600초이며 0~86,400초까지 설정합니다. 0이면 같은 초만 합칩니다. 주간 마감에는 남은 변경을 모아 보냅니다. `seller_batches`가 발송 묶음 수입니다. 실습의 5건 중 1시간 모으면 2건, 즉시 보내면 5건을 3시간 안에 찾습니다. 두 경우 모두 5묶음과 가격표 조회 5회입니다. 자기 기록에서 시각을 바꿔 검산하세요.

- `--delay`는 신호를 받기까지의 지연입니다. `--wait`은 `weekly`에서만 추가로 기다리는 시간입니다. 둘 다 초 단위 0~86,400이며 기본값은 0입니다. 대기 중 추가 신호가 와도 예정 시각은 그대로입니다. 이미 끝난 할인에 대한 신호도 조회 한 번을 쓸 수 있습니다. 다음 주로 넘기지는 않습니다.
- `episodes`는 새 진입 수입니다. 각 방식마다 가격이 다시 한도를 초과하기 전에 3시간 안에 발견한 수 `within3h`, 더 늦게 발견한 수 `late`, 놓친 수 `missed`를 더하면 진입 수와 같습니다. `requests`는 전체 가격표 조회 수입니다. 신호 방식에는 별도로 모든 하락 신호 `signals`를 처리하는 비용이 듭니다. 예산에 없는 상품도 포함합니다.
- 예시에서는 기회 5건에 하락 신호 6건입니다. 즉시 도착할 때 `reserve`가 전체 조회 9회로 5건을 3시간 안에 찾습니다. 한 시간 늦으면 2건으로 줄어듭니다. 파일 내용이 완전하고 가격표를 항상 조회할 수 있다는 가정입니다. 기기 상태를 바꾸거나 사용자에게 보내지 않습니다.

## 내 매장에 한 시간 묶음이 맞는지 판단하려면

판매자는 하락 때마다 관심 상품이나 한도를 물어보지 않고 정해진 시간 동안 공개할 하락을 모읍니다. 비서는 개인 예산을 기기에 두고 이 서비스를 써도 되는지 과거 기록으로 시험합니다. 계정 설정과 예약은 바꾸지 않습니다.

**예시부터 열어 보기** · 다음 세 줄을 빈 비공개 폴더에서 실행하세요. `fit-demo`는 예시를 내장하고 있습니다. 기존 파일을 덮어쓰지 않도록 결과 이름은 새로 정하세요.

```sh
python3 -I -B -S OfferWatch-Gap.pyz fit-demo --brief
python3 -I -B -S OfferWatch-Gap.pyz fit-demo --html > example-fit.html
python3 -I -B -S OfferWatch-Gap.pyz fit-demo --limit 28 --delay 600 --html > example-fast.html
```

브라우저에서 `example-fit.html`을 열어 보세요. 첫 4주에는 매주 아침 8시에 가격이 하락하고 9시에 돌아옵니다. 60분을 기다리면 늦습니다. 마지막 주에도 매시간 제때 발견한 4건 중 60분 방식은 2건만 제때 찾습니다. 표의 즉시 발행 행과 비교하세요. `example-fast.html`에는 주간 한도를 28회, 신호 지연을 600초로 둔 결과가 나옵니다.

**직접 기록으로 바꾸기** · 아래는 앞서 풀어 둔 35일 예시 파일을 씁니다. 내 파일로 바꿀 때 원래 변경 행 수, 처음 가격표, 변경 기록, 마지막 가격표, 예산을 순서대로 지정합니다. 한국 시간 자정에 시작하고 마지막 가격표는 정확히 35일 뒤 자정이어야 합니다. `events`의 형식과 상품·배송 조건 제한이 그대로 적용됩니다.

```sh
python3 -I -B -S OfferWatch-Gap.pyz fit 20 sample/trial/opening.csv sample/trial/changes.csv sample/trial/closing.csv sample/trial/budgets.json --html > my-fit.html
python3 -I -B -S OfferWatch-Gap.pyz fit 20 sample/trial/opening.csv sample/trial/changes.csv sample/trial/closing.csv sample/trial/budgets.json --delay 600 --limit 28 --brief
```

- `--limit`은 묶음을 받고 가격표를 추가로 읽는 주간 상한입니다. 14·28·56 중 하나이며 기본은 14회입니다. 신호가 도착할 때 이미 할인이 끝났어도 한 번을 씁니다. 모든 방식은 매주 마지막에 한 번 더 조회합니다. `--delay`는 발행 후 고정 수신 지연으로 0~86,400초, 기본 0초입니다. 신호를 모두 받고 가격표 조회도 매번 성공하는 실험입니다.
- 처음 4주의 매시간 조회가 제때 찾은 기회가 있고, 60분 묶음이 그중 95% 이상을 제때 찾고, 종료 전까지 놓친 수가 늘지 않고, 처리 건수가 3시간 조회보다 적으면 수신 시험 후보가 됩니다. 마지막 주에 유지되는지 따로 봅니다. 발행 간격을 바꿀 수 있는 판매자는 표에서 즉시·15·60·120분 발행도 대조할 수 있습니다.
- `--html`을 빼면 상세 JSON을 출력합니다. `--brief`로 바꾸면 수치와 상품을 빼고 60분 기준의 판단 코드만 받습니다. `reason`은 처음 4주, `observed_reason`은 다음 한 주입니다. `empty`는 매시간 확인해서 찾은 비교 대상 부족, `timing`은 제때 발견한 동일 구간 부족, `missed`는 전체 누락 증가, `volume`은 처리 건수 과다, `pilot`은 과거 조건 통과입니다. `pilot`도 실서비스 도입이나 발송 승인을 뜻하지 않습니다.
- 현재 구조는 판매자와 기기 사이의 실제 전달을 설치하지 않습니다. 판매자 원장에서 누락된 변동은 알아낼 수 없습니다. 같은 총액으로 돌아온 변동도 포함해 원본과 대조하세요. 판매자에게 관심 목록·예산·보고서를 전달하지 마세요. 짧은 판단 코드에서도 활동이 있었는지 추정할 수 있어 신뢰하는 로컬 환경에서만 사용하세요. 비서가 외부 모델을 쓰면 도구 출력과 경로가 전송될 수 있습니다.

## 개인 비서가 다시 시작할 때

```sh
python3 -I -B OfferWatch-Gap.pyz enroll watch.db shop 1 sample/example/budgets.json sample/example/day1.csv
python3 -I -B OfferWatch-Gap.pyz review watch.db 5 < gap.json
python3 -I -B OfferWatch-Gap.pyz status watch.db
```

한도 파일은 `{"BOOK":100000}`처럼 상품별 양의 원 단위 정수를 담습니다. 등록할 때 이미 한도 안인 상품은 조용합니다. `through`는 저장한 마지막 회차입니다. `new`는 이번에 발견한 상품입니다. `pending`은 처리가 끝날 때까지 남는 목록이며 `seen_at`은 복귀 후 처음 발견한 회차입니다. 실제 할인 시작 시각은 알 수 없습니다. 중간에 여러 번 재진입했다면 현재 남아 있는 한 건만 다룹니다. 가격이 계속 한도 안이면 미처리 금액만 갱신합니다. 한도를 넘으면 목록에서 지웁니다.

로컬 호스트가 표준 입력으로 계속 연결할 수도 있습니다. 한 줄은 신뢰하는 경로로 확인한 최신 회차, 탭 한 개, 요약 JSON 한 개와 줄바꿈입니다. 예시는 방금 처리한 파일을 다시 보내므로 `duplicate`이고 `new`는 비어 있습니다. 입력이 잘리거나 구간이 어긋나면 그 줄부터 중단합니다. 재시작할 때 status로 확인하고 마지막 저장 회차에서 다시 이어 주세요.

```sh
{ printf '5\t'; cat gap.json; } | python3 -I -B OfferWatch-Gap.pyz listen watch.db
```

## 처리 확인과 철회

호스트는 실제 동의와 철회 여부, 최신 기한, 재고, 옵션, 배송비 포함 장바구니를 다시 확인해야 합니다. 처리 결과를 영구 저장한 뒤에만 **그때 받은** receipt로 해당 묶음 전체를 처리 완료합니다. 다음은 모의 데이터에서 처리할 묶음을 파일에 보관하고 확인하는 예입니다.

```sh
python3 -I -B OfferWatch-Gap.pyz status watch.db > batch.json
python3 -I -B -c 'import json; print(json.load(open("batch.json"))["receipt"])' | python3 -I -B OfferWatch-Gap.pyz ack watch.db 5
python3 -I -B OfferWatch-Gap.pyz withdraw watch.db
```

다른 기기 또는 이후 회차에는 그 확인값을 쓸 수 없습니다. 같은 묶음을 여러 프로세스가 읽을 수 있어 외부 처리는 호스트가 중복을 막아야 합니다. 한 기기 파일을 복제해 여러 기기에 쓰지 마세요. 철회는 해당 기기 파일을 영구 폐쇄합니다. 별도 파일이나 출력, 백업은 남습니다. 한도 파일, 응답과 DB는 본인만 접근 가능한 신뢰하는 디렉터리에 보관하세요.

모든 기기 응답은 `sent=false`, `may_display=false`입니다. 자동 실행 등록, 외부 통신, 알림과 구매 기능은 없습니다. 가격 변화가 드문 짧은 구간에는 기존 변경 기록이 더 작을 수 있습니다. 정확한 진입 회차가 필요한 경우에는 전체 이력이나 시작 근거가 남는 Tail 방식을 사용하세요.

## 푸시가 끊길 때 매장 파일 하나로 이어받기

웹훅이 없어도 매장 호스트가 연속 요약을 파일 한 개로 제공할 수 있습니다. 앞에서 만든 `first.json`과 `second.json`은 각각 줄바꿈으로 끝납니다. 한 줄에 요약 한 개씩, 이 순서대로 연결합니다. 복사한 매장 파일로 먼저 한 구간을 받은 비서와, 나중에 두 구간을 함께 받은 비서를 비교해 보세요.

```sh
cat first.json second.json > board.ndjson
first_token=$(python3 -I -B OfferWatch-Gap.pyz seal first.json)
latest_token=$(python3 -I -B OfferWatch-Gap.pyz seal board.ndjson)
python3 -I -B OfferWatch-Gap.pyz enroll returning.db shop 1 sample/example/budgets.json sample/example/day1.csv
python3 -I -B OfferWatch-Gap.pyz sync returning.db "$first_token" < first.json
python3 -I -B OfferWatch-Gap.pyz cursor returning.db > cursor.json
offset=$(python3 -I -B -c 'import json; print(json.load(open("cursor.json"))["offset"])')
tail -c "+$((offset+1))" board.ndjson | python3 -I -B OfferWatch-Gap.pyz sync returning.db "$latest_token" "$offset"
python3 -I -B OfferWatch-Gap.pyz sync returning.db "$latest_token" < board.ndjson
python3 -I -B OfferWatch-Gap.pyz enroll sleeping.db shop 1 sample/example/budgets.json sample/example/day1.csv
python3 -I -B OfferWatch-Gap.pyz sync sleeping.db "$latest_token" < board.ndjson
```

먼저 읽은 비서는 3회차에 BAG, BOOK, TEA를 확인합니다. 5회차에는 MUG가 새로 들어오고 한도를 벗어난 TEA는 처리 목록에서 사라집니다. 같은 파일을 다시 읽으면 `duplicate`이고 새 항목은 없습니다. 늦게 복귀한 비서는 현재 유효한 BAG, BOOK, MUG를 한 번에 확인합니다. 세 항목은 검산 대상입니다. 화면에 표시하기 전 실제 장바구니와 사용자 동의를 확인하세요.

**매장이 할 일**

1. `build` 또는 `events`의 표준 출력을 변경 없이 이어 붙입니다. 이전 구간의 마지막 가격표를 다음 구간의 첫 가격표로 씁니다. 원본에서 완성한 전체 파일에 `seal`을 실행합니다. 최신 회차, 원문 바이트 수, 줄 수, 순서대로 계산한 검증값을 점으로 이은 토큰이 나옵니다.
2. 공개 가능한 총액과 상품 ID만 사용합니다. 완성된 파일을 원자적으로 교체하고 토큰을 신뢰할 수 있는 경로로 제공합니다. 파일을 받은 뒤 수신자가 직접 만든 값으로 원본 인증이나 최신성 검증을 대신할 수 없습니다. 원본에서 사라진 할인, 두 자료가 동시에 오래된 경우나 조작은 독립적으로 확인하세요.
3. 요약 한 줄은 LF를 빼고 2 MiB, 전체 파일은 LF 포함 16 MiB와 4,096줄까지입니다. 파일 끝에 LF가 있어야 합니다. 한도를 넘기기 전에 기존 파일을 보관하고 새 파일에 맞춘 별도 등록으로 전환하세요. 진행 중인 파일의 앞부분을 삭제하거나 다시 쓰지 마세요.

**비서 호스트가 할 일**

- 첫 동기화에는 전체 파일이 필요합니다. 등록 가격표가 파일의 시작·중간·마지막 경계와 정확히 같아야 합니다. 마지막 경계로 등록했다면 이전 행사는 조용히 건너뜁니다. 처음으로 요약을 올리기 전에는 `seal`과 `sync`를 실행하지 않습니다.
- 다음부터 `cursor`가 알려 주는 `offset`은 **압축하지 않은 원본 기준, 0부터 센 첫 미수신 바이트**입니다. 토큰이 같으면 파일을 다시 받지 않아도 됩니다. 미처리 목록은 `status`로 확인하세요. 키·토큰·장바구니 확인은 신뢰하는 호스트가 맡습니다. 주소 조회만으로도 매장에 상품군과 접속 시각이 알려질 수 있습니다.
- HTTP로 연결할 때는 같은 표현을 쓰고 내용 변환을 끕니다. 범위 요청에 206이 오면 시작 위치와 전체 길이가 요청 및 최신 토큰과 맞는지 확인하고 해당 위치 인자를 붙여 `sync`합니다. 200으로 전체 파일이 오면 위치 인자를 빼고 사용합니다. 304는 본문이 없습니다. 별도로 확인한 토큰과 저장한 토큰이 다르면 최신 전체 파일을 다시 확인하세요.
- 실패하면 새 결과를 사용하지 말고 `cursor`를 다시 읽으세요. 마지막 구간을 포함한 전체 파일로 재시도할 수 있습니다. 다른 기기 파일의 위치는 사용할 수 없습니다. `review`·`listen`으로 진행한 기기와 `sync`용 기기는 분리합니다. 사용 중인 파일마다 처리 확인과 철회가 따로 필요합니다. 실제 발송·승인 여부는 `ack` 전에 호스트가 별도로 기록합니다.
- 이 프로그램은 로컬에서 파일을 읽습니다. 웹 서버, 주기적 실행이나 실제 사용자 알림을 설치하지 않습니다. 오프라인 실습의 두 기기는 다음 명령으로 철회할 수 있습니다.

```sh
python3 -I -B OfferWatch-Gap.pyz withdraw returning.db
python3 -I -B OfferWatch-Gap.pyz withdraw sleeping.db
```
