# 같은 행사를 다시 알리지 않기

판매자용 로컬 시험이다. 카페24 형식의 합성 상품과 기간할인에서 출발한다. 매장 응답이 같아도 기획표가 다르면 다음 회차가 될 수 있다. 여기서는 사용자가 이미 검토한 행사에는 상품 가격이 바뀌어도 새 카드를 만들지 않는다. 목표가 도달 알림과 구분해 사용한다.

## 1. 매장 연결 없이 체험

Python 3.11 이상과 Linux 또는 macOS 터미널을 쓴다. 새 비공개 작업 폴더에 OfferWatch-Origin.zip 하나를 놓고 진행한다. 네트워크나 추가 설치가 필요 없다. 다음 명령은 예제용이다. 현재 매장 자료나 사용자 동의를 대신하지 않는다.

```sh
umask 077
python3 -I -B OfferWatch-Origin.zip demo
python3 -I -B OfferWatch-Origin.zip sample first > first.json
python3 -I -B OfferWatch-Origin.zip sample second > second.json
python3 -I -B OfferWatch-Origin.zip sample third > third.json
python3 -I -B OfferWatch-Origin.zip sample pause > pause.json
python3 -I -B OfferWatch-Origin.zip sample back > back.json
python3 -I -m zipfile -e OfferWatch-Origin.zip example
```

`demo`는 개인 비서가 새 할인에 카드 하나를 만들고 같은 자료를 다시 보면 건너뛰는 예다. 중지 중에는 조용히 있고 원래 할인으로 재개하면 또 알리지 않는다. 합성 시계와 장바구니다. 실제 화면이나 주문, 전송은 없다.

## 2. 기존 행사 기획표가 있을 때

```sh
python3 -I -B OfferWatch-Origin.zip audit shop1 1 example/calendar.csv
python3 -I -B OfferWatch-Origin.zip calendar-open seller.db first.json example/calendar.csv > a.json
python3 -I -B OfferWatch-Origin.zip calendar-publish seller.db second.json example/calendar.csv > b.json
python3 -I -B OfferWatch-Origin.zip export seller.db board.json
python3 -I -B OfferWatch-Origin.zip compare a.json b.json P1 100000 0 yes
```

`audit`은 매장 코드와 지점 번호가 일치하는지, 기간이 겹치는지 점검한다. 한 번호에 여러 기획이 연결되면 `reused_numbers`, 한 기획이 여러 번호에 걸치면 `runs_with_multiple_numbers`에 센다. 둘 다 원래 번호만 믿기 위험하다는 신호다. 실제 행사 의도나 현재 활성 상태를 보장하지 않는다.

- CSV 헤더는 `store,shop_no,benefit_no,valid_from,valid_until,run`이다. 한 매장의 지점 하나만 넣는다. 마지막 열은 같은 기획이면 유지하고 새 행사면 바꾸는 기존 내부 키다. 영문자, 숫자, 밑줄, 점, 붙임표 1~64자를 쓴다. 이름과 개인정보를 넣지 않는다.
- 두 시간은 혜택과 기획의 연결이 유효한 기간이다. 홍보한 할인 기간과 다를 수 있다. 시작 초를 포함하고 종료 초는 제외한다. 시간대 오프셋을 쓴다. 중지한 시점도 연결할 수 있어야 한다. 한 번호의 시간이 겹치거나 관측한 혜택에 대응이 빠지거나 같은 기획이 동시에 둘 이상인 경우 보류한다. 최대 20,000행, UTF-8 6MB다.
- 매번 같은 파일을 참조할 수 있다. 이미 있던 기획 키를 연결할 때 재입력을 줄일 수 있다. 이 작업을 위해 모든 행사를 새로 작성해야 하면 그 비용을 포함한다. 실제 기획 기록과 별도로 대조해야 한다. 공개 값은 매장 DB에서 무작위 발급하며 비공개 키가 그대로 나가지 않는다.
- `publish`는 로컬 변환이다. `export`는 마지막 성공 결과만 지정한 .json에 원자적으로 교체한다. 신뢰하는 전용 폴더와 작성자 한 명을 쓴다. 외부 게시 기능은 없다. 실패 뒤 오래된 출력은 새 자료로 쓰지 않는다.

## 3. 기획표가 없을 때

다른 매장 기록 파일로 시작한다. `review` 모드에서는 새 번호도 확인한다. 매장이 평소 새 행사마다 새 번호를 쓰며 복사·이전 등의 예외를 빠짐없이 알려줄 때에만 `native`를 고른다. 다음 예제는 후자를 쓴다.

