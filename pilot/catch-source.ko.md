# 매장 가격 파일을 개인 비서에 연결하기

기존 가격표를 이용해 **배송비를 포함한 한 개 상품의 가격이 다시 예산 안으로 들어왔는지** 확인합니다. 판매자는 가격 이력을 만들고 비서만 관심 상품을 선택합니다. 가입, 설치, 모델 호출, 발송과 주문은 없습니다. Linux, Python 3.11 이상과 표준 SQLite를 사용합니다.

## 먼저 3초간 실행해 보기

`python3 -I -B -S OfferWatch-Source.pyz demo`

상품가는 95,000원입니다. 배송비만 바뀌어 총액이 99,000원 → 102,000원 → 99,000원이 됩니다. 임시 폴더 두 곳에 매장과 비서 파일을 분리합니다. 첫 관측을 읽은 비서가 중간에 쉬었다가 마지막 두 관측을 함께 받습니다. 본인 동의를 유지한 감시에서 한 번만 가상 장바구니를 확인합니다.

|기대 결과|의미|
|---|---|
|`permission=fetch`|개인 비서가 한 번의 재확인 기회를 얻었습니다.|
|`result.status=local_card`, `total=99000`|새 장바구니와 금액이 일치했습니다.|
|`optout=withdrawn` · `repeat=spent`|철회한 감시와 이미 확인한 감시에는 새 권한이 없습니다.|
|`displayed=false`|프로그램은 사용자 화면에 알림을 표시하지 않습니다.|

호스트가 느리거나 시계가 바뀌면 이 실습도 시간 부족으로 보류될 수 있습니다. 이전 결과를 알림으로 재사용하지 마세요.

## 매장이 준비할 가격표

`catch-scout.ko.html`에서 **내 상품 파일**을 열어 예시 CSV나 저장한 파일을 먼저 확인할 수 있습니다. 직접 내보내는 파일은 다음 구조를 권합니다.

```csv
id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at
BOOK,WC-1,95000 KRW,,,KR:::4000 KRW,in_stock,2026-01-01T00:00:00Z
PEN,WC-2,2000 KRW,,,KR:::0 KRW,in_stock,2026-01-01T00:00:00Z
```

1. 동일한 국내 단일 배송 조건, 수량 1, 별도 세금·쿠폰·조건부 수수료가 없는 총액을 사용합니다. 한 가격표의 모든 행에 같은 실제 관측 시각을 넣습니다. 재전송하거나 업로드할 때 시각을 바꾸지 않습니다.
2. 위 예시의 `mpn`은 실습용 WooCommerce 상품 식별자입니다. 실제 제품의 제조사 번호를 덮어쓰지 마세요. 브라우저는 이 예시 순서의 단순한 8열 CSV, 대문자 SKU, WC-숫자, 정수 원화, 초 단위 UTC만 받습니다. 명령줄은 인용부호 있는 CSV와 TSV, 시간대가 있는 시각과 추가 상품 열도 처리합니다. 판매자가 보장하는 식별자 `mpn`, `gtin`, `link` 중 하나 이상이 필요합니다. `observed_at`은 이 도구가 추가로 요구하는 필드입니다.
3. `sale_price`는 정가보다 작은 양의 금액입니다. 행사 기간은 시작/종료를 슬래시로 구분하고 종료와 정확히 같은 관측은 보류합니다. `shipping`은 해당 관측에 실제 적용되는 요금입니다. 무료도 명시합니다. `out_of_stock`이면 기존 상품 행과 형식을 유지하고 재고 상태만 변경합니다. 공개 파일에서 이 상품의 유효 가격을 지웁니다.
4. 첫 관측에 지정한 상품 집합을 전부 유지합니다. 누락·식별자 교체·지원하지 않는 열은 전체 기록을 거절합니다. 상품 구성이나 배송 지역이 바뀌면 새 매장 식별자와 경로로 시작하고 담당 비서의 동의도 확인합니다. 파일당 4 MiB, 한 번에 최대 2,000개 상품, 공개 파일은 최대 168개 관측과 32 MiB입니다.

## 매장과 비서가 별도 폴더를 쓸 때

