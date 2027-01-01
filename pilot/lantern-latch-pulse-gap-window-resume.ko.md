# 꺼져 있던 비서가 새 할인을 한 번만 확인하는 실습

Linux의 개인 폴더에 OfferWatch-Resume.zip을 풀고 안쪽 OfferWatch-Resume 폴더에서 실행하세요. Python 3.11 이상과 SQLite, 교체 없는 파일 생성을 지원하는 로컬 파일 시스템이 필요합니다. 패키지 설치, 네트워크, 실제 화면 표시, 주문은 없습니다.

```sh
python3 -I -B -S OfferWatch-Resume.pyz demo
python3 -I -B -S OfferWatch-Resume.pyz --help
```

첫 명령은 임시 폴더와 모의 시계에서 99,000원 → 102,000원 → 99,000원을 재생합니다. 한도 10만 원을 다시 만족한 시각이 2,000ms입니다. 메모리 기록 1회 뒤 재시도는 empty이며 철회로 끝납니다. accepted는 예제 함수의 수락만 뜻합니다.

## 실제 시계와 별도 프로세스 사용하기

예제 CSV만 사용하세요. 빈 작업 폴더에 압축을 새로 풀고 아래 블록을 한 번에 실행합니다. 이미 있는 DB는 덮어쓰지 않습니다. 실제 시계에서 공개 후 1.37초 안에 검토가 끝나야 pending을 볼 수 있습니다. 바쁜 기기에서 expired가 나오는 것은 안전하게 만료된 결과입니다.

```sh
set -eu
umask 077
resume_watch() { python3 -I -B -S OfferWatch-Resume.pyz "$@"; }
watch_time_ms() { python3 -I -B -S -c 'import time; print(time.time_ns() // 1000000)'; }
epoch=$(watch_time_ms)
resume_watch enroll watch.db shop "$epoch" catalog.csv private.csv 5
sleep 2.1
at=$(watch_time_ms)
resume_watch publish shop "$epoch" catalog.csv applied.csv 5 0 "$at" "$((at+5000))" "$((at+12000))" > seller.json
pin=$(python3 -I -B -S -c 'import hashlib; print(hashlib.sha256(open("seller.json","rb").read()).hexdigest())')
resume_watch receive watch.db "$pin" < seller.json
resume_watch status watch.db
resume_watch withdraw watch.db
resume_watch status watch.db
```

여기서는 판매자와 비서가 같은 신뢰 폴더에 있고 판매자가 직접 만든 원본에서 먼저 지문을 얻습니다. 실제 연결에서는 호스트가 신뢰하는 별도 경로로 **최신** 응답의 지문과 발행자를 확인해야 합니다. 수신한 외부 파일을 그대로 해시해 신뢰하면 위조나 누락을 알 수 없습니다. 공개 응답은 정렬된 키와 공백 없는 ASCII JSON이며 끝에 줄바꿈을 추가하면 거부됩니다. hold와 종료 코드 2가 나오면 오류를 확인하세요. 이전 기록으로 발송하지 마세요.

## 판매자와 비서의 경계

