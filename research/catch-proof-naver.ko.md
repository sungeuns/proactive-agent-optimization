# 스마트스토어에서 저장한 상품 목록을 비교할 때

**같은 상품 한 개의 공통 표시 가격이 기준을 초과했다가 기준 이하로 내려와 지금까지 유지된 마지막 구간의 첫 관측**을 찾을 때 쓴다. 이 입력만으로 배송비 포함 결제액, 실제 할인 시작·종료 시각, 개인별 혜택이나 알림 도달을 증명할 수 없다.

## 판매자가 준비할 자료

1. 본인 상점에서 이미 사용하는 연동 도구가 저장한 [네이버 커머스 상품 목록 조회](https://apicenter.commerce.naver.com/docs/commerce-api/current/search-product) `POST /v1/products/search`의 성공 응답 본문을 시점별 UTF-8 JSON 파일로 준비한다. 인증 헤더, 키, 요청 로그를 넣지 않는다. 이 도구는 네이버에 접속하지 않는다.
2. 같은 상점에서 같은 원상품번호 집합을 조회한다. 매번 **전체 검색 결과가 한 페이지**에 들어와야 한다. 기본 페이지 크기는 50이고 최대 500이다. 더 큰 카탈로그는 관심 원상품번호 집합을 미리 고정해 검색한다. 여러 페이지 중 첫 페이지만 저장하거나 최종 수정일로 변경분만 추리면 빠진 상품의 상태를 알 수 없다.
3. 파일을 실제 조회 순서대로 둔다. 정해 둔 간격에 빠진 파일이 있으면 구간을 나눈다. `modifiedDate`는 상품 수정일이다. 판매 기간과 할인 기간도 따로 확인한다. [원상품 조회](https://apicenter.commerce.naver.com/docs/commerce-api/current/read-origin-product-product)의 할인 정책에 기간이 있다면 시작과 종료 전후에 다시 조회한다. [네이버 지원 사례](https://github.com/commerce-api-naver/commerce-api/discussions/1546)에서도 예약 할인 시작 시점과 수정일의 차이가 제기됐으나 해당 사례의 원인은 확정되지 않았다.
4. 각 시점에 **동일 옵션, 수량 1개, 원화, 일반 고객에게 공통으로 적용되는 가격**인지 판매자가 확인한다. 목록에서 옵션별 추가금, 회원·쿠폰 조건, 도서산간 할증이나 조건부 무료배송 등을 모두 판별할 수 없다. 불명확하면 이 자료로 구매 가능 여부를 판단하지 않는다.

## 합성 예시

아래는 실제 판매자 자료 없이 [응답 스키마](https://apicenter.commerce.naver.com/docs/commerce-api/2.91.0/search-product)를 따라 만든 한 시점이다.

```json
{
  "page": 1, "size": 50, "totalPages": 1, "totalElements": 1,
  "first": true, "last": true,
  "contents": [{
    "originProductNo": 123,
    "channelProducts": [{
      "originProductNo": 123, "channelProductNo": 456,
      "channelServiceType": "STOREFARM",
      "statusType": "SALE", "channelProductDisplayStatusType": "ON",
      "salePrice": 30000, "discountedPrice": 28000,
      "stockQuantity": 3, "deliveryFee": 3000
    }]
  }]
}
```

이 한 장에서 읽는 가격은 **28,000원**이다. 30,000원은 같은 시점의 판매가이며 직전 가격을 알려주지 않는다. 3,000원은 기본 배송비이므로 결제액 계산에 쓰지 않는다. 연습할 때는 이 예시의 `discountedPrice`만 30,000원, 28,000원, 29,000원으로 바꾼 세 파일을 순서대로 쓴다. 기준이 29,000원이면 두 번째 관측이 진입 시점이고 세 번째에도 기준 이하다. 관측 사이의 일시적인 가격 반전은 알 수 없다.

## 개발자가 확인할 판정 규칙

[로컬 판독기](../tools/catch-proof-naver.js)의 `parse(text)`는 Node에서 `require("./tools/catch-proof-naver.js").parse`, 브라우저에서 `globalThis.CatchProofNaver.parse`로 호출한다. 반환값의 `total`은 보류 행을 포함한 전체 채널 수다. 원상품 수인 `totalElements`와 다를 수 있다. `products`는 비교 가능한 행만 `[채널상품번호, 할인가, 동일성 확인 문자열]`로 돌려준다. 세 값은 모두 문자열이며 내부 비교에만 쓴다. 원본과 반환값은 공개하지 않는다.

- 동일 채널상품번호라도 원상품번호, 카탈로그 ID, 배송 속성이나 기본 배송비가 달라지면 동일성 확인 문자열이 달라진다. 비교에서는 그 구간을 제외한다.
- 판매 중이고 전시 중인 스마트스토어의 양수 재고 행만 후보로 둔다. 판매가, 명시된 양수 할인가, 기본 배송비가 필요하다. 할인가가 빠진 행에 판매가를 대신 넣지 않는다. 할인가는 판매가 이하여야 한다. 그룹·수급 상품, 모바일 가격 차이, 복수 구매 할인, 일반 배송 이외의 명시된 배송 속성, 미지원 채널 필드는 보류한다. 이는 이 연구용 판독기의 보수적인 범위다.
- 페이지 누락·건수 불일치, 비어 있는 결과, 원상품번호 불일치, 중복 원상품·채널상품번호·JSON 키, 정밀도 손실 우려가 있는 숫자 등은 파일 전체를 거부한다. 정수는 부호·소수점·지수 없이 JavaScript에서 정확히 표현되는 범위만 받는다. 오류 메시지에 원문을 넣지 않는다.

[오프라인 테스트](../tests/catch-proof-naver.test.cjs)는 `node --test tests/catch-proof-naver.test.cjs`로 실행한다. 합성 응답으로 최대 페이지, 보류 조건, 페이지 절단, 번호 및 JSON 키 충돌, Node와 브라우저용 코드의 일치 여부를 검증한다. 실제 상점의 응답 호환성과 가격 정확도는 별도 검증이 필요하다.
