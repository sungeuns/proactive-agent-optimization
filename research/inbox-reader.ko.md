# 할인 메일을 읽은 뒤 에이전트 입력에 남는 정보

2026-12-26 · [측정 계획](inbox-reader-plan.ko.md) · [조건별 결과](../results/inbox-reader.json) · [WPC 비교](../results/inbox-reader-woo.json)

**판매자가 먼저 확인할 곳은 일반 텍스트 본문 첫 부분이다.** HTML에 상품 코드·현재가·종료 시각과 JSON-LD가 모두 있어도, 일반 텍스트에 가격과 상품명만 두면 이 경로에서는 세 항목이 함께 남은 건이 0/36이었다. 일반 텍스트에 세 항목을 한 줄로 넣자 36/36이었다. 이 수치는 고정된 합성 조건에서 훅이 구성한 입력의 정보 보존 건수다. 실제 알림률, 모델의 독해력, 다른 메일 앱에서의 개선 폭은 알 수 없다.

> SKU OR-02 · 현재가 100,000원 · 종료 2027-01-11T12:01:00Z

HTML과 일반 텍스트를 같은 가격 기록에서 만들고 위와 같은 줄을 양쪽 앞부분에 싣는 방식을 권한다. SKU는 판매자 안에서만 식별자다. 수신 측은 발신처와 관심 상품의 일치를 확인하고 최신 가격·판매 상태·실제 마감·알림 동의를 다시 확인해야 한다. 서로 다른 가격이나 기한을 볼 수 있으면 자동 알림을 보류한다. 대체 본문 하나만 받으면 두 버전 사이의 불일치를 알 수 없어, 발송 전 대조도 필요하다.

## 어떤 차이가 있었나

