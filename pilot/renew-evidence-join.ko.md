# Android 알림 전송 기록을 화면 실험에 붙이기

**승인된 기기의 작업 폴더 안에서만 실행하세요.** 이 도구는 기존 JSON의 마지막 칸 `transport`에 확인된 전송 기록만 붙입니다. Firebase에 접속하거나 메시지를 보내지 않습니다. Python 3 표준 라이브러리만 사용합니다. 설치 ID와 메시지 ID가 있는 두 CSV는 웹 화면에 넣지 마세요. 결과 JSON에도 시험 번호·금액·시각이 남으므로 외부에는 검토한 합계만 공유하세요.

## 계정 없이 먼저 해 보기

압축을 풀고 스크립트가 있는 폴더에서 다음 명령을 실행하세요. 합성 자료 검사가 끝나면 `ok`가 출력됩니다.

```sh
python3 catch_renew_evidence_join.py --self-test
```

별도의 빈 시험 폴더에 다음 예문을 파일명대로 저장하고 압축을 푼 폴더의 스크립트들을 복사하세요. 원래 예제 파일은 그대로 보관하세요.

**fcm.csv**에는 첫째 앱의 기기 도착이 두 번, 둘째 앱의 서버 접수가 한 번 있습니다. 두 앱에서 메시지 ID와 설치 ID가 같다고 가정합니다.

```csv
project_number,app_name,sdk_platform,message_id,instance_id,event
112233,com.test.one,ANDROID,0:abc,install-x,MESSAGE_DELIVERED
112233,com.test.one,ANDROID,0:abc,install-x,MESSAGE_DELIVERED
112233,com.test.two,ANDROID,0:abc,install-x,MESSAGE_ACCEPTED
```

**map.csv**는 승인된 시험 발송대장입니다. 셋째 시도에는 대응하는 FCM 기록이 없습니다.

```csv
run,id,attempt,project_number,app_name,sdk_platform,message_id,instance_id
PILOT001,UNIT0001,SEND0001,112233,com.test.one,ANDROID,0:abc,install-x
PILOT001,UNIT0002,SEND0002,112233,com.test.two,ANDROID,0:abc,install-x
PILOT001,UNIT0002,SEND0003,112233,com.test.two,ANDROID,0:def,install-x
```

**evidence.json**에는 등록마다 한 줄을 미리 준비합니다. 각 행은 등록 번호, 장바구니 검산, 화면 시계 오차 한계(ms), 관찰 표본, 빈 전송 목록 순입니다. 검산값은 미확인 `null`, 거절 `false`, 승인 `[ms,합계]` 중 하나입니다. 확인과 화면이 같은 기기 시계를 쓰면 `[ms,합계,"DEVICE"]`도 가능합니다.

이 변환 도구는 **원본 프레임 `[t,value]`의 목록만** 받습니다. 요약된 관찰 자료는 지원하지 않습니다. `t`는 시험 시작 기준 밀리초이고 `value`는 확인한 금액, 화면이 비었으면 `0`, 판독할 수 없으면 `null`, 다른 상품이면 `-1`입니다. 표본이 전혀 없으면 빈 목록 `[]`을 씁니다.

```json
[1,"PILOT001",[
  ["UNIT0001",null,0,[],[]],
  ["UNIT0002",null,0,[],[]]
]]
```

**store.json**은 독립 채점 때만 사용합니다. 등록 번호와 회차가 시험 전에 정한 명단과 일치하는지 확인하세요. 변환 도구는 매장 명단을 읽지 않습니다.

```json
[1,"PILOT001",[
  ["UNIT0001","A",2000,null,98000],
  ["UNIT0002","B",2000,null,98000]
]]
```

아래 명령은 새 파일 `linked.json`을 만듭니다. 출력 경로를 입력 파일과 다르게 지정하고, 변환이 성공했을 때만 같은 폴더의 Node.js 채점기를 실행하세요.

```sh
python3 catch_renew_evidence_join.py fcm.csv map.csv evidence.json > linked.json &&
node offerwatch_renew_evidence.cjs store.json linked.json
```

결과에서 A의 `stages.delivered`와 B의 `stages.accepted`는 각각 1입니다. 각 방법의 `attempts`도 1입니다. 첫째 시도의 중복 도착은 한 번만 남고, 관측되지 않은 접수나 셋째 시도는 만들어지지 않습니다. 두 화면 모두 표본이 없어 `u`가 각각 1입니다. `map.csv`에 첫 데이터 행을 한 번 더 넣거나 둘째 앱에 대응하는 행을 지우면 변환은 종료 코드 2로 중단됩니다. 이때 표준출력은 비어 있고 표준오류에는 고정 문구만 나옵니다.

## 기존 BigQuery 내보내기가 있는 팀

아래 GoogleSQL은 **동의한 시험 전용 프로젝트**의 [FCM 내보내기](https://firebase.google.com/docs/cloud-messaging/understand-delivery)에서 앞의 여섯 열을 만드는 예입니다. 도구는 SQL을 실행하지 않습니다. 기존 승인 환경에서 프로젝트 이름과 TIMESTAMP 매개변수 두 개를 지정하세요. 운영 고객이 섞인 테이블의 전체 기록을 추출하지 마세요.

```sql
SELECT project_number, app_name, sdk_platform, message_id, instance_id, event
FROM `TEST_PROJECT.firebase_messaging.data`
WHERE _PARTITIONTIME >= @first_load_day_utc
  AND _PARTITIONTIME < @after_last_load_day_utc
  AND event IN ('MESSAGE_ACCEPTED', 'MESSAGE_DELIVERED')
```

- `_PARTITIONTIME`은 UTC 적재일입니다. 일 단위 지연과 자정을 고려하세요. 이 변환은 시각을 추정하지 않습니다. FCM 서버 접수와 앱 SDK 도착만 구분하며 화면 표시·철회·사람의 열람은 별도 관찰이 필요합니다. 내보내기 설정이 꺼져 있거나 수집이 늦으면 도착 여부를 알 수 없습니다.
- 입력은 각 4 MiB 이하의 UTF-8 일반 파일이며 출력도 4 MiB 이하입니다. CSV는 예시와 같은 헤더와 열 순서를 사용합니다. 이 시험은 양의 프로젝트 번호, Android 패키지명, `ANDROID`, 공백과 큰따옴표가 없는 인쇄 가능한 ASCII 메시지·설치 ID(각각 1~512자)를 받습니다. ID를 잘라내거나 시각·가격으로 짐작해 맞추지 마세요.
- 매핑은 다섯 열 전체와 시도 번호가 일대일로 확인된 발송만 포함합니다. `run`, `id`, `attempt`에는 각각 독립적으로 만든 영문 대문자·숫자 8~24자 시험 번호를 쓰세요. 토큰·고객 번호·원문 ID는 사용하지 마세요. 같은 등록의 재시도에는 새 시도 번호가 필요합니다. FCM 행의 매핑 누락, 중복 매핑, 회차 불일치, 미등록 번호, 이미 채워진 전송 목록은 모두 중단 사유입니다.
- 전송 기록이 없는 등록도 명단에 남겨 두세요. 같은 시도에 접수·도착 둘 다 관찰되면 둘 다 보존합니다. 순서는 시간 순서로 해석하지 마세요. 전송 단계별 수는 기록을 관측한 범위에만 해당합니다. 시험이 끝나면 승인된 보관 일정에 맞춰 작업 사본과 대응표를 정리하세요.
