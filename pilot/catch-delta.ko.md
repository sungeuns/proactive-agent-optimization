# 개인 비서가 다시 연결된 뒤 유효한 할인만 확인하기

Python 3.11 이상이 설치된 Linux 또는 macOS용 로컬 실습이다. ZIP 안의 프로그램은 별도 설치와 외부 접속 없이 실행된다. 판매자와 비서를 같은 기기에서 다른 파일로 시험한다. 실제 메시지, 주문, 상점 로그인은 없다.

## 한 번에 실행

새로운 비공개 폴더에 OfferWatch-Delta.zip을 놓고 실행한다.

```sh
umask 077
python3 -I -B OfferWatch-Delta.zip demo
```

상품 100개 중 P001을 지켜보던 비서가 연결을 놓친다. 판매자가 P001의 새 행사를 열고 다음에는 P099만 바꾼다. 비서는 두 변경을 한 번에 받아 P001을 검산 후보로 올린다. 그사이 판매자가 P001을 목록에서 철회하므로 앞선 검산 응답은 쓸 수 없다. `found`는 P001, `old_request`는 spent, `sent_to_customer`는 false다.

## 판매자와 비서에 각각 파일 만들기

```sh
python3 -I -B OfferWatch-Delta.zip sample 0 > first.json
python3 -I -B OfferWatch-Delta.zip sample 1 > second.json
python3 -I -B OfferWatch-Delta.zip sample 2 > third.json
python3 -I -B OfferWatch-Delta.zip sample 3 > removed.json
python3 -I -B OfferWatch-Delta.zip publish-complete public.db first.json
python3 -I -B OfferWatch-Delta.zip start public.db personal.db
python3 -I -B OfferWatch-Delta.zip sync-poll public.db personal.db
python3 -I -B OfferWatch-Delta.zip publish-complete public.db second.json
python3 -I -B OfferWatch-Delta.zip publish-complete public.db third.json
python3 -I -B OfferWatch-Delta.zip sync public.db personal.db
python3 -I -B OfferWatch-Delta.zip publish-complete public.db removed.json
python3 -I -B OfferWatch-Delta.zip sync public.db personal.db
python3 -I -B OfferWatch-Delta.zip show personal.db > restored.json
```

- public.db는 판매자의 공개판 전용이다. 상품 파일의 회차, 가격, 기한, 활성 상태와 판매자가 공개에 동의한 코드만 사용한다. 비서에는 공개판 응답만 전달한다. 데이터베이스 파일 자체를 외부에 공개하지 않는다.
- personal.db는 비서의 로컬 파일이다. 관심 상품, 한도, 검토한 회차와 검산 요청이 남을 수 있다. 매장과 공유하지 않는다. 두 파일은 신뢰하는 별도 경로에 두며 같은 파일을 두 역할로 쓸 수 없다.
- `start`는 출처와 상점을 확인한 뒤 처음 한 번만 실행한다. `sync`는 재접속이나 변경 신호에 대응해 한 번 요청한다. 주기적으로 확인하고 판이 자주 바뀌지 않으면 `sync-poll`로 판 번호부터 비교한다. `sync-full`은 전체판을 다시 읽는다. 매번 로컬 MCP 서버를 시작하고 종료한다. 반환값 중 wire는 초기화와 송수신을 포함한 표준 입출력 바이트, gzip은 본문만 압축해 추정한 크기다.
- 정상 예시에서는 첫 등록 후 same, 두 변경을 받은 뒤 delta, 마지막 철회 뒤 delta가 된다. 복구한 목록에는 P001이 없고 P099의 회차가 B99다. `show`는 공개 목록을 보여 준다. 실제 할인 유효성을 확인하는 명령은 아니다.

## 매장 파일 연결

OfferWatch-Origin 실습에서 내보낸 공개 상품 JSON을 바로 쓸 수 있다. 이번 ZIP의 sample 0도 같은 형태다. version은 정수 1, store는 공개 상점 코드, channel은 mobile 또는 web, currency는 KRW, at은 Unix 초다. offers에는 최대 1,000개 상품을 넣는다. 각 상품은 sku, episode, start, end, price, active만 가진다. 시각은 Unix 초, 가격은 양의 정수 원, 활성 여부는 참 또는 거짓이다. 같은 행사 정정은 같은 episode, 별도 행사는 새 episode를 쓴다.

