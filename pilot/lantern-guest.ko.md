# 판매자와 개인 에이전트의 공개 가격 확인 실습

**실제 고객 계정이나 운영 매장을 연결하지 마세요.** 배송지 04524, 비회원, 한국 원화, 실물 단품 한 개의 예시 견적을 사용합니다. 구매자 장바구니, 재고 확보나 결제 금액을 보장하지 않습니다.

## 1분 실습

압축을 푼 뒤 [비교 화면](../docs/lantern-guest.ko.html)을 여세요. 100건이 함께 도착할 때 얼마나 기다렸는지 확인할 수 있습니다. 판매자가 모든 하락을 미리 확인할 때와 서비스가 필요할 때 확인하는 경우를 비교합니다.

Linux와 Python 3.11 이상이면 OfferWatch-Guest 폴더에서 다음 두 명령을 실행해 보세요. 외부 통신 없이 저장된 11개 공지를 당시 시각으로 다시 처리합니다.

```sh
python3 -I -B tools/lantern_guest_demo.py 100000 100001 96000
python3 -I -B tools/lantern_guest_demo.py 96000 96000
```

첫 실행에서 예산별 새 기회는 7건·6건·0건입니다. 100,001원 예산에서는 총액이 100,001원으로 올랐다 내려갈 때 예산을 넘은 적이 없어 다시 알리지 않습니다. 첫 실행의 개별 확인은 13회, 함께 확인하면 7회, 매장 선확인은 10회입니다. 두 번째 실행에서 매장은 여전히 10회, 서비스는 0회입니다. `matches_by_slot`은 입력 순서대로 공지 순번과 합계를 보여줍니다. 응답 기록은 실습에만 쓰며 실시간 입력으로 보내지 않습니다.

## 실시간 로컬 매장 실습

테스트 전용 Linux 한 대에서 실행합니다. WordPress 7.2, WooCommerce 11.4.1, WP-CLI, PHP 8.5, Python 3.11 이상을 사용했습니다. 초기화한 일회용 매장 하나와 승인한 한 가지 상품, 한 번에 한 명이 저장하는 조건입니다. 계정 정보나 다른 쇼핑몰을 연결하지 마세요.

1. 매장과 키트를 서로 다른 폴더에 풀고, 키트 안의 `offerwatch-tag-0.4.0.zip`만 WordPress에 설치해 활성화합니다. 상품 번호 10, SKU LOC01, 가격 95,000원, 국내 전국 단일 구역, 비과세 정액 배송 7,000원, 주문액 200,000원부터 무료, 무료일 때 다른 방법 숨김을 설정합니다. 기타 수수료, 쿠폰, 회원 할인가, 배송 등급과 가격 변경 플러그인은 없어야 합니다.
2. 아래처럼 판매자 폴더와 에이전트 폴더를 분리합니다. 같은 OS 사용자로 실행되므로 운영 환경의 격리를 제공하지 않습니다. 키트 경로는 실제 절대 경로로 바꿉니다.

```bash
KIT=/absolute/path/OfferWatch-Guest
SELLER=$(mktemp -d)
DEVICE=$(mktemp -d)
printf '%s\n' "$SELLER"
date -d '+1 hour' +%s
```

3. WordPress가 초기화되기 전 `wp-config.php`에서 아래 설정을 적용합니다. 같은 이름의 상수는 한 번만 정의하세요. `until` 값 0은 비활성 상태입니다. 위에서 나온 고정 종료 시각과 판매자 폴더 경로를 넣고, 다른 매장과 겹치지 않는 새 시리즈 이름을 사용합니다. 매 호출마다 기한을 늘리지 마세요. 상품의 공개 카드와 가격 이력 공개를 승인한 때만 사용합니다.

```php
define('WP_ENVIRONMENT_TYPE', 'local');
define('WP_HTTP_BLOCK_EXTERNAL', true);
define('DISABLE_WP_CRON', true);
define('OFFERWATCH_TAG', [
    'profile'=>'KR-single-no-extras-v1',
    'items'=>[10=>'LOC01'], 'series'=>'ShopTrial',
    'until'=>0, 'history'=>'peaks', 'tap'=>true,
    'socket_dir'=>'/tmp/replace-me',
]);
```

