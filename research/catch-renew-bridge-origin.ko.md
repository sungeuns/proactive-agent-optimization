# 판매자가 직전 가격을 함께 공개하면 무엇을 확인할 수 있을까

배송 포함 10만 원인 상품을 본 비서가 할인 시작을 놓쳤다고 하자. 현재 가격만 담은 공지를 처음 받으면 직전 가격을 알 수 없다. 직전 순번도 공개하면 105,000원에서 100,000원으로 내려온 사실과 정상가가 유지된 시간을 같은 응답으로 확인할 수 있다.

[판매자 PHP 예제](../tools/offerwatch_renew_bridge_origin.php) · [Python 판독기](../tools/offerwatch_renew_bridge_origin.py) · [상호 검증](../tests/test_catch_renew_bridge_origin.py)

## 판매자 쪽 예제

실습 ZIP에서 `origin.php`와 `origin.py`를 같은 폴더에 풀어 쓴다. 64비트 PHP 8.1 이상에서 아래 코드로 두 형식의 본문을 만들 수 있다. 이 예제는 고정 시각의 공지를 문자열로 만들며 매장에 접속하거나 변경 사항을 전송하지 않는다.

```php
<?php
declare(strict_types=1);
require __DIR__ . '/origin.php';

$prior = [1, 1798627775068, 105000, 1];
$now = [2, 1798627776728, 100000, 1];
$end = 1798627781000;
$html = \OfferWatch\Bridge\render($now, $prior, $end, 'html');
$json = \OfferWatch\Bridge\render($now, $prior, $end, 'json');
```

각 행은 순번, 적용 시각, 배송 포함 원화 총액, 재고 있음 표시 1을 순서대로 담는다. 시각은 Unix 밀리초다. 실습 범위는 판매자 Demo, 상품 RP-01, 배송 지역 63122, 원화와 재고가 있는 상태로 고정했다. 게시자는 이 조건을 직접 확인해야 한다. 재고가 사라지면 이전 공지를 내리고 유효성을 다시 판단해야 한다.

- 직전 행을 제공할 때는 순번이 정확히 1 작고 적용 시각이 더 빨라야 한다. 직전 행을 모르면 `null`로 남긴다. 오래된 다른 행을 끌어오지 않는다.
- 마감은 현재 적용 시각보다 뒤여야 한다. 순번과 총액은 1~999,999,999 범위의 정수, 시각은 1~253,402,300,799,999 범위의 정수다.
- HTML에서는 판매자, 상품, 배송 지역, 가격, 재고와 밀리초 단위 UTC 시각을 사람에게 보이는 문장으로 제공한다. JSON에서는 같은 정보를 이름이 있는 필드로 구분한다. 어느 쪽에도 비서의 예산, 관심 등록 여부, 지역별 구독자 목록과 고객 식별자를 넣지 않는다.

| 위 가격 예제의 UTF-8 본문 | 현재만 | 직전 포함 | 추가 크기 |
| --- | ---: | ---: | ---: |
| 한국어 HTML | 264바이트 | 364바이트 | 100바이트 |
| JSON | 166바이트 | 235바이트 | 69바이트 |

한 번의 응답 본문 크기다. 순번과 금액의 자릿수에 따라 달라진다. HTTP 헤더, 압축 및 재조회 비용을 포함하지 않는다.

## 비서 쪽 예제

압축을 푼 폴더에서 Python 3.12 또는 3.14로 실행한다. 저장소에서는 첫 줄의 가져오기를 `from tools.offerwatch_renew_bridge_origin import parse, render`로 바꾼다.

```python
from origin import parse, render

now = [2, 1798627776728, 100000, 1]
prior = [1, 1798627775068, 105000, 1]
end = 1798627781000
for fmt in ("html", "json"):
    raw = render(now, prior, end, fmt)
    offer = parse(raw, fmt)
    assert offer == {"record": now, "prior": prior, "end": end}
    assert offer["record"][1] - offer["prior"][1] == 1660
    assert parse(render(now, None, end, fmt), fmt)["prior"] is None
```

직전 가격은 1,660ms 유지됐다. 관심 등록이 그 구간 중간에 이뤄졌다면 비서가 등록 이후의 시간만 다시 계산한다. 예를 들어 정상가 적용 600ms 뒤에 관심을 등록했다면 1,060ms만 인정되므로 1,200ms 유지 조건을 충족하지 않는다.

판독기는 이 실험에서 발행하는 고정된 두 형식만 허용한다. UTF-8 본문이 1,024바이트를 넘거나, 판매자가 다르거나, JSON 키가 중복되거나, HTML 문장과 시각 표기가 달라지면 거부한다. 임의의 쇼핑몰 HTML을 읽는 성능은 측정하지 않는다.

**판독에 성공해도 알림을 보낼 수 있다는 뜻은 아니다.** 기기에서는 출처, 이전에 수신한 순번, 현재 시각과 마감, 동의 상태 및 최신 장바구니 합계를 다시 확인한다. 위의 공지 시각을 지났다면 실습용 기록으로만 다룬다.

## 검증

저장소 최상위에서 `python3 -B -S -m unittest tests.test_catch_renew_bridge_origin`을 실행한다. PHP 실행기가 있으면 한국의 시간대 설정에서도 UTC 경계와 윤일을 포함한 정상 입력 10개를 바이트 단위로 비교하고 오류 입력 95개의 거부를 확인한다. 실행기가 없으면 PHP 대조 한 건을 건너뛰고 Python 검사 7건을 실행한다.