```sh
python3 -I -B OfferWatch-Origin.zip open other.db native first.json > known.json
python3 -I -B OfferWatch-Origin.zip publish other.db second.json > current.json
python3 -I -B OfferWatch-Origin.zip publish other.db third.json > later.json
python3 -I -B OfferWatch-Origin.zip publish other.db pause.json > paused.json
python3 -I -B OfferWatch-Origin.zip review other.db back.json > review.json
python3 -I -B OfferWatch-Origin.zip decide review.json 4=keep > decision.json
python3 -I -B OfferWatch-Origin.zip publish other.db back.json decision.json > resumed.json
```

`review`로 공개하기 전에 어떤 결정이 필요한지 확인한다. `reasons`의 resume은 중지 후 재개, start와 end는 기간 수정, return은 이전 번호의 복귀, regroup은 대상 변경, unseen은 처음 본 번호다. 자동 판단이 있어도 내용이 같은 별도 행사에는 직접 `4=new`를 준다. 새 번호로 옮긴 같은 행사라면 `4=keep`을 준다. 재등장한 번호의 직전 사용 회차로 되돌릴 때는 `restore`를 쓴다. 선택지는 상품 묶음이 정확히 일치할 때만 과거 회차를 제공한다. 둘 이상의 결정은 공백으로 이어 쓴다. 서로 다른 판정이 필요한 상품이 섞였거나 적절한 선택지가 없으면 중단한다. 검토 파일은 매장용이며 토큰은 결정의 적용 대상을 확인한다. 판매자 신원이나 정답을 인증하지 않는다.

## 4. 합성 자료를 바꿀 때

압축 안 CAFE24.ko.md의 필드 정의와 확인 항목을 따른다. 이 키트의 입력은 예시처럼 `seller.campaigns`를 빼고 최상위에 1부터 1씩 증가하는 정수 `serial`과 전체 선택 상품을 확인한 `complete`를 둔다. 상품과 혜택 상세는 관리자 응답 구조다. `seller.at`은 이전보다 늦은 관측 시각이다. 한 고정 상품 목록 안에서만 쓴다. 모바일 웹 원화, 비회원 단품, 중복 혜택 없는 기간할인만 지원한다. 상품·혜택 각각 100개 이내, 합계 6MB다.

기존 확인 중 `stable_episodes`는 해당 기획표 또는 자동 판단과 예외 결정을 매장 기록으로 확인했을 때만 참으로 둔다. 예제의 확인값을 그대로 복사하지 않는다. 자료 순서와 완전성 표시는 원천에서 관측하지 못한 상태를 복원할 수 없다. 혜택 없는 상품도 이전 판매 종료로 추정하지 않는다. 실제 개인정보, 접근 토큰과 고객 코드는 넣지 않는다.

## 5. 개인 비서에 넘길 때

`board.json`만 분리해 전달한다. 관리 파일, 기획표, 매장 DB는 개인 비서와 공유하지 않는다. 같은 기기에서 독립적인 읽기 전용 MCP 클라이언트로 시험한다면 실행 파일을 python3, 인자를 아래 명령처럼 설정한다. 각 파일은 절대 경로로 지정한다.

```sh
python3 -I -B OfferWatch-Origin.zip mcp board.json
```

`offerwatch://local/board`를 읽고 변경 알림을 구독한다. 다시 연결하면 현재판을 다시 읽는다. 신호만으로 기기 표시를 승인하지 않는다. 신호 사이에 사라진 행사는 복구하지 못한다. 이 실습은 파일 접근을 운영체제에서 격리하지 않으므로 실제 판매자와 사용자의 저장 공간은 분리한다.

```sh
python3 -I -B OfferWatch-Origin.zip arm personal.db a.json P1 100000
python3 -I -B OfferWatch-Origin.zip inspect personal.db b.json
python3 -I -B OfferWatch-Origin.zip cancel personal.db
```

`arm`은 활성인 첫 행사를 이미 본 조건으로 등록한다. `inspect`는 관측 시계를 쓰는 재생용이다. `check`는 장바구니 검산 요청이다. 실제 사용에는 사용자 동의, 기기 현재 시각, 금액과 회차를 다시 확인한 장바구니, 배송비, 옵션 재고, 남은 시간 확인이 필요하다. ZIP의 tools/offerwatch_catch_bridge.py에 기기 시계를 직접 받는 check와 confirm 예제가 있다.

오류 시 출력을 배포하지 않는다. 같은 최신 입력과 같은 결정을 재시도하면 같은 코드가 나온다. 원본과 매장 DB를 함께 보호한다. DB를 잃거나 오래된 백업으로 돌리면 중복 판단이 달라질 수 있다. 종료 코드 2는 확인이 필요하다는 뜻이다.
