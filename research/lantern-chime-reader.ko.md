# 취소한 가격 확인 일정이 되살아나는 조건

2026년 12월 28일 한국 시각 · [실험 계획](lantern-chime-reader-plan.ko.md) · [원장](../results/lantern-chime-reader.json) · [실제 판독 호출](../optional/lantern_chime_reader.mjs) · [검산기](../optional/lantern_chime_reader.py) · [호스트 대조 검사](../tests/test_lantern_chime_reader.py)

**매장의 취소 공지를 받으면 실행할 예약은 지우고, 그 취소의 순번은 보관해야 한다.** 취소와 과거 확정 공지가 뒤섞인 순서 264개에서 취소 상태까지 지우면 198개 순서에서 예약이 되살아났다. 순번과 취소 상태를 보관하면 264개 모두 취소로 끝났다. 가능한 도착 순서를 열거한 수치다. 실제 통신에서 취소가 실패할 확률은 측정하지 않았다.

## 실제 두 판독기가 읽은 값

공식 npm 패키지 [node-ical](https://github.com/jens-maus/node-ical) 0.28.0의 `sync.parseICS`와 [ical.js](https://github.com/kewisch/ical.js) 2.2.1의 `parse`, `Component.getAllSubcomponents`, `Event`를 호출했다. Node.js 24.19.0 환경에서 프로세스 시간대를 UTC, 서울, 뉴욕으로 바꾸어 반복했다. 필드·순서와 시각을 UTC로 정규화한 결과가 세 시간대에서 일치했다.

한 상품의 한 행사에 동일한 UID를 부여했다. 2030년 5월 12일 UTC 06:00 예정인 1판을 05:30으로 변경하고 05:45로 다시 수정했다. 4판에서 마지막 확인 시각을 유지하고 취소했다. 모두 생성 시각을 05:00:00 한 초에 맞춘 합성 공지다. 단건은 [판매자 코드](../tools/lantern_chime.py)의 출력과 바이트 단위로 일치한다. 미래 가격·개인 정보·알람·참석자·자동 등록 지시는 없다.

- **매번 한 건을 별도 파일로 수신**. 두 판독기 모두 매번 그 파일의 UID, SEQUENCE, DTSTAMP, DTSTART, STATUS, SUMMARY를 읽었다. 앞서 받은 최신판은 이후 별도 호출을 할 때 자동으로 반영되지 않았다.
- **여러 판을 한 파일로 합친 추가 대조**. node-ical은 서로 다른 순번 중 가장 높은 한 판을 UID 키에 남겼다. ical.js에서 모든 VEVENT를 요청하면 최신판을 포함한 전체가 입력 순서대로 나왔다. 라이브러리의 반환 형태가 다르므로 호스트가 직접 확인할 입력도 달라진다. 매장이 이 묶음을 발행해야 한다는 의미는 없다.

[RFC 5545의 SEQUENCE](https://datatracker.ietf.org/doc/html/rfc5545#section-3.8.7.4)는 판을 구분하고 [STATUS](https://datatracker.ietf.org/doc/html/rfc5545#section-3.8.1.11)는 취소를 나타낸다. 이번 입력은 [이벤트 정의](https://datatracker.ietf.org/doc/html/rfc5545#section-3.6.1)에 따라 별도 종료 시각을 두지 않은 단일 확인 시점이다. 두 리더 모두 이때 종료 시각을 시작과 같게 반환했다. 할인 종료 시각은 알 수 없다.

## 단건 수신 후 어떤 상태가 남는가

1~3판을 모두 받는 확정과 1~4판을 모두 받는 취소를 별도로 구성했다. 각 집합에서 매 판을 한 번씩 받는 모든 순열과 한 판만 추가 복제한 모든 고유 순열을 사용했다. 확정은 6+36개 순서, 취소는 24+240개 순서다. 한 시간대의 판독기 하나당 단건 1,458개와 묶음 306개를 읽었다. 아래는 단건 판독이 끝난 뒤 **마지막 예약 상태가 맞는 순서 수**다.

| 호스트 동작 | 확정 42개 | 취소 264개 |
|---|---:|---:|
| 매번 마지막 도착으로 교체 | 14 | 66 |
| DTSTAMP가 더 늦을 때만 교체 | 14 | 66 |
| 높은 순번을 쓰되 취소와 함께 순번도 삭제 | 42 | 66 |
| 높은 순번과 취소 상태 유지 | 42 | 264 |

시각만 쓰면 같은 초의 첫 입력에 머물러서 생긴 결과다. 마지막 도착을 쓰는 방식과 개수는 같아도 맞는 사례가 다르다. 첫 판부터 순서대로 1→2→3→4를 받은 경우 마지막 도착으로는 취소가 남지만 시각만 쓰면 1판이 남는다. 역순은 반대다. 최종 상태가 맞아도 중간에 과거판으로 돌아갈 수 있다. 지금까지 본 순번보다 낮은 판이 한 번이라도 온 경우는 확정 38개, 취소 259개였다.

3판의 순번과 시각을 그대로 쓰면서 취소로 바꾼 X판도 추가로 시험했다. 단일 묶음에서 node-ical은 3→X일 때 취소, X→3일 때 확정을 남겼다. ical.js는 두 판을 모두 반환했다. 별도 파일을 받은 호스트는 양쪽 순서에서 모두 충돌을 감지해 보류했다. 한 번 합친 뒤 한 판만 남은 자료로는 이 충돌을 재구성하기 어렵다. 마지막 취소 자체가 누락된 1→2→3은 정상 확정과 입력이 동일하다. 최신 원본을 다시 확인할 수 있어야 한다.

## 추가 관측에서 취소가 두 번 나타난 이유

판독 후 [node-ical의 기간 조회 함수](https://github.com/jens-maus/node-ical#readme) `expandRecurringEvent`도 호출했다. 입력은 05:45:00 확정판 하나 또는 취소판 하나다. 각각을 따로 읽었다. UTC 기준으로 05:44부터 05:45까지, 다시 05:45부터 05:46까지 요청하니 **확정판도 취소판도 두 구간에 각각 한 번씩** 나왔다. 첫 구간의 끝을 1ms 앞당기거나 둘째 구간의 시작을 1ms 늦추면 해당 구간에서 나오지 않았다. 세 시간대 설정에서 같았다.

기간 조회 결과를 곧바로 큐에 옮기면 두 번 예약하거나 취소 대상을 다시 예약할 수 있다. 먼저 매장·UID에 연결된 순번과 취소를 판정하고 다음으로 시작 이상, 끝 미만의 한 구간에만 배정한다. 마지막 조회 직전에 활성 상태와 사용자 권한을 다시 확인한다. 이 실험은 개인 달력에 일정을 쓰거나 기기에 알림을 보내지 않았다.

## 재현

첫 두 명령은 외부 연결이나 별도 npm 의존성이 필요 없다. 각 원장 행에는 묶음에서 node-ical과 ical.js가 반환한 판의 순서, 별도 파일에서 각각 읽은 판의 순서가 차례대로 들어 있다. 단건 내용을 바탕으로 공지별 필드 사전과 대조한다.

```sh
python3 -B -m optional.lantern_chime_reader
python3 -B -m unittest tests.test_lantern_chime_reader
```

직접 재측정하려면 같은 Node.js 버전에서 아래 명령으로 연구용 폴더에만 의존성을 준비한다. 첫 명령은 공식 npm 연결이 필요하다. 판독과 검산은 로컬에서 진행한다. 패키지 6개의 설치 파일 지문, npm 보관본 무결성 값, 측정용 스크립트와 입력 지문을 대조한다.

```sh
npm install --ignore-scripts --no-fund --no-audit --save-exact --prefix artifacts/lantern-chime-reader --cache artifacts/lantern-chime-reader/cache --registry=https://registry.npmjs.org node-ical@0.28.0 ical.js@2.2.1 rrule-temporal@2.3.2 temporal-polyfill@1.0.9 temporal-spec@1.0.1 temporal-utils@1.0.5
python3 -B -m optional.lantern_chime_reader --replay
```