- 판매자는 catalog.csv에서 SKU 순서와 공개 가격 범위를 고정합니다. applied.csv에는 각 상품 최초의 0ms 가격과 이후 **실제로 적용된** 모든 가격을 기록합니다. 이 시간은 7일 시리즈 시작 이후의 밀리초입니다. 예약 시각을 넣지 마세요. KRW 비회원 1개 배송 포함 총액이며 계속 재고가 있어야 합니다. 100개 상품, CSV당 8 MiB와 15만 행까지입니다.
- publish의 마지막 네 값은 묶음 번호, 관측 시각, 총액 보장 종료, 행사 종료입니다. 번호는 0부터입니다. CSV 밖 시각은 유닉스 밀리초입니다. 보장은 최장 5초이고 업체가 실제로 지켜야 합니다. 폭 1, 5, 10, 20, 100을 지원하며 작은 목록은 한 묶음으로 합칩니다. 소수 상품은 관심 품목을 드러낼 수 있습니다.
- 비서만 private.csv의 한 상품과 한도를 읽습니다. revoke_ms는 시작 후 동의 종료까지의 밀리초이며 빈칸은 시리즈 종료를 뜻합니다. DB와 상태 출력은 기기 밖으로 공유하지 마세요. 동의 종료 뒤 정상적인 상태 조회, 검토나 전달 시도에서 개인 상태를 만료 표시로 바꿉니다. 프로그램이 꺼져 있는 동안에는 자동으로 삭제되지 않습니다. withdraw는 복구할 수 없는 종료 표시만 남깁니다. 백업과 기존 출력 파일까지 지우지는 않습니다.
- 등록 시점까지의 할인, 3시간 이상 지난 진입, 종료된 가격은 제외합니다. 같은 진입의 총액 보장은 다시 받을 수 있지만, 이미 알려진 행사 종료를 뒤로 미룰 수 없습니다. 저장 후 프로세스가 바뀌어도 같은 경로를 여세요. DB 복원이나 복제, 기기 간 중복, 시계 오류, 유실된 수정 이력, 가격 보장 위반은 다루지 않습니다.

## 호스트가 직접 통합하는 경우

신뢰한 ZIP 안의 pyz를 Python 모듈 경로에 추가하면 같은 라이브러리를 쓸 수 있습니다. 이 예제의 함수는 직접 호출해야 동작합니다. 외부 발송 기능은 포함되지 않습니다.

```python
import sys
sys.path.insert(0, "OfferWatch-Resume.pyz")
from tools import lantern_latch_pulse_gap_window_resume as resume

def examine(db, raw, trusted_pin, read_guest_cart, still_allowed, submit):
    state = resume.receive(db, raw, trusted_pin)
    if not state["pending"]:
        return state
    quote = read_guest_cart(state["pending"]["sku"])
    return resume.deliver(db, quote, submit, allowed=lambda: still_allowed(trusted_pin))
```

호스트는 최신 지문과 시계, 권한을 독립적으로 보장합니다. 카트는 관측 직후 새로 읽은 딕셔너리로 at, end, until에 요청 시작, 완료, 보장 종료를 적습니다. sku, stock, unit, fee, total, quantity, currency에 상품 코드, 참, 단가, 배송비, 총액, 1, KRW를 넣습니다. 정확한 합계와 재고가 필요합니다. 시작 후 1,600ms 미만이며 가격 보장, 카트 유효기간, 진입 후 3시간, 동의와 행사 중 가장 이른 만료까지 3,630ms를 초과해 남아야 합니다.

submit은 ((상품 코드, 총액, 진입 시각),)과 제출 마감 밀리초를 받습니다. 마감과 같거나 늦으면 제출하지 마세요. 같은 DB에 재진입하지 않는 짧은 동기 함수만 쓰세요. 호출 전에 시도를 기록합니다. 수락하면 True를 반환합니다. 호출 중 종료, 예외, 거절, 권한 재검사 실패 시 uncertain이 남고 이 기회는 자동 재시도하지 않습니다. 중복을 막는 대신 한 건이 누락될 수 있습니다. 이 상태를 사람의 열람이나 구매로 집계하지 마세요.

## 두 화면 중 한 곳에서만 받기

```sh
python3 -I -B -S OfferWatch-Resume.pyz pair-demo
( set -C; python3 -I -B -S OfferWatch-Resume.pyz pair-example > windows.csv )
python3 -I -B -S OfferWatch-Resume.pyz pair-fit windows.csv
```

새 폴더에서 실행하세요. 이미 windows.csv가 있는 폴더에서는 예제 파일 생성을 중단합니다. 첫 명령은 화면 둘 다 닫힌 상태, 보조 화면만 연결된 상태, 주 화면이 돌아온 상태를 순서대로 시험합니다. unavailable, accepted, empty가 나오고 보조 화면에 해당하는 메모리 기록 한 건만 남습니다. 외부 알림과 주문은 없습니다.

### 판매자가 하락 적용 직후 보낼 묶음 고르기

```sh
python3 -I -B -S OfferWatch-Resume.pyz pair-release catalog.csv applied.csv 5 0 2000
```

