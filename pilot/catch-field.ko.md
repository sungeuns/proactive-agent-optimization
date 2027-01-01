# 관심 상품을 기다리는 로컬 비서

Python 3.11 이상이 설치된 Linux 또는 macOS에서 실행한다. ZIP 하나가 판매자 변환기, 로컬 MCP 서버, 개인 기기의 구독 프로그램을 포함한다. 비서가 먼저 해야 할 일은 사용자가 원하는 알림을 구분하는 것이다. 처음 한도에 들어오는 할인을 기다릴지, 이미 확인한 행사 다음의 새 회차부터 기다릴지 정한다.

## 계정 없이 1분 실습

비공개 빈 폴더에 OfferWatch-Field.zip을 놓고 실행한다. 별도 패키지 설치가 필요 없다.

```sh
umask 077
python3 -I -B OfferWatch-Field.zip demo
python3 -I -B OfferWatch-Field.zip compare first_last
python3 -I -B OfferWatch-Field.zip compare rank10
python3 -I -B OfferWatch-Field.zip budget 100 10 stale
```

- demo는 임시 매장과 별도 기기 기록을 만든다. 구독 후 P001이 처음 한도에 들어오고 P002는 같은 가격으로 새 행사를 연다. 두 상품 모두 검산 대상이다. 기기에 철회가 아직 반영되지 않은 시점에는 before_sync가 refresh다. P001의 모의 검산을 통과하면 기기 카드 후보 하나를 만든다. P002가 철회된 뒤 도착한 옛 응답은 무효다. 결과의 events는 same, delta, delta이고 checks는 P001과 P002다. 주문과 실제 메시지는 0이다.
- compare는 가상 시계에서 네 가지 자료와 두 추가 조건을 비교한다. first_last는 관심 순서가 마지막인 상품의 첫 할인이다. rank10은 이미 본 10개 중 마지막 상품만 같은 조건으로 새 회차에 들어간 경우다. html과 jsonld는 각각 가격·기간만, html_id와 jsonld_id는 회차도 가진다. all은 앞의 HTML에서 최대 10개를 검산한다. delta는 전체판과 증분 중 작은 압축 본문을 사용한다. checks는 순서대로 검산 결과, card는 모의 표시 후보를 뜻한다.
- budget은 관심 상품 수, 한 번에 허용한 상품 검산 횟수, 매장 상황을 인자로 받는다. 관심 상품 수와 한도는 2·5·10·25·100 중에서 선택하며 한도는 1도 되고 상품 수를 넘지 않는다. rank1은 정상, stale은 공개 자료에만 이전 회차가 남은 경우, shared_old는 장바구니까지 이전 값을 공유하는 경우, resume은 새 행사가 없는 경우다. 모든 순서에서 얻은 카드와 검산 횟수 합계를 출력한다. spare는 명시적으로 추가 조회를 허용한 실험용 비교 방식이다. 구독 프로그램이 임의로 추가 검산을 실행하지 않는다.

## 판매자용 응답 만들기

```sh
python3 -I -B OfferWatch-Field.zip catalog rank10 > board.json
python3 -I -B OfferWatch-Field.zip render html board.json > ordinary.html
python3 -I -B OfferWatch-Field.zip render html_id board.json > campaign.html
python3 -I -B OfferWatch-Field.zip render jsonld board.json > ordinary.json
python3 -I -B OfferWatch-Field.zip render jsonld_id board.json > campaign.json
python3 -I -B OfferWatch-Field.zip publish-profile public.db html_id campaign.html
python3 -I -B OfferWatch-Field.zip publish-profile public.db jsonld_id campaign.json
python3 -I -B OfferWatch-Field.zip start public.db personal.db
python3 -I -B OfferWatch-Field.zip show personal.db
```

마지막 두 공개 동작은 같은 자료를 같은 시각으로 한 번씩 넣으므로 동일한 공개판 번호가 나온다. 출력 HTML에는 회차가 글자로 보인다. JSON-LD는 Offer의 identifier에 propertyID가 offerwatch.campaign인 PropertyValue를 쓴다. 이 이름과 ow 접두사의 필드는 실험 당사자 간 약속이다. 플랫폼이나 검색 서비스가 이를 알아본다고 가정하지 않는다. 이 판독기는 ZIP이 내보낸 형식만 받는다. 임의의 원격 페이지, 웹훅이나 일반 JSON-LD를 해석하는 범용 도구가 아니다.

