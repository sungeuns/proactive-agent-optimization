# 어떤 비서가 재시작 후 할인을 놓쳤나

[할인 기록 비교](../docs/markup-shape.ko.html#themes) · [사전 계획](markup-theme-plan.ko.md) · [테마별 수치](../results/markup-theme.json) · [개별 기록](../results/measured/markup-theme-ipsum-first.json)

**OpenClaw가 읽는 Markdown에서는 판매자가 상품 설명의 HTML 경계를 바꾸자 기한 안에 표시된 알림이 23/40에서 39/40으로 늘었다.** 화면 문장과 JSON-LD가 같은 조건에서 57.5%에서 97.5%로 40%p 상승했다. Hermes 브라우저 본문에서는 두 판본 모두 39/40이었다. 화면에 보이는 상품 정보에 JSON-LD만 추가한 경우 두 도구 모두 결과가 유지됐다. 이 결과를 모든 에이전트에 적용할 수는 없다.

## 같은 금액을 두 방식으로 내렸다

[앞선 한 테마 실험](markup-shape.ko.md)은 배송료를 바꿨다. 이번에는 **판매가가 바뀌어도 재시작한 비서가 할인 종료 전에 알리는지**를 확인했다. 가격 97,500원과 배송료 4,000원이면 예산 10만 원보다 1,500원 비싸다. 가격만 96,000원으로 내리거나 배송료만 2,500원으로 내려 총액을 정확히 맞췄다.

- 사용자 역할의 비서는 국내 비회원 단품 LEAD-B에 대해 알림을 한 번 신청한다. 실제 WooCommerce에 테마를 적용해 같은 상품을 렌더링하고 고정 문구와 시험 설명을 추가했다. 테마별로 매장을 두 번 만들고 다음 회차는 테마 순서를 뒤집었다. 읽는 순서도 회차와 단계에 따라 바꿨다.
- A에는 화면의 금액 문장과 경로 정보가 있다. B는 상품 가격과 배송료를 담은 Product JSON-LD를 더한다. F는 B에서 시험 설명만 감싼 `article` 태그 한 쌍을 뺀다. 차이는 19바이트다. 세 판본은 Chromium에서 보이는 본문과 순서가 같다. D는 주소를 아는 경우만 시험한 별도 HTML이다. 구매 양식과 설명을 생략하고 같은 금액 문장을 준다.
- [OpenClaw web_fetch](https://docs.openclaw.ai/tools/web-fetch)는 Markdown으로 변환하고, [Hermes browser_exec](https://hermes-agent.nousresearch.com/docs/user-guide/features/browser)는 Chromium에서 `document.body.innerText`를 읽었다. 양쪽 모두 도구가 반환한 본문에서 같은 한국어 문장을 찾는다. 구조화 정보를 직접 파싱하는 비서는 [별도 실험](markup-channel.ko.md)에서 확인할 수 있다.
- 등록 때 장바구니를 확인하고, 이후 두 번 관측하는 동안 추가로 한 번만 확인할 수 있다. 첫 관측에만 할인하거나, 첫 관측까지 비싸고 브라우저를 재시작한 다음 할인한다. 예산에 맞거나 판독이 불분명해지면 확인 기회를 쓴다. 별도 카트와 일치하는 상품과 총액이 3초 전에 수신되고 표시 응답까지 와야 성공이다.

## 16건의 차이가 생긴 시점

도구와 판본마다 네 테마에서 다섯 상황을 두 번씩 측정했다. 주 비교의 각 열은 40회 감시 또는 등록을 포함한 120회 페이지 읽기다. 등록 40회와 추가 40회로 장바구니 사용량은 모두 같았다. 제때 수신한 건수와 제때 표시된 건수가 같았다.

| 판본 | OpenClaw 문장 판독 | OpenClaw 표시 | Hermes 문장 판독 | Hermes 표시 |
|---|---:|---:|---:|---:|
| A · 화면 문장 | 24/120 | 23/40 | 120/120 | 39/40 |
| B · A에 Product 추가 | 24/120 | 23/40 | 120/120 | 39/40 |
| F · B에서 설명 바깥 태그 한 쌍 제거 | 120/120 | 39/40 | 120/120 | 39/40 |
| D · 짧은 별도 안내 | 120/120 | 39/40 | 120/120 | 39/40 |

OpenClaw에서 B와 F 모두 성공한 경우는 23건, F만 성공한 경우는 16건, B만 성공한 경우는 0건, 둘 다 실패한 경우는 1건이었다. Ipsum은 5/10에서 9/10으로, Twenty Twenty-Three, Twenty Twenty-Four, Twenty Twenty-Five는 각각 6/10에서 10/10으로 변했다. Hermes가 읽은 세 본문 A·B·F는 대조를 포함해 208회 모두 해시가 같았다.

1. **할인 전**에 B는 긴 설명에서 금액을 읽지 못했다. 이때 장바구니를 확인하면 101,500원이라 알릴 수 없는데도 기회를 써 버린다. F는 예산 초과를 읽고 이 확인을 남겼다.
2. **재시작 후** 할인이 시작된 시점에 F만 장바구니에서 10만 원을 확인하고 알렸다. F가 얻은 16건 모두 이 과정과 일치했다. 첫 관측에만 할인한 16건에서는 B도 즉시 카트를 확인해 모두 알렸다.
3. **상품가와 배송료**를 비교할 때 설명 길이를 37문단으로 맞췄다. 상품가를 내린 16건과 배송료를 내린 16건을 짝지으면 OpenClaw B는 두 할인 모두 8건씩, F는 16건씩 알렸다. Hermes의 B와 F는 두 할인 모두 16건씩이었다. 같은 쌍에서 인하 항목에 따라 결과가 바뀐 경우는 없었다.

한 문단짜리 단가 인하 8건은 별도로 보았다. 모든 경로가 7건씩 알렸다. [Ipsum 1차](../results/measured/markup-theme-ipsum-first.json)는 읽기가 끝난 시각이 1.965054초, 장바구니 완료가 3.009291초였다. 가격은 맞았지만 여덟 경로 모두 발송하지 못했다. 이 실패를 주 분석에 포함했다. [Twenty Twenty-Five 1차](../results/measured/markup-theme-twentytwentyfive-first.json)에서 3.005003초가 걸린 단계는 알림 대상이 없는 등록이었다.

## 별도 안내의 이득과 위험

주소를 알고 정확히 갱신되는 별도 안내 D는 두 도구에서 F와 같은 39건을 알렸다. 주 비교에서 도구당 120회 읽은 **원본 HTML 합계**는 F 16,556,826바이트, D 27,480바이트로 약 603분의 1이었다. 반환된 본문도 OpenClaw는 645,672에서 10,680바이트로, Hermes는 726,990에서 10,560바이트로 줄었다. 압축 전 문서와 추출문 크기다. 네트워크 총량과 비용, 처리 속도, 알림 수가 같은 비율로 개선된다는 뜻은 아니다.

- D만 이전 배송료를 유지한 대조에서 두 도구 모두 F는 8/8, D는 0/8이었다. 비서는 101,500원으로 읽고 카트 확인을 생략했다. 별도 안내가 있어도 갱신에 실패하면 정확한 본문보다 불리하다.
- 끝까지 예산을 넘으면 모든 경로에서 발송은 0건이었다. 철회 후 추가 조회와 발송도 0건이었다. 수신을 강제로 늦춘 대조에서 마감 뒤 도착한 48건은 모두 표시를 막았다. 이 네 가지 대조는 40건의 분모에서 제외했다.

## 측정 범위

대조를 포함해 각 도구로 832회씩, 총 1,664회 읽었다. 브라우저 재시작 72회, 비서 카트 1,040회와 정답 카트 216회, 주문 0건이다. 완료한 경로도 본문 비교를 위해 계속 읽었다. 총 72개 시나리오에 여덟 경로를 적용한 576개 기록이다.

같은 WooCommerce 상품과 템플릿 계열을 반복했다. 독립 고객이나 독립 플랫폼 표본으로 볼 수 없다. 3초는 매장 설정, 정답 확인과 브라우저 재시작을 마친 뒤 관측을 시작할 때부터 센다. 여덟 경로가 읽기와 카트 처리, 로컬 수신과 표시 시계를 공유했다. 개별 도구의 응답 속도 또는 판매자가 가격을 바꾼 시점부터 걸린 시간은 알 수 없다. 언어 모델의 판단, 외부 수신함, 실제 고객의 열람과 구매 효과는 측정하지 않았다. 추가 카트 확인을 더 허용하거나 문장 형식과 매장 조건을 바꾸면 차이가 달라질 수 있다.

## 판매자가 먼저 해볼 일

[판독 점검](../docs/markup-channel.ko.html#check)에 할인 **전** 비서가 읽은 문장과 카트 금액을 넣는다. 비쌀 때 가격을 못 읽어 제한된 확인 기회를 써 버리는지 살핀다. 다음으로 할인 때도 같은 점검을 반복한다. 이미 잘 읽히면 마크업을 유지한다. [HTML의 article 정의](https://html.spec.whatwg.org/multipage/sections.html#the-article-element)를 참고해 독립적으로 이해되는 콘텐츠의 의미를 보존한다. 이 결과를 근거로 사이트 전체의 태그를 제거하면 안 된다.

가격을 별도로 제공하려면 우선 한 SKU로 주소 발견과 갱신 누락을 시험한다. 상품과 안내를 같은 가격 원장으로 생성하고, 확인한 금액이 다르거나 갱신이 뒤처졌을 때는 원본을 다시 확인한다. 새 안내를 찾는 비용, 재확인 횟수와 알림 누락을 함께 측정해야 도입을 결정할 수 있다. [매장 시험 순서](../pilot/markup.ko.md)

## 재현하기

저장한 원장 여덟 개의 계획 해시, 노출 금액, 카트, 시각, 화면 응답과 합계를 다시 확인할 수 있다. 원문 HTML, 브라우저 프로필과 임시 매장을 보존하지 않는다. [검산 코드](../optional/markup_theme.py)는 원장과 집계의 일관성을 확인한다. 저장하지 않은 본문 자체를 다시 관찰하려면 새 측정이 필요하다.

```sh
python3 -B -S -m optional.markup_theme
python3 -B -S -m optional.markup_theme_kit
python3 -B -S -m unittest tests.test_markup_theme tests.test_markup_theme_woo tests.test_markup_theme_hermes
node tests/markup-channel-pages.cjs
```

새 측정에는 [기존 Linux 실험 환경](markup-channel.ko.md)과 [격리한 Hermes 실행기](../optional/markup_theme_hermes.py)의 로컬 환경이 필요하다. OpenClaw 2026.12.12, Hermes 3158e0779add50282a6fa69e16e4eb2a26a9a623, browser-harness 0.1.13과 Chromium 153.0.8010.12를 사용했다. Hermes는 임시 홈과 분리한 네트워크에서 합성 문서만 읽으며 페이지 스크립트를 차단했다. 아래 명령은 보관된 기록을 덮어쓰지 않는다.

```bash
set -eo pipefail
node optional/markup-theme-screen.cjs
for run in first repeat; do
  themes=(ipsum twentytwentythree twentytwentyfour twentytwentyfive)
  if [ "$run" = repeat ]; then
    themes=(twentytwentyfive twentytwentyfour twentytwentythree ipsum)
  fi
  for theme in "${themes[@]}"; do
    node optional/markup-theme-browser.cjs "$theme" "$run" |
      python3 -B -S -c 'from optional.markup_theme import audit, aggregate, parse
import sys
print(aggregate([audit(sys.argv[1], sys.argv[2], parse(sys.stdin.buffer.read()))])["totals"])' "$theme" "$run"
  done
done
```
