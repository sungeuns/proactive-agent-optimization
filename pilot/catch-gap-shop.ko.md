# WooCommerce 예고가 없는 상품도 현재 목록에서 확인하기

한 매장의 일반 상품을 하나씩 사는 경우를 지원한다. 이 경로는 비회원용 현재 목록을 읽는다. 공개 일정은 선택 사항이다. 호스트는 서로 다른 매장의 SKU를 섞지 않는다.

## 먼저 확인할 권한

- 사용자가 현재 상품 목록 조회를 허용했고 유효한 기기 등록이 있을 때만 조회한다. 예고 확인에만 동의했으면 공개된 시간표에 없는 상품을 더 조회하지 않는다.
- 요청 주소에 SKU가 들어간다. 매장과 프록시가 관심 상품을 알아낼 수 있다. 기기 예산, 주소, 구매 이력, 예고되지 않은 다른 관심사나 동의 정보는 보내지 않는다. 주소를 명령 기록이나 분석 로그에 남기지 않는다.
- 이 실습은 운영 매장에 플러그인을 설치하거나 사용자 계정에 연결하지 않는다. 복제본을 쓰고 주문과 결제를 막는다.

## 호스트에서 현재 목록을 읽는 순서

압축을 푼 키트의 최상위 폴더에 있는 신뢰한 프로그램에서 표준 라이브러리만으로 호출할 수 있다. 아래 예시는 호스트가 따로 받아 놓은 시험 응답 `products.json`을 읽는다. 경로를 만드는 함수와 읽는 함수 모두 인터넷에 접속하지 않는다.

```python
from pathlib import Path
from tools import offerwatch_catch_gap_catalog as catalog

watched = ["WX-1", "WX-2", "WX-3", "WX-4", "WX-5", "WX-6"]
route = catalog.path(watched)
raw = Path("products.json").read_bytes()
summary = catalog.normalize(raw, watched)
candidates = [p["sku"] for p in summary if p["on_sale"]]
```

`summary`는 사람이 볼 요약이다. **기기의 `discover scan`에는 상품 ID 등이 남아 있는 원본 배열을 넣는다.** 아래 함수의 `raw`에는 발급받은 방문으로 새로 조회한 본문 바이트만 사용한다. 예시 파일을 실시간 응답으로 넘기지 않는다. `ticket`은 해당 방문에서 받은 값이고 `checked_ms`는 응답을 확인한 기기 시각이다.

```python
from tools import offerwatch_catch_window as w

def scan_input(ticket, checked_ms, raw):
    data = {"ticket": ticket, "checked_ms": checked_ms, "products": w.read(raw)}
    packet = w.encode(data).encode("utf8")
    if len(packet) > 131072:
        raise ValueError("scan input too large")
    return packet
```

반환한 바이트를 줄바꿈 없이 `discover scan`의 표준 입력으로 보낸다. 단독 분석용 `normalize`는 최대 512 KiB를 받지만 CLI는 티켓과 시각까지 합친 전체 입력이 128 KiB 이하여야 한다. 크기를 초과하거나 파싱에 실패하면 보류한다.

1. 호스트가 사용자가 허용한 시험 매장의 HTTPS 원본을 고정한다. 모델이나 판매자가 준 다른 주소로 바꾸지 않는다. 예약된 조회 시점에 동의와 최신 요청 권한을 다시 확인한다.
2. 해당 원본에 `route`를 붙여 별도 승인한 호스트가 익명 GET 한 번으로 확인한다. 워드프레스가 하위 경로에 설치됐거나 기본 REST 경로가 다르면 해당 사이트에 맞는 사전 설정이 필요하다. 인증 헤더나 로그인 쿠키를 넣지 않는다. 응답을 새로 받지 못했거나 이동·실패·시간 초과·불명확한 캐시를 만났으면 보류한다. HTTP 200이고 JSON 배열인 경우에만 본문 바이트를 넘긴다. 크기 제한은 512 KiB다.
3. `normalize`는 승인 상품 1~100개에 한해 원화, 소수점 0자리, 양수 판매 가격, 일반 상품, 재고 있음, 구매 가능, 비밀번호 없음 조건을 본다. 중복 ID와 SKU, 범위 밖 상품, 금액 모순, 잘못된 형식은 보류한다. 보이지 않는 SKU는 가격 0원이나 종료로 추정하지 않는다. 응답이 비어 있거나 일부만 돌아와도 호스트는 누락을 따로 기록한다. 이 도구는 공개 상태·원본·최신 여부를 본문만으로 보증할 수 없다.
4. 예고 여부와 관계없이 허용한 상품에서만 현재 할인 후보를 고른다. 같은 이름의 다른 상품으로 바뀔 수 있으므로 SKU를 재사용하는 매장에서는 고정된 상품 ID와 추가로 대조한다. 장바구니 권한은 별도로 확인한다. 배송비·유효 기간·실제 적용·동의가 모두 유효할 때만 표시를 검토한다. `on_sale`이 참인 자료만으로는 조기 알림을 허용할 수 없다. 쿠폰 전용 할인, 변형 상품, 묶음과 최종 결제 예산은 이 단계에서 판정하지 않는다.

[WooCommerce 상품 API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)는 비공개 상품과 비밀번호가 걸린 공개 상품을 다르게 취급한다. 비밀번호를 걸어도 가격과 다른 일부 공개 필드는 조회될 수 있다. 미리 알려서는 안 되는 정보는 공개 상품의 필드에 올리지 않는다. [WordPress 응답 필드 제한](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/#_fields)은 전송 대상을 좁힐 수 있다. 접근 권한은 매장이 별도로 관리한다.

## 마감 경계에서 확인할 점

일부 환경에서 종료 작업이 끝난 직후에도 공개 상품 목록과 장바구니가 모두 할인 가격을 반환했다. 판매자가 공개한 종료 시각이 오면 가격이 내려가 있어도 마감으로 처리한다. 종료 시각이 없는 상품은 이 목록만으로 남은 표시 시간을 계산할 수 없다. 독립된 기한을 검증할 수 없다면 기한 내 알림 성과에 포함하지 않는다.
