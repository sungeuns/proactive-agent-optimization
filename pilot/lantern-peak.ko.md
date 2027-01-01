# 같은 할인이 이어지는지 확인하는 1분 실습

먼저 [오프라인 화면](../docs/lantern-peak.ko.html)을 열고 ‘한도를 1원 넘김’을 누르세요. **예산을 100,000원과 100,001원으로 바꾸면** 같은 상품과 같은 배송료를 보고도 이번에 새로 알려야 할지가 달라집니다. 어떤 예산을 선택했는지는 매장에 전송되지 않습니다.

## 개인 에이전트 개발자

실습 ZIP을 풀고 `OfferWatch-Peak` 폴더에서 Python 3.11 이상으로 실행합니다. [판독기](../tools/lantern_peak_local.py)는 한 매장과 한 상품의 감시를 새 SQLite 파일 하나에 저장합니다. 이미 같은 이름의 파일이 있다면 아래 명령에서 새 이름을 사용하세요. 실습에는 외부 통신, 로그인, 주문, 실제 알림이 없습니다.

```sh
python3 -I -B tools/lantern_peak_local.py peak.db demo join ShopTrial 10 LOC01 100000 peaks
python3 -I -B tools/lantern_peak_local.py peak.db demo read 1 sample/peaks/start.html
python3 -I -B tools/lantern_peak_local.py peak.db demo read 2 sample/peaks/first.html
python3 -I -B tools/lantern_peak_local.py peak.db demo confirm 2 sample/first.json
python3 -I -B tools/lantern_peak_local.py peak.db demo read 3 sample/peaks/same.html
python3 -I -B tools/lantern_peak_local.py peak.db demo read 4 sample/peaks/return.html
python3 -I -B tools/lantern_peak_local.py peak.db demo confirm 4 sample/return.json
python3 -I -B tools/lantern_peak_local.py peak.db demo withdraw
```

|순서|왜 이렇게 판단할까|
|---|---|
|가입|매장 별칭 demo, 발행 이력 이름 ShopTrial, 상품 번호 10, SKU LOC01, 한도 100,000원, 읽을 형식 peaks를 고정합니다.|
|1 · baseline|첫 합계 105,000원을 기준으로 잡습니다. 이미 예산에 맞아도 첫 관측에서는 알리지 않습니다.|
|2 · entered|처음 예산에 듭니다. 같은 시점의 선택 배송 수단과 합계가 일치하면 `matched_krw`가 100000입니다.|
|3 · inside|100,000원이 이어집니다. 중복 알림 후보를 만들지 않습니다.|
|4 · returned|지금은 98,000원입니다. 마지막 방문 뒤 12판에서 100,001원까지 올랐던 사실이 남아 있습니다. 새로 카트를 확인해 98000을 얻습니다.|
|철회|이번 감시와 저장한 HTML을 해제합니다. DB 파일은 남습니다.|

샘플은 27개 관측 중 네 개를 골라 **실습용 방문 순번**만 1~4로 새로 매겼습니다. 상점의 실제 발행 번호는 1·2·3·15입니다. 중간에 이미 끝난 기회는 소급해서 알리지 않습니다. 같은 `confirm`을 두 번 실행하거나 4번째 방문에서 첫 카트를 다시 쓰면 거부합니다.

또 다른 결과를 보려면 새 DB에서 `peaks`를 `two`로 모두 바꿔 보세요. 마지막 관측의 최근 두 변경만으로는 한도를 초과한 이력이 남지 않아 `unknown`이 됩니다. 이 경우에는 마지막 확인 명령을 생략합니다. `plain`과 `current`의 샘플도 들어 있습니다. `unknown`은 새 기회인지 증명할 수 없다는 뜻입니다.

**연동 시 책임 범위**　입력은 이 버전의 정확한 간이 상품 HTML과 개인 정보를 뺀 카트 파일입니다. 카트 파일은 상점 별칭 `shop`, 방문 순번 `seq`와 `cart`를 담습니다. 원본 Store API 응답을 바로 넣을 수 없습니다. 호스트는 승인된 상점에서 같은 조건의 새 응답을 얻고 현재 시각, 재고, 이용자 동의와 남은 행사 시간을 따로 확인해야 합니다. 이 도구는 금액 일치와 순서만 검사합니다. `confirm`은 처리 권한을 한 번 소진합니다. 이후 프로그램이 종료되면 자동 재전송하지 않습니다. 등록 파일은 개인 폴더에 보관하세요.

## 내 예산으로 하락 45회 재생하기

실습 ZIP 안에는 82개 판매 상태 중 최초 등록과 합계가 내린 45번의 실제 카드가 들어 있습니다. 외부에서 신호를 받는 부분을 생략하고 시간순으로 저장해 둔 자료입니다. 다음 명령의 마지막 숫자만 바꿔 보세요.

```bash
python3 -I -B tools/lantern_peak_demo.py 100000
```

