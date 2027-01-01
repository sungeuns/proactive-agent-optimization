# 판매자가 먼저 보내지 않아도 개인 에이전트가 확인할 수 있을까

2026년 12월 28일 한국 시각 · [쿠폰 시점 비교](lantern-timing.ko.md) · [공개 범위 설정](../pilot/lantern-timing.ko.md) · [에이전트 재시작 실습](../pilot/lantern-clock.ko.md)

**매장은 읽기 전용 정보만 제공하고, 사용자가 요청한 감시는 개인 에이전트가 예약하는 방식부터 시험했다.** 공식 MCP 클라이언트가 실습 도구를 찾아 실제 임시 매장의 쿠폰 확인 시각 정보를 가져왔다. 한 번만 남은 같은 쿠폰에 대해 기기 쪽의 두 설정은 기다림, 한 설정은 즉시 확인을 택했다. 판매자 측에는 사용자의 예산이나 희망 시각을 보낼 필요가 없었다.

## Adobe가 지원하는 규격과의 관계

[Adobe의 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 Personal Agent Protocol 지원과 개인 에이전트를 위한 경험을 설명한다. [프로토콜 공식 로드맵](https://personalagentprotocol.org/docs/introduction#push-notifications)은 회사 측에서 먼저 변경을 알리는 기능을 별도 과제로 둔다. [공개된 1.0 규격](https://personalagentprotocol.org/docs/1.0/spec)과 [1.1 초안](https://personalagentprotocol.org/docs/1.1/spec)을 구분했다.

- 12월 21일 갱신된 [알림 확장 제안 22번](https://github.com/personal-agent-protocol/personal-agent-protocol/issues/22)은 확인 시점에 열린 제안이었다. 관심 상품의 가격 하락을 문제 사례로 들지만, 3절의 오퍼 전달 범위는 사용자의 기존 주문이나 예약이 달라지는 경우로 한정한다. 요청한 가격 감시와 판매자가 보내는 새 쿠폰을 동일하게 취급할 근거가 부족하다. 새 행사를 먼저 보낼 수 있다고 전제하지 않았다.
- 같은 제안 7절에서 에이전트가 정상 처리할 수 있는 메시지를 수신한 상태와 사람이 직접 본 상태는 다르다. [화면 측정](lantern-timing.ko.md)에서도 매장 응답, 카트 확인, 기한 안 표시를 따로 셌다. 제안이 바뀌면 전송 범위와 수신 보고 의미를 다시 검토해야 한다.
- [Scelto의 WooCommerce 구현 보고](https://github.com/personal-agent-protocol/personal-agent-protocol/issues/117)에서는 Muse가 테스트 매장의 MCP 도구를 고른 사례를 설명한다. 고객 요청이 없을 때 쿠폰을 감시했다는 결과나 모든 매장이 발견된다는 증거로 해석할 수 없다. 이 프로젝트의 [기존 발견 예제](bindings.md)는 별도 OpenAPI 문서에 관한 것이다.

## 공식 클라이언트로 수행한 대조

[기존 MCP 실험 환경](mcp-client.md)에 설치된 TypeScript 클라이언트 2.6.0과 표준 입출력으로 연결했다. 협상한 프로토콜 버전은 2025-11-25였다. [실험 클라이언트](../optional/lantern_mcp.cjs)가 직접 이름을 지정해 목록을 조회했다. [판매자 도구](../examples/lantern/merchant.py)는 `get_coupon_timing` 한 가지만 제공한다. 상품 구매, 카트, 발송, 메시지 구독과 결제는 제공하지 않는다.

| 관측 경로 | 정상 조회 | 잘못된 입력 거절 | 60초 뒤 확인 | 종료만 고려 | 종료와 한도 모두 고려 |
| --- | ---: | ---: | --- | --- | --- |
| 고정 합성 판매자 | 2 | 4 | 대기 | 대기 | 지금 |
| [WooCommerce 임시 매장](../optional/lantern_mcp.py) | 2 | 4 | 대기 | 대기 | 지금 |

임시 매장에서는 실제 고정 쿠폰의 사용 한도를 두 번으로 두고 한 번을 임시 점유했다. 만료는 지정하지 않았다. 도구는 새 조회 표지로 익명 공개 응답의 `X-OfferWatch-Timing`만 읽는다. 두 경로 모두 텍스트와 구조화된 결과가 같았다. 같은 조회 표지 재사용, 잘못된 표지, 예산 추가, 표지 누락은 거절했다. 표지는 중복을 확인하는 일회용 값이고 인증을 대신할 수 없다.

에이전트는 같은 공개 자료를 보며 조기 허용과 한도 신호 사용을 로컬에서 다르게 설정했다. 조기 허용을 껐거나 종료 시각만 고려하면 대기했다. 둘 다 켜면 바로 카트를 확인할 시점이다. **여기서 측정한 것은 조회와 시각 선택까지다.** 재시작, 카트와 화면은 각각 별도 실험이다. 실제 Poppy 회사 등록, 원격 전송, Muse 또는 다른 회사 에이전트의 자율 선택, 실제 이용자의 장기 수신은 검증하지 않았다.

## 재현

작은 실습 ZIP에서는 [합성 판매자와 입력 검사](../tests/test_lantern_mcp.py)를 별도 의존성 없이 실행한다.

```sh
python3 -B -m unittest discover -s tests -p test_lantern_mcp.py
```

전체 프로젝트에서 [선택형 클라이언트 설치 안내](mcp-client.md)를 따른 뒤 아래 명령을 사용한다. 두 번째 명령은 일회용 WooCommerce 시험 환경도 필요하다. 외부 MCP 주소나 실제 고객 계정은 받지 않는다.

```sh
node optional/lantern_mcp.cjs --sample
node optional/lantern_mcp.cjs --lab
```
