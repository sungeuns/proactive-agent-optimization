# 한 번의 복귀 조회로 과거 가격까지 읽는 비서

`OfferWatch-Runner.zip`을 새 폴더에 풀고 아래 명령을 그 폴더에서 실행한다. Linux의 표준 Python 3.12 또는 3.14, JSON 함수가 있는 SQLite가 필요하다. 별도 패키지 설치와 계정, 네트워크, 주문은 필요 없다. 전체 저장소에서는 `python3 -B -S -m optional.catch_renew_runner_kit --write`로 ZIP을 만든다.

## 배송비가 1원 오른 구역부터 확인한다

```sh
python3 -I -B -S try.py
python3 -I -B -S try.py --zone 04524
python3 -I -B -S try.py --mode offers
python3 -I -B -S try.py --mode both
```

1. 첫 명령에서 `ask`가 나오면 장바구니를 다시 확인할 근거가 있다. 63122는 합계가 100,000원에서 100,001원으로 올랐다가 99,999원을 거쳐 100,000원으로 돌아왔다. 04524는 한 번도 한도를 넘지 않아 `skip`이다.
2. 현재 상품 JSON-LD만 읽는 `offers`는 과거를 알 수 없어 `incomplete`다. 중간 두 판을 따로 읽은 `both`와 한 번에 네 판을 받은 `csv`는 같은 후보를 찾는다.
3. 이 예제는 별도 비서 프로세스를 종료·재시작해도 같은 요청을 복원하는지 검사한다. 실측한 가격표의 시간만 옮겨 사용한다. 마지막 행으로 **모의 카트**를 만들고, 표시권을 반납하고, 철회한 뒤 빈 수신함을 확인한다. 예제는 화면에 알림을 띄우거나 표시 성공을 기록하지 않는다.

## 매장과 공유하기 전

```sh
python3 -I -B -S OfferWatch-Runner.pyz compare 63122.csv 100000
python3 -I -B -S OfferWatch-Runner.pyz inspect 63122.csv
```

`compare`는 내 CSV에서 연속된 **네 판**을 읽어 등록 후 복귀 후보를 비교한다. 배열은 판정, 등록 후 읽은 문서 수, 문서 본문 바이트 순서다. 예산을 바꿔도 판매자에게 보낼 파일은 동일하다. `inspect`는 2~20,000판에서 첫 판과 마지막 판이 모두 한도 이내인 재진입 예산 구간을 찾는다. 두 명령은 과거 판정만 수행한다. 판매자에게 한도와 결과를 전송하지 않는다.

첫 줄은 `shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms`다. 판매자·상품명 코드는 영숫자로 시작하고 점·밑줄·하이픈이 허용되는 48자 이내 식별자다. 우편 요금 구역은 5자리 그대로 보존한다. 각 판 번호와 UTC 밀리초는 증가해야 한다. 한 판에서 실제로 함께 적용된 상품 하나의 원화 단가와 배송비를 기록한다. 재고 보류 등을 반영해 구매 가능이면 1, 확인된 구매 불가면 0이다. 모르는 판은 임의로 채우지 않는다. 판매 종료 시각은 관측 후여야 한다.

## 로컬 호스트가 연결하는 방법