[OpenClaw 훅 설정](https://docs.openclaw.ai/gateway/config-hooks)의 본문 포함 경로를 택했다. [gogcli 0.52.0의 watch](https://github.com/openclaw/gogcli/blob/v0.52.0/internal/cmd/gmail_watch_source.go#L134-L135)가 쓰는 [BestBodyText](https://github.com/openclaw/gogcli/blob/v0.52.0/internal/gmailcontent/content.go#L38)와 같은 버전의 UTF-8 절단 함수를 로컬에서 실행했다. 비어 있지 않은 일반 텍스트를 우선하며, 없으면 HTML 원문이 남을 수 있다. 20,000바이트 한도를 적용해 네트워크를 격리한 OpenClaw 2026.12.12의 기본 Gmail 매핑 함수에 넣었다. 제목·미리보기에는 상품 단서를 넣지 않았다.

아래는 MIME 전송 인코딩을 푼 뒤 판독기에 넣은 결과다. 각 행은 가격 세 건 × 상품명·가격만 표시하거나 희망가까지 표시하는 양식 두 가지 × 전송 인코딩 두 가지 × 위치 세 가지다. HTML의 위치는 짧은 본문, 가격 뒤에 긴 주석, 가격 앞에 같은 주석으로 나눴다. 대체 본문 비교에서는 HTML을 문구와 JSON-LD가 모두 있는 상태로 고정했다.

| 입력 | 문구만으로 세 항목 일치 /36 | JSON-LD까지 읽고 세 항목 일치 /36 | 그 밖의 결과 |
|---|---:|---:|---|
| HTML 상품명·가격 | 0 | 0 | 현재가는 24건 유지 |
| HTML 상품명·가격 + JSON-LD | 0 | 24 | 뒤쪽 12건 누락 |
| HTML 상품명·가격 + 한 줄 | 24 | 24 | 뒤쪽 12건 누락 |
| HTML 상품명·가격 + 한 줄 + JSON-LD | 24 | 24 | 뒤쪽 12건 누락 |
| 일반 텍스트에 상품명·가격만 | 0 | 0 | 현재가는 36건 유지 |
| 일반 텍스트에 세 항목 한 줄 | 36 | 36 | HTML 스크립트를 읽을 필요 없음 |
| 일반 텍스트에 공백 두 칸 | 24 | 24 | 아래 인코딩 예외 참고 |
| 긴 일반 텍스트 끝에 한 줄 | 0 | 0 | 36건 모두 한도 뒤에 위치 |
| 일반 텍스트에 이전 가격 | 0 | 0 | 36건 모두 130,000원으로 오독 |
| HTML 문구와 JSON-LD 종료 시각이 다름 | 24 | 0 | 두 표현을 읽을 때만 24건 충돌 감지 |

**표현만 바꾼 비교**에서 HTML 한 줄과 JSON-LD 각각이 같은 필드를 담으면 JSON까지 읽는 채점기의 회수 건수는 같다. 한 줄에 JSON-LD를 더해도 이 건수는 그대로였다. **내용을 추가한 비교**에서 상품명·가격 위에 JSON-LD를 더하면 빠져 있던 코드와 마감이 처음 생긴다. 이 차이로 형식의 우월성을 설명할 수 없다. 제목이나 미리보기에서 같은 정보를 보충할 수 있는 조건도 다루지 않았다.

두 WPC 합성 메일은 [모의 매장 발송](../optional/woo/inbox.php) 후 격리된 SMTP와 IMAP을 거친 별도 비교다. 기본 HTML 6,524바이트와 Product/Offer JSON-LD를 더한 HTML 6,758바이트 모두 잘리지 않았고 상품명과 100,000원이 남았다. 후자에는 명시적인 SKU·가격·통화와 종료 시각 필드를 담은 스크립트도 남았다. 기존 정보로 가격을 확인할 수 있는 사례다. 상품명이 SKU 문자열을 포함해 이름만으로 상품을 찾을 수 없는 경우까지 일반화할 수 없다. 두 건의 원문·링크는 결과에 저장하지 않았다.

## 판매자용 영문 한 줄을 그대로 넣으면

후속 [36건의 별도 실험](../results/inbox-line.json)에서 오프라인 브라우저로 [상품 공지 만들기](../docs/offer-line.ko.html)를 열었다. 세 상품 모두 화면의 영문 문구가 [Python 생성기](../tools/offer_line.py)의 `parts` 결과와 같았다. 기본 예시는 아래와 같다.

> SKU OW-42 | KRW 100000 | Ends 2031-06-04T18:04:05Z

실습하려면 화면에서 받은 한 줄을 메일의 **일반 텍스트 첫 줄에 단독으로 한 번** 넣고 기존 안내문은 다음 줄부터 쓴다. HTML에는 같은 값을 표시한다. 두 전송 인코딩과 상품 세 개를 조합해 각 조건을 6번씩 검사했다. HTML은 생성기의 짧은 공지로 고정했다. 매핑 결과를 HTML 변환이나 문구 추출 없이 `verify_text`에 통째로 넣었다.

| 합성 메일 | 문구 자체가 남음 | 평문 검증 통과 |
|---|---:|---:|
| HTML만 보냄 | 6/6 | 0/6 |
| 일반 텍스트에 상품명·현재가만 | 0/6 | 0/6 |
| 일반 텍스트 첫 줄 + 기본 안내 | 6/6 | 6/6 |
| 일반 텍스트 첫 줄 + 긴 안내 | 6/6 | 6/6 |
| 같은 긴 안내 뒤 마지막 줄 | 0/6 | 0/6 |
| 일반 텍스트에 같은 줄 두 번 | 6/6 | 0/6 |

HTML만 있을 때는 앞뒤에 `<p>`와 `</p>`가 붙어 독립된 한 줄을 요구하는 검증기가 거절했다. 긴 두 조건은 모두 20,000바이트에서 잘렸지만 한 줄이 먼저 오면 남았다. 중복도 거절했다. 이 결과는 해당 버전의 입력 변환과 평문 검증기에 한정된다. HTML에서 별도로 텍스트를 추출하거나 모델이 이해할 가능성은 측정하지 않았다.

## 예상과 달랐던 전송 인코딩

[Gmail API의 본문 자료형](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages.attachments)은 base64url로 감싼 바이트를 받는다. 자체 변환기로 같은 360건에 대해 MIME의 전송 인코딩을 유지한 경우와 푼 경우를 따로 만들었다. 어느 쪽이 실제 Google 처리와 일치하는지는 검사하지 않았다.

공백 두 칸의 일반 텍스트를 quoted-printable로 표현한 18건에서만 선택 결과가 달랐다. 인코딩이 남아 있으면 공백과 `=20` 및 줄바꿈이 담긴 6바이트가 [판독기의 추정 조건](https://github.com/openclaw/gogcli/blob/v0.52.0/internal/gmailcontent/content.go#L353)에 걸리지 않아 일반 텍스트로 선택됐다. HTML을 읽었다면 세 항목이 보였을 12건까지 빠져 공백 행의 결과가 24/36에서 12/36으로 바뀌었다. 공백으로 HTML 선택을 유도하는 동작에 의존하기 어렵다.

별도 묶음 실험에서 1·10·200개의 짧은 메시지를 넣으면 순서대로 1·10·200개의 동작이 구성됐다. 201개에는 200개만 구성되고 제외 수가 1로 기록됐다. 이 매핑에 직접 전달할 때는 200개 이하로 나누고 처리 기록을 대조할 필요가 있다. 실제 메일 연결기가 한 번에 201개를 보냈다는 근거는 없다.

[Gmail 마크업 문서](https://developers.google.com/workspace/gmail/markup/getting-started)는 HTML 메일에 구조화된 정보를 쓰는 방법을 안내하며 공개 사용에는 [별도 등록 기준](https://developers.google.com/workspace/gmail/markup/registering-with-google)이 있다. 실험용 Product/Offer 스크립트가 Gmail에서 카드로 노출되거나 별도 알림을 만든다는 근거는 없다. 이 실험은 Google 계정·실행 중인 게이트웨이·모델을 사용하지 않았다. 다음 검증에서는 같은 사실을 담은 메일을 대상으로 수신자 동의 아래 메시지 수신, 판독, 조건 재확인, 마감 전 도착을 분리해 관찰해야 한다.

## 재현

저장된 표와 입력 생성 규칙은 Python만으로 검사할 수 있다.

```sh
python3 -B -m optional.inbox_reader
python3 -B -m unittest tests.test_inbox_reader
```

[Python](../optional/inbox_reader.py)에서 만든 고정 양식만 채점한다. 행 순서는 모드, 위치, 양식, 전송 인코딩, 상품 번호, 절단 전 본문 바이트, 절단 여부, 문구 점수, JSON 포함 점수, JSON 존재 여부다. `rows`는 MIME 전송 인코딩을 유지했고 `decoded`는 풀었다. 같은 사례의 두 표현을 독립 표본으로 합산하지 않는다. `batches`는 입력 수, 구성 수, 제외 수, 순서 보존 여부다.

[Go 판독기](../optional/inbox_reader.go)와 [Node.js 매핑](../optional/inbox_reader.cjs)을 다시 실행하려면 Linux에서 Go 1.26.8, Node.js 24.19.0, 동일한 OpenClaw 2026.12.12 배포본과 네트워크 격리가 가능한 bubblewrap이 필요하다. 공개 모듈 준비에만 네트워크를 쓴다. 아래 명령은 저장된 결과와 바이트 단위로 대조한다.

```sh
set -eu
D="$(mktemp -d)"
curl -fsSL https://proxy.golang.org/github.com/openclaw/gogcli/@v/v0.52.0.zip -o "$D/gogcli.zip"
echo "48e9e624e89a859e3ed3722094b4b4d2faa19ee59bf5478d5a891ea3d47308f4  $D/gogcli.zip" | sha256sum -c -
python3 -m zipfile -e "$D/gogcli.zip" "$D"
(
  cd "$D/github.com/openclaw/gogcli@v0.52.0"
  env GOWORK=off GOTOOLCHAIN=local GOENV=off GOPATH="$D/go" GOCACHE="$D/go-cache" GOPROXY=https://proxy.golang.org go build -mod=readonly ./internal/gmailcontent
)
python3 -B -m optional.inbox_reader --archive "$D/gogcli.zip"
```

### 판매자 페이지에서 가져온 한 줄 검사하기

[영문 한 줄 실험](../optional/inbox_line.py)의 저장 결과는 `python3 -B -m optional.inbox_line`으로 검사한다. 실제 재실행은 위에서 준비한 `$D`와 Node에서 불러올 수 있는 Playwright 및 Chromium이 필요하다. 측정에 Playwright 1.66.0과 Chrome for Testing 153.0.8010.12를 사용했다. 기존 Chrome Headless Shell을 사용할 때는 환경 변수 `OW_HEADLESS_SHELL`에 실행 파일의 절대 경로를 지정할 수 있다.

```sh
python3 -B -m optional.inbox_line --archive "$D/gogcli.zip"
```

### WPC 합성 메일 두 건 다시 만들기

[격리된 WooCommerce 매장](../optional/woo/mail_store.py)과 [GreenMail 실험 환경](inbox-lab.ko.md)을 준비한 뒤 위와 같은 셸에서 실행한다. [표본 생성기](../optional/woo/inbox_sample.py)는 로컬 SMTP·IMAP으로 받은 기본 메일 `0.eml`과 JSON-LD를 더한 `1.eml`을 새 임시 디렉터리에 쓰고 그 경로를 출력한다.

```sh
pair="$(/usr/bin/python3 -B -m optional.woo.inbox_sample)"
python3 -B -m optional.inbox_reader --archive "$D/gogcli.zip" --woo-pair "$pair"
```

재생성한 두 표본도 본문 길이·절단 여부·상품명·가격·구조화된 정보 유무가 저장된 결과와 일치했다. 판독기에서는 실행마다 달라지는 행사 종료 시각의 형식만 확인한다. 원문과 추적 링크는 배포하지 않는다.
