# 후보를 담기 직전에 다시 선택하기

로컬 WooCommerce 매장용 실험이다. 같은 매장 상품 중 **내가 정한 순서로 새로 할인한 한 개만** 배송과 포장비를 합친 상한 안에서 알린다. 매장의 비교 그룹은 공개를 허용한 단순 상품 1~10개다. 회원가, 쿠폰, 지역별·중량별 비용, 세금, 수량별 요금, 다른 수수료는 다루지 않는다.

## 1. 매장 없이 연습하기

Linux와 Python 3.12 이상에서 실행한다. 매장 응답과 시간을 미리 만든 데모다. 실제 카트 총액 검증은 격리 매장 실험에서 별도로 확인했다.

    python3 -I -B OfferWatch-Packing.zip demo

목록에서 A가 첫 후보였지만 배송지를 입력한 시점에 A의 포장비 2,200원을 확인한다. B를 담고 배송 포함 10만 원을 확인한다. 실행 결과에는 카트 한 개, HTTP 다섯 번과 재시작 뒤 종료가 나온다.

## 2. 판매자 설정

별도 임시 단일 사이트와 HTTPS 루트에 WooCommerce를 설치한다. WP_ENVIRONMENT_TYPE은 local이어야 한다. 가격은 원화 정수, 한국 비회원 한 개, 04524 배송지, 고정 배송료로 준비한다. 상품을 직접 선택하고 각 번호를 wp-config.php에 설정한다.

    define('OFFERWATCH_NEXT', [10,11,12]);
    define('OFFERWATCH_PACKING', [10,11,12]);

ZIP에서 offerwatch-next, offerwatch-sprint와 아래 두 폴더 중 **하나만** wp-content/plugins에 복사한다. WooCommerce와 Next 활성화 후 Sprint와 선택한 플러그인을 켠다. 서버·기기 시계를 맞추고 비회원 카트가 공유 캐시를 통과하지 않게 한다. 정상가에서 시작일과 마감일을 함께 지정한 즉시 할인으로 한 번에 한 상품씩 저장한다. 등록 직후 1초 이내의 전환과 사전 예약은 제외될 수 있다.

| 추가 폴더 | 포장비 정보를 받는 응답 | 기기 등록 옵션 |
|---|---|---|
| offerwatch-select | 요청한 기기의 배송지 입력과 최종 배송료 확인 | --select |
| offerwatch-packing | 가격 옆 문구, 상품 API와 비회원 카트 | 기본값 |

Packing은 요금을 부과하지 않는다. 매장의 기존 요금 계산 함수를 연결해야 한다. 다음 코드는 매장의 my_store_single_guest_fee 함수가 해당 상품 한 개를 샀을 때 실제로 부과할 포장비를 원화 정수로 반환하는 경우에만 적용한다. 시험 매장 전용 플러그인에 넣는다. 비용을 알 수 없으면 null을 반환한다. 임의로 0을 채우지 않는다.

    add_filter('offerwatch_packing_krw', static function ($unknown, $product) {
        return my_store_single_guest_fee($product->get_id());
    }, 10, 2);

두 상품 번호 목록은 동일하게 유지하고 그 안에서만 감시를 등록한다. 진행 중인 공개 행사의 포장비가 하나라도 미상이면 전체 비교를 보류한다. 두 방식 모두 비교 그룹 내 다른 상품의 공개 행사도 보낸다. 가입 고객만 볼 수 있는 가격이나 비공개 행사는 넣지 않는다. 선택 제공은 접근 권한을 제한하지 않는다. 판매자는 실제 단일 상품 카트와 이 금액을 먼저 대조한다. 요금 설정을 바꿀 때도 같은 검사를 한다.

Select에서는 카트 토큰을 보낼 때마다 필요한 두 요청에 새 X-OfferWatch-Packing 값을 넣는다. 프록시는 이 요청과 응답 헤더, 최종 요청의 X-OfferWatch-Check 및 응답의 X-OfferWatch-Rates를 보존해야 한다. 응답에서 동일한 요청 번호, Cache-Control의 private 및 no-store, Vary의 X-OfferWatch-Packing을 확인한다. 누락되면 중단한다. 서버 변경 시 이전 감시를 철회하고 새 폴더로 다시 등록한다.

## 3. 사용자 등록과 재개

docs/next.ko.html의 ‘후보’에서 설정 파일을 만든다. Packing은 상품을 최대 10개까지 받는다. 상품 번호와 SKU, 선호 순서, 각 배송 포함 한도, 고정 배송료, 확인 시각, 마감 전에 필요한 시간을 지정한다. 사용자 개인 폴더에서 다음 명령을 실행한다.

    python3 -I -B OfferWatch-Packing.zip begin watch --share-list --guest-cart < bouquet-watch.json
    python3 -I -B OfferWatch-Packing.zip pending watch
    python3 -I -B OfferWatch-Packing.zip run watch

Select 매장에서는 위 첫 줄을 아래처럼 바꾼다. 이후 pending, tick, run, stop 명령은 같다. 선택 제공 설정은 폴더에 계속 보존한다. 매장이 응답하지 않아도 전체 공개 방식으로 재시도하지 않는다.

    python3 -I -B OfferWatch-Packing.zip begin watch --share-list --guest-cart --select < bouquet-watch.json

두 옵션은 목록 전송과 비회원 카트 생성에 대한 별도 동의다. 상품 번호가 한 URL에 모여 매장·프록시 기록에서 관심사가 연결될 수 있다. 순위와 상한은 로컬에 둔다. 카트에는 지정된 우편번호와 선택한 상품 하나를 보낸다. 등록 뒤 감시를 재개할 때 같은 폴더에 run을 호출하거나 호스트가 next 시각에 tick을 호출한다. 시각 출력은 Unix 밀리초다. 밀린 조회는 합쳐 처리하고 기본값으로 첫 카트를 열면 감시가 끝난다. 오류 후 자동 재시도는 없다. 빈 카트에서 모든 상품이 탈락해도 카트 한 번을 쓴다.

담은 뒤 더 선호하는 상품이 새로 적격이 된 경우에만 새 비회원 카트 하나를 더 허용하려면 begin에 --second-cart-on-rerank를 붙인다. 이미 확인한 하위 후보는 알리지 않고, 두 번째 배송지 응답에서도 방금 발견한 상위 후보가 첫째일 때만 그 상품을 담는다. 다른 오류나 단순 한도 초과에는 추가 카트를 열지 않는다. 기존 감시로는 권한을 늘릴 수 없다.

## 4. 알림과 철회

상품 목록을 읽은 후 새 할인 후보가 있어야 빈 카트를 만든다. 배송지 설정 응답을 이용해 포장비를 반영한 첫 후보를 정하고 하나만 담는다. 최신 배송료 재계산을 확인하고 같은 카트의 금액과 모든 후보의 행사 정보를 대조한다. 담은 뒤 더 선호하는 후보가 새로 한도 안에 들면 표시를 보류한다. 그 뒤 변화를 추적하거나 결제하지 않는다.

실제 화면은 호스트가 ZIP의 tools.bouquet.Display를 감시 하나마다 하나씩 유지해 순서대로 deliver에 결과를 넣고 poll을 네트워크와 독립적으로 호출한다. show_by가 지나면 표시하지 않는다. 철회나 오류 때 호스트에서도 표시와 예약을 지운다. CLI는 기기 알림을 자동으로 보내지 않는다.

    python3 -I -B OfferWatch-Packing.zip stop watch
