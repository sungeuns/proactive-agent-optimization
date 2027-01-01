# DropLine · 변경 중인 매장에서 새 카트를 독립 조회하기

[격리 매장](../optional/catch_renew_dropline_woo.py)은 외부 네트워크 없이 새 WordPress 7.2와 WooCommerce 11.4.1을 시작한다. 승인한 가상상품 OW-D 한 개만 만들고 원화 120,000원, 재고 한 개, 비회원 한 개, 쿠폰·세금·배송·추가금 없음으로 시작한다. 주문, 결제, 고객 계정, 외부 게시가 없다. 종료 시 주문·선점·고객 수가 모두 0인지 확인한 뒤 매장을 폐기한다.

## 같은 시각에 보일 수 있는 차이

[실측 자료](../results/measured/catch-renew-dropline-woo.json)에서 동일가 저장도 포함해 8번 저장했다. 각 저장이 완료되고 동시 작업도 모두 끝난 뒤 별도 프로세스로 상품과 새 빈 카트를 차례로 읽었다. 여덟 번 모두 저장 금액과 일치했다. 원본 가격 HTML은 Woo의 `get_price_html()` 조각이다. 카트는 별도 비회원 Store API 세션에서 한 개를 직접 담아 받은 총액이다.

마지막 다섯 번은 저장과 동시에 상품 조회 하나와 카트 두 개도 시작했다. 상품 조회 다섯 번은 직전 금액, 카트 열 번은 새 금액을 반환했다. 열 카트의 PHP 처리 구간은 모두 저장 구간과 겹쳤다. 상품 조회는 두 번 겹쳤고 세 번은 저장 시작 전에 끝났다. 이렇게 시점이 다른 값은 표시 시점의 정답으로 바로 쓰기 어렵다. 처리 구간이 변경과 겹치면 어느 판을 보았는지 구분해 보류하거나 다시 확인한다.

|지표|이 실행의 관측값|
|---|---:|
|매장 준비 및 예열|5,555ms|
|저장 호출 8회|160~217ms|
|PHP 내부 저장과 검산|8~14ms|
|각 단계가 끝난 뒤의 별도 상품 조회 8회|148~156ms|
|각 단계가 끝난 뒤의 별도 카트 8회|193~212ms|
|저장과 동시에 시작한 카트 10회|212~259ms|

관측된 한 호출의 시간을 바탕으로 0.5초 간격을 시험해 볼 수 있다. 지속 처리량이나 고객 응답 시간은 따로 측정해야 한다. 프로세스 시작·대기·파이프 왕복을 포함하는 바깥 시각과 PHP 작업 내부의 시각은 각각 UTC 기준 밀리초로 기록했다.

## 재현

```sh
python3 -B -S -m unittest tests.test_catch_renew_dropline_woo
python3 -B -S -m tests.test_catch_renew_dropline_woo --live
```

기본 명령은 원본과 소스 해시, 가격·카트·표시 조각·시각을 검산한다. 두 번째 명령은 기존 오프라인 번들과 bwrap이 있는 환경에서 새 매장을 만들고 동결본을 덮어쓰지 않는다. 재실행 시 동시 작업 순서는 달라질 수 있다.

```python
from optional.catch_renew_dropline_woo import shop, sources

with shop() as merchant:
    saved = merchant.edit(100000)
    current = merchant.read()
    guest = merchant.quote()
```

[파이프 처리기](../optional/catch_renew_dropline_woo_live.py)는 쓰기 한 개와 조회 최대 여섯 개를 별도 작업자로 처리한다. 매 호출마다 독립 PHP 프로세스로 접근한다. 저장은 [시험 코드](../optional/catch_renew_dropline_woo_lab.php)에서 Woo 상품 업데이트 훅을 확인하고 가격과 HTML을 다시 읽은 뒤 반환한다. `merchant.read()`도 같은 모양의 결과를 준다. `merchant.quote()`는 HTML 없이 시작·종료 시각과 카트 합계를 준다. 주기, 지연, 중복 처리와 고객 화면은 호출자가 별도로 검증한다.
