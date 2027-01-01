# 같은 금액을 읽는 비서가 달라지면 할인 알림도 달라질까

[판독 경로와 알림 재생](../docs/markup-channel.ko.html) · [문장 위치 비교](../docs/markup-channel.ko.html#depth) · [매장용 예제](../docs/markup-channel.ko.html#seller) · [사전 계획](markup-channel-plan.ko.md) · [집계](../results/markup-channel.json)

**배송료를 JSON-LD에 한 번 더 넣었을 때 알림이 늘어난 경로는 네 종류 중 하나였다.** 지정된 CSS 클래스를 쓰는 비서는 16건 중 10건에서 16건으로 늘었다. 같은 형식의 문장을 모든 본문 문단에서 찾은 비서는 이미 16건을 잡았다. OpenClaw의 두 본문 추출 모드에서는 각각 14건으로 같았다. 비서가 실제로 받는 입력과 판매자의 공개 방식이 맞는지 먼저 확인해야 한다.

[Adobe의 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에서는 에이전트 방문과 과업 분석, 상품·할인 제공을 소개한다. 여기서는 사용자가 관심 상품에 대한 알림을 허용한 다음에 생기는 일을 측정했다. **매장 조건이 같을 때, 개인 비서가 기한 안에 올바른 구매 총액을 한 번 표시했는가?** 타사 제품과의 성능 순위는 비교하지 않았다.

## 배송료를 더 알려 준 효과와 형식의 효과 분리하기

[앞선 실험](markup-live.ko.md)에서는 배송료와 포장비를 함께 공개하자 비서가 장바구니를 확인할 시점을 더 잘 골랐다. 이번에는 화면에 이미 배송료가 보이는 경우만 모았다. 97,500원짜리 LEAD-B 한 개의 배송료가 4,000원에서 2,500원이 되면 배송 포함 10만 원 이하라는 조건을 충족한다.

| 판독 경로 | A · 본문 | B · 본문과 기본 Product | C · B에 배송료 추가 | C에서만 성공 / A에서만 성공 |
|---|---:|---:|---:|---:|
| 원본 HTML에서 지정 문단과 JSON-LD 확인 | 10/16 | 10/16 | 16/16 | 6 / 0 |
| 원본 HTML의 모든 본문 문단과 JSON-LD 확인 | 16/16 | 16/16 | 16/16 | 0 / 0 |
| OpenClaw Markdown에서 한 줄 찾기 | 14/16 | 14/16 | 14/16 | 0 / 0 |
| OpenClaw 텍스트에서 한 줄 찾기 | 14/16 | 14/16 | 14/16 | 0 / 0 |

- 각 칸은 네 가지 배치 × 두 가지 인하 시점 × 두 매장이다. 두 매장은 같은 설정으로 순서를 뒤집은 기술 반복이다. 서로 다른 구매자 16명을 조사한 결과로 해석할 수 없다. 같은 판독기에서 A와 B의 판정이 바뀐 쌍은 없다.
- WooCommerce가 렌더링한 동일 문서에서 A는 경로 정보만 남기고 Product를 제거했다. B는 배송 지역이 있는 기본 Product, C는 같은 Offer에 금액을 더한 판본이다. 세 판본의 스크립트 밖 내용과 Chromium 본문 텍스트가 동일하고 문장이 표시되는지 확인했다. 같은 배치 안에서만 비교했다.
- 등록할 때 각자 한 번, 등록 후 기회도 한 번씩 사용해 각 칸의 장바구니 확인은 32회다. 금액을 읽지 못하거나 두 금액이 충돌하면 실제 장바구니로 확인한다. 첫 관측에만 싸면 이 방법으로도 성공한다. 두 번째에만 싸면 앞서 기회를 쓴 비서는 확인할 수 없다. 더 자주 확인하는 비서에서 차이가 유지될지는 별도 질문이다.
- 문단의 클래스만 바꾸면 지정 문단을 찾는 방식은 문장을 놓친다. 뒤 세 배치에서 늦게 인하한 두 매장씩, 총 6건이 여기에 해당했다. C에서는 구조화 배송료를 읽어 첫 확인을 아꼈다. **+37.5%p는 이 시나리오 구성에서만 측정한 차이**다. 관측한 알림 증가 배수는 최대 1.6배다.

## 어디서 문장이 사라졌나

실제 OpenClaw 2026.12.12의 `web_fetch`를 전용 환경에서 실행하고 출력 본문에 동일한 한국어 한 줄 규칙을 적용했다. 모델 호출, 개인 계정, 외부 전송은 없다. 주 비교의 등록 후 조회에서 세 판본의 판독 결과는 두 모드 모두 32묶음 전부 일치했다. 추출문에서 `shippingRate` 문자열이 보인 경우는 0건이었다.

구매 양식 앞에 문장을 두고 뒤에 설명 80문단을 붙이자 두 모드와 세 판본을 합친 **48회 모두 문장이 사라졌다.** 출력 잘림 표시는 없었다. 같은 문장을 설명 첫머리로 옮기면 48회 모두 읽었다. 늦은 인하에서 모드·판본별 알림이 0/2에서 2/2로 회복됐다. 짧은 인하에서는 양쪽 모두 2/2였다. 읽기 성공과 알림 성공을 따로 볼 이유다.

### 설명이 한 문단이면 결과가 뒤집힌다

위 결과를 보고 [추가 계획](markup-depth-plan.ko.md)을 정한 뒤 새 매장에서 문장의 위치와 설명 길이를 바꿔 360회 추출했다. 표의 각 칸은 두 배송료 × 두 모드 × 세 판본에서 **한 줄로 문장을 읽은 횟수**다. 같은 결과를 보인 길이는 묶었다. 이 실험에서 장바구니 확인과 발송은 하지 않았다.

| 시험한 설명 문단 수 | 구매 양식 앞 | 설명 첫머리 | 설명 끝 | 출력 잘림 |
|---|---:|---:|---:|---:|
| 1 | 12/12 | 0/12 | 0/12 | 0/36 |
| 2, 4, 8 각각 | 12/12 | 12/12 | 12/12 | 0/36 |
| 16, 32, 64, 80, 128 각각 | 0/12 | 12/12 | 12/12 | 0/36 |
| 512 | 0/12 | 12/12 | 0/12 | 36/36 |

[360회 집계](../results/markup-depth.json)에서 A·B·C 추출문은 120묶음 중 112묶음에서 바이트까지 같았다. 요청마다 붙인 고유 주소 번호만 통일하면 120묶음 모두 같았다. 본실험에서도 짧은 페이지의 Markdown 해시는 달랐다. 당시 원문은 남기지 않아 그 차이까지 주소 때문이라고 단정할 수 없다. 같은 테마와 네 문장을 반복해 만든 설명의 결과다. 16문단을 다른 페이지의 기준점으로 삼을 근거는 없다.

## 잘못된 금액과 철회도 확인했다

- 예산 초과를 유지하면 발송은 0건이었다. 철회 후 페이지·장바구니 조회와 발송은 모두 0건이었다. 마감 뒤 도착한 20건은 표시되지 않았다.
- 마지막 인하 때 C의 배송료만 4,000원에 머물게 했다. 지정 문단을 잃은 비서는 두 매장에서 모두 인하를 놓쳤다. 모든 본문 문단을 읽는 비서는 2,500원과의 충돌을 확인하고 새 장바구니로 판단해 두 번 모두 알렸다. 이 대조는 위 16건에서 제외했다.
- 등록과 대조를 포함해 페이지 판독 840회 중 420회가 OpenClaw 추출이었다. 별도 정답용 72회와 비서용 534회를 합쳐 비회원 장바구니 606회를 확인했다. 브라우저 재시작은 24회, 주문은 0건이었다. 완료한 요청도 추출 비교를 위해 계속 읽었고 추가 확인과 중복 발송은 금지했다.

## 매장과 비서에서 적용하는 방법

1. 매장은 같은 가격 원본에서 [표시 문장과 Offer의 배송료 조각](../docs/markup-channel.ko.html#seller)을 함께 만든다. 이 예제는 국내 비회원 단품의 고정 요금만 다룬다. [Schema.org의 배송 조건](https://schema.org/OfferShippingDetails)과 [Google의 표시 정보 일치 지침](https://developers.google.com/search/docs/appearance/structured-data/sd-policies)을 확인한다. 이 조각만으로 검색 노출이나 알림을 보장할 수 없다.
2. 비서는 실제 배포할 판독 경로로 짧은 페이지와 긴 페이지를 다시 읽는다. 원본 HTML을 쓸 수 있으면 문장과 구조화 금액의 충돌을 점검한다. 추출문만 받는 비서는 해당 줄의 존재를 기록한다. 배송료가 없으면 무료로 계산하지 않는다.
3. 별도 시험 계정으로 [같은 조건의 쌍을 만들고](../pilot/markup.ko.md) 철회, 첫 인하, 지연 수신을 검증한다. 실제 고객에게 중복 발송하지 않는다. 매장별로 다음에 측정할 것은 기존 비서에서 늘어난 기한 내 표시 수, 잃은 표시 수와 장바구니 요청 비용이다.

## 시간과 재현 범위

첫 관측 뒤 브라우저를 종료하고 같은 임시 프로필을 다시 열었다. 매장 설정, 표시 문장 검사, 정답 확인과 재시작은 각 3초 창 밖에서 끝냈다. 창을 연 뒤 12개 경로의 페이지 읽기, 직렬 추출, 장바구니 일괄 처리, 로컬 수신과 화면 확인 응답까지 측정했다. 주 비교의 등록 후 가장 늦은 확인 응답은 1,163.684ms였다. 한 묶음 안의 처리 시간이 서로 영향을 주므로 경로별 속도로 해석할 수 없다. 매장 변경을 발견하기까지의 대기, 외부 전송 지연, 사람이 읽은 비율과 구매 전환은 측정하지 않았다.

[첫 실행](../results/measured/markup-channel-first.json) · [순서 반전](../results/measured/markup-channel-repeat.json) · [추가 추출](../results/measured/markup-depth.json)에는 요약값과 해시를 보관했다. 원문과 임시 프로필은 저장하지 않는다. [독립 검산기](../optional/markup_channel.py)는 판독과 장바구니 일치, 상태 복원, 타임라인과 집계를 확인한다. 삭제된 HTML과 추출문을 해시만으로 다시 검증할 수는 없다.

### 기존 기록 검증

```sh
python3 -B -S -m optional.markup_channel
python3 -B -S -m optional.markup_depth
python3 -B -S -m optional.markup_channel_kit
python3 -B -S -m unittest tests.test_markup_channel tests.test_markup_depth
node tests/markup-channel-agent.cjs
node tests/markup-channel-pages.cjs
node tests/markup-channel-openclaw.cjs
```

### 새로 측정하기

Linux의 bwrap, [WooCommerce 실험 런타임](../optional/woo/runtime.py), Playwright Chromium과 로컬 OpenClaw 2026.12.12가 필요하다. 측정에는 Node.js 24.19.0, Chromium 153.0.8010.12를 썼다. [격리 실행기](../optional/markup_channel_openclaw.py)는 로컬 패키지와 임시 상태만 사용한다. 아래 명령은 기존 원장을 덮어쓰지 않는다.

```bash
set -eo pipefail
for run in first repeat; do
  node optional/markup-channel-browser.cjs "$run" |
    python3 -B -S -c 'from optional.markup_channel import audit, aggregate, parse
import sys
print(aggregate([audit(sys.argv[1], parse(sys.stdin.buffer.read()))])["totals"])' "$run"
done
node optional/markup-depth.cjs |
  python3 -B -S -c 'from optional.markup_depth import audit, parse
import sys
print(audit(parse(sys.stdin.buffer.read()))["totals"])'
node optional/markup-channel-screen.cjs
```
