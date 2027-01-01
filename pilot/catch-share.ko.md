# OfferWatch · 같은 가격에 다시 내려온 상품

Node.js 22 이상에서 별도 패키지 없이 실행하는 연구용 예제다. 네트워크, 실시간 발송, 구매 기능은 없다. 아래 예제는 판매자와 기기 프로그램을 각각 별도 프로세스로 실행한다.

## 바로 실행하기

ZIP을 빈 폴더에 풀고 그 안에서 실행한다. 소스 저장소에서는 최상위 폴더에서 같은 명령을 쓴다.

```sh
node tools/offerwatch_catch_share.cjs demo
```

2025년 5월 5일 호주 퀸즐랜드 일반 휘발유 사례다. 정오에 리터당 155.9센트, 최근 3시간 최고가는 159.9센트다. 오후 1시에도 두 값이 같다. 기기 한도는 157.9센트다.

- 실제 기록 `posted`에서 12시 10분에 159.9로 올랐다가 12시 30분에 155.9로 다시 내렸다. 정오와 오후 1시는 서로 다른 기회다. 같은 오후 1시 응답을 한 번 더 처리하면 두 번째 진입은 이미 확인한 것으로 나온다. 결과는 `review → review → repeat`다.
- 정오 이후 변경을 제거한 가상 기록 `withoutReturn`에서는 최초 진입이 계속됐다. 결과는 `review → repeat → repeat`다. 금액만으로 두 사례를 구분할 수 없다.

## 판매자와 비서를 따로 실행하기

Bash에서 빈 폴더에 파일을 만든다. 예시 파일명과 같은 파일이 이미 있다면 새 폴더에서 시작한다. 기기 설정과 처리 상태는 기기에 남긴다. 상품·지점 키와 가격 이력은 공개 가능한 자료만 사용한다.

```sh
umask 077
node tools/offerwatch_catch_share.cjs sample > merchant.json
node tools/offerwatch_catch_share.cjs policy > private-watch.json
node tools/offerwatch_catch_share.cjs publish 178680 < merchant.json > noon.json
node tools/offerwatch_catch_share.cjs publish 178740 < merchant.json > next.json
node tools/offerwatch_catch_share.cjs check 178680 private-watch.json < noon.json > private-first.json
node tools/offerwatch_catch_share.cjs check 178740 private-watch.json private-first.json < next.json > private-second.json
node tools/offerwatch_catch_share.cjs check 178740 private-watch.json private-second.json < next.json
```

마지막 출력의 `proposal.action`은 `repeat`다. 판매자는 `noon.json`과 `next.json`만 공개한다. 기기 전용 파일 이름은 `private-`으로 시작한다. 한도와 읽은 시각이 들어가는 기기 출력은 외부로 보내지 않는다. 첫 호출 이후에는 이전에 검토를 마친 상태를 반드시 넘긴다. 예제에서는 모든 검토가 성공했다고 가정한다.

## 내 상품 한 묶음으로 바꾸기

1. `merchant.json`의 `scope`는 판매자·통화·단위·지역·수량·배송 조건을 식별하는 키다. `start`는 기준 시각이다. 예제의 분 시계는 2025년 1월 1일 00시 UTC부터 경과한 정수 분이다. 한도와 총액은 리터당 0.1호주센트다. 원화로 바꾸면 같은 조건의 배송비 포함 원 단위 정수를 쓰고 범위 키도 바꾼다.
2. `items`에는 기준 시각에 유효한 [상품 키, 총액] 쌍을 상품 키의 ASCII 오름차순으로 넣는다. 키는 영문·숫자와 점, 밑줄, 콜론, 하이픈 조합으로 최대 96자다. 총액은 0 이상 1조 이하 정수다. 음수 요금과 소수는 이 예제에서 받지 않는다.
3. `edits`는 [변경 분, 0부터 세는 상품 순번, 새 총액]이다. 변경 시각과 상품 순번 순으로 정렬하고 같은 금액의 재저장은 제거한다. 같은 상품이 같은 분에 두 번 바뀌거나 이력이 누락되거나 중간에 품절되면 구간을 다시 정한다. 예제에서는 지정한 시각 이후 행은 계산에 사용하지 않는다.
4. `private-watch.json`은 같은 범위의 한 상품을 지정한다. `id`는 키, `limit`은 기기 한도, `since`는 등록 시각, `active`는 동의 여부다. 한도나 등록이 바뀌면 그 시점부터 새 감시로 시작한다. 철회된 감시를 이전 상태로 다시 활성화하지 않는다.
5. 입력은 각 4,000,000바이트 이내의 UTF-8 JSON이다. 최대 상품 2만 개, 변경 50만 행이고, 명령행에서는 바이트 한도가 먼저 적용될 수 있다. 기준판이 180분보다 짧으면 공개할 수 없다. 회귀 테스트로 사용한 환경은 Node.js 24다.

## 사용할 때 지켜야 할 한계

`review`는 검토 후보, `quiet`는 해당하는 새 가격 없음, `repeat`는 이전에 다룬 기회, `withdrawn`은 철회다. 공개 시각과 판단 시각이 다르면 입력을 거부한다. `until`은 가격이 그대로일 때 진입 180분 뒤의 만료 시각이다. 실제 행사가 먼저 끝나면 더 이른 기한이 우선이다.

사용자가 실제로 보거나 구매했음을 확인하는 기능은 없다. 판매자가 공백 없는 정직한 이력과 최신 가격을 준다고 가정한다. 기준판 지문은 같은 기준판인지 비교하며 판매자를 인증하지 않는다. 같은 분 안의 변경, 시계 오차, 발행 지연, 가격 정정, 개인 할인과 여러 프로세스의 동시 쓰기는 별도로 다뤄야 한다. 상태 파일을 잃거나 실제 표시 직전에 중단되면 중복이나 누락이 생길 수 있다. 실제 연동 전에 동의, 재고, 결제 직전 총액, 마감과 수신을 분리해 무발송으로 먼저 검증한다.

자료는 [Queensland Treasury, Fuel price reporting 2025](https://www.data.qld.gov.au/dataset/fuel-price-reporting-2025), State of Queensland의 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 기록에서 지점 61477083의 일부를 뽑아 분 단위로 변환했다. 비교용 가상 기록에서는 두 행을 제거했다.
