# 카페24 기간할인을 개인 비서의 검토 후보로 변환하기

2026년 12월 29일 · Python 3.11 이상 · 표준 라이브러리 전용

한 매장에서 일반 고객이 모바일 웹으로 한 개씩 살 수 있는 원화 상품을 다룬다. 판매자가 저장한 상품 목록과 혜택 상세 파일을 로컬에서 읽고, 지정한 시각에 검토할 공개 후보를 JSON으로 출력한다. 프로그램은 계정 접속, 파일 업로드, 알림 발송, 주문을 하지 않는다.

## 먼저 가상 상품 두 개로 확인하기

저장소 최상위 또는 키트를 푼 폴더에서 실행한다. 다음 예제는 가상의 5월 2일 정오에 상품 두 개에 10% 기간할인을 적용한다. P1은 99,000원, P2는 72,000원으로 나온다. 두 상품은 같은 행사 E1을 공유한다.

```sh
python3 -I -B tools/offerwatch_catch_bridge_cafe.py demo
```

자료를 하나씩 확인하려면 아래 명령을 쓴다. 새 파일 네 개를 만들므로 같은 이름의 파일이 없는 폴더에서 실행한다.

```sh
python3 -I -B tools/offerwatch_catch_bridge_cafe.py sample seller > example-seller.json
python3 -I -B tools/offerwatch_catch_bridge_cafe.py sample products > example-products.json
python3 -I -B tools/offerwatch_catch_bridge_cafe.py sample benefit > example-benefit.json
python3 -I -B tools/offerwatch_catch_bridge_cafe.py convert example-seller.json example-products.json example-benefit.json > example-public.json
```

`example-benefit.json`에서 `use_benefit`을 `F`로 바꾸고 마지막 명령을 다시 실행하면 마감은 그대로인데 두 상품이 모두 `active=false`로 바뀐다. 다시 `T`로 돌린 뒤 적용 기간만 연장하면 회차는 E1으로 유지된다. `example-products.json`에서 모바일 할인가만 잘못 바꾸면 변환이 중단된다.

## 매장의 자료 준비

가상 예제에는 여섯 확인 항목이 이미 켜져 있다. 실제 파일을 시험할 때는 모두 꺼진 판매자용 양식으로 시작한다.

```sh
python3 -I -B tools/offerwatch_catch_bridge_cafe.py template > my-seller.json
```