이 예제는 화면과 예산을 모르는 판매자 쪽에서 실행합니다. 적용 시각 2,000ms에 0번 그룹을 갱신하라는 결과가 나옵니다. 개인 감시와 무관하게 공개 범위 안의 한도 중 하나라도 넘었다가 그 이하로 내려오면 해당합니다. 같은 시각 같은 그룹은 한 번만 기록합니다. 이 작업은 발송을 예약하지 않습니다.

판매자는 실제로 가격을 적용할 때마다 그 시각까지의 완전한 원장으로 실행합니다. 마지막 세 값은 묶음 폭, 직전까지 처리한 시각(제외), 이번에 적용을 확인한 시각(포함)입니다. 시각은 7일의 시작부터 지난 밀리초입니다. 같은 시각의 모든 변경이 반영된 뒤에만 처리 위치를 옮기세요. 뒤늦게 도착한 과거 기록이나 삭제는 이 목록만으로 알아낼 수 없습니다.

호스트는 각 묶음의 현재 총액과 가격 보장 종료를 확인하고 앞의 publish 명령으로 최신 응답을 만듭니다. 오래된 하락 시각을 새 발행 시각으로 쓰지 마세요. 기기 복귀 때에는 마지막 하락 이후의 전체 가격 변동을 포함해 요약을 새로 만드세요. 이 명령은 파일을 매번 읽는 실험용 구현이므로 대량 원장의 발행 속도를 보장하지 않습니다.

### 내 기기 기록으로 가능 범위 확인하기

마지막 명령은 한 주 동안 한 상품을 지켜본 기록에서 **이미 확인된 유효 기회 중 몇 건에 화면을 쓸 수 있었는지** 계산합니다. 예제 다섯 건 중 주 화면만 쓰면 2건, 보조 화면만 쓰면 3건, 둘 중 한 곳을 쓰면 4건이 가능합니다. 한 건은 양쪽에서 가능하므로 합계에서 한 번 제외합니다. 이 값은 이상적인 상한입니다. 실제 발행이나 장바구니 지연이 길면 줄어듭니다.

- 열 이름은 kind,start_ms,end_ms입니다. 임의의 같은 주 시작을 0으로 두고 604800000까지 정수 밀리초로 적습니다. 시작은 포함하고 종료는 제외합니다. 금액, 계정, 기기 ID는 넣지 않습니다.
- DEAL은 등록과 동의 이후 실제로 한도 안에 들어온 시각과 연속한 기회가 끝난 시각입니다. 같은 기회를 쪼개지 마세요. PRIMARY와 BACKUP은 해당 화면의 권한과 연결이 모두 유지된 구간입니다. 모르는 시간은 비워 두세요. 적어도 DEAL 한 건이 필요합니다.
- 종류마다 시간순으로 쓰고 중복과 겹침을 제거하세요. 같은 화면의 맞닿은 구간만 이어서 계산합니다. 서로 다른 두 화면의 시간을 합치지 않습니다. 필드 따옴표와 공백이 없는 2 MiB 이하의 ASCII CSV를 사용하세요. 최대 50,000행입니다.
- 진입 후 3시간까지 한 화면에서 준비 1,000ms와 표시 여유 3,630ms를 초과하는 시간이 연속해서 필요합니다. 먼저 가능한 화면을 고르고 동시에 가능하면 주 화면을 택합니다. 이 계산에는 미래 가용 시간이 쓰이며 실제 전송 순서를 예측하지 않습니다.
- either는 합집합, added는 주 화면에 더해지는 순증, both는 두 화면 모두에서 가능한 기회입니다. first_backup은 보조 화면이 먼저 가능했던 건수로 순증과 다를 수 있습니다. too_short는 행사 자체가 짧았던 건수로 unreachable에 포함됩니다. possible_95는 기기 상태만으로 기회 95%를 확보할 여지가 있는지 표시합니다. 잘못된 입력은 종료 코드 2로 중단합니다.

### 실제 연동의 경계