실제 어댑터를 시험할 때는 별도 폴더에서 완전한 공개 상품판을 준비한다. 매장 코드와 SKU, 회차에는 영문자·숫자·점·밑줄·붙임표만 1~64자를 쓴다. board.json은 원화 금액, web 또는 mobile 채널, Unix 초 단위 관측·시작·종료 시각과 진행 여부를 포함한다. end는 해당 시각을 제외한다. JSON-LD의 validThrough에는 1초를 뺀 마지막 유효 초를 적는다. 매번 상점·채널을 확인하고 서로 다른 기획이면 새 회차, 기존 기획 정정이면 원래 회차를 사용한다. 개인정보·자격 증명·관리용 댓글을 넣지 않는다.

## 개인 비서에 연결

공개 파일과 기기 파일은 신뢰하는 전용 폴더에 분리한다. 동의받은 사용자만 자신의 기기에서 감시를 등록한다. 위 고정 시계 자료로 실제 감시를 등록할 수는 없다. 다음은 매장과 기기의 역할을 구분한 연결 순서다. 각 명령 앞에 `python3 -I -B OfferWatch-Field.zip`을 붙인다.

1. 매장에서는 `publish-complete public.db board.json`으로 공개 자료를 발행한다. 범위 안의 전체 목록을 확인한 경우에만 사용한다. 누락은 철회이고 빈 목록은 전체 철회다. 조회 실패나 부분 자료를 올리지 않는다. 서로 다른 판은 관측 시각이 증가해야 한다. 기본 보관은 최근 32판이다. 동시에 여러 변경이 있으면 완전한 한 판으로 만든다.
2. 처음 연결할 때 `start public.db personal.db`로 신뢰한 매장의 현재판을 기기에 보관한다. `sync public.db personal.db`는 한 번 갱신한다. 상점·채널·통화를 바꾸거나 이미 본 시각을 거슬러 자료를 설치하지 않는다. 첫 확인과 검산에는 기기 시각보다 미래이거나 5초 이상 지난 자료를 사용하지 않는다.
3. 처음 할인을 기다린다면 `follow personal.db P001 100000`을 실행한다. 아직 목록에 없거나 진행 중이 아니거나 가격이 한도를 넘은 상품에 쓴다. 기존 행사를 이미 검토했다면 `arm personal.db P002 100000`으로 그 회차를 기억한다.
4. `listen public.db personal.db`를 실행해 두면 로컬 구독 프로그램이 현재판부터 확인하고 변경 신호마다 기기에 반영한다. 비서 호스트에 자동으로 설치되지 않는다. 이 명령은 포그라운드에서 유지된다. 요청이 없으면 requests가 비어 있다. refresh라면 매장에서 최신 자료를 확인한다. 표준 출력에는 감시 SKU가 포함될 수 있어 개인 기기 안에서만 사용한다.
5. local.requests에 나온 상품과 ticket으로 기기 측에서 동의와 예산 범위 안의 장바구니 검산을 별도로 수행한다. `confirm public.db personal.db P001 요청번호 quote.json`으로 응답을 확인한다. quote.json에는 store, channel, currency, sku, episode, price, fee, checked_ms, stock, active, end를 쓴다. checked_ms는 검산 완료 Unix 밀리초다. 같은 매장의 공개판과 기기판이 일치할 때만 진행한다. 공개판을 읽지 못하거나 refresh가 나오면 보류하고 재연결해 최신판을 받은 후 다시 검산한다. 활성 상태, 옵션 재고, 배송비 포함 금액, 시각과 회차가 맞아야 한다. local_card는 기기에 넘길 후보이며 실제 표시 증명이 아니다.
6. `cancel personal.db P001`은 감시와 해당 검산 요청을 삭제한다. Ctrl+C는 로컬 구독 프로그램만 종료한다. 다시 시작하면 마지막 기준으로 복구한다. 급속한 연속 변경의 중간판은 건너뛸 수 있다. 검산이 끝나기 전에 로컬 매장에 반영된 철회는 차단한다. 매장 원천의 갱신 지연이나 마지막 대조 이후의 변경은 감지할 수 없다.

이 키트는 별도 로그인이나 네트워크 송신 없이 로컬 매장과 개인 기기 사이의 통신을 실습한다. 다른 호스트에서 시험할 때는 `mcp public.db`로 서버를 실행하고 offerwatch://local/head의 변경 신호를 구독한다. 첫 전체판은 offerwatch://local/updates, 기기 기준값이 있을 때는 그 뒤에 슬래시와 64자리 값을 붙인다. 호스트가 구독을 지원하지 않으면 명시적인 조회 또는 위의 listen 과정이 필요하다. 사용자의 OpenClaw 환경과 운영 게이트웨이는 변경하지 않는다.