| 저장할 내용 | 매장에서 확인할 항목 |
| --- | --- |
| 판매자 양식 | 공개용 상점 코드 `store`, 멀티쇼핑몰 번호 `shop_no`, 관측 시각 `at`을 입력한다. `items`에는 상품 번호 `product_no`와 공개용 `sku`, `campaigns`에는 혜택 번호 `benefit_no`와 매장이 직접 확인한 행사 회차 `episode`를 한 쌍씩 넣는다. |
| [상품 목록](https://apidocs.cafe24.com/docs/2026-09-01/admin/get-products) | 선택한 상품만 담은 `products` 응답 하나를 사용한다. [할인 판매가 포함 예시](https://developers.cafe24.com/cs/front/notice/33)처럼 `embed=discountprice`에 해당하는 자료가 필요하다. `discountprice.mobile_discount_price`를 읽고 PC·앱 가격은 대신 쓰지 않는다. |
| [고객혜택 상세](https://apidocs.cafe24.com/docs/2026-09-01/admin/get-benefits-by-benefit-no) | 할인 하나당 `benefit` 응답 한 파일을 준비한다. 진행 여부, 기간, 채널, 참여 조건, 적용 상품과 할인 규칙을 보존한다. 여러 혜택이 있으면 변환 명령에서 상품 목록 뒤에 혜택 파일 이름을 차례로 붙인다. |

기존에 읽기 권한으로 확보한 2026-09-01판 응답 본문만 사용한다. `sample products`와 `sample benefit`에서 필드 모양을 확인할 수 있다. 접근 토큰, 요청 헤더, 고객 정보는 넣지 않는다. 회원 제한을 숨기려고 관련 필드를 삭제하면 안 된다. 제한된 상품은 시험 대상에서 뺀다. 원자료와 판매자 양식은 매장에만 보관한다.

### 판매자가 확인한 사실만 true로 바꾸기

| 양식의 confirmed 항목 | 확인해야 하는 사실 |
| --- | --- |
| same_mall | 모든 자료가 같은 쇼핑몰과 멀티쇼핑몰 번호에 속한다. 다른 쇼핑몰에도 같은 번호가 있을 수 있어 번호만으로는 확인할 수 없다. |
| public_codes_and_prices | 상점·상품·회차 코드와 상품 금액·기간·진행 여부를 공개해도 된다. 코드에는 영숫자, 점, 밑줄, 붙임표만 1~64자 쓴다. |
| stable_episodes | 행사 연장이나 정정은 같은 회차다. 동일한 번호를 재사용한 별도 행사에는 새 코드를 지정했다. 단일 파일에서는 회차의 연속성을 판별할 수 없다. |
| current_at_observation | 관측 시각에 매장과 자료의 상태가 일치한다. [혜택 상세](https://apidocs.cafe24.com/docs/2026-09-01/admin/get-benefits-by-benefit-no)와 [할인 판매가](https://apidocs.cafe24.com/docs/2026-09-01/admin/get-products-by-product-no-discountprice) 모두 캐시가 적용될 수 있다. 파일 저장 시각을 할인 적용 시각으로 간주하지 않는다. |
| guest_single_item_no_stack | 모바일 웹에서 비회원도 단품 한 개를 살 수 있고 가격이 원화다. 옵션 추가금, 쿠폰, 별도 회원 조건이나 다른 혜택을 합산하지 않은 상품 금액이다. |
| exclusive_end | 시작 시각에 적용되고 종료 시각부터 적용되지 않는다는 점과 시간대를 확인했다. 입력에는 초 단위와 오프셋을 포함한다. 예컨대 `2026-05-02T12:00:00+09:00`이다. |

매장이 직접 만든 한 파일로도 시험할 수 있다. `sample`이 보여 주는 묶음에서 `seller`는 판매자 양식, `products`는 상품 목록 응답 전체, `benefits`는 상세 응답 전체를 모은 배열이다. `convert 파일이름`으로 불러오거나 `convert`의 표준 입력에 전달한다.

## 해석과 한계

- [혜택 설정의 구분값](https://apidocs.cafe24.com/docs/2026-09-01/admin/post-benefits)에 따라 기간할인 DP, 모바일 웹 M 포함, 회원·비회원 공통 A, 전체 상품 A 또는 특정 상품 P만 처리한다. 카테고리 예외나 중첩 혜택은 보류한다. 상세 응답 문서의 예시는 `period_sale` 객체와 숫자 상품 번호를, 속성 표는 배열과 문자열 번호를 보여 준다. 객체 한 개 또는 원소 하나인 배열을 받고 번호는 두 표현을 지원한다.
- 구매수량과 무관한 정액 할인 또는 반올림 없이 정확히 맞는 정률 할인만 검산한다. 부가 할인이나 대상 여부가 불분명하면 전체 변환을 중단한다. 한 번에 상품·혜택·개별 적용 목록 각각 100건까지, UTF-8 JSON 합계 6MB까지 처리하는 연구용 도구다. 종료 코드 2는 보류를 뜻한다. 이전 가격을 그대로 게시하거나 판매 종료로 처리하지 않는다.
- 출력의 `at`, `start`, `end`는 Unix 초다. `active`는 관측 시점의 행사 진행, 기간, 진열·판매 및 품절 표시를 함께 적용한 값이다. `false`인 가격은 후보에서 제외한다. 웹훅이 늦거나 누락될 수 있어 진행 중지·가격 수정·품절·기한 도달 때는 최신 자료를 다시 대조한다.
- 이 예제는 카페24 공식 자료의 필드 모양을 참고한 합성 응답으로 검증했다. 운영 매장의 실제 응답·전환율·알림 수신 여부는 측정하지 않았다. 실제 표시 직전에 사용자 동의, 기존 검토 회차, 선택한 옵션의 재고, 배송비 포함 총액, 남은 시간을 따로 확인해야 한다.
