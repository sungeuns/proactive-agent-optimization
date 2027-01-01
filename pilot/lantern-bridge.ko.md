# 같은 할인이 돌아올 때 · 판매자와 개인 에이전트 실습

압축을 풀고 [가격 알림 비교실](../docs/lantern-bridge.ko.html)을 열면 설치나 계정 없이 시작할 수 있다. 브라우저에서 가격 사이트에 접속하거나 실제 알림을 보내지 않는다. Python 실습은 3.10 이상으로 압축을 푼 최상위 폴더에서 실행한다.

비교실에서 첫 정기 확인 시각을 2,100ms로 옮겨 보자. 700ms 안에 처리와 표시를 마칠 수 있으면 같은 12개 행사에서 정기 확인도 전부 성공하는 모형이다. 처리와 표시를 1,500ms로 늘리거나 판매자 공지 오차를 바꾸면 결과가 달라진다. 이 모형은 위쪽의 실시간 기록과 구분해 읽는다.

## 판매자라면

[판매자 CSV](../examples/lantern/bridge-seller.csv)에서 재고가 없는 B가 가장 싸다. 작은 실습 압축본의 `store.html`을 열어 구매 가능한 옵션 A와 품절 B, 예약 상품 C를 확인한다. [판매자 안내](../pilot/lantern-bridge-seller.ko.md)에 따라 본인이 공개를 승인한 옵션으로 바꿀 수 있다. 아래 명령은 예시 상품의 HTML과 ProductGroup JSON-LD를 표준 출력에 쓴다.

```sh
python3 -B -I tools/lantern_bridge_seller.py
```

관심자를 식별할 데이터는 필요 없다. 옵션의 SKU와 재고를 표시하고 같은 가격이 나중에 다시 내려가면 중간에 정상가였던 시점도 확인할 수 있게 한다. 품절·종료 변경을 빠뜨렸을 때는 가격이 맞아도 사용자에게 틀린 정보를 보낼 수 있다.

## PriceBuddy를 쓴다면

[상품 응답 예시](../examples/lantern/bridge-product.json)는 임시 매장과 가상 사용자가 있는 PriceBuddy v1.1.7에서 ProductTransformer가 만든 JSON이다. [상품 검사 안내](../pilot/lantern-bridge-import.ko.md)를 읽고 자신의 설치본에서 내려받은 한 상품의 응답에만 적용한다. 응답 파일은 외부에 올리지 않는다. API 토큰, 비밀번호를 실습 도구에 주지 않는다.

```sh
python3 -B -I tools/lantern_bridge_import.py
```

이 예시에서 저장 가격은 목표가 이하다. 시각을 확정하지 않았고 재고가 명시되지 않아 확인을 보류한다. 내부 가격 저장 시각과 원본 매장에서 가격을 가져온 시각은 다를 수 있다. 실제로 할인이 적용되는지와 재고·배송·총액은 개인이 허용한 경로에서 별도로 확인한다.

## 에이전트 호스트를 만든다면

[행사 예시](../examples/lantern/bridge.csv)에는 3초짜리 행사 12개가 있다. 한 파일에 한 매장의 한 SKU, 같은 할인가와 배송·재고 조건만 넣는다. 등록 때는 더 비싸고 각 행사 사이에 정상가로 돌아온다는 가정이다. 첫 줄은 `start_ms,end_ms`, 시간은 같은 기준의 정수 밀리초다. 시작 순서로 정렬하고 최대 1,000행까지 쓴다. 종료 시각 자체는 제외한다. 인접하거나 겹친 할인은 연속된 한 기회로 본다.

```sh
python3 -B -I examples/lantern/bridge.py
python3 -B -I examples/lantern/bridge.py examples/lantern/bridge.csv --delay 500 --reading 900 --display 500
```

- `observe`는 할인 시작 뒤의 확인 제안 시각이다. 확인과 표시가 늦으면 `null`이다. `restore`는 종료 후 정상가를 관측할 시각이다. 다음 행사와 간격이 모자라면 `null`이다. 마지막 행사 뒤에는 다른 일정이 없다고 본다. 일정표는 주문이나 조회를 실행하지 않는다.
- [개인별 추가 확인 코드](../tools/lantern_bridge_agent.py)는 별도 SQLite 파일에 동의한 일정과 남은 확인을 저장한다. 매장·사용자·상품·기간에 고정한 한 위임에만 사용한다. 권한과 원본 조회 여부는 신뢰한 호스트가 확인해야 한다. PriceBuddy 저장 시각만 보고 `fresh=True`를 주지 않는다. 다음 예시는 가상 시각으로 같은 행사에 두 번 도착한 알림을 대조한다. 프로젝트 최상위에서 실행한다.

```python
import sqlite3
from tools.lantern_bridge_agent import open_watch, claim

db = sqlite3.connect(":memory:")
open_watch(db, "demo", "start_ms,end_ms\n1000,4000\n6000,9000", now=1, baseline=10000, ceiling=9500)
for t in (1100, 2100, 6100):
    print(claim(db, "demo", now=t+50, observed=t, price=9000, permitted=True, fresh=True))
db.close()
```

결과는 True, False, True다. True일 때만 개인 카트 검증을 한 번 더 요청한다. 후속 검증과 발송을 연결하지 않았다. 실행권을 쓴 뒤 중단되면 기회를 잃을 수 있다. 알림 직전에 사용자 동의, 정확한 상품·수량·재고·결제액·종료 시각을 다시 확인한다. 원래 PriceBuddy 알림 채널에 영향을 주지 않으며 이미 발송된 중복을 취소하지 않는다.
