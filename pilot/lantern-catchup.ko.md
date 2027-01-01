# 에이전트가 꺼진 사이에 가격이 바뀌었다면

먼저 [화면 실험](../docs/lantern-catchup.ko.html)을 열고 ‘저장 중 종료’와 ‘검증 자료도 누락’을 차례로 눌러 보세요. 앞의 경우에는 다시 확인할 상품이 남습니다. 뒤의 경우에는 1차에서 목록이 맞는 것처럼 보여도 할인 두 건이 보이지 않습니다. 상단에서 ‘2차 · 별도 API로 대조’를 선택하고 같은 사례의 화면과 추가 요청을 비교하세요.

## 판매자가 준비할 파일

폴더를 푼 곳에서 Python 3.10 이상과 SQLite가 포함된 표준 라이브러리만 사용합니다. 네트워크·설치·계정은 필요 없습니다. 예제 시간은 고정된 초 단위입니다. 재실습에는 새 폴더를 사용하세요.

```sh
python3 -I -B tools/lantern_catchup_local.py export --shop demo --end 3 --stamp 1800000000 --approved --directory public-demo examples/lantern/catchup-baseline.csv examples/lantern/catchup-open.csv examples/lantern/catchup-middle.csv examples/lantern/catchup-current.csv
```

- [기준 목록](../examples/lantern/catchup-baseline.csv)부터 [현재 목록](../examples/lantern/catchup-current.csv)까지 연속된 원화 할인 목록을 넣습니다. 열은 id,sku,krw입니다. 고유한 양의 정수 ID와 고유한 영문·숫자 코드, 양의 정수 금액을 사용합니다. 예제는 0~3판입니다. 한 판 최대 1만 행, 2~33개 파일, 한 파일 200만 바이트까지 읽습니다.
- public-demo에 전체 목록 current.json과 최근 변경 recent.json 두 개가 생깁니다. 중간에 변했다가 돌아온 CUP도 포함해 변경은 네 줄입니다. LAMP 제거는 판매 종료를 증명하지 않습니다. 예제 ZIP의 sample과 비교할 수 있습니다.
- 승인한 공개 가격만 사용하세요. 누락된 판, 지점·통화·상품 번호 재사용, 부분 내보내기가 있으면 중단합니다. 도구는 입력 파일의 연속성이나 승인 권한을 확인하지 못합니다. 실제 연동 시 판매자가 전체와 변경을 같은 판으로 고정하고, 별도 원장과 대조한 뒤 신뢰할 수 있는 경로로 제공해야 합니다. 검증용 지문은 출처를 인증하지 않습니다.

## 판매 전 별도 자료로 대조하기

같은 시점의 같은 지점에서, 독립적으로 확보한 현재 할인 목록이 있다면 위 export에 `--ledger verified.csv`를 추가하세요. 열은 똑같이 맞추고 행 순서는 달라도 됩니다. 항목이나 단가가 다르면 새 폴더를 만들기 전에 멈춥니다. 두 파일을 같은 원본에서 복제하면 그 원본의 오류는 검출하지 못합니다. 이 실습은 공지 생성을 중단합니다. 화면의 두 번째 실험은 이미 배포한 잘못된 변경 행에 올바른 개수와 지문만 실어도 복구되는지를 다룹니다.

## 개인 기기에서 재개하기

```sh
python3 -I -B tools/lantern_catchup_local.py enroll --shop demo --end 0 --db local.sqlite examples/lantern/catchup-baseline.csv
python3 -I -B tools/lantern_catchup_local.py resume --shop demo --now 1800000003 --age 15 --db local.sqlite --directory public-demo --watches examples/lantern/catchup-watches.csv
python3 -I -B tools/lantern_catchup_local.py pending --shop demo --db local.sqlite --watches examples/lantern/catchup-watches.csv
```

등록은 초기 상태만 저장합니다. 새로 관심 등록한 상품은 그 시점에 별도로 확인하세요. [관심 목록](../examples/lantern/catchup-watches.csv)과 local.sqlite는 비공개로 관리합니다. 변경 세 판을 한 번에 따라잡고 재시작해도 TEA 97,500원 한 건만 재확인 대상으로 남습니다. 이 목록에는 인상도 들어갈 수 있습니다. 같은 판을 다시 저장하려면 거부되므로 미완료 조회에는 pending을 사용하세요.

공지가 없거나 손상됐거나 허용 시간 15초를 넘으면 최신 전체 목록을 검사합니다. 간격이 보존 범위를 넘거나 개수·지문이 맞지 않아도 마찬가지입니다. 전체 목록마저 오래됐거나 저장된 판보다 새롭지 않으면 저장을 중단합니다. 기기에서 새 공지가 있는지 확인할 때는 독립적인 최신 판 확인이 필요합니다.

## 확인한 한 건만 정리하기

배송비·수량·옵션·지역·쿠폰·재고·행사 종료와 관심 철회를 다시 확인하세요. 아래에서는 TEA 확인을 마쳤다고 가정합니다.

```sh
python3 -I -B tools/lantern_catchup_local.py ack --shop demo --end 3 --db local.sqlite --id 21 --sku TEA --krw 97500
python3 -I -B tools/lantern_catchup_local.py pending --shop demo --db local.sqlite --watches examples/lantern/catchup-watches.csv
```

판과 내용이 모두 일치할 때만 해당 항목을 지웁니다. 마지막 결과는 빈 배열입니다. 철회한 관심은 즉시 처리 중단하고 보류 항목도 폐기하세요. pending의 필터링만으로는 저장된 항목을 삭제하지 않습니다. 도구는 상품 조회·구매·알림 전송을 하지 않습니다. 실제 발송에 연결한다면 중복 발송 방지와 수신 확인이 따로 필요합니다.