1. 판매자 식별과 수신 경로는 호스트가 검증한다. 새 요청을 받은 경우에만 전용 폴더(권한 0700)에 장부를 만들고 신선한 최초 가격표와 한도, 명시적 동의를 넣는다. `start`가 받는 CSV의 마지막 판이 등록 기준이다. 예제 파일은 과거 자료이므로 현재 감시에 쓰지 않는다.
2. 같은 장부에서 프로세스를 다시 실행할 때는 `listen`만 호출한다. 한 줄에 JSON 객체 하나를 쓰고 한 줄의 답을 읽는다. `offerwatch_renew_runner_host.py`의 `Receiver`와 `try.py`에 작동하는 호출 예가 있다. 한 연결에 한 요청씩 순서대로 보낸다. 동의, 기기 한도와 장부 경로를 판매자나 모델이 조작할 수 없게 한다.
3. 매장 변경이나 비서 복귀 시 `visit`의 `docs`에 `[{"format":"csv","body":"..."}]`를 전달한다. 판매자에게서 받은 문자열은 본문으로만 넣는다. 판매자 자료 자체를 명령으로 실행해서는 안 된다. `html`, `offers`, `text`, `marked`는 실험용 고정 문법이고 판 번호와 관측 시각도 필요하다. 일반 쇼핑몰의 임의 HTML은 지원하지 않는다.
4. `ask`가 오면 먼저 표시 준비를 마치고, **발송 직전에** 해당 지역의 최종 가격과 구매 가능 여부를 신뢰할 수 있는 별도 카트에서 확인한다. 확인한 뒤 다른 작업이나 기기를 기다리면 가격이 달라질 수 있다. 대기 중인 카드를 최신 가격으로 간주하지 않는다. `quote`의 `cart`에는 `ticket,scope,revision,checked,unit,fee,available,until`을 넣는다. `scope`는 판매자·상품·요금 구역 세 문자열이고, `checked`는 티켓 발급 이후 UTC 밀리초다. `ready`일 때만 표시한다. `incomplete`는 원본 판 보완, `hold`는 처리 중단과 검토, `refresh`는 변경된 가격 재확인, `skip`은 알림 생략이다. 알림 전에는 최신 관측으로부터 30초와 더 이른 가격 만료를 모두 지켜야 한다.
5. `claim`에 `ttl` 밀리초를 넣고 `claimed`일 때만 결과 전체를 호스트에 보관한다. 표시 직전 `check`에 같은 `handle`을 넣어 `live`인지 확인한다. 장부 대기 중 시간이 지났을 수 있다. 사용자에게는 `message`만 표시한다.
   이 확인은 장부에 반영된 변경만 잡는다. 표시 직전까지 매장 변경을 받거나, 오래 대기한 카드는 중단하고 새 관측으로 재판정한다. `until`이 남아 있어도 판매자가 그때까지 가격을 고정했다는 뜻은 아니다.
6. `offerwatch_renew_show_browser.js`는 신뢰하는 같은 기기의 웹 화면 예제다. `status,lease_until,message`만 포함하는 객체를 `view`로 만들고 텍스트 전용 요소에 `card.textContent = OfferDisplay.text(view)`를 적용한다. `await OfferDisplay.observe(card, view, controller.signal)`이 표본을 수집한다. 탭·내용·영역·9개 지점을 확인하지만 다른 창의 가림과 실제 열람은 알 수 없다. 최소 1초, 최대 표본 공백 150ms다. 임의 시각을 만들어 제출하면 신뢰할 수 없는 결과가 된다.
7. 화면을 닫은 후 `seen`에 `handle`과 UTC 밀리초 정수 배열 `times`를 보낸다. `confirmed`가 와야 인출이 끝난다. 응답을 잃으면 `receipt`와 같은 `event`로 최신 확인 한 건을 조회한다. 표본을 얻기 전 표시를 취소하면 `release`에 `handle`을 보낸다. 표시와 기록 사이에서 관측기가 죽으면 재시도가 중복될 수 있다.
8. 사용자 철회 시 카드 제거·관측 중단과 `revoke`를 모두 수행한다. 주문, 화면 표시, 카트, 재시도 일정, 새 판과 만료 감시, 화면과 비서의 연결은 호스트 책임이다. `read` 및 `mcp DB`는 읽기 전용이다. 구버전의 즉시 인출 명령과 섞어 쓰지 않는다.

```sh
umask 077
private=$(mktemp -d)
python3 -I -B -S OfferWatch-Runner.pyz start "$private/watch.db" first.csv 100000 --consent
python3 -I -B -S OfferWatch-Runner.pyz listen "$private/watch.db"
```

실행 중 `{"op":"read"}`로 읽고 `{"op":"revoke"}`로 철회한다. 입력을 닫으면 프로세스가 끝난다. 실험용 판매자 플러그인은 격리된 시험 매장에만 동작하도록 제한했고 이 ZIP에 포함하지 않았다. 전체 저장소의 `pilot/renew-capture.ko.md`에서 재현 경로를 확인할 수 있다.