결과의 `matched`가 19이면 45회 하락 중 19번이 10만 원 밖에서 안으로 들어온 것입니다. 각 항목의 세 수는 새 판 번호, 직전 합계, 현재 합계입니다. 처음부터 한도 안에 있으면 한 번 벗어났다가 돌아올 때까지 기다립니다. 100001원을 넣으면 1원 초과 때문에 갈라졌던 기회가 합쳐져 14건이 됩니다.

각 하락에서 매장이 공개한 최근 두 변화 중 마지막 금액과 현재 합계를 비교합니다. 새 후보가 생긴 경우에만 같은 시점에 보관한 카트 파일을 열어 대조합니다. 샘플의 카트는 예산 안이면 매번 확인하는 대조군에서 얻었습니다. 등록한 예산은 임시 SQLite 파일에만 쓰고 재생이 끝나면 파일을 지웁니다. 새 카트를 가져오거나 실제로 메시지를 보내지 않습니다.

## 판매자

이 버전은 **인터넷과 분리한 일회용 시험 매장 전용**입니다. 상품의 과거 합계까지 공개할 수 있는 경우에만 사용하세요. 공개 카드를 읽는 누구나 과거 고점을 볼 수 있습니다.

1. WordPress 7.2와 WooCommerce 11.4.1을 사용한 로컬 단일 매장에 실습 ZIP의 `offerwatch-tag-0.3.1.zip`을 설치합니다. 이전 Tag와 함께 켜지 마세요. 단일 실물 상품, 원화 정수, 국내 비회원 한 개, 한국 전국 단일 배송 구역, 비과세, 고정 배송료와 금액 기준 무료배송, 무료일 때 다른 요금 숨김, 추가 요금·회원가·배송 등급 없음이 전제입니다.

   설치한 뒤 매장 루트에서 아래 두 명령으로 활성화와 버전을 확인하세요. 이 실험에서 첫 명령이 성공해도 실제 상태가 `inactive`인 경우가 있었습니다. 이때 두 명령을 한 번 더 실행합니다. `active`와 `0.3.1`을 확인한 경우에만 진행하세요.

   ```bash
   wp plugin activate offerwatch-tag
   wp plugin get offerwatch-tag --fields=status,version --format=json
   ```
2. WordPress 환경을 local로 하고 캐시와 매장 준비 화면을 끕니다. WordPress가 로드되기 전에 `wp-config.php`에서 아래 설정을 사용합니다. `0`이면 꺼집니다. 24시간 안에 만료될 고정 Unix 초를 한 번 구해 입력합니다. 실제 시험 상품의 ID와 SKU로 교체하고 이력 이름도 새로 발급하세요.

```php
define('OFFERWATCH_TAG', [
    'profile' => 'KR-single-no-extras-v1',
    'items' => [10 => 'LOC01'],
    'until' => 0,
    'series' => 'ShopTrial',
    'history' => 'peaks',
]);
```

3. 상점 관리자가 상품가 95,000원, 기본 배송료 5,000원, 무료 기준 200,000원을 모두 적용한 뒤 매장 루트에서 WP-CLI로 첫 판을 발행합니다. 한 계정의 단일 발행 프로세스만 사용하며 WP-CLI에 WordPress 로그인 사용자 옵션을 넣지 않습니다.

```bash
wp eval '$r=OfferWatch\Tag\publish_history(10,0); if (!$r) { WP_CLI::error("Publication refused"); } echo $r;'
```

4. 반환값이 1이면 운임을 5,001원으로 바꾼 후 두 번째 인수를 1로 하여 같은 명령을 실행하세요. 결과 2를 확인하고 운임을 다시 5,000원으로 돌린 뒤 두 번째 인수를 2로 바꾸세요. 상품 URL에 `?ow_card=1`을 붙여 쿠키 없는 GET으로 읽습니다. 주소에 이미 물음표가 있다면 `&ow_card=1`을 붙입니다. 마지막 카드의 `ow-history`에는 `"rev":3`과 `"prior":[[2,100001]]`이 있어야 합니다.
5. 이력 제공을 중단할 때는 설정의 `history`를 빼고 카드에서 블록이 사라졌는지 확인합니다. DB의 `offerwatch_local_history_10` 옵션은 별도로 남습니다. 만료, 상품 누락, 발행 실패나 기록 공백이 생기면 이전 이력을 신뢰하지 마세요. 새 이력 이름과 새 등록으로 시작하세요.

**플러그인은 변경을 자동 수집하지 않습니다.** 상태가 확정될 때마다 다음 변경 전에 새 비회원 환경에서 한 번 발행해야 합니다. 상품 저장 외에 배송 설정과 예정된 할인 만료도 확인합니다. 설정이 바뀌는 도중에 읽은 가격을 그대로 기록하면 허위 재진입이 생길 수 있습니다. 공개 고점은 여덟 개까지이며, 더 오래된 값이 빠져 판단이 어려우면 에이전트가 보류합니다.