신뢰한 Linux 호스트 **한 곳**에서만 watch.db를 엽니다. 각 화면으로 DB를 복사하거나 네트워크 드라이브에 올리지 마세요. 두 기기는 같은 소유자가 따로 허가해야 합니다. 아래 함수는 감시를 등록하고 최신 응답과 실제 카트를 확인한 호스트가 호출할 수 있는 예입니다. 예시 자체는 어떤 전송 경로도 설정하지 않습니다.

```python
from tools import lantern_latch_pulse_gap_window_pair as pair

def handoff(db, quote, trusted_pin, host):
    def ready(role):
        return host.permitted(role) is True and host.online(role) is True

    def submit(role, cards, cutoff):
        return host.submit_if_current(trusted_pin, role, cards, cutoff)

    return pair.deliver(db, quote, pin=trusted_pin,
                        allowed=host.current_and_consented, ready=ready, emit=submit)
```

host.current_and_consented는 판매자의 최신 응답 지문과 현재 감시 동의를 확인합니다. ready는 primary와 backup 순서로 검사하며 권한을 잃은 화면을 제외합니다. 두 번의 검사 사이 화면 상태가 바뀌면 실제 호출 직전에 주 화면부터 다시 고릅니다. 마지막 submit_if_current는 지문, 동의, 개별 화면 권한과 마감을 실제 제출과 한 동작으로 검증해야 합니다. DB 잠금만으로 외부 권한 변경을 막을 수 없습니다. 각 함수는 같은 DB를 다시 열지 않고 짧은 시간 안에 끝나야 합니다.

호출 전 unavailable과 denied는 시도하지 않았다는 뜻입니다. held는 품절이나 금액 불일치입니다. superseded는 관측이 바뀐 경우입니다. 만료된 카트는 다시 읽고, 가격 보장이 지났다면 새 응답을 받아야 합니다. status로 현재 상태부터 확인하세요. route가 비어 있어도 이미 시도가 저장된 경우가 있습니다. uncertain, 예외 또는 응답 분실 뒤에는 다른 화면으로 재전송하지 마세요. 같은 기회의 중복을 막기 위해 한 건을 잃을 수 있습니다. 화면 접근 자체를 철회하려면 해당 기기의 허가를 취소하고, 감시 자체를 철회하려면 withdraw를 사용하세요.

## 가격 보장이 끝난 뒤 놓친 상품만 다시 읽기

비서 호스트가 켜져 있고, 두 화면을 모두 쓸 수 없는 동안에도 가격 공지를 받는 경우에 사용하세요. 사용자가 등록한 상품에 한해 **다시 읽을 기한**을 남깁니다. 이 기록만으로 가격을 표시하거나 결제할 수 없습니다.

```sh
python3 -I -B -S OfferWatch-Resume.pyz recheck-demo
```

예제에서는 99,000원 → 102,000원 → 99,000원이 됩니다. 최초 5초 가격 보장이 끝난 뒤 10ms가 지나 보조 화면이 돌아옵니다. 재요청 결과는 refresh와 consumed입니다. 새 가격표와 새 장바구니가 일치해 보조 화면용 메모리 기록이 한 건 생깁니다. 실제 알림이나 주문은 없습니다.

### 내 가격표로 놓친 기회 계산하기

판매자는 catalog.csv와 applied.csv를 준비합니다. 비서가 사용자의 기기에서 private.csv와 screens.csv를 더해 계산합니다. 예제 화면 기록은 다음 명령으로 받을 수 있습니다. 이미 screens.csv가 있다면 첫 줄은 생략하세요.

```sh
( set -C; python3 -I -B -S OfferWatch-Resume.pyz recheck-screens > screens.csv )
python3 -I -B -S OfferWatch-Resume.pyz recheck-fit catalog.csv applied.csv private.csv screens.csv
```

한 주 시작을 0으로 맞추고 모든 시각을 정수 밀리초로 씁니다. 등록할 때부터 철회할 때까지의 완전한 원장이 있어야 합니다. 화면 기록의 첫 줄은 kind,start_ms,end_ms이며 PRIMARY와 BACKUP만 사용하세요. DEAL은 가격표에서 자동으로 계산합니다. 화면별 허가와 연결이 동시에 유지된 시간만 넣습니다. 모르는 시간은 비워 두고 각 종류를 시간순으로 정렬합니다. 같은 화면의 맞닿은 구간만 이어서 셉니다.

