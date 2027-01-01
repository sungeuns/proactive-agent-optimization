# 매장이 할인 시간을 고쳤을 때 개인 에이전트를 깨우는 방법

2026년 12월 28일 한국 시각 · [판매자 측 관측 코드](../optional/lantern_knock.php) · [개인 에이전트의 타이머](../tools/lantern_knock.py) · [현재가와 예고 시각을 구분한 실험](lantern-forecast.ko.md)

**한 번에 여러 상품의 행사를 예약하는 WooCommerce 매장과, 기존 일정 조회를 유지할 수 있는 에이전트 운영자부터 함께 시험한다.** 매장은 변경을 공개해도 되는 상품만 고른다. 개인은 관심 상품과 가격 상한을 기기에 보관한다. 매장 공지를 받으면 에이전트는 기존 조회를 앞당길지 결정한다. 실제 표시 여부는 최신 가격과 배송비까지 확인한 후에 결정한다.

예를 들어 판매자가 오후 3시에 시작하던 30분 행사를 오후 1시로 앞당겼다고 하자. 매장이 새 시각을 페이지에 공개하면 에이전트는 수정 공지를 받고 페이지를 한 번 읽은 뒤 1시 직후 두 번째로 읽을 수 있다. 새 시각을 공개하지 않는 매장은 행사가 실제로 시작됐을 때만 공지하는 경로를 시험한다. 이 경우 에이전트가 이미 두 번을 다 썼거나 개시 공지가 늦으면 기회를 잃는다. 이 예시는 [세부 비교 계획](lantern-knock-plan.ko.md)의 두 경로를 설명한다.

## 매장 안에서 걸러야 할 두 사건

