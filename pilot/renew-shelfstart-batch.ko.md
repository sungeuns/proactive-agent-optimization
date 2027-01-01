# 한 번에 여러 상품의 실험 가격표 만들기

판매자가 승인한 목록을 한 번 준비하면 이후에는 매번 단가와 배송비, 판매 가능한 재고를 매장에서 읽습니다. 개인의 관심 상품과 예산은 별도 기기에서 관리합니다.

## 1. 격리한 실험 매장에서 범위를 정하세요

- 실험 전용 Linux에서 고객 정보가 없는 폐기 가능한 매장을 쓰세요. WP-CLI를 켜기 전부터 외부망, 메일, 웹 요청을 차단하세요. 도구는 격리 환경을 만들지 않습니다. 운영 매장에는 설치하지 마세요.
- 실측 환경은 WordPress 7.2, WooCommerce 11.4.1, WP-CLI 3.0.1, PHP 8.5.4입니다. 단일 사이트에 WooCommerce만 활성화하고 별도 필수 플러그인, 가격 필터, 개인화, 쿠폰을 쓰지 않습니다. 환경 유형은 `local`이고 `WP_HTTP_BLOCK_EXTERNAL`, `DISABLE_WP_CRON`이 켜져 있습니다. DB를 쓰는 다른 작업이 끝난 뒤 실행하세요. 여러 상품을 읽는 동안의 변경을 저장소 한 거래로 묶지는 않습니다.
- 비과세 원화 정수, 공개 단순 실물 상품, 재고 관리, 예약 주문과 배송 등급 없음, 수량 1개만 다룹니다. 배송 구역은 국가 KR과 정확한 우편 요금 구역 한 개입니다. 활성 배송 방식은 주문당 비과세 고정액 한 가지입니다. 수식과 등급별 추가금은 지원하지 않습니다.
- ZIP의 `판매자.html`에서 **내 WooCommerce CSV 열기**를 사용하세요. 실험 매장의 현재 파일과 배송비를 넣고, 상품을 선택해 매장 별칭과 공개 실험 구역을 확인한 뒤 승인하면 `approved.csv`를 받습니다. 여기 입력한 배송비는 예비 비교용입니다. 아래 프로그램은 매장의 실제 설정을 다시 읽습니다.

한 파일에 한 매장, 한 실험 구역의 1~128개 상품을 넣습니다. 아래는 형식 예시입니다. 실제 매장의 SKU와 내부 상품 번호가 모두 일치해야 합니다. 매장 별칭은 사용자가 정하므로 매장마다 달리 지정하세요. 상품 번호는 중복 없이 양의 정수, 매장 별칭과 SKU는 영문 또는 숫자로 시작하는 1~48자의 영문, 숫자, 점, 밑줄, 하이픈을 씁니다. 구역 앞자리 0과 마지막 줄바꿈을 유지하세요.

```csv
shop,sku,zone,id
CartLab,CL-101,63122,10
CartLab,SKU-001,63122,12
```

## 2. 저장을 마칠 때마다 한 번 실행하세요

압축을 푼 폴더에서 Bash를 사용하세요. `SHOP`은 준비한 임시 WordPress 폴더, `APPROVED`는 승인 파일의 절대 경로입니다. 파일은 압축 폴더와 매장 밖의 비공개 공간에 보관하고 링크를 사용하지 마세요. 같은 매장, 경로와 목록을 유지하세요.

```bash
set -euo pipefail
umask 077
: "${SHOP:?isolated WordPress path required}"
: "${APPROVED:?approved.csv path required}"
KIT="$PWD"
PRIVATE=$(mktemp -d)
SERIES="$PRIVATE/observations"

capture_region() {
  WP_CLI_DISABLE_AUTO_CHECK_UPDATE=1 wp --path="$SHOP" \
    --skip-themes --skip-packages --no-color eval-file \
    "$KIT/tools/offerwatch_renew_shelfstart_batch.php" "$APPROVED" "$1" |
    python3 -I -B -S "$KIT/tools/offerwatch_renew_shelfstart_batch.py" \
      "$2" "$APPROVED" "$SERIES"
}

capture_region 1 start
```

첫 관측은 새 폴더를 만듭니다. 숫자가 나오면 누적 `current.csv`의 바이트 수입니다. 다음 저장 뒤 같은 셸에서 `capture_region 2 next`, 그다음에는 `capture_region 3 next`를 실행하세요. 가격이 그대로인 상품도 포함됩니다. 번호를 건너뛰거나 이전 자료를 다시 사용하지 마세요. 예약 실행 기능은 없습니다.

## 3. 기기에서 시험할 때

한 컴퓨터에서 두 역할을 시험하는 예입니다. 예시의 SKU가 매장과 같을 때만 사용하세요. 가입용 한도 파일은 상품당 한 줄입니다. 실제 한도는 매장으로 보내지 마세요. 첫 관측 **직후**에 등록합니다. 시간이 지나면 새 폴더에서 시작하세요.

```bash
printf 'sku,budget_krw\nCL-101,100000\nSKU-001,100000\n' > "$PRIVATE/limits.csv"
python3 -I -B -S "$KIT/OfferWatch-CartChecks.pyz" enroll \
  "$PRIVATE/device.db" "$SERIES/current.csv" "$PRIVATE/limits.csv" --consent
```

2판에서 배송 포함 금액을 10만 원 초과로 올리고 3판에서 10만 원 이하로 내립니다. 매장에 저장할 때마다 위의 관측 명령을 실행하고 3판 직후에 한 번 조회하세요. 기기가 2판 때 꺼져 있었어도 누적 파일에서 중간 조건을 읽습니다.

```bash
python3 -I -B -S "$KIT/OfferWatch-CartChecks.pyz" inspect \
  "$PRIVATE/device.db" "$SERIES/current.csv"
```

`check`는 장바구니에서 다시 검사할 후보입니다. 실제 알림을 보내거나 주문하지 않습니다. 수신 동의와 철회, 남은 시간, 최신 배송 포함 가격, 재고, 중복 표시 여부를 다시 확인하세요. `empty`, `hold`, 오류, 중단, 시간 초과에서는 이전 후보를 사용하지 마세요.

## 4. 운영 범위를 좁히는 법

- 한 판의 상품 판독은 1초 이내이며, 표본의 유효 기간은 관측부터 최대 30초입니다. 판매 종료가 빠르면 더 짧습니다. 조회 시 1초 초과 여유가 필요합니다. 관측 사이에 시작하고 끝난 행사는 복원할 수 없습니다.
- 잘못된 승인, 상품 숨김, 지원하지 않는 요율 등 한 항목의 실패로 한 묶음이 멈춥니다. 정상 폴더에서 다음 관측 입력이 잘못되면 파일을 `hold`로 바꿉니다. 프로그램 중단이나 저장장치 오류 때는 이전 파일이 남을 수 있으니 종료 코드도 확인하세요.
- 자주 바뀌는 상품은 작은 묶음으로 나눠 각각 승인 파일, 결과 폴더, 기기 장부를 구분하세요. 128개 실험에서 한 상품이 숨김이 되자 전체 묶음은 멈췄고 16개씩 나눈 경우 나머지 7묶음 112개를 계속 읽었습니다.
- 누적 상한은 20,000행과 4 MiB입니다. 128개씩이면 최대 156판입니다. 목록을 변경하거나 중단 뒤 재개할 때는 원인을 해결하고 새 폴더와 새 동의로 시작하세요. 새 장부는 이전 판의 이력을 이어받지 않습니다.