| 출력 | 뜻 | 예제 |
| --- | --- | ---: |
| opportunities | 등록 후 예산 초과에서 예산 이내로 새로 들어온 횟수 | 1 |
| direct | 하락 순간부터 준비와 표시 시간이 확보되는 기회 | 0 |
| possible | 첫 3시간 안에 한 화면에서 시간을 확보할 수 있는 기회 | 1 |
| added | 하락 순간을 놓쳤지만 나중에 시간이 남는 기회 | 1 |
| reads | 매시 30분에 화면을 쓸 수 있어 가격표를 읽는 횟수 | 1 |
| hourly_current | 이 중 직전 관측 금액과 현재가로 찾을 기회 | 0 |
| hourly_history | 같은 시각에 변경 이력까지 알면 찾을 기회 | 1 |
| extra_history | 이력으로 추가 판단할 수 있는 기회 | 1 |

화면 한 곳이 연속 4,630ms를 초과해 열려 있어야 합니다. 예산 이내인 채로 금액이 바뀌면 같은 기회로 봅니다. 등록 시 이미 저렴했던 상품에는 첫 알림을 만들지 않습니다. 계산은 기회 상한을 추정합니다. 가격 보장, 장바구니 조건, 전송 지연, 실제 화면 표시나 열람은 검증하지 않습니다. 결과에는 상품명, 예산, 시각이 없으며 외부로 전송하지 않습니다.

### 두 프로세스로 시험하기

아래 블록은 예제 파일 세 개가 있는 폴더에서 실행합니다. 임시 폴더에 개인 감시를 등록하고 실제 시계로 약 7초를 기다립니다. 결과의 scope만 판매자에게 보낼 그룹 번호입니다. 시간·개인 파일·DB·기기 정보·감시 한도는 로컬에 유지하세요.

```sh
set -eu
umask 077
agent_recheck() { python3 -I -B -S OfferWatch-Resume.pyz "$@"; }
recheck_time() { python3 -I -B -S -c 'import time;print(time.time_ns()//1000000)'; }
recheck_wait() { python3 -I -B -S -c 'import sys,time;time.sleep(max(0,int(sys.argv[1])/1000-time.time()))' "$1"; }
recheck_dir=$(mktemp -d)
book_db="$recheck_dir/watch.db"
epoch=$(recheck_time)
at=$((epoch+2000))
agent_recheck enroll "$book_db" shop "$epoch" catalog.csv private.csv 5
recheck_wait "$at"
agent_recheck recheck-notice shop "$epoch" catalog.csv applied.csv 5 0 "$at" "$((at+5000))" "$((at+60000))" > "$recheck_dir/seller.json"
trusted=$(python3 -I -B -S -c 'import hashlib,sys;print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())' < "$recheck_dir/seller.json")
agent_recheck recheck-remember "$book_db" "$trusted" offline < "$recheck_dir/seller.json"
recheck_wait "$((at+5010))"
back=$(recheck_time)
agent_recheck recheck-request "$book_db" "$back" allow backup
agent_recheck recheck-request "$book_db" "$back" allow primary
agent_recheck withdraw "$book_db"
```

예제의 판매자와 비서는 신뢰하는 한 컴퓨터에서 실행됩니다. 실제 연동에서는 공지 지문과 최신 가격표 지문을 각각 독립적으로 인증할 수 있는 출처에서 받아야 합니다. 받은 본문의 지문만 계산하면 누가 만든 것인지 알 수 없습니다. 테스트가 끝나면 임시 폴더에는 판매자 공지와 철회 상태 DB가 남습니다.

### 판매자의 역할

