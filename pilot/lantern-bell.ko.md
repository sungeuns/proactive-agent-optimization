# 한 번 끝난 무료배송을 다시 알리는 실습

[비교 화면](../docs/lantern-bell.ko.html)에서 1차와 2차의 15번째 조회를 번갈아 보세요. 단가 상한을 똑같이 적용해도 한도 밖으로 돌아간 상품을 확인한 경우에만 LOC07의 두 번째 알림이 나타납니다.

## 에이전트 개발자용 1분 실습

작은 ZIP을 풀고 `OfferWatch-TagList` 폴더에서 Python 3.11 이상으로 실행합니다. 별도 설치나 통신 없이 [로컬 도구](../tools/lantern_bell_local.py)가 같은 폴더에 새 SQLite 파일 하나를 만듭니다. 이미 같은 이름의 파일이 있으면 모든 명령에서 다른 이름을 사용하세요. 하드링크를 지원하는 개인용 폴더에서 진행합니다.

```sh
python3 -I -B tools/lantern_bell_local.py demo.db demo join sample/watch.json
python3 -I -B tools/lantern_bell_local.py demo.db demo read 1 sample/base.json
python3 -I -B tools/lantern_bell_local.py demo.db demo read 2 sample/free.json
python3 -I -B tools/lantern_bell_local.py demo.db demo read 3 sample/same.json
python3 -I -B tools/lantern_bell_local.py demo.db demo confirm 3 LOC01 sample/cart.json
python3 -I -B tools/lantern_bell_local.py demo.db demo read 4 sample/back.json
python3 -I -B tools/lantern_bell_local.py demo.db demo read 5 sample/again.json
python3 -I -B tools/lantern_bell_local.py demo.db demo withdraw LOC01
python3 -I -B tools/lantern_bell_local.py demo.db demo state
```

|순서|기대 결과|
|---|---|
|가입과 첫 목록|LOC01, 상품 ID 10, 예산 100,000원. 첫 관측은 합계 103,000원을 기준으로 삼습니다.|
|무료배송과 재방문|두 번 모두 `check`에 LOC01이 보입니다. 두 번째의 304는 본문이 같다는 뜻입니다. 아직 확인하지 못한 후보가 남습니다.|
|카트 확인|같은 회차의 배송 수단과 합계가 맞으면 `matched_krw`가 100000입니다. 같은 명령을 다시 실행하면 거부합니다.|
|유료로 복귀한 뒤 다시 무료|후보가 사라졌다가 LOC01이 다시 나타납니다. 앞의 카트는 새 판에서 사용할 수 없습니다.|
|철회 후 확인|미확인 후보도 함께 해제되며 `watching`이 0이 됩니다.|

예시는 시험 상점의 실제 응답을 골라 새 순번을 붙였습니다. 세 번째 관측의 카트는 이 회차에서 자격을 대조하던 별도 카트입니다. 첫 확인을 미룬 상황을 재생합니다. 순번은 상점별로 증가시킵니다. 같은 DB에서 다른 매장이나 ID를 섞을 수 없습니다. 등록 파일은 `{"LOC01":{"id":10,"budget":100000}}` 형태입니다. 목록 파일에는 매장 별칭 `shop`, HTTP 상태 `code`, 응답 ETag인 `tag`, 원문 그대로의 문자열 `raw`가 들어갑니다. 304에서는 빈 문자열을 사용합니다. 카트 파일의 `shop`, `seq`, `cart`에는 매장 별칭과 현재 순번, 개인 정보를 뺀 단품 배송 결과가 들어갑니다. WooCommerce 원문을 직접 넣을 수 없습니다.

**도구가 보장하는 범위**　첫 관측에서는 알리지 않습니다. 이후 처음 보이는 감시 상품이 한도 안에 있으면 후보가 됩니다. 누락된 상품은 상태를 유지하고 그동안에는 확인할 수 없습니다. 한도 안에서 추가 인하가 있어도 같은 기회로 봅니다. 철회하면 해당 예산과 ID는 지워지지만 마지막 공개 목록과 매장 정보는 기기에 남습니다. 실습이 끝나면 직접 만든 DB를 관리하세요.

