# OfferWatch · Proactive Agent Optimization

[English](README.md) · [웹사이트](https://sungeuns.github.io/proactive-agent-optimization/) · [규격 0.2](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=ko#contract) · [30개 예제 검사](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=ko#check) · [오프라인 데모](docs/index.html) · [전체 연구 목록](RESEARCH.ko.md)

**OfferWatch**는 커머스와 개인 AI 비서가 사용자가 요청한 가격 알림을 처리하기 위한 상호운용 규격 초안입니다. 매장은 상품의 변경 번호를 알리고, 비서는 배송 포함 총액을 다시 확인합니다. 예산과 알림 동의는 비서 안에 남습니다. [Python·JavaScript 키트 받기](https://sungeuns.github.io/proactive-agent-optimization/downloads/OfferWatch-0.2.0.zip)

## 매장과 비서 연결하기

- **판매자**는 [변경 신호와 가격 조회](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=ko#merchant)를 구현하세요. [예시나 매장 CSV에서 재할인을 찾아보세요](docs/renew-roundtrip.ko.html#shop). 비서의 기록을 더하면 마감 전에 알림이 떴는지 확인할 수 있습니다.
- **비서 개발자**는 [승인과 중복 검사](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=ko#agent)를 확인하세요. [알림을 재생하고 실습 ZIP을 받으세요](docs/renew-roundtrip.ko.html). [로컬 실행 안내](pilot/renew-roundtrip.ko.md)를 따라 결과를 확인하세요.

<details><summary>판매자 · 다른 상품 파일로 실습하기</summary>

[오프라인 실습](docs/lantern-latch.ko.html)을 브라우저에서 열고 **재진입 뒤 인상 예시**를 누르세요. 매장 계정은 필요 없습니다. 비서가 연결을 잃은 사이 합계가 99,000원 → 100,001원 → 98,000원 → 100,000원으로 바뀌었습니다. 예산이 10만 원이라면 마지막 두 가격만 봐서는 새 할인을 놓칩니다. 중간에 예산을 넘긴 기록이 있으면 98,000원부터 할인이 다시 시작됐음을 알 수 있습니다.

| 보유한 자료 | 바로 해 볼 일 |
| --- | --- |
| 원화 Google 상품 파일 여러 장 | [배송비를 더해 비교](docs/lantern-latch-feed.ko.html) · [방법과 한계](research/lantern-latch-feed.ko.md) |
| 예정된 할인과 기획 이력 | [행사 기간 확인](docs/launch.ko.html) · [가격표를 내 비서에 연결](docs/renew-connect.ko.html) · [로컬 MCP 실행](pilot/renew-connect.ko.md) · [할인 시간과 알림률 비교](research/catch-renew-connect.ko.md) · [내 매장에 행사 번호가 필요할까?](docs/catch-ledger.ko.html) · [여러 상품을 두 번만 확인한다면](docs/catch-window.ko.html) · [매장·비서 연결](pilot/catch-window.ko.md) · [예고가 빠진 상품까지 비교](docs/catch-window.ko.html#partial) |
| 네이버 상품 목록 JSON 또는 Shopify 상품 CSV | [지난 가격과 비교해 재할인 찾기](docs/catch-proof.ko.html) |

</details>

## 알림이 달라진 조건

**화면을 그대로 두고 HTML 구조만 바꾸면 어떨까요?** WooCommerce 네 테마에서 상품 설명을 감싼 article 태그 한 쌍을 빼자 OpenClaw Markdown의 기한 내 알림이 40건 중 23건에서 39건으로 늘었습니다. Hermes 브라우저 본문은 39건 그대로였습니다. JSON-LD만 추가했을 때는 두 도구 모두 변화가 없었습니다. [두 도구 비교](docs/markup-shape.ko.html#themes) · [여섯 가지 방식 비교](docs/markup-shape.ko.html) · [내 추출문과 장바구니 점검](docs/markup-channel.ko.html#check) · [실측 결과와 한계](research/markup-theme.ko.md) · [우리 매장 재방문 응답량 계산](docs/markup-shape.ko.html#wire-model) · [같은 가격표에서 놓친 할인 찾기](docs/markup-origin.ko.html)

**내 비서가 배송비를 읽을 수 있을까요?** 화면에 같은 문장과 가격을 두고 JSON-LD에 배송료를 더했습니다. 지정 문단을 찾는 비서의 기한 내 알림은 16건 중 10건에서 16건으로 늘었습니다. OpenClaw로 본문을 추출한 두 방식은 각각 14건으로 같았습니다. [문장 위치 비교와 매장용 코드 만들기](docs/markup-channel.ko.html) · [실험과 반례](research/markup-channel.ko.md)

**비서가 재시작해도 새 할인을 잡을까요?** WooCommerce에서 배송비만 적은 두 방식은 각각 12건 중 8건을 제때 표시했습니다. 포장비도 본문에 적자 같은 횟수의 장바구니 확인으로 각각 12건을 표시했습니다. 동일한 여섯 사례를 두 번씩 측정한 실험입니다. [포장비 표시 전후 비교](docs/markup.ko.html#liveLab) · [실측 결과와 한계](research/markup-live.ko.md)

**같은 페이지에 JSON-LD만 더해도 효과가 있을까요?** 모의 수신함으로 확인한 8쌍에서 CSS로 가격을 찾는 비서가 JSON-LD를 보조로 쓰면 유효 알림이 2건에서 4건으로 늘었습니다. 만료 알림도 2건에서 4건으로 늘었습니다. ‘현재 총액’ 문구를 읽는 비서는 양쪽 모두 4건을 제때 알렸습니다. [판독기와 전송 지연 바꿔 보기](docs/markup.ko.html) · [내 CSV로 비교하기](pilot/markup.ko.md) · [오프라인 검증 도구](docs/downloads/offerwatch_compare.js?raw=1)

[3초 A/B 결과](research/markup-trial.ko.md) · [전송 지연과 기기 시계 실험](research/markup-delivery.ko.md) · [24개 동시 감시와 매장 조회 횟수 계산](docs/markup-flight.ko.html)

**WooCommerce에서 어떤 정보가 도움이 됐을까요?** 요청마다 카트를 한 번만 확인하면 HTML과 기본 Product는 각각 18건 중 10건을 잡았습니다. 현재 배송료를 본문이나 JSON-LD에 적으면 둘 다 18건을 잡았습니다. HTML에 재확인 기회를 줘도 18건을 잡았고 카트 조회는 36회, 배송료를 표시하면 18회였습니다. 같은 실험을 두 번 재생한 합계입니다. [방식 바꿔 보기](docs/markup.ko.html#shipping) · [가격 이력 검산](pilot/markup.ko.md#배송료와-장바구니-확인-시점) · [실험과 한계](research/markup-shipping.ko.md)

**배송비가 바뀌었다는 표시만으로 충분할까요?** 아마존 두 기간의 기록에서 배송료 변화가 즉시 표시된다고 가정하면 등록을 포함한 장바구니 확인이 52.2%, 35.9% 줄었습니다. 표시가 한 단계만 늦어도 적격 기회를 놓쳤습니다. [등록 비용과 지연 비교](docs/markup.ko.html#revisionStudy) · [내 CSV로 실습](docs/markup.ko.html#rateLab) · [가정과 반례](research/markup-versions.ko.md)

**다른 상품이 먼저 할인되면 어떻게 될까요?** 두 상품 실험에서 매장 전체 신호에 곧바로 반응하면 12건 중 3건을 제때 알렸습니다. 비서가 상품과 배송 포함 금액을 함께 대조하면 HTML 표에서 11건, JSON에서 12건을 알렸습니다. 한 건은 가격 재확인 응답이 늦었습니다. [직접 조건 바꾸기](docs/renew-sift.ko.html) · [실측 결과](research/catch-renew-sift.ko.md) · [비서 개발 예제](pilot/renew-sift.ko.md)

[오프라인 재생 키트](docs/downloads/OfferWatch-Sift.zip?raw=1)를 받아 Python 3.12 이상에서 `python3 -I -B -S OfferWatch-Sift.zip demo both`를 실행해 보세요. 설치나 로그인 없이 공개 신호, 할인 재확인, 실제 화면에 나타난 시각을 JSON으로 비교할 수 있습니다.

[OpenClaw 스킬과 격리 실습](pilot/renew-sift-skill.ko.md) · [비서가 다시 켜지면 알림이 올까요?](research/catch-renew-rejoin.ko.md)

<details><summary>비서 개발자 · 연동 예제와 오프라인 실습</summary>

[상품 파일 비교 화면](docs/lantern-latch-feed.ko.html)에서 `OfferWatch-Latch.zip`을 받으세요. 데모를 실행하려면 Linux와 Python 3.11 이상이 필요합니다. 다운로드 폴더나 전체 배포본을 푼 폴더에서 아래 명령으로 ZIP을 직접 실행합니다. 별도 패키지나 API 키는 필요 없습니다.
```sh
python3 -I -B OfferWatch-Latch.zip demo
```
소스 코드를 받은 경우 저장소 최상위 폴더에서 같은 키트를 만들어 실행합니다.
```sh
python3 -B -m optional.lantern_latch_kit --write
python3 -I -B artifacts/OfferWatch-Latch.zip demo
```
[판매자와 기기 실습 안내](pilot/lantern-latch.ko.md) · [Offer Watch 동작 규약](PROFILE.md) · [로컬 연동 검사](CONTRIBUTING.md)

**재시작 뒤에도 같은 상품을 지켜보려면** 비교 화면에서 상품을 선택하고 ‘재시작해도 이 상품 계속 확인하기’를 여세요. ZIP의 `follow` 명령으로 등록한 예산과 미처리 후보를 내 기기에 보관합니다. 판매자는 이전 마지막 상품 파일 한 장과 새 파일로 이력을 이을 수 있습니다. [재시작 실험과 사용법](research/lantern-latch-return.ko.md)

</details>

기존 항목과 제목은 [전체 연구 목록](RESEARCH.ko.md)에 보존했습니다. 예전 북마크는 주소의 `README.ko.md`를 `RESEARCH.ko.md`로 바꾸고 `#` 뒤의 항목을 그대로 두면 됩니다.

[새 0.2 규격과 해당 키트](docs/spec/0.2/README.md)에 [Apache-2.0](docs/spec/0.2/LICENSE)을 적용합니다. 저장소 전체에 적용되는 라이선스는 없습니다. 외부 데이터는 원출처의 조건을 따릅니다.
