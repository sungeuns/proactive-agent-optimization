# 판매자 예고로 비서의 첫 알림을 예약해 보기

[60건 비교 화면](../docs/renew-dropstart.ko.html)에서 취소된 할인을 고른 뒤, 예정 총액을 믿었을 때와 복귀 후 확인했을 때를 비교한다. 화면은 로컬 HTML 하나로 열 수 있다. 아래 실습에는 Node.js 24.19가 필요하고 비용 계산은 Python 3.12 이상으로 확인했다.

## 1. 알림과 재확인

쓰기 가능한 개인 폴더에 OfferWatch-DropStart.zip을 풀고 그 안에서 실행한다. 저장소에서는 DropStart.cjs 대신 `tools/offerwatch_renew_dropstart_watch.cjs`를 쓴다.

```sh
node DropStart.cjs demo
```

가상 시계로 네 가지 결정을 재생한다. 사용자가 별도로 허용한 약속은 시작 직후 105,000원 알림 한 번, 기본 동작은 연결 복구 후 카트에서 확인한 105,000원 한 번이다. 새로운 판에서 110,001원으로 오르거나 사용자가 관심을 거두면 알리지 않는다. 실습 파일은 끝날 때 지운다.

## 2. 실제 시계에 맞춰 한 건 예약

아래 명령을 한 번에 복사한다. 고객 계정이나 실서비스를 사용하지 않는다. 비서가 보는 기준은 비회원 한 명의 가상 상품 OW-D 한 개, 배송·세금·쿠폰이 없는 원화 결제 총액이다.

```sh
printf '%s\n' '{"cap":110000}' | node DropStart.cjs enroll watch.db
node -e 'const open=Date.now()+5000;console.log(JSON.stringify({scope:"OW-D/1/guest/KRW",version:1,open,close:open+20000,total:105000,stock:1,fixed:true}))' | node DropStart.cjs publish > offer.json
node DropStart.cjs remember watch.db --accept-local-promise < offer.json
node DropStart.cjs wait watch.db
node DropStart.cjs alarm watch.db
node DropStart.cjs retire watch.db
```

- publish는 같은 사실을 두 형식으로 쓴다. json은 조건 객체, html은 두 time 요소와 총액·재고·조건 유지 여부를 담은 작은 조각이다. 공개 사이트에 업로드하지 않는다. 비서가 받는 자료에는 예산이 없다.
- remember는 양식 두 개를 대조한다. json 객체 하나 또는 위 도구가 만든 html 조각만 넣어도 된다. 다른 페이지를 가져와 임의로 실행하지 않는다. 등록과 수신 모두 시작 전이어야 한다. 시작·종료는 같은 시계의 Unix 밀리초이고 시작은 포함, 종료는 제외한다. 한 번에 한 매장·한 상품·한 행사만 다룬다.
- **기본값은 약속을 신뢰하지 않는다.** 위 명령의 선택 항목은 이 로컬 실습에서만 사용한다. 고정 여부를 판매자가 잘못 표시하면 틀린 금액이 나갈 수 있다. 조건 변경이 가능한 경우에는 fixed를 false로 보내고 새 카트를 확인한다. 외부 발행자를 인증하거나 재고를 확보하는 기능은 없다.
- wait는 내 기기에서 기다렸다가 시작 20ms 뒤부터 한 번 평가한다. 강제 종료했다면 같은 명령으로 다시 연다. 컴퓨터가 꺼지면 표시할 수 없다. 새로 시작한 이후에는 이미 마감된 금액을 내보내지 않는다. alarm은 지금 한 번만 평가한다. timer로 다음 평가 시각을 볼 수 있다.
- 알림 결과가 alert이고 현재 시각이 until보다 이를 때만 금액을 사용한다. 이 예제는 표준 출력에 응답을 쓰고, 운영체제의 알림을 발송하지 않는다. 출력 전에 SQLite에 사용을 표시한다. 기록 직후 프로세스가 죽으면 알림을 잃을 수 있다. 액션을 한 번만 예약하는 것과 사람이 실제로 읽는 것은 다르다.
- 더 높은 version으로 시작과 종료가 같은 행사를 시작 전에 갱신할 수 있다. withdraw는 현재 예고를 보류한다. retire는 등록 내용을 비우고 영구 종료한다. 새 동의에는 새 파일을 만든다. 따로 만든 offer.json은 지우지 않는다.

### 변경 가능한 예고만 받았을 때

새 파일명으로 등록부터 다시 진행하고 remember의 선택 항목을 뺀다. 행사 중에 로컬 시험용 카트가 110,000원을 확인했다고 가정하면 아래처럼 한 번 평가한다. 이미 종료한 파일에서는 retired가 맞는 결과다.

```sh
node -e 'const at=Date.now();console.log(JSON.stringify({version:1,at,end:at,status:201,amount:110000}))' | node DropStart.cjs cart watch.db
```

측정 코드에서 at은 매장이 조건을 고정한 시각, end는 검산을 마친 시각이다. 판이 과거거나 완료 뒤 250ms 이상 지나면 사용하지 않는다. 품절은 status 400과 amount null로 전달한다. 실제 연동 전에는 한 시계로 맞출 수 있는지, 수수료·품절을 포함한 모든 변경을 관리할 수 있는지와 발행자·카트 출처를 별도 검증해야 한다.

## 3. 약속이 틀릴 때의 비용

```sh
python3 -I Risk.py < paired.csv
python3 -I Risk.py --all < paired.csv
```

파일에는 60건의 실험 결과가 쌍으로 들어 있다. 직접 만든 CSV를 사용한다면 동일한 기회에서 두 방법을 모두 검증한 행만 넣는다. 1~80행의 작은 표본용이며 개인 식별자와 구매 이력이 필요 없다.

| 열 | 의미 |
| --- | --- |
| fixed | 판매자가 유효 조건을 유지한다고 표시하면 1 |
| changed | 나중에 실제 조건이 예고와 달랐으면 1 |
| wait | 복구 시점까지 기다렸을 때 결과 |
| early | 미리 알릴 수 있게 했을 때 결과 |

결과는 valid(적중), wrong(오안내), missed(놓침), quiet(불필요한 알림 없음) 중 하나다. 첫 세 쌍의 숫자는 각각 성공과 오류 건수다. falseTags는 바뀐 행사에 잘못된 약속을 추가하고 lostTags는 유지된 행사에서 약속을 제거한다. 비용 계수 0·1·2·5·10은 오안내 1건의 손실을 몇 번의 성공과 같게 볼지에 대한 가정이다. 요약의 min, sum, max는 불리한 조합·조합 평균·유리한 조합에서 각각 기다릴 때보다 이득이 사라지는 최초 개수다. null이면 시험 범위에서 이득이 사라지지 않았다. --all의 sum은 같은 조건의 모든 조합에서 나온 이익의 합이며 ways로 나누면 평균이다. 실제 오류 발생 확률이나 수익을 예측하지 않는다.