`confirm`은 이번 기회의 처리 권한을 한 번 사용합니다. 이후 화면을 띄우기 전에 프로세스가 중단되면 자동 재전송하지 않습니다. 순번과 ETag만으로는 파일의 출처·시각·재고를 보장할 수 없습니다. 호스트가 승인된 매장과 연결해 새 응답을 가져오고 실제 배송지, 유효 기한, 남은 시간과 사용자 동의를 별도로 확인해야 합니다. 실습은 결제나 알림을 실행하지 않습니다.

## 매장 개발자용 로컬 설치

1. 외부 접속을 차단한 일회용 WordPress 7.2, WooCommerce 11.4.1 비회원 시험 매장을 준비합니다. 공개 단일 실물 상품, 한국 전국 단일 배송 구역, 원화 정수, 비과세, 배송 등급·추가 수수료·쿠폰·개인화 없음, 정액 배송과 최소 금액 무료배송, 무료일 때 다른 수단 숨김을 적용합니다. 한 번에 한 개를 삽니다.
2. 이전 Tag를 함께 켜지 말고 키트의 `offerwatch-tag-0.2.0.zip`을 설치합니다. WordPress 환경이 `local`인지 확인하고 캐시를 끕니다. 아래 예시를 `wp-config.php`에서 WordPress 로드 전에 넣습니다. 숫자 10과 LOC01은 시험용 상품 ID와 실제 대소문자 그대로의 SKU로 바꿉니다. **0은 꺼진 상태입니다.** 24시간 이내의 고정된 미래 Unix 초로 한 번만 바꿉니다.

```php
define( 'OFFERWATCH_TAG', [
    'profile' => 'KR-single-no-extras-v1',
    'items'   => [ 10 => 'LOC01' ],
    'list'    => true,
    'until'   => 0,
] );
```

3. 인증과 쿠키 없는 GET으로 WordPress REST 기본 주소 뒤의 `offerwatch/v1/tag-list`를 읽습니다. 일반 경로는 `/wp-json/offerwatch/v1/tag-list`입니다. 프로필에 맞는 공개 상품만 최대 100개 승인하세요. 목록을 요청할 수 있는 모든 사람이 이 내용을 볼 수 있습니다. 관심 상품과 예산은 보내지 않습니다. 카트 요청에서는 선택이 드러날 수 있습니다.
4. 단가를 100,000원, 정액을 3,000원에 두고 무료 문턱을 105,000원에서 100,000원으로 내립니다. `{"v":1,"items":{"LOC01":[100000,0]}}`로 바뀌고 ETag도 바뀌어야 합니다. 바뀌기 전의 두 번째 숫자는 3000입니다. 직전 ETag 하나를 `If-None-Match`로 보내고 같을 때 304를 확인합니다. 발행 순번이 없어서 방문 사이에 유료와 무료가 반복되면 구분할 수 없습니다.
5. 별도의 같은 시점 비회원 카트에서 선택한 배송 수단과 수량, 합계를 대조합니다. 누락, 불일치, 오류가 있으면 표시를 보류합니다. 목록만 끌 때는 `list`를 끄고, 전체 기능을 끌 때는 만료를 0으로 돌리거나 플러그인을 비활성화합니다.

## 기존 경로로 시작할 때

관심 상품이 적고 단일 페이지를 완전히 읽을 수 있는 매장은 기본 Store API의 `max_price`로 후보를 고르고 매번 카트 합계를 확인하는 방법부터 시험하세요. 배송료 외 추가 할인이나 개인 가격이 있으면 이 기준에서 누락될 수 있습니다. 누락을 곧바로 예산 초과로 처리하려면 재고·페이지·오류 등 다른 원인부터 배제해야 합니다.

가격 추적기를 계속 쓴다면 시험용 `pricebuddy/card.json`은 상품 주소에 `?ow_card=1`을 붙인 간이 HTML의 단가와 배송료를 읽는 예시입니다. PriceBuddy 1.1.7에서는 가져온 뒤 기본 배송비 3,000원을 따로 설정했습니다. 실제 요금이 불분명할 때 기본값만 믿지 마세요. 목록을 읽어 전환 시점에 재조회하는 동작은 별도 호스트가 담당합니다. 일반 예약과 강제 조회를 섞으면 예전 가격과 중복 알림이 생길 수 있습니다.
