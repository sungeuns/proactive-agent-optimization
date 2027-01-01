# FirstWire · 판매자와 비서가 마지막 확인 위치를 이어 쓰기

[비용 비교 화면](../docs/renew-firstwire.ko.html)을 파일로 열면 별도 설치 없이 송수신량과 매장 CPU 시간의 단가를 바꿀 수 있다. 기본 단가는 설명용이다. ‘전체 신호와 1분 조회’를 누르면 판매자가 관심 목록을 보관하지 않는 두 선택을 비교한다. 이 화면의 가격 기록은 실제 상품에 알림을 걸지 않는다.

## 1분 실습

ZIP을 비어 있는 폴더에 풀고 그 안에서 Python 3.12 이상으로 실행한다. 저장소에서는 Wire.py 대신 `tools/offerwatch_renew_firstwire.py`를 쓴다.

```sh
python3 -I Wire.py demo
```

한 고객이 가상의 공개 조건 상품 A를 11만 원 이하로 기다린다. 판매자는 합계를 12만 원에서 10만 5천 원으로 바꿨다. 비서가 첫 신호를 놓친 상황에서, 공개 목록을 재조회하고 직전 금액을 거절한 뒤 새 금액을 한 번 알린다. 여섯 결과는 공개한 변경 1건, 저장한 위치 1, 낡은 금액 재시도, 새 금액 105000, 이미 발행함, 관심 철회 순서다. 모든 시각은 같은 실습 시계의 정수 밀리초다.

## 판매자와 비서를 따로 실행하기

쓰기 가능한 새 폴더에서 실행한다. 기준은 하나의 매장과 한 상품 한 개의 공개 최종가다. 표시한 합계에 필수 비용이 모두 들어 있어야 한다. 실제 사이트를 수정하거나 고객에게 보내지 않는다.

```sh
echo '{"store":"local","sku":"A","at":1,"until":6000,"total":120000,"stock":1}' | python3 -I Wire.py post shop.db
echo '{"store":"local","sku":"A","at":2,"until":5000,"cap":110000}' | python3 -I Wire.py watch agent.db
echo '{"store":"local","sku":"A","at":200,"until":6000,"total":105000,"stock":1}' | python3 -I Wire.py post shop.db
python3 -I Wire.py where agent.db | python3 -I Wire.py page shop.db | python3 -I Wire.py ingest agent.db
```

공개 목록은 순번, 상품, 가격이 내려간 시각만 담는다. 예산과 개별 감시 시작 시각은 비서에 남긴다. where는 마지막으로 저장한 순번을 보낸다. page는 최대 100건을 돌려준다. more가 참이면 마지막 줄을 반복한다. 저장 직전에 종료되면 이미 처리한 마지막 위치에서 다시 시작한다. 저장에 성공하면 확인할 상품과 위치가 함께 남는다. 별도로 알림 서버가 없어도 비서가 주기적으로 이 절차를 실행할 수 있다.

```sh
python3 -I Wire.py ask agent.db
python3 -I Wire.py ask agent.db | python3 -I Wire.py quote shop.db | python3 -I Wire.py show agent.db 360
python3 -I Wire.py ask agent.db
python3 -I Wire.py retire agent.db
```

첫 ask가 store와 sku를 반환할 때만 다음 줄을 실행한다. 판매자는 이 재확인 시점에는 조회한 상품을 알 수 있다. 비서는 최신 판의 금액과 재고를 확인한다. 새 값이 아직 도착하지 않았으면 retry로 보류한다. 더 새 판이 들어왔으면 이전 후보는 쓰지 않고 다음 목록에서 새 하락을 찾는다. 철회되거나 창이 닫혔거나 조건이 바뀌면 금액을 알리지 않는다. 이 실습에서 quiet는 알릴 금액이 없다는 뜻이다. 하나를 발행한 뒤에는 issued, 철회한 뒤에는 retired다. 이미 생성한 비서 DB를 새 동의로 덮어쓰지 않는다.

실제 사용 전에는 **상품·조건별 격리, 인증된 최신 견적, 시각 차이, 변경 기록 보관 기간과 초기화, 외부 수신 확인**을 따로 검증해야 한다. 같은 상품의 한 시각에는 한 판만 받는다. 실습에서는 신뢰하는 로컬 입력으로 매장 제공 시각과 현재 시각을 지정한다. 오래된 응답을 최신으로 잘못 넣거나 검산 직후 판매자가 조건을 바꾸는 문제를 해결하지 않는다. 발행 상태를 먼저 저장하므로 저장 뒤 출력 전에 중단되면 알림이 사라질 수 있다. 실제 전송을 보장하지 않는다. 전체 판매가가 일정 기간 끊기면 기존 금액과 이어진 인하로 보지 않는다.

## TCP 통신 실습

위의 JSON과 SQLite 실습은 개인 비서가 재시작하는 과정을 보여 준다. 화면의 전송량은 아래 C++ 이진 실험으로 측정했다. 두 실행 환경의 전송량을 혼용하지 않는다. ZIP에 들어 있는 가상 예시를 Linux와 g++로 실행한다. 저장소에서는 replay.cpp 대신 `tools/offerwatch_renew_firstwire.cpp`, firstwire.tsv 대신 `examples/firstwire.tsv`를 지정한다.

```sh
g++ -O3 -std=c++17 -Wall -Wextra -Werror replay.cpp -o replay
./replay firstwire.tsv 900 poll5 hour shared public cursor5 cursor1
```

구조는 첫 열부터 방식, 요청·응답 바이트, 요청·응답 메시지, 요청·응답 쓰기 묶음, 가격을 조회한 상품 수, 받은 변경 수, 재검산 상품 수, 등록, 해제, 적격, 짧은 가정과 긴 가정의 적중, 응답 없음, 금액 다름, 평가 구간을 넘긴 수, 매장 요청 처리 CPU, 매장 갱신 CPU, 전체 CPU, 실행 시간이다. 끝 네 값은 나노초다. 예시의 세 기회에서 짧은 가정의 적중은 위 순서로 1·0·2·2·1·2다.

실습 시각표는 초 단위다. 한 줄에 시각, 종류, 상품 번호, 첫째 값, 둘째 값을 탭으로 구분한다. 같은 초에는 관심 종료(-), 시작(+), 현재 가격(P), 하락(D), 평가용 기회(W) 순이다. P는 첫째 값에 가격을, D는 새 가격과 기존 관심 수를, W는 두 가지 유효 길이를 넣는다. 다섯째 값이 없는 경우 0을 쓴다. D와 W는 측정 전에 계산한 입력이다. 실험기는 같은 프로세스 안에서 루프백 TCP로 두 역할을 번갈아 수행한다.

[REES46의 공개 행동 자료](https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-cosmetics-shop)는 비상업적 분석의 근거다. ZIP에는 가상 예시와 전체 집계만 포함한다. 원자료·개별 상품·사용자 식별자를 넣지 않았다. 실제 기기 수신과 비용은 각 매장에서 검증한다.
