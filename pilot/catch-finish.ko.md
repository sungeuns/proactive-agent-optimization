# 책값이 내려갔을 때 비서가 한 번 더 확인하는 법

**먼저 한 번 실행하세요.** Linux의 Python 3.11 이상과 표준 SQLite가 필요합니다. 설치, 회원 가입, 모델 호출, 통신은 없습니다. 실습 파일을 푼 곳에서 `python3 -I -B -S OfferWatch-Finish.pyz demo`를 실행합니다. 결과는 99,000원짜리 책의 로컬 카드 후보와 재시도 결과 `spent`입니다. 실제 화면 표시, 전송, 주문은 모두 꺼져 있습니다.

- **판매자**는 공개 가능한 배송비 포함 금액만 모아 `publish`를 실행합니다. 모델에 구매 의사를 전달하거나 사용자 한도를 수집할 필요가 없습니다.
- **비서 개발자**는 명시적 동의를 받은 시점에 기기에서 `arm`으로 시작합니다. 등록할 때 이미 기록이 여러 줄이라면 `register`를 사용합니다. 받은 시각을 과거로 돌리면 안 됩니다.
- **MCP 리소스를 읽는 호스트**라면 `START-FINISH-MCP.ko.md`의 공개 원장 읽기를 연결합니다. 상점을 인증하고 최신 관측을 별도로 확인하세요. MCP에 기기 데이터베이스나 장바구니를 전달하지 않습니다.

## 한 매장과 한 기기 재현하기

다음 블록은 별도 임시 폴더에 가상 입력만 만듭니다. 99.900초에 동의하고 100초에 본 12만 원이 110초에 9만 9천 원으로 내려가는 사례입니다. 공개 기록은 정수 초, 기기 시계와 매장 저장·종료 시각은 밀리초입니다. 시각은 모두 실습용입니다.

```sh
(
set -eu
umask 077
app="$(pwd)/OfferWatch-Finish.pyz"
cd "$(mktemp -d)"
watch_example() { python3 -I -B -S "$app" "$@"; }

printf '%s\n' '[[100,{"BOOK":120000,"PEN":2000}],[110,{"BOOK":99000,"PEN":2000}]]' |
  watch_example publish Store > public.jsonl
printf '%s\n' '{"series":"Store","sku":"BOOK","cap":100000,"stop":500}' > watch.json
watch_example arm device.db watch.json 99900
head -n 1 public.jsonl | watch_example hint device.db 100 101200
tail -n 1 public.jsonl | watch_example hint device.db 110 110280
watch_example claim device.db 110 110300
watch_example verify device.db 110100 119000 110400 yes < public.jsonl > request.json
python3 -I -B -S - <<'PY' > response.json
import json
with open("request.json") as src:
    request = json.load(src)
assert request["status"] == "checkout" and request["sku"] == "BOOK"
data = {k: request[k] for k in ("series","request","saved","sale")}
data["consent"] = True
data["cart"] = {"sku":"BOOK","stock":True,"currency":"KRW","quantity":1,
                "unit":95000,"fee":4000,"total":99000,"at":110420,
                "end":110880,"until":119000}
print(json.dumps(data))
PY
watch_example finish device.db 110900 < response.json
watch_example finish device.db 110901 < response.json
watch_example register new.db watch.json 110 110902 < public.jsonl
watch_example withdraw new.db
)
```

화면에 차례로 `armed → waiting → ready → fetch → local_card → spent → waiting → withdrawn`이 나옵니다. 새 기기는 등록 전 가격 하락을 알리지 않습니다. 재확인 허가인 `checkout`은 개인 파일에만 기록했습니다. 장바구니 응답을 만드는 부분은 실제 연동에서 매장에 새로 요청한 **관심 상품 한 개**의 응답으로 대체하세요.

## 연동 시 지켜야 할 순서