1. 가격 편집 시 상품가와 배송비를 합산한 실제 적용 원장을 만드세요. 공개 가격 범위 안의 정수 중 하나라도 **직전 총액 > 기준 ≥ 새 총액**이 되면 공개 하락입니다. 사용자의 예산은 판매자에게 전달하지 않습니다.
2. `pair-release`가 선택한 각 그룹에 대해 `recheck-notice SERIES EPOCH_MS catalog.csv applied.csv WIDTH SCOPE AT_MS FIRM_MS SALE_MS`를 실행합니다. 같은 적용 시각의 모든 편집이 들어 있어야 합니다. 미래 편집을 넣으면 거절합니다. 원장의 시각만 주 시작부터의 상대 밀리초입니다.
3. 공지에는 공개 그룹, 적용 시각, 보장 및 행사 종료와 하락한 상품 코드가 담깁니다. 호스트가 새로 읽을 때에는 `publish`로 그때까지의 원장 전체를 반영한 최신 응답을 만드세요. 새 보장을 제공할 수 없으면 표시를 보류합니다.

### 비서의 역할

- `recheck-remember DB EXPECTED_SHA256 offline`은 둘 다 사용할 수 없을 때, `online`은 한 곳 이상 가능할 때 사용합니다. 명령은 공지 본문을 표준 입력에서 읽습니다. 보장 여유가 수신 시각부터 4,630ms 이하면 연결됐어도 기록합니다. 온라인에서 바로 처리할 알림은 기존의 새 가격표와 카트 확인 절차를 거치세요.
- `recheck-request DB RETURNED_MS allow backup`에서 allow 또는 deny는 현재 감시 허가, primary·backup·both·none은 허가되고 연결된 화면입니다. 두 화면이 모두 불가능했다가 처음 돌아온 시각을 모든 작업자가 공유하세요. 현재 시각으로 계속 바꾸면 별개 복귀로 해석합니다. 이 인수는 호스트의 판단을 전달하는 값이며 기기 권한을 부여하지 않습니다.
- refresh에서만 새 그룹을 요청하세요. 같은 복귀는 한 작업자만 사용합니다. 발급 직후 장애가 나면 해당 복귀에서 놓칠 수 있습니다. denied, unavailable, idle, late, consumed는 조회 허가가 아닙니다. 새로운 실제 복귀는 기한 안에서 다시 평가할 수 있습니다.
- 감시·행사 종료와 공개 하락 후 3시간 중 가장 이른 시각이 마감입니다. 같은 공지의 재수신은 연장하지 않습니다. 이전 공지, 같은 시각의 다른 내용, 순서 누락이나 불명확한 입력이 발생하면 관련 처리를 멈추고 원장과 대조하세요. 누락은 이 모듈만으로 감지하지 못합니다.
- 새 응답은 복귀 시각 이후 발행되어야 하며, 새 장바구니는 그 응답 시각 이후 확인해야 합니다. 실제 사용 직전에도 철회, 개별 화면 허가, 최신 판매자 지문과 기한을 검사하세요. 상태 변경과 최종 호출을 호스트에서 직렬화해야 합니다. 별도의 네트워크 발송 기능은 포함되지 않습니다.

```python
from tools import lantern_latch_pulse_gap_window_recheck as check

def on_return(db, returned_at, host):
    ticket = check.request(db, returned_at, allowed=host.authorized, ready=host.ready)
    if ticket["status"] != "refresh":
        return ticket
    # The host checks current authority again when it reads the public group.
    raw, pin = host.read_group_if_authorized(ticket["scope"], ticket["until"])
    result = check.w.receive(db, raw, pin)
    if result["status"] != "pending" or result["at"] < returned_at:
        return {"status": "hold"}
    cart = host.read_guest_cart(result["pending"]["sku"])
    return check.deliver(
        db, ticket, cart, pin=pin, allowed=host.current_and_consented,
        ready=host.ready,
        emit=lambda role, cards, cutoff: host.submit_if_current(pin, role, cards, cutoff),
    )
```

위 예제의 host는 실행 환경에서 구현할 인터페이스입니다. 파일럿의 등록과 철회 함수는 그대로 사용합니다. `authorized()`는 인수가 없고, `current_and_consented(pin)`은 최신 응답 지문도 검사합니다. 각 함수는 허용할 때만 True를 반환해야 합니다. 호출 중 같은 DB를 다시 열지 마세요.
