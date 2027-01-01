# 첫 가격과 행사 번호가 같을 때, 상품 설명 저장 후에도 구별할 수 있나

**행사 번호 바로 앞에 # 한 글자를 붙이면 이번 28개 문장에서 모두 가격 인하와 마감 연장을 다시 읽을 수 있었다.** 전용 속성을 남긴 방식도 28개를 모두 읽었다. 일반 문구에 사용한 판독기는 처음부터 값이 같아 28개 모두 판단을 보류했다. 이 결과는 예약 공지의 문장을 해석한 것이다. 확인 당시 실제 판매가는 여전히 15만 원이었다.

[독립 문구 28개](../optional/unseen_extra.py) · [매장 실행기](../optional/unseen_store.py) · [상품 설명 관측 원문](../results/unseen-store.json) · [오프라인 검사](../tests/test_unseen_store.py)

## 무엇을 바꾸고 무엇을 고정했나

두 번째 문구 모음은 확정 통보를 받은 뒤 SHA-256 `b04a2822e121aebd5ba33a8388befb3d6ca3c07a9401389af5c2e42f0b88f507`을 확인하고 열었다. 모든 문구에서 같은 상품 `LT-83`과 행사 번호 `105000`을 사용했다. 최초 공지의 105,000원이 다음 공지에서 95,000원으로 내려가고, 2027년 3월 2일의 마감이 UTC 11시 00분 10초에서 12시로 연장됐다. 시작은 UTC 3월 1일 9시로 같았다.

[이전 상품 저장 실험](store-return.ko.md)과 같은 WooCommerce 11.4.1 및 WordPress 7.2 환경에서 `unfiltered_html` 권한이 없는 기본 상점 관리자를 사용했다. 매장과 계정은 각각 하나다. 28개 문구 × 3개 형식 × 최초·인하 공지를 같은 공개 상품 ID 10에 차례로 적용했다. 매번 [상품 수정 API](https://developer.woocommerce.com/docs/apis/rest-api/v3/products)로 가격, 시작·종료와 설명을 함께 저장하고, 별도의 PHP 실행에서 비회원 [Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)로 상품의 설명을 다시 받았다.

| 설명 형식 | 작성한 HTML과 바이트 일치 | 제출한 문장과 텍스트 일치 | 첫 HTML과 후속 텍스트로 정확히 복원 | 일반 HTML 대비 문단당 추가 바이트, 작성 / 공개 |
|---|---:|---:|---:|---:|
| 일반 HTML | 56/56 | 56/56 | 0/28 | 0 / 0 |
| Microdata와 전용 속성 병기 | 0/56 | 56/56 | 28/28 | 341 / 171 |
| 행사 번호 앞에 # 표시 | 56/56 | 56/56 | 28/28 | 1 / 1 |

저장한 상품 본문과 Store API 설명 필드는 168건 모두 일치했다. 병기한 문단에서는 Microdata가 사라졌고 `data-ow-card`와 여섯 `data-ow-field`가 남았다. # 방식은 [기존 보정 규칙](../optional/unseen_hint.py)으로 붙어 있는 필드 사이에 공백을 넣고 행사 번호 앞에 #을 넣었다. 이번 28개 문구는 추가로 공백을 넣을 자리가 없어 각각 정확히 1바이트만 늘었다. 바이트는 각 설명 문자열의 UTF-8 크기로 측정했다. 공개 HTML 전체나 네트워크 전송량으로 해석할 수 없다.

## 판독 과정과 한계

* 첫 HTML은 실제로 저장 후 공개된 값을 사용했다. 다음 문장은 다시 받은 설명에서 태그를 제거하고 문자 참조를 해석한 텍스트다. 브라우저의 줄바꿈, 번역, 요약, 화면 낭독은 재현하지 않았다.
* 일반 HTML은 [plain_example](../optional/unseen_readers.py)에 상품 코드와 첫 문구의 여섯 필드 경계를 줬다. 이 판독기는 동일한 두 값의 역할을 구분하지 못하면 보류한다. 전용 속성과 # 방식은 [reread](../tools/sale_card.py)에 신뢰한 최초 여섯 값의 원본도 제공했다. 판독기가 받는 정보와 규칙이 다르므로 표현 형식만의 일반적 효과를 추정할 수 없다.
* 정확한 복원은 여섯 값 모두가 일치한 경우다. 저장 전 원문을 판독해도 각 방식의 복원 건수는 같았다. 같은 상품의 행사 표지가 유지됐다는 사실로 사용자 동의가 계속 유효하다고 결론 내릴 수 없다.
* 표본의 시작·종료는 측정일보다 뒤였다. 모든 응답에서 `on_sale`은 거짓이고 가격은 150,000원이었다. 예약 조건은 판매자 저장값과 일치했으나 즉시 구매 가능한 95,000원으로 안내할 근거는 없었다. 주문, 알림 발송, 실사용자 대상 노출은 없었다.

## 저장된 예시 다시 읽기

```python
import json
from optional.unseen_store import OUT, ORIGINAL, sentence
from tools.sale_card import reread

sample = json.loads(OUT.read_bytes())["rows"]["extra-01"]["cue"]
print(reread(ORIGINAL, sample["start"]["html"], sentence(sample["cut"]["html"])))
```

`python3 -B -m optional.unseen_store`로 전체 기록을 다시 검사한다. `--measure`를 추가하면 준비된 임시 매장에서 재측정하고 결과 파일을 갱신한다. 요청은 WordPress 프로세스 내부에서 처리했다. 자료의 `offerwatch.invalid` 주소는 실험 내 식별용이며 외부에서 접속할 수 없다.
