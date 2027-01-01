# 판매자 변경과 개인 비서 알림을 연결하기

## 설치 없이 먼저 확인하기

실습 ZIP을 풀고 [비교 화면](../docs/lantern-tap.ko.html)을 엽니다. 상품과 배송비를 한 요청에서 바꿀 때, 같은 합계를 한 번 더 저장할 때, 예약 할인이 끝날 때의 차이를 살펴보세요. 브라우저 밖으로 나가는 통신은 없습니다.

Linux와 Python 3.11 이상에서는 압축을 푼 OfferWatch-Tap 폴더에서 아래 명령도 실행할 수 있습니다.

```sh
python3 -I -B tools/lantern_tap_demo.py 100000
python3 -I -B tools/lantern_tap_demo.py 100001
```

`decreases`는 합계 하락 수입니다. `cart_checks`는 해당 예산에 새로 들어와 저장된 카트와 일치한 횟수입니다. 세 숫자는 공개 판 번호, 하락 직전 합계, 현재 합계입니다. 처음부터 한도 안인 경우는 한 번 밖으로 나간 뒤 돌아올 때까지 기다립니다. 같은 레코드를 두 번 넣어도 한 번만 처리합니다.

실습은 함께 담긴 `sample.json`과 당시 시각을 사용합니다. 예산은 임시 SQLite에만 저장합니다. 인쇄된 결과는 실제 수신이나 구매를 증명하지 않습니다.

## 한 대의 Linux 컴퓨터에서 시험 매장 연결하기

개발자용입니다. 새로 만든 로컬 WordPress 7.2, WooCommerce 11.4.1, PHP 8.5, WP-CLI와 같은 OS 사용자로 실행하는 Python 환경을 가정합니다. 외부 통신, 캐시, 운영 데이터가 없는 일회용 매장에서만 사용하세요. 단순 실물 상품 한 개, KRW 정수, 국내 비회원 배송지 한 곳, 비과세, 배송 등급·쿠폰·부가 수수료 없음, 한국 전국 단일 구역, 고정 배송과 금액 기준 무료배송, 무료일 때 다른 방법 숨김이 대상입니다. 매장 준비 화면을 끕니다.

1. ZIP 안의 `offerwatch-tag-0.4.0.zip`을 설치합니다. 이전 버전과 동시에 켜지 마세요. `wp plugin get offerwatch-tag --fields=status,version --format=json`으로 실제 상태가 `active`, 버전이 `0.4.0`인지 확인합니다. 첫 활성화 직후에도 비활성이면 `wp plugin activate offerwatch-tag`로 다시 활성화하고 확인합니다.
2. 매장 밖에 본인만 읽고 쓸 수 있는 **새 빈 디렉터리**를 만듭니다. 아래 예는 `/tmp/ow-tap-example`입니다. 실제로는 `mktemp -d`로 임의의 이름을 얻고 모든 경로를 그 값으로 바꾸세요. PHP와 Python이 같은 경로를 봐야 합니다. 이미 사용한 폴더, 다른 소유자의 폴더, 웹에서 접근할 수 있는 위치를 사용하지 마세요.
3. WordPress 환경을 local로 설정하고 `wp-config.php`의 초기화 전에 다음을 추가합니다. 상품 번호와 SKU, 새 이력 이름을 실제 시험값으로 바꾸세요. `until`은 기본 0이면 꺼집니다. 허용하려면 24시간 안의 고정 Unix 초를 한 번 구해 입력합니다. 매 호출 때 만료를 갱신하지 마세요.

```php
define('OFFERWATCH_TAG', [
    'profile'=>'KR-single-no-extras-v1',
    'items'=>[10=>'LOC01'],
    'series'=>'ShopTrial',
    'until'=>0,
    'history'=>'peaks',
    'tap'=>true,
    'socket_dir'=>'/tmp/ow-tap-example',
]);
```