4. 매장 루트에서 새 감시를 두 개 만듭니다. 예산은 각 파일에 보관합니다. 예산 인수는 로컬 셸 기록과 프로세스 목록에 보일 수 있으니 예시 값만 쓰세요.

```bash
python3 -I -B "$KIT/tools/lantern_guest.py" join "$DEVICE/a.db" demo ShopTrial 10 LOC01 100000
python3 -I -B "$KIT/tools/lantern_guest.py" join "$DEVICE/b.db" demo ShopTrial 10 LOC01 99000
```

5. 다음 중 한 가지를 선택합니다. **판매자 선확인**에서는 에이전트가 요청하지 않아도 매장이 새 하락마다 예시 카트를 계산합니다. 판매자에게는 예산, 감시 파일이나 감시 수가 전달되지 않습니다.

```bash
python3 -I -B "$KIT/tools/lantern_guest.py" publish "$SELLER" 10 | python3 -I -B "$KIT/tools/lantern_guest.py" watch demo "$DEVICE/a.db" "$DEVICE/b.db"
```

**호스트 요청 시 확인**에서는 다음 명령을 대신 사용합니다. 같은 호스트의 감시 중 하나라도 조건에 들어올 때 매장에 한 번 요청합니다. 매장은 요청 시점을 볼 수 있습니다. WP-CLI 접근이 필요한 개발자 전용 구성입니다.

```bash
python3 -I -B "$KIT/tools/lantern_tap.py" "$SELLER" 10 | python3 -I -B "$KIT/tools/lantern_guest.py" demand demo "$DEVICE/a.db" "$DEVICE/b.db"
```

6. 순번 1의 빈 결과를 확인합니다. 관리 화면에서 배송료를 5,000원으로 바꾸고 결과를 기다린 뒤 4,000원으로 내리세요. 첫 하락에서는 `slot` 0, 다음에는 1이 해당됩니다. `ready` 한 행은 **그 시각의 비회원 확인 결과**입니다. 실시간 기기에서는 `use_before_ms`가 지나기 전에 사용자 동의와 시간을 다시 확인하세요. 알림에 ‘비회원 예시, 배송비 포함’과 확인 시각을 명시하고 실구매 전에는 다시 검증하세요. 출력만으로 표시가 완료되지는 않습니다.
7. Ctrl+C로 중단합니다. 기존 파일을 다시 가입시키지 마세요. 재시작하면 최신 공지가 유효한 경우에만 다시 확인하며 원래 기한을 연장하지 않습니다. 같은 프로필이어도 서로 다른 매장과 시리즈를 연결하지 마세요. 한 매장에 하나의 발행자, 전용 로컬 파이프만 사용합니다. 공개 인터넷에서 출처를 검증하는 기능은 없습니다.
8. 철회는 아래처럼 합니다. `held`는 실패한 슬롯입니다. 철회했거나 순번·금액·신선도 확인에 실패한 슬롯을 알림으로 취급하지 마세요. 계산 이후 사용자가 철회할 수 있어 최종 표시는 호스트 동의와 함께 관리해야 합니다. 저장 후 출력 전 종료하면 재시도 시 중복을 막는 과정에서 결과가 빠질 수 있습니다.

```bash
python3 -I -B "$KIT/tools/lantern_guest.py" withdraw "$DEVICE/a.db" demo
python3 -I -B "$KIT/tools/lantern_guest.py" withdraw "$DEVICE/b.db" demo
```

감시가 끝나면 매장 설정을 끄고 임시 환경을 폐기합니다. 편집이 관측보다 두 건 이상 앞서거나 순번 공백이 생기면 새 실험에서 다시 시작합니다. 예시 세션을 정리해도 카트 추가 이벤트는 발생하므로 상용 분석에 섞이지 않도록 분리해야 합니다.
