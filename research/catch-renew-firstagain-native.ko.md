# 장바구니 원문에서 비서에 필요한 정보만 남기기

2026년 12월 31일 UTC · [판독기](../tools/offerwatch_renew_firstagain_cart.py) · [판매자 측 이력](catch-renew-firstagain-seller.ko.md) · [축약 관측](../results/measured/catch-renew-firstagain-native.json) · [집계](../results/catch-renew-firstagain-native.json)

**비서는 장바구니 원문을 저장하지 않고도 재진입을 구분했다.** 실제 비회원 장바구니 응답 네 건을 최소 필드로 바꾸고 다시 실행하자 첫 등록, 같은 판, 계속 한도 안인 변경, 한도 밖을 거친 복귀를 구분했다. 독립 프로세스에서도 결과는 같았다. 마지막은 표시를 검토할 후보로만 기록했다.

## 비서에 연결하기

실습 ZIP에서 `Again.py`와 `Cart.py`를 같은 폴더에 둔다. 예시에는 합계가 100,000원 → 100,001원 → 100,000원으로 바뀐 이력이 있다. 데모는 기기 시계를 사용하지 않고 고정된 예시 시각을 재생한다.

```sh
python3 -B -S Cart.py demo
```

호출자는 매장 출처와 상품, 개인의 조회 허용 범위를 먼저 확인한다. 승인한 WooCommerce 매장에서 오류 없이 받은 Store API 장바구니 GET 응답 본문만 표준 입력으로 보낸다. 수신 직후 기록한 유닉스 밀리초를 `received_ms`에 넣어 아래 명령을 실행한다. 실제 응답이나 인증 헤더를 명령줄, 파일과 로그에 남기지 않는다.

```sh
python3 -B -S Cart.py extract --shop trial --sku INBOX-0 --checked-ms "$received_ms"
```

- 성공 출력은 `{"cart": ...}`이며 기존 등록이 있으면 그대로 `Again.py check`의 입력이다. 첫 등록은 비서가 기기에서 동의와 한도, 기한을 담은 `watch`를 합쳐 `Again.py register`에 전달한다. 두 명령에는 같은 `--db` 경로를 준다. 원문 오류가 있으면 판독기는 보류만 출력하고 종료 코드 1을 반환한다. 이때 다음 작업에 넘기지 않는다.
- 라이브러리의 `extract(raw_bytes, shop, sku, checked_ms, now_ms)`는 내부 카트 객체를 반환한다. 매장 코드와 확인 시각의 신뢰성은 호출자 책임이다. 전달을 늦게 했더라도 원래 수신 시각을 바꾸지 않는다. 기한까지 남은 시간과 동의는 실제 표시 시점에 다시 확인한다.
- 이 도구는 [격리된 판매자 플러그인](../woocommerce/offerwatch-firstagain/offerwatch-firstagain.php)의 단일 SKU와 시험용 배송지, 단일 원화 요금만 허용한다. 카트의 일반 필드만으로 재고를 확정할 수 없다. 판매자 확장이 구매 가능·재고 조건을 통과한 경우에만 담기는 점에 의존하고, 원문에서도 수량 제한·예약 판매·품절 표시·오류를 검사한다.
- 상품 가격, 품목별 소계와 합계, 배송 방법과 요금, 최종 합계 및 확정 이력 마지막 판이 일치해야 한다. 세금·수수료·쿠폰이 있으면 보류한다. 마감 시각과 수신 후 2,500ms 중 이른 쪽에서 만료한다. 가격과 배송비 외에 매장 코드, SKU, 수량, 통화, 재고 판정, 오류 없는 상태, 수신 시각과 해당 이력만 남긴다. 개인의 관심 상품 정보가 담기므로 변환 결과도 기기 안에서 다룬다.

## 실제 카트와 오류 대조

[판독 계획](catch-renew-firstagain-native-plan.ko.md) · [수집기](../optional/catch_renew_firstagain_native_live.py) · [독립 실행 계획](catch-renew-firstagain-native-pipe-plan.ko.md) · [파이프 대조](../optional/catch_renew_firstagain_native_pipe.py)

WordPress 7.2와 WooCommerce 11.4.1 임시 매장 두 곳을 썼다. UTC 매장에서는 내부 REST 응답 본문을 격리 환경의 메모리에서만 처리했다. 원문 판정 9건 중 정상 GET 4건의 결과는 다음과 같다.

| 상황 | 합계 | 원문 바이트 | 비서용 바이트 | 판정 |
|---|---:|---:|---:|---|
| 첫 확정 | 100,000 | 2,967 | 283 | 등록 |
| 같은 이력 재조회 | 100,000 | 2,967 | 283 | 이미 확인 |
| 95,000원과 배송료 5,000원이 98,000원과 2,000원으로 바뀜 | 100,000 | 3,004 | 320 | 연속 |
| 중간에 100,001원을 거쳐 처음과 같은 조건으로 복귀 | 100,000 | 3,078 | 394 | 검토 후보 |

표의 네 응답은 총 12,016바이트에서 1,280바이트로 줄었다. 이미 GET을 받은 뒤 기기 안에서 넘기는 JSON 크기다. 네트워크 비용은 그대로다. 나머지 다섯 건은 첫 확정 전, 다른 SKU, 쿠폰 적용, 가격 편집 중, 배송 규칙 변경으로 보류했다. 복귀 응답의 21개 필드를 각각 잘못 바꾸거나 시계를 두 경계로 옮긴 23건도 모두 보류했다. 다른 확장, 이름, 주소에 넣은 시험 문자열은 결과에 포함되지 않았다.

서울 매장에서는 두 스크립트를 각각 매번 새 프로세스로 시작했다. 미발행 GET을 먼저 거절하고 위 네 단계의 판정이 모두 같았다. 두 프로그램을 통과하는 데 85.517~87.045ms가 걸렸다. 로컬 프로세스 시작, 검산과 SQLite 작업을 포함하며 네트워크 지연·브라우저 표시·읽음은 포함하지 않는다. 취소한 뒤 이미 도착한 같은 카트를 다시 보냈을 때 비활성으로 판정했다. 두 매장 모두 주문은 없었다.

## 검산

```sh
python3 -B -S -m optional.catch_renew_firstagain_native
python3 -B -S -m unittest tests.test_catch_renew_firstagain_native
```

[검산기](../optional/catch_renew_firstagain_native.py)는 축약 관측과 코드 지문을 대조한다. 원문을 보존하지 않았으므로 독립 재생은 합성 본문에 실제 금액과 확정 판을 넣어 수행한다. 별도의 실측이 필요하면 WooCommerce 격리 환경에서 [원문 판독](../optional/catch_renew_firstagain_native_run.sh)과 [독립 프로세스](../optional/catch_renew_firstagain_native_pipe.sh)를 다시 실행한다.