4. `?ow_card=1`을 붙인 공개 상품 카드에서 합계와 최대 8개 고점을 볼 수 있습니다. 이 공개를 허용하는 경우에만 사용하세요. **직렬로 편집하는 관리자 한 명과 발행자 한 개**가 전제입니다. 이 버전에서는 수동 이력 발행 명령을 섞지 마세요.
5. 매장 루트에서 아래와 같이 전용 파이프를 연결합니다. `KIT`은 ZIP을 푼 실제 위치, `RUN`은 앞 단계의 전용 폴더입니다. 이 예시는 매장과 기기를 한 컴퓨터에서 모의합니다. 실제 고객 DB를 판매자와 공유하면 안 됩니다. 서비스로 자동 등록되지 않습니다.

```bash
KIT=/absolute/path/OfferWatch-Tap
RUN=/tmp/ow-tap-example
python3 -I -B "$KIT/tools/lantern_tap_watch.py" "$RUN/local-demo.db" demo join ShopTrial 10 LOC01 100000
python3 -I -B "$KIT/tools/lantern_tap.py" "$RUN" 10 | python3 -I -B "$KIT/tools/lantern_tap_watch.py" "$RUN/local-demo.db" demo stream
```

6. 첫 `start`를 확인한 뒤 다른 터미널이나 매장 관리자에서 95,000원짜리 상품의 배송료를 7,000원에서 5,000원으로 내리세요. 무료 기준은 200,000원입니다. `entered`와 `check`가 참이면 호스트가 새 카트를 확인할 차례입니다. 한도 밖으로 돌아갈 때는 아무것도 출력하지 않습니다. 발행자가 읽을 시간을 두고 한 번에 한 건씩 변경하세요.

## 호스트가 확인하고 철회하는 방법

수신 도구는 주문하지 않습니다. 같은 상점에서 현재 배송지·선택 배송 방법·수량·재고와 남은 시간을 확인하세요. 실시간 호스트가 새 WooCommerce 카트를 조회하고 샘플의 `receipt`와 동일한 형식으로 개인 정보를 뺀 JSON 한 개를 만들어 아래 `CART` 경로에 둡니다. `shop`과 `seq`는 감시와 수신 순번에 연결합니다. 전달 내용의 출처를 검증하고 해당 기회가 아직 유효한지 확인할 책임은 호스트에 있습니다. 형식 예시는 [판독기](../tools/lantern_tag_local.py)의 `receipt`와 `sample.json`에 있습니다. 실시간 확인에는 실습 카트를 쓰지 않습니다.

```bash
python3 -I -B "$KIT/tools/lantern_tap_watch.py" "$RUN/local-demo.db" demo confirm "$CART"
python3 -I -B "$KIT/tools/lantern_tap_watch.py" "$RUN/local-demo.db" demo withdraw
```

유효시간은 최대 15초이고 승인·할인 종료가 더 이르면 단축됩니다. 확인 성공은 한 번만 소비됩니다. 확인과 화면 표시 사이에 앱이 종료되면 자동 재발송하지 않습니다. 철회 후에는 이전 승인으로 처리할 수 없습니다. 파이프는 Ctrl+C로 끝냅니다.

판매자 변경 신호에는 가격이 없습니다. 비회원 WP-CLI가 읽은 값만 발행합니다. 소켓이 유실되면 기본 60초마다 및 할인 경계에서 다시 확인합니다. 재시작할 때는 최신 판과 같은 아직 유효한 통지 하나만 원래 기한으로 재전달합니다. 같은 파이프만 다시 실행하고 가입 명령은 반복하지 않습니다. 다른 판매자와 파이프를 섞지 마세요. 발행과 수신 사이에 빠진 순번, 두 번 이상의 미확인 수정, 만료, 품절, 다른 이력과 충돌하면 중지합니다. 신뢰할 수 없는 공백은 새 시험 매장과 새 시리즈, 새 파일에서 기준을 다시 잡습니다. 기능을 끌 때는 구성을 제거하고 개인 파일·옵션을 포함한 일회용 시험 환경을 폐기합니다. 호스트가 파일과 DB를 별도로 보존할 수 있으며 설정 제거만으로 저장값이 사라지지 않습니다.
