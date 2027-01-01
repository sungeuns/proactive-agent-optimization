# 개인 비서에게 공개 할인 합계만 보여 주기

호스트가 미리 고른 상품 한 개와 수량 한 가지의 예상 합계만 읽을 수 있다. 비서에 공개하는 MCP 도구는 인자를 받지 않는 `offerwatch_preview` 하나다. 비서가 예산, 감시 기록, 쿠폰 코드나 행사명을 읽거나 장바구니를 만들 수 없다. 이 기능에는 알림 발송이나 표시 확인 권한도 없다.

## 시험 준비

1. Python 3.11 이상과 `O_NOFOLLOW`를 지원하는 유닉스 환경에서 작업한다. 공개 시험 매장의 같은 상품에서 받은 `head`와 `offer`의 JSON 본문을 각각 `head.json`과 `offer.json`으로 준비한다. 두 파일은 호스트가 관리하는 로컬 디렉터리의 일반 파일이어야 한다. 링크, 16 KiB를 넘는 파일, 잘못된 형식, 범위나 판 번호가 다른 자료는 거부한다.
2. 호스트가 아래와 같이 파일 두 개와 수량 1~4 중 하나를 직접 고른다. 경로·수량·실행할 명령은 모델에 맡기지 않는다. 비서에게 별도 셸이나 로컬 파일 접근 권한을 줄 필요가 없다. 이 예시는 단발성 표준 입출력 시험이다.

```sh
python3 -I -B OfferWatch-FreshCheck.zip mcp head.json offer.json 1 <<'JSON'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","clientInfo":{"name":"local-check","version":"1"},"capabilities":{}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"offerwatch_preview","arguments":{}}}
JSON
```

예를 들어 1판에서 120,000원짜리 상품 한 개에 25,000원 할인이 적용되고 배송비가 4,000원이면 마지막 응답의 `result.structuredContent`는 다음과 같다.

```json
{"estimated_krw":99000,"quantity":1,"revision":1,"checkout_verified":false}
```

## 결과 해석

- `estimated_krw`는 판매자가 공개한 단일 쿠폰 조건과 정액 배송비로 계산한 원화 추정치다. 호스트가 별도 승인된 장바구니에서 적용 여부와 실제 총액을 확인해야 한다.
- 호출마다 두 파일을 다시 읽고 시작할 때의 조건과 대조한다. 내용이나 판 번호가 바뀌었거나 품절, 철회, 최소 금액 미달 또는 종료까지 3초 이하라면 `isError:true`로 보류한다. 실행 시 자료가 유효하지 않으면 표준 오류에 `hold`를 출력하고 종료한다.
- 두 사본이 함께 오래됐을 때는 로컬 비교만으로 알아낼 수 없다. 새 자료를 확인할 때는 호스트가 신뢰하는 판매자 원본에서 두 파일을 새로 준비하고 별도 세션을 시작한다. 실행 중 자동 조회·외부 통신·파일 기록·운영 호스트 등록은 하지 않는다.
