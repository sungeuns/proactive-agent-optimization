# 비서가 놓친 할인 변경을 한 번에 확인하기

비서가 배송비 포함 10만 원을 표시한 뒤 연결이 끊겼다. 다시 연결했을 때 가격은 그대로다. 중간에 할인이 끝났다가 돌아왔다면 **처음 띄운 알림을 계속 보여도 될까?**

이 실험은 표시한 조건이 내내 유지돼야 한다고 가정한다. 중간에 상품이 사라졌다면 그 알림은 닫는다. 마감이 한 번이라도 앞당겨졌다면 가장 이른 마감까지만 유지한다. 복귀한 순간의 조건만 중요하다면 이 규칙이 아직 유효한 알림까지 닫을 수 있다.

## 1. 세 가지 사례 실행하기

[검증 도구 ZIP](../docs/downloads/OfferWatch-Fold.zip)을 받아 압축을 풀지 않고 Python 3.12 이상에서 실행한다. 추가 설치나 네트워크 연결이 필요 없다. 실제 알림을 보내거나 저장하지 않는다.

```sh
python3 -I -B -S OfferWatch-Fold.zip demo
```

처음 마감은 110초다. 비서는 102.1초에 돌아온다. 세 사례에서 처음과 마지막 목록은 같다.

| 중간에 일어난 일 | 마지막 변경만 적용 `last` | 처음과 최신만 비교 `latest` | 모두 재생 `replay` 및 한 번에 적용 `folded` |
|---|---|---|---|
| `restore` 상품이 빠졌다가 돌아옴 | 유지 | 유지 | `close` 즉시 닫기 |
| `shorten` 105초로 단축됐다가 돌아옴 | 유지 | 유지 | `shorten` 105초에 닫기 |
| `same` 변화 없음 | 유지 | 유지 | `keep` 110초에 닫기 |

## 2. 원하는 판매 기록으로 검산하기

[브라우저 실습](../docs/renew-fold.ko.html)에서 조건을 바꾸고 **history.json 저장**을 누른다. ZIP과 같은 폴더에서 실행한다.

```sh
python3 -I -B -S OfferWatch-Fold.zip compare < history.json
```

출력에서 `folded`의 `decision`과 `until_ms`가 `replay`와 같은지 확인한다. `packet.cuts`의 `[10, 0]`은 상품 10의 기존 알림을 닫으라는 뜻이다. `[10, 105]`는 105초까지로 단축한다. 빈 배열은 해당 구간에 필요한 정정이 없다는 뜻이다. 원래 기한과 기기에서 이미 단축한 기한은 계속 적용한다.

## 3. 판매자와 비서의 입력 분리하기

판매자는 `store`와 `revisions`만 넣어 `publish`를 실행한다. 각 판은 `[발행 번호, 전체 목록]`이다. 한 매장과 배송 조건에서 발행 번호가 1씩 증가하는 [전체 목록](renew-clear.ko.md) 2~128개가 필요하다. 같은 초에 발행한 목록도 번호로 구분한다. `cuts`와 목록의 시각은 유닉스 초, `now_ms`와 `until_ms`는 유닉스 밀리초다.

한 목록에 상품을 1,000개까지 담을 수 있고, 명령 한 번에 받는 UTF-8 JSON 전체 크기는 8 MiB 이하다. 상품 수와 발행 수가 각각 한도 안에 있어도 [전체 크기가 넘을 수 있다](../research/catch-renew-fold-scale.ko.md). 크기를 맞추려고 중간 발행이나 상품을 빼면 잘못된 판정이 나올 수 있다.

비서는 처음 표시한 상품 행 `active`와 동의 상태를 기기에만 둔다. 실제 사용자의 `history.json`을 판매자에게 보내지 않는다. 아래 예시는 앞에서 받은 가상 기록으로 두 역할을 한 기기에서 실행한다.

```sh
python3 -I -B -S - <<'PY'
import json, subprocess, sys
from pathlib import Path

def run(mode, **data):
    cmd = [sys.executable, "-I", "-B", "-S", "OfferWatch-Fold.zip", mode]
    raw = json.dumps(data, separators=(",", ":")).encode()
    return json.loads(subprocess.check_output(cmd, input=raw, timeout=10))

h = json.loads(Path("history.json").read_bytes())
issues = h["revisions"]
packet = run("publish", store=h["store"], revisions=issues)
print(run("apply", store=h["store"], base=issues[0][0], head=issues[-1][0],
          active=h["active"], now_ms=h["now_ms"], packet=packet))
PY
```

실제 연동에서는 비서가 매장 출처와 정정 내용의 진위, 최초 표시 판 `base`, 최신 판 `head`, 현재 시각과 동의를 직접 확인해야 한다. 받은 패킷에서 판 번호를 복사하면 오래된 응답을 걸러낼 수 없다. 도구는 판매자가 중간 변경을 숨겼는지 검증할 수 없다.

입력 오류 시 종료 코드는 2이고 `error`가 `invalid_input`인 `close`를 출력한다. 위 예시에서는 이때 예외가 발생한다. 검증 실패, 시간 초과, 동의 철회 또는 기한 도달 시 기존 알림을 닫는다. 다시 알리려면 현재 조건과 권한을 새로 확인한다.
