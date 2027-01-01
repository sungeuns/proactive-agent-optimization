# FirstRecall · 화면에 올린 혜택을 다시 확인하기

[실측 기록 재생](../docs/renew-firstrecall.ko.html)에서 **실시간 갱신만 중단**을 선택하세요. 첫 회차 커피 ②는 지원을 회수한 지 300ms 뒤에도 지난 금액이 보입니다. 실시간 갱신이 멈췄을 때 개별 조회를 한 번 더 하는 경로는 그때 이미 회수를 확인했습니다. 커피 ①은 계속 유효합니다. **두 경로 모두 중단**에서는 사용 가능한 금액도 일시적으로 가려집니다. 오프라인 페이지에서는 고객 알림이나 주문이 발생하지 않습니다.

## 먼저 한 명령으로 체험하기

Linux의 Python 3.12 또는 3.14에서 ZIP을 그대로 둔 채 실행합니다. 예시 장부는 임시 폴더 안에 만들고 실행이 끝나면 없어집니다.

```sh
python3 -I -B -S ./OfferWatch-FirstRecall.zip
```

처음 네 줄은 서로 다른 수령인의 승인 상태입니다. 이어서 마지막 두 건에 한해 회수가 들어옵니다. 시간은 실행할 때마다 달라집니다. 이 실습은 판매자가 네 건을 비교하기 위한 것입니다. 실제 비서에는 해당 기기의 한 건만 전달하세요.

## 한 장바구니를 등록하고 철회하기

빈 비공개 폴더에서 아래 예제를 한 번 실행하세요. ZIP 파일명은 그대로 유지합니다. 실제 쿠폰 발행이나 주문 보류를 실행하지 않습니다.

```sh
set -eu
umask 077
recall() { python3 -I -B -S ./OfferWatch-FirstRecall.zip "$@"; }
recall recall-demo --html
end_ms=$(( ($(date +%s) + 300) * 1000 ))
recall open --db seller.db --budget 5000 --stock-a 2 --stock-b 2 \
  --until-ms "$end_ms" --ttl-ms 120000
printf '{"policy":"maximum","entries":[["C7",1,0,1100,%s]]}\n' "$end_ms" |
  recall batch --db seller.db --file -
recall take --db seller.db --cart C7 > receipt.json
recall recall --db seller.db --file receipt.json --ticket demo7
recall withdraw --db seller.db --cart C7
recall recall --db seller.db --file receipt.json --ticket demo7 --html
```

최초의 상태 값은 `taken`, 마지막 HTML에는 `withdrawn`이 들어갑니다. 한 개의 임시 승인을 사용했습니다. `take`는 비서가 표시할 권한을 얻는 동작입니다. 그 응답을 받았다는 사실만으로 실제 화면 표시를 기록하지 마세요.

- 판매자가 이미 받은 표시 권한의 응답을 `--file`로 전달합니다. 장부와 원본 응답은 판매자 호스트 안에 둡니다. `--ticket`은 비서와 미리 합의한 알림별 임의 식별자입니다. 예제의 짧은 식별자를 서비스에 쓰지 마세요. 매장·고객·행사·발급 건마다 새로 만들고, 다른 계정과 공유하거나 재사용하지 마세요. 인증은 별도로 필요합니다.
- `--follow`를 붙이면 장부를 계속 확인합니다. 기본 `--check-ms 20`으로 변경 여부를 읽고, 상태가 바뀌거나 `--renew-ms 200`이 지나면 한 줄을 보냅니다. 장부가 바뀌지 않아도 기한은 확인합니다. 사용·취소·회수·만료·근거 부족에서는 마지막 응답 후 종료합니다. 읽기 오류나 출력 중단은 지난 가격을 다시 허용하는 근거가 될 수 없습니다.
- 출력은 `[식별자, 표시 권한 획득 시각, 지원 종료 시각, 상태 확인 시작 시각, 상태]`입니다. 시각은 Unix 밀리초입니다. 상태에는 `taken`, `revoked`, `withdrawn`, `used`, `expired`, `unknown`이 있습니다. `--html`은 같은 필드를 고정된 한 줄로 보냅니다. 전체 카트와 지원액을 담지 않습니다. 개인별 응답에 공개 캐시를 사용하지 마세요.
- 판매자 한 곳에서 동시에 여러 비서를 관리하면 `Reader(path, {ticket: receipt, ...})` 한 개로 묶어 읽을 수 있습니다. 각 키에 해당하는 결과만 그 기기의 인증된 연결로 보냅니다. 장부가 교체되거나 시간이 역행하면 다시 연결해 최신 발급 근거를 확인하세요. `Reader`가 직접 로그인이나 네트워크 서버를 제공하지는 않습니다.