실행 파일을 둔 곳에서 아래 블록을 실행합니다. 예제는 저장한 과거 파일로 전달 과정을 확인합니다. 과거 할인을 지금의 알림으로 만들지 않습니다.

```sh
(
set -eu
umask 077
app="$(pwd)/OfferWatch-Source.pyz"
cd "$(mktemp -d)"
mkdir shop device
source_lab() { python3 -I -B -S "$app" "$@"; }
cat > shop/catalog.csv <<'CSV'
id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at
BOOK,WC-1,95000 KRW,,,KR:::4000 KRW,in_stock,2026-01-01T00:00:00Z
PEN,WC-2,2000 KRW,,,KR:::0 KRW,in_stock,2026-01-01T00:00:00Z
CSV
source_lab inspect < shop/catalog.csv
source_lab feed Store shop/public.jsonl < shop/catalog.csv > shop/receipt.json
pin=$(python3 -I -B -S -c 'import json;print(json.load(open("shop/receipt.json"))["sha256"])')
source_lab mirror Store device/local.jsonl "$pin" < shop/public.jsonl
source_lab mirror Store device/local.jsonl "$pin" < shop/public.jsonl
cmp shop/public.jsonl device/local.jsonl
)
```

결과는 `valid` → `synced` → `unchanged` 순서입니다. 두 번째 전달은 기존 파일을 바꾸지 않습니다.

- `inspect`는 형식과 상품 수를 확인합니다. `feed`는 기존 원장과 연결 여부도 검사합니다. 판매자 폴더의 숨김 파일 `.public.jsonl.origin`은 신원과 직전 게시를 검산하기 위한 기록입니다. 원본 CSV·숨김 파일·개인 DB는 배포하지 않습니다. 게시 도중 중단되면 **같은 원본**으로 다시 실행하세요. 원장이나 숨김 파일을 임의 복구하지 마세요.
- 비서에게는 검증된 공개 파일 또는 이전에 받은 바이트 이후의 추가분, 최신 전체 파일 지문만 전달합니다. 동기화 프로그램에서 판매자와 최신 게시를 인증한 뒤 `mirror` 표준 입력에 파일을 연결합니다. 전체 지문은 별도로 신뢰할 수 있는 경로에서 확보하세요. 실습은 같은 운영자의 매장 폴더를 신뢰합니다. 지문만으로 판매자의 정체나 최신성을 증명할 수 없습니다. 자동 업로드나 원격 다운로드는 하지 않습니다.
- 별도 기기에 관심 상품, 한도와 종료 시각을 권한 600인 설정 파일에 둡니다. `enroll first.db watch.json`으로 동의를 받고 `local Store device/local.jsonl 60 first.db`로 현재 시계에서 60초간 직접 감시합니다. `scout`은 여기에 MCP 구독도 더합니다. 명령 앞에 `python3 -I -B -S OfferWatch-Source.pyz`를 붙입니다. 설정 형식과 감시 순서는 `START-SCOUT.ko.md`에서 확인하세요.
- `fetch`가 나오면 `START-SOURCE-CART.ko.md`의 `confirm`과 `quote`를 호출합니다. 원천의 실제 가격 저장 시각이 마지막 관측과 같은 초여야 하며 실제 종료 시각과 최신 동의도 별도로 확인합니다. 파일이 늦었다고 그 시각을 고쳐 쓰지 않습니다. 새 장바구니까지 검증한 뒤에도 앱은 실제 표시 직전 상태를 다시 확인합니다.
- `hold` 또는 누락된 관측이 있으면 해당 상품군의 알림을 멈추고 원본과 빠진 변동을 확인합니다. 원장만으로 매장의 미기록 사건이나 재고 부족을 추론할 수 없습니다. 변경이 전혀 없는 반복 내보내기는 새 할인의 근거가 되지 않습니다.

실험용 WooCommerce 추출기는 저장소의 `tools/lantern_latch_pulse_woo.php`입니다. 외부 요청을 차단한 제한된 로컬 복제 매장, 승인된 단순 상품과 배송 구성에서만 시험했습니다. 운영 사이트용 플러그인을 설치하거나 개인 OpenClaw 설정을 바꾸지 않습니다.