**publish-complete는 자료 범위 안의 모든 상품이 들어 있고 누락이 철회를 뜻할 때만 실행한다.** 원천의 일부 페이지, 잘린 덤프, 한 상품의 변경 통지, 조회 실패를 전체판으로 올리지 않는다. 빈 목록은 모두 철회한다. 같은 상점과 채널로 더 늦은 시각만 받으며 같은 시각에 내용도 같으면 재실행할 수 있다. 같은 초에 여러 변경이 있다면 확인된 최신 상태 한 건으로 모은다. 원천의 전달 순서가 불확실할 때에는 다시 조회한다.

기본으로 최근 32판만 유지한다. publish-complete 뒤 상점 DB와 파일명 다음에 1~256 사이 보관 판 수를 줄 수 있다. 오래된 기준판은 전체로 복구한다. 보관을 한 번 줄여 삭제한 이전 판은 다시 늘려도 돌아오지 않는다. 이전 판에 있던 자료도 공개 가능한 값만 넣는다.

## 계속 실행 중인 비서

MCP를 지원하는 로컬 호스트에서 실행 파일은 python3, 인자는 아래와 같이 설정한다. ZIP과 공개 DB의 절대 경로를 쓴다. 서버를 단독 실행하면 표준 입력에서 요청을 기다린다.

```sh
python3 -I -B OfferWatch-Delta.zip mcp public.db
```

1. `offerwatch://local/head`를 구독하고 연결 직후 최신판을 읽는다. 재연결 때도 직접 읽는다. 신호만으로는 할인 여부를 판단할 수 없다.
2. 처음에는 `offerwatch://local/updates`를 읽고 응답의 contents[0].text에 든 JSON만 파일로 저장한다. `pin personal.db 파일명`으로 등록할 수 있다.
3. `cursor personal.db`가 반환한 64자리 token을 `offerwatch://local/updates/{base}`의 {base} 자리에 넣어 읽는다. token이 null이거나 응답을 신뢰할 수 없으면 전체를 다시 읽는다. `install personal.db 파일명`으로 반영한다. 기기별로 요청을 하나씩 처리한다.
4. 기준판과 결과 전체의 일치 여부를 검사한다. 불일치하면 이전 검산 요청을 취소하고 전체를 다시 요청한다. token은 자료 일치 확인용이다. 원격 매장 신원을 증명하지 않는다. 동기화 오류가 나면 고객 표시를 중지한다.

## 기기에서만 판단하기

위의 예제에는 고정된 실험 시간이 들어 있다. 실제 기기 시각으로 판단하는 아래 명령은 신선한 매장 자료가 필요하다. demo에서 이 절차의 일부를 합성 시계로 확인할 수 있다.

- 사용자가 이미 확인한 활성 회차를 기준으로 `arm personal.db P001 100000`을 실행한다. 사용자 동의를 먼저 받아야 한다.
- `inspect personal.db`에서 새 회차의 검산 요청을 받는다. 자료가 미래이거나 5초 이상 지났다면 refresh다. 새 매장 자료를 받는다. 같은 판을 읽어도 시각은 갱신되지 않는다.
- 비서가 독립적으로 검산한 장바구니 JSON으로 `confirm personal.db P001 요청번호 quote.json`을 실행한다. 필드는 store, channel, currency, sku, episode, price, fee, checked_ms, stock, active, end다. fee는 배송비 포함 추가 금액, checked_ms는 검산한 Unix 밀리초, end는 Unix 초다. 공개 가격·회차, 재고, 한도, 남은 시간을 판정한다. 검산 전에 자료가 바뀌면 다시 검사한다.
- `cancel personal.db P001`은 해당 상품의 감시와 검산 요청을 지운다. local_card는 기기 안의 표시 후보이며 실제 전송 또는 열람을 보장하지 않는다. 사용자가 동의한 채널의 표시 직전에 유효 조건을 다시 검사해야 한다.

이 구현은 동일 상품의 이전 상태를 모두 기록하는 원장이 아니다. 연결 중 끝나 버린 행사는 표시하지 않는다. 판매자의 기획표 오류와 실제 장바구니에도 같은 오류가 있으면 코드 비교로 발견할 수 없다. 접근 권한, 출처, 시간대와 기기 시계를 운영 환경에서 별도로 확인한다.