## 브라우저 비서에 연결하기

오프라인 페이지의 **브라우저 연동 코드 받기**에서 내려받은 `offerwatch-recall.js`를 페이지의 일반 스크립트로 불러오세요. 아래 예제는 기존 비서 호스트가 인증된 동일 출처의 이벤트 경로와 현재 상태 조회를 제공하는 경우입니다. 예제 주소는 실제 운영 주소로 연결되어 있지 않습니다. `binding`은 승인 당시 기기에 저장한 식별자와 시작·종료 시각입니다. 새 메시지에서 임의로 가져오지 마세요.

```js
const watch = OfferWatchRecall.listen(
  { ticket: binding.ticket, start: binding.taken, end: binding.expires, fresh: 500 },
  () => recheckOfferWatch(
    { ticket: binding.ticket, start: binding.taken, end: binding.expires, fresh: 500 },
    () => new EventSource("/my/offer/status-stream"),
    async (signal) => {
      const reply = await fetch("/my/offer/status", { cache: "no-store", signal })
      if (!reply.ok) throw Error("조회 실패")
      return (await reply.text()).trimEnd()
    },
    260,
    1500
  ),
  (state, label) => {
    statusLine.textContent = label
    amountLine.hidden = state !== "taken"
  }
)
```

금액은 처음에 숨겨 둡니다. 실시간 연결은 열릴 때마다 현재 상태부터 보내고 메시지 하나마다 판매자 출력 한 줄을 `data`로 보냅니다. 별도 조회는 같은 한 줄에서 끝의 줄바꿈을 제거해 반환합니다. 이 예시에서 비서와 판매자는 같은 시계를 가정합니다. 같은 사용자 세션에서 두 주소가 같은 발급 건에 연결되도록 서버에서 확인합니다. 실제 회차마다 260ms 무응답과 500ms 유효시간을 조정하세요. 다운로드 예제의 조회 제한시간은 1,500ms입니다. 과거 응답이 연달아 오면 재확인 시점을 미루지 않으며, 한 번 확인 중이면 답이 도착하거나 제한시간이 지날 때까지 기다립니다. 긴 조회 중에는 화면의 기존 금액이 먼저 사라질 수 있습니다. 지연을 더 줄이려면 판매자 갱신 75ms와 비서 재조회 110ms도 비교해 보세요. 왕복 지연과 시계 차이가 크면 실제 사용 조건에 맞게 평가해야 합니다.

`watch.cancel()`로 현재 기기의 구독을 중단할 수 있습니다. 계정의 동의 철회와 매장 지원금 반환은 각각 별도 처리하세요. 화면을 다시 열거나 데이터가 사라졌다면 인증된 매장에서 새로 읽고 기기의 중복 표시 기록을 대조합니다. 브라우저 등록 알림에는 ZIP의 `service-worker-recall.js` 예시가 있습니다. 이 함수에는 단조롭게 증가하는 판 번호가 별도로 필요합니다. 시각과 판 번호가 같다고 가정하지 마세요.

지원이 유지돼도 실제 결제 단계에서 장바구니 금액, 모든 품목의 해당 주문 재고 보류, 사용자 동의와 유효기간을 다시 확인하세요. [배정·기한·카트 연결 실습](renew-firstgrant.ko.md)의 기존 명령도 이 ZIP에서 계속 사용할 수 있습니다.
