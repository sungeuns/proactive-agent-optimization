# WooCommerce 상품 변환 결과로 배송비까지 알 수 있을까

**Google for WooCommerce 3.14.0의 기본 실물 상품 변환 결과만으로는 한 개를 살 때의 배송비나 무료배송 기준액을 알 수 없었다.** 한국을 대상으로 한 실물 상품의 배송 항목에는 국가만 있었다. 국가만 있는 행을 무료배송으로 처리하면 안 된다.

## 배포본에서 직접 실행한 부분

로컬에 보관한 [3.14.0 배포본](https://downloads.wordpress.org/plugin/google-listings-and-ads.3.14.0.zip)의 SHA-256은 `45760235aae84dfbc37cd82858c7678f339cf954cb84fc3389f32062888f74de`다. [PHP 실험](../optional/postage_woo.php)은 상품·배송 구역·메서드·필터에 합성 입력을 사용했다. 실제 배포본의 [상품 배송 변환](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Product/WCProductInputAdapter.php#L874-L907)과 [속성 덮어쓰기](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Product/WCProductInputAdapter.php#L1204-L1267)를 분리 호출했다. 전체 생성자와 WordPress, 데이터베이스, 계정, 외부 서비스는 실행하지 않았다.

| 조건 | 관측한 속성 |
|---|---|
| 실물, 등급 없음 | 배송 국가 KR만 있음 |
| 실물, 등급 boxed | 국가 외에 배송 등급명만 추가 |
| 가상, KR과 JP | 두 국가에 각각 KRW 0이 명시되고 등급은 빠짐 |
| 실물, 필터에 직접 비용과 기준 주입 | 3,000원과 99,500원에 해당하는 마이크로 단위 값이 각각 `shipping`, `freeShippingThreshold`에 남음 |

마지막 행은 테스트 필터로 만든 값이다. 기본 자동 생성, 필드 모양의 외부 유효성, Merchant Center의 수신 여부는 검증하지 않았다.

## 별도의 배송 구역 변환

실제 [ZoneMethodsParser](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Shipping/ZoneMethodsParser.php#L66-L110)를 호출했다. 무료배송 방식의 `min_amount`와 `either`는 모두 최소 주문액 99,500과 요금 0을 유지했다. 쿠폰이 필요한 `coupon`과 `both`는 빈 목록을 반환했다. 정액에서 수량을 곱하는 식만 지정한 경우도 빈 목록이었다.

**금액을 다시 확인해야 할 경계가 있었다.** PHP 8.5.4에 소수 자릿수 0인 원화 조건을 주고 [ShippingRate](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Shipping/ShippingRate.php#L39-L50)의 중간값을 읽었다.

| 입력한 정액 | 999 | 1,000 | 2,500 | 3,000 |
|---|---:|---:|---:|---:|
| 파서 직후 반환값 | 999 | 1 | 2 | 3 |

생성자가 천 단위 구분자가 있는 문자열로 포맷한 뒤 실수로 바꾸는 동작과 일치한다. 실험은 이 중간값에서 멈췄다. 실제 결제·동기화 금액이 이렇게 바뀐다는 주장은 할 수 없다.

소스만 읽은 [계정 배송 설정 변환기](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Shipping/GoogleAdapter/WCShippingSettingsAdapter.php#L143-L193)에는 별도 배송 서비스에 요금 그룹과 `minimumOrderValue`를 넣는 경로가 있다. 서비스의 최소 주문액만으로 특정 옵션의 무료배송을 판단하려면 해당 서비스의 실제 요금과 국가·지역·등급·다른 서비스까지 확인해야 한다.

## 기존 표본의 적용 한계

[기존 상품 실험](feed-export.ko.md)의 5개 매장 95개 [저장 행](../results/feed-export.json)에서 상품 피드 ID와 매장 SKU가 일치하는 경우는 0개였다. [저장용 필드 선별](../optional/woo/feed_export.py)에서 배송 필드를 뺐기 때문에 저장본에 없는 값이 원래 본문에도 없었다고 추론할 수 없다. 기본 상품 변환을 그대로 Google 상품 TSV로 간주하거나 이 자료로 기존 배송비 판단을 검증할 수 없다.

적용하려면 매장이 승인한 개별 옵션 SKU와 피드 ID의 대응을 먼저 확보한다. 같은 시점에 확정된 전국 단일 요금과 면제 조건을 해당 옵션에 연결하고, 중간 변환값과 실제 한 개 주문의 장바구니 합계를 대조한다. 조건이 불명확하면 추가 비용을 하한 0으로 두고 확인 기회를 유지한다.

[검산기](../optional/postage_woo.py)는 기본 실행에서 [측정값](../results/postage-woo.json)과 기존 표본의 지문을 대조한다. [검사](../tests/test_postage_woo.py)와 기본 실행은 PHP 없이 가능하다. 마지막 명령만 로컬 ZIP과 PHP 8.5.4를 사용한다. 고정 파일 다섯 개를 임시 위치에서 읽고 작업 종료 시 정리한다. 플러그인 코드는 결과에 포함하지 않는다.

```sh
python3 -B -m optional.postage_woo
python3 -B -m unittest tests.test_postage_woo
python3 -B -m optional.postage_woo --replay
```