1. 매장별로 통화와 수량, 배송지 범위, 세금과 회원 조건이 같은 관측만 한 계열에 둡니다. 여기서는 원화 한 개, 최종 단가와 배송료뿐입니다. 쿠폰·회원가·세금·옵션·묶음 할인을 같은 조건으로 대조할 수 없으면 보류합니다. 매장 계열은 글자로 시작하는 영문 식별자, 상품은 대문자나 숫자로 시작하는 식별자입니다. 가격표 한 장마다 전체 상품의 양의 정수 총액을 넣습니다. 누락은 삭제를 뜻합니다. 기기에서는 수신한 공개 원본을 줄바꿈까지 그대로 보관합니다. 발행당 최대 168개 관측, 상품 2,000개, 전체 32 MiB입니다.
2. 비공개 폴더와 권한 600의 설정 파일을 쓰세요. `stop`은 기기 감시 종료 초입니다. 감시 한 개당 한 DB를 둡니다. 새 매장 기준 관측 한 줄로 바로 시작하려면 `init device.db watch.json 100 100100`에 그 행을 입력합니다. 이미 여러 줄이 있다면 위의 `register`처럼 최신 초와 현재 밀리초를 넣고 전부 읽습니다. 미리 동의를 저장했다면 `arm` 뒤 첫 기준 행부터 순서대로 보냅니다. 등록한 밀리초를 올림한 초부터 첫 가격 증거로 쓸 수 있습니다. `armed`가 다시 나오면 다음 초에 같은 첫 행부터 재시도합니다.
3. `hint DB 최신초 현재ms`에 매번 공개 행 하나를 넣습니다. 중간 행이 빠져 `gap`이 나오면 빠진 순서대로 공급하고 최신 초는 되돌리지 않습니다. `ready` 뒤에만 `claim DB 최신초 현재ms`을 호출합니다. `fetch` 한 번에만 공개 원장을 새로 읽습니다. `status DB 현재ms`에서 `claimed`는 이 조회권을 이미 가져갔다는 뜻입니다.
4. `verify DB 저장ms 행사종료ms 현재ms yes`에 새 원장 전체를 넣습니다. `yes`는 유효한 현재 동의를 확인한 경우에만 씁니다. `no`이면 철회합니다. 저장 시각은 매장이 확인한 최신 관측의 실제 밀리초이며 최초 수신 시각보다 뒤일 수 없습니다. 전체 이력과 연속된 한도 초과·복귀, 시간 순서가 맞고 표시 시간을 확보할 수 있어야 `checkout`을 한 번 받습니다. 다른 상품 응답을 기다리지 마세요.
5. 허가를 받으면 그때 장바구니를 새로 열고 응답 도착 시점에 현재 동의와 매장의 **현재** 계열·저장·종료 시각을 다시 읽습니다. 실습에서는 고정했지만 실제로는 옛 요청의 값을 그대로 복사하면 안 됩니다. `request`는 기기 내부에서 요청을 구분하는 값입니다. `finish DB 현재ms`에 응답을 넣습니다. 대기 중 새 공개 내용이 도착하면 `hint`로 즉시 무효화합니다. 오류·시각 역행·변경·취소·응답 유실·새 근거 미확인 시에는 화면에 표시하지 마세요. `hold`는 입력이나 상태를 신뢰할 수 없다는 뜻입니다. 실패한 호출로 기존 요청이 취소됐다고 가정하지 마세요. 필요하면 `withdraw DB`로 닫습니다.
6. `local_card`는 기기 안에서 검토할 후보입니다. 호스트는 실제 표시 직전에 다시 동의·원본·시계를 확인해야 합니다. 발급 시각 이상이며 `start_before_ms` **미만**일 때만 시작할 수 있습니다. 장바구니 시작 후 1,600ms 미만, 판매자 저장 후 5초와 행사 종료, 감시 종료, 초과 근거 만료 중 가장 이른 시각까지 3,630ms 초과가 남아야 합니다. 3,500ms 표시와 130ms 여유를 가정했습니다. `remove_by_ms` 전에 지우고 동의 철회나 조건 변경 시 즉시 대기열과 이미 보인 카드까지 취소하세요. 발급 후 `spent`는 전달 확인도 화면 취소도 보증하지 않습니다.

이 파일은 시험용입니다. 로컬 시계와 판매자·호스트의 보고를 신뢰합니다. 서버 인증, 자동 감시 예약, 재시작 후 권한 복구, 운영체제 알림 및 사용자의 주목 여부는 제공하지 않습니다. 한 번만 허가하므로 허가 뒤 프로세스가 멈추면 해당 기회를 놓칠 수 있습니다. 예산은 기기에 남지만 장바구니를 요청하면 상점은 대상 상품을 알 수 있습니다.