| 관찰할 사건 | 매장이 확인할 지점 | 전달 시 주의할 점 |
|---|---|---|
| 예약 시각 수정 | WooCommerce 11.4.1의 [변경 필드 통지](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-product-data-store-cpt.php#L1005-L1018)에서 `date_on_sale_from` 또는 `date_on_sale_to`를 확인한다. 그다음 [상품 저장 훅](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-product-data-store-cpt.php#L402-L418)에서 대상 상품을 대조한다. [WordPress의 콜백 인자 수](https://developer.wordpress.org/reference/functions/add_action/)는 둘 다 2로 지정한다. | 설명을 고친 것만으로 개인의 제한된 재조회 기회를 쓰지 않는다. 시작일과 종료일을 함께 지우는 취소도 변경 후보로 남긴다. 매장 운영자의 [편집 권한](https://developer.wordpress.org/reference/functions/current_user_can/)과 변경 사실을 공개할 권한은 따로 확인한다. |
| 예약 할인가 적용 | [시작 처리 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/wc-product-functions.php#L663-L749)는 일정과 가격을 다시 보고 적용을 건너뛸 수 있다. 적용 때는 상품을 저장한 뒤 `_price`를 직접 갱신한다. | 시작 작업이 끝난 뒤 원본을 다시 읽는다. [임시 매장 실험](woo-hooks.md)에서 저장 훅 안의 이전 금액만 사용하면 개시 두 건을 모두 놓쳤다. 날짜 수정 공지와 실제 개시 공지를 구분한다. |

매장에 이미 `product.updated`가 있다면 매장이 관리하는 수신기에서 먼저 받는다. [기본 토픽](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php#L1098-L1102)은 옵션 상품 수정까지 포함한다. [웹훅 작성자 권한](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php#L475-L498)으로 만든 [REST 상품 본문](https://developer.woocommerce.com/docs/apis/rest-api/v3/webhooks/)에는 공개를 승인하지 않은 정보가 섞일 수 있다. [기존 관측](nativequeue.ko.md)에서도 현재가 14만 원과 미래 할인가 9만 4천 원이 함께 들어갔고, 세 차례 수정이 최종 예약 한 건으로 합쳐졌다. 매장 내부에서 원본과 대조한 뒤 공개용 필드만 새로 만든다.

## 같은 공지를 두 경로로 제공하는 제안

- **공개 Atom 피드**에는 매장이 허용한 상품 코드와 변경 순번만 업무 정보로 싣는다. [Atom 항목 ID](https://www.rfc-editor.org/rfc/rfc4287.html#section-4.2.6)는 동일 공지 재발행 때 유지하고 별개 공지에는 새 값을 쓴다. [수정 시각](https://www.rfc-editor.org/rfc/rfc4287.html#section-4.2.15)은 공지의 수정 시각이다. 할인 예정 시각으로 해석하지 않는다. 항목 ID, 제목, 수정 시각 등 피드 형식에 필요한 정보도 공개되므로 편집 시점 자체가 기밀이면 발행을 보류한다.
- **짧은 행사**에는 상시 수신 서버가 있는 운영자가 같은 피드의 [WebSub 허브와 정식 주소](https://www.w3.org/TR/websub/#discovery)를 확인한다. 허용한 허브에만 HTTPS로 요청하고, [대기 중인 구독 의사와 실제 임대 기간](https://www.w3.org/TR/websub/#verification-details)을 확인하고 만료 전에 갱신한다. 구독마다 별도 비밀값을 지정해 [서명을 검증](https://www.w3.org/TR/websub/#signing-content)한다. [WebSub 전송 규칙](https://www.w3.org/TR/websub/#content-distribution)에 따라 허브가 이미 보낸 Atom 항목을 생략하거나 특정 공지의 재시도를 끝낼 수 있다. 수신 성공 응답만으로 알림 성공을 세지 않는다. [WordPress WebSub 기본 설치 실험](sub-native.ko.md)에서는 상품·쿠폰·배송 변경 11건의 발행 요청이 0건이었다. 매장에서 발행이 실제로 일어나는지 먼저 검사한다.
- **긴 행사와 도입 전 대조**에는 [Home Assistant Feedreader](https://www.home-assistant.io/integrations/feedreader/)에서 같은 Atom 주소를 읽어 자동화 이벤트를 관찰할 수 있다. 이 경로는 기본 한 시간 간격으로 조회한다. 여러 사람의 관심 상품을 매장별 공용 피드로 받으면 상품별 콜백 주소를 허브에 등록할 필요가 줄어든다. 허브에는 매장과 수신처의 연결이 남을 수 있다.

각 경로의 수신기가 인증과 공개 범위를 확인한 후, 일정 수정용 피드와 개시용 피드를 구분해 `{"sku":"LEAD-B","seq":42}`처럼 두 필드만 타이머에 넘긴다. 순번은 매장·주제·상품별로 마지막 처리 값을 저장하고 중복과 역순을 거른다. 누락이 의심되면 남은 조회 한도 내에서 승인한 원본을 대조한다. 공지의 링크를 그대로 열거나 공지로 동의를 연장하지 않는다. 사용자의 목표가, 주소, 쿠폰, 비공개 상품 코드와 카트는 공유하지 않는다. 이 단락의 공개 피드와 허브는 도입 제안이다.

## 한 번에 21개를 고치면 21번째 상품은 어떻게 될까

[Home Assistant 2026.12.3의 기본 설정](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/feedreader/const.py#L10-L14)은 조회당 20개다. [설정에서 상한을 바꿀 수 있다](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/feedreader/config_flow.py#L137-L150). [원본 메서드 세 개](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/feedreader/coordinator.py#L172-L232)를 분리 실행해 보니, 앞에서부터 상한까지 남긴 다음 이전 조회에서 저장한 가장 늦은 시각을 초과하는지 비교했다.

합성 입력은 관심 상품마다 공지 하나씩을 같은 시각에 발행한 경우다. 이전 처리 시각보다 1초 뒤에 발행하고, 다음 조회에서는 같은 공지들을 역순으로 다시 제공했다. 맨 끝에 밀렸던 상품이 두 번째에는 맨 앞에 오게 했다.

| 공지 개수 | 기본 설정의 첫 조회 이벤트 | 기본 설정의 역순 재조회 추가 이벤트 | 처음부터 상한을 공지 수로 맞춘 경우의 총 이벤트 |
|---:|---:|---:|---:|
| 20 | 20 | 0 | 20 |
| 21 | 20 | 0 | 21 |
| 200 | 20 | 0 | 200 |
| 2,000 | 20 | 0 | 2,000 |

상한을 두 번째 조회에서만 공지 수로 올린 네 조건에서도 추가 이벤트 수는 모두 0개였다. 같은 시각의 두 공지가 한 조회에 들어오면 둘 다 발생했지만, 조회 두 번에 하나씩 들어오면 첫 건만 발생했다. 1초 늦은 시각의 공지를 먼저 받고 과거 공지가 뒤늦게 보이는 경우도 후자는 빠졌다. 같은 ID를 1초 뒤 수정하면 이벤트가 두 번 발생했다. **수신 시각만으로 중복과 누락을 동시에 해결하기 어렵다.** 이미 놓친 항목은 상한을 올린 뒤에도 원본과 별도로 대조한다.

실무에서는 조회 한 번에 상한만큼 이벤트가 발생하면 누락 가능성을 표시한다. 매장이 확인한 최대 동시 수정량을 반영해 첫 설정을 정하고, 재시작이나 피드 중단 뒤에는 운영자가 보관한 상품별 최종 순번과 매장의 공개 목록을 맞춰 본다. 화면에 보인 이벤트가 상한보다 적더라도 위의 시각 역전 사례가 있을 수 있다. 원본 대조에 드는 비용도 기록한다.

이 수치는 파싱이 끝난 가상 항목에서 발생한 내부 이벤트 수다. 실제 매장별 동시 수정 분포, XML 파싱, 네트워크, Home Assistant 전체 설치, 카트와 기기 표시는 측정하지 않았다. 상한을 키우는 비용과 실제 기회 회복도 따로 재야 한다.

## 첫 매장에서 계속 사용할지 결정하는 기준

1. **판매자**는 지금 쓰는 예약 편집 화면에서 상품 하나를 골라 공개 예정 내용을 미리 본다. 실제 발행은 끄고 설명 수정, 일정 앞당김, 연기, 취소, 동시 수정 21건으로 대조한다. 공개 범위를 벗어난 항목이 하나라도 있으면 중단한다. 허브 전송과 공용 피드 조회까지 합한 요청 수·바이트·발행 지연을 기기 표시 추가 성공 수와 함께 제시한다.
2. **에이전트 운영자**는 같은 대상에 기존 일정 확인을 유지한 상태로 새 경로의 발송을 끈다. 두 경로 모두 등록 이후 공개 조회 최대 두 번, 개인 카트 한 번으로 고정한다. 공지는 첫 건 누락, 중복, 역순, 지연, 중간 동의 철회까지 넣어 대조한다. 기존에 잡던 기회를 잃으면 해당 경로의 교체를 보류한다.
3. **개인**은 관심 상품 하나와 결제 총액 한도를 지정하고 즉시 해지할 수 있어야 한다. 무동의·한도 초과·마감 후·중복 표시가 한 번이라도 있으면 개인 발송을 중단한다. 유효한 행사 중 기기에서 마감 전에 정확히 한 번 표시된 비율과 누락 수를 함께 본다. 신규 가입이나 허브 접수 건수로 대체하지 않는다.

<details>
<summary>필터와 이벤트 수를 오프라인에서 재현하기</summary>

위에 링크한 2026.12.3 버전의 전체 `coordinator.py`를 로컬에 두고 그 폴더에서 실행한다. 사용한 환경은 Python 3.14.6이다. 원본 172~232행의 지문을 확인한다. 콜백 등록, 이벤트 버스와 저장소만 메모리에서 흉내 내고, 마지막 시각은 각 조회가 끝날 때 이어 받는다. 각 행에는 기본 상한, 처음부터 조정한 경우, 두 번째에만 조정한 경우를 차례로 출력한다. 괄호 안은 조회별 이벤트 수와 고유 ID 수다. 마지막 두 줄은 시각과 ID를 바꾼 조건이다.

```sh
python3 -I -B -c '
from __future__ import annotations
from hashlib import sha256
import logging, sys
from time import gmtime
from types import SimpleNamespace as Box

source = "".join(sys.stdin.read().splitlines(keepends=True)[171:232])
if sha256(source.encode()).hexdigest() != "78de2254e409f1641a803fe46d0726025605e4d42c790b66442941066f332d59":
    raise ValueError("Expected coordinator.py from Home Assistant 2026.12.3")
callback = lambda method: method
_LOGGER = logging.getLogger("dry")
exec("class Reader:\n" + source)

def replay(pages, cap, second=None):
    saved, events, counts = gmtime(100), [], []
    r = Reader()
    r._storage = Box(get_timestamp=lambda key: saved)
    r._max_entries, r.url, r._feed_id = cap, "test", "test"
    r._log_no_entries = lambda: None
    r.hass = Box(bus=Box(async_fire=lambda kind, item: events.append(item["id"])))
    r._event_type = "feedreader"
    for index, page in enumerate(pages):
        if index == 1 and second is not None:
            r._max_entries = second
        r._feed = Box(entries=[dict(id=i, updated_parsed=gmtime(t)) for i,t in page])
        r._filter_entries()
        counts.append(len(r._publish_new_entries()))
        saved = r._last_entry_timestamp
    return counts, len(set(events))

for n in (20, 21, 200, 2000):
    page = [(i, 101) for i in range(n)]
    pages = [page, page[::-1]]
    print(n, replay(pages, 20), replay(pages, n), replay(pages, 20, n))
print(replay([[(1,101), (2,101)]],20), replay([[(1,101)], [(2,101)]],20))
print(replay([[(1,102)], [(2,101)]],20), replay([[(1,101)], [(1,102)]],20))
' < coordinator.py
```

</details>
