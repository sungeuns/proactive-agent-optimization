# 배송비가 바뀐 할인만 다시 확인하기

## 2분 시연

Python 3.11 이상과 이 버전의 `CheckEnd.pyz`를 같은 터미널에서 사용한다. 명령은 로컬 입력만 비교한다. 사이트 접속, 주문, 알림 발송은 없다.

```sh
python3 -I -B CheckEnd.pyz fare-demo
echo '{"approved":{"WX-1":46,"WX-2":47}}' | python3 -I -B CheckEnd.pyz fare-path
```

시연은 원화 단품 여섯 건의 견적을 받은 뒤 무료배송 기준만 10만 원과 93,000원 사이에서 바꾼다. 정액은 4,000원이다. `down`과 `up` 모두 가격과 마감만 비교하면 잘못된 합계가 3건이다. `selective`는 3건을 다시 확인해 잘못된 합계를 0건으로 줄인다. 최초 견적을 더하면 총 9건이다. `unknown`은 새 견적을 받아도 공개 배송비가 계속 비어 있어 6건을 모두 보류한다. 이 숫자는 가상 입력을 사용한 비교 결과다.

아래 코드는 내장 예시의 공개 목록에 가상 배송비를 넣어 두 명령을 연결한다. 표준 입력용 형식을 확인하는 예제다.

```sh
python3 -I -B - <<'PY'
import json, subprocess, sys

def check(*args, data=None):
    raw = b"" if data is None else json.dumps(data).encode()
    cmd = [sys.executable, "-I", "-B", "CheckEnd.pyz", *args]
    return json.loads(subprocess.check_output(cmd, input=raw))

example = check("notice", "example")
example["kr_single"] = True  # 가상 매장에만 적용
for row in example["products"]:
    if row["on_sale"]:
        fee = 0 if int(row["prices"]["price"]) >= 93000 else 4000
        row["extensions"]["offerwatch_fare"] = {"kr_guest": fee}
plan = {k: example[k] for k in ("approved", "products", "now_ms", "consent", "fresh", "kr_single")}
plan["cap"] = 95000
print(check("fare-pair", data=dict(plan, shared_threshold=True, any_one=True)))
print(check("fare-groups", data={"approved": plan["approved"], "size": 3}))
review = {k: v for k, v in example.items() if k != "entries"}
review["bills"] = {k: v["bill"] for k, v in example["entries"].items()}
print(check("fare-recheck", data=review))
plan["previous"] = {
    sku: {k: entry["bill"][k] for k in ("unit", "fee")}
    for sku, entry in example["entries"].items()
}
print(check("fare-plan", data=plan))
print(check("fare", data=example))
PY
```

확인 순서는 WX-5, WX-2, WX-6, WX-1이다. WX-3은 할인 철회, WX-4는 시간 부족으로 순위에서 빠진다. 기존 견적과 비교하면 WX-1·2는 배송료 변경, WX-5는 가격 변경이고 WX-6만 합계 94,000원으로 일치한다.

## 비서가 사용할 입력과 출력

### 한 가지 대안만 찾는 경우

`fare-pair`에는 `fare-plan`에서 `previous`를 빼고 `shared_threshold`와 `any_one`을 넣는다. 매장이 **같은 비회원 조건에서 모든 후보에 같은 정액과 금액 기준 무료배송만 적용**하고, 사용자가 아무 대안 하나만 원해 두 값이 모두 참일 때 쓴다. 상품별 배송료가 비어 있어도 된다. 정액과 문턱을 아는 매장은 배송 포함 합계를 계산해 그중 최저가부터 확인할 수 있다.

`check_first`는 단가가 예산 이하인 상품 중 최저가와 최고가 순이다. 최저가의 카트가 적격이면 멈춘다. 배송비 때문에 한도를 넘으면 두 번째를 확인한다. 두 상품이 같으면 한 번만 확인한다. 그 밖의 상품은 `unexamined`에 남는다. 품절, 시간 변경, 주소별 추가비, 응답 실패 또는 서로 다른 판매자가 섞이면 두 번으로 충분하다고 추론하지 않는다. 이 명령은 조회 순서만 정한다. 공개 배송료가 없을 때는 독립적인 최종 견적 확인 절차가 필요하며 `fare`는 일치 판정을 내리지 않는다.

### 여러 상품을 따로 확인하는 경우

1. `fare-groups`에 `approved`와 선택적인 `size`를 넣는다. 기본 10개씩 SKU 순으로 나눈다. 전체 승인 목록을 매장에 한 번에 보낼 필요가 없다. 모든 상품을 동시에 비교해야 하는 경우에는 쓰지 않는다.
2. 각 묶음에서 별도 승인과 조회 한도를 확인하고 최초 카트를 검산한다. 그 직후 이 묶음만 다시 읽는다. `fare-recheck`는 `fare`에서 `entries` 대신 `bills`에 SKU별 `bill`을 넣는다. `reserve_ms` 기본값은 200이다. 견적이 800ms를 넘었거나 금액이 바뀌었거나 배송비가 비어 있으면 `recheck`에 들어간다. 시간이 늦거나 상품이 없으면 `hold`다.
3. 별도로 허락된 조회만 실행한다. 재검산했다면 그 뒤에 공개 목록도 다시 읽는다. `same_amount`를 포함해 각 상품마다 최신 자격과 견적을 갖춰 `fare`로 마지막 대조를 한다. 유효시간과 철회 여부는 실제 표시 시점에도 다시 확인한다. 캐시가 갱신됐는지 알 수 없으면 `fresh`를 참으로 설정하지 않는다. 새 요청 시간만으로 과거 응답이 최신이라는 증거가 되지 않는다.

### 명령별 세부 조건

- `fare-path`는 신뢰한 한 매장의 `approved`만 받아 상대 경로를 만든다. **SKU → 상품 ID**를 1~100개 지정한다. SKU는 영문·숫자·점·하이픈·밑줄 1~64자이며 단독 `0`은 제외한다. 대소문자 차이만 있는 중복 SKU와 중복 ID도 제외한다. 요청 URL에 SKU가 보이므로 개인별 관심 목록 대신 공개 그룹을 쓸 수 있다. 호스트가 정한 매장 밖으로 요청을 보내지 않는다.
- `fare-plan`에는 위 예시의 8개 필드를 넣는다. `products`는 공개 Store API 응답 배열, `cap`은 양의 정수 원, `previous`는 이전 검산의 단가와 배송료다. 최초에는 빈 객체를 쓴다. `order`는 예상 총액이 한도 이내인 후보, 배송비 미확정 후보, 한도 초과 예상 후보 순이다. 확인 가능한 시간 여유가 4초 이하이거나 할인·재고·시각을 확인하지 못하면 `hold`로 빠진다. `changes`는 이전 기록이 있는 SKU만 비교한다. `same_amount`여도 할인 시각과 자격은 바뀔 수 있다. `recheck`와 `unknown`은 새 견적을 먼저 검토한다.
- `fare`는 `notice example`의 입력에 `kr_single`을 더한다. 승인한 각 SKU에 수량 1의 `bill`, 호스트가 검증한 `verified`, 최신 `guard`가 모두 필요하다. 마지막 견적 뒤 시작한 공개 조회의 `requested_ms`, 수신한 `observed_ms`, 대조하는 `now_ms`는 UTC 밀리초다. 견적은 1초 이내여야 한다. `fare_changed`이면 다시 견적을 받고 그 뒤 새 목록을 읽는다. `no_fare`는 배송료를 확인할 수 없다는 뜻이다. 두 경우 모두 이전 합계를 표시하지 않는다.
- `consent`, `fresh`, `kr_single`은 신뢰한 호스트가 각각 현재 동의, 원본 최신성, 아래 단품 조건을 확인한 뒤에만 참으로 지정한다. 공개 응답에서 이 값을 복사하지 않는다. `matched`는 기록끼리 일치했다는 뜻이다. 이 명령은 예산을 집행하거나 알림을 허가하지 않는다. 사용자 한도, 철회, 중복, 남은 시간과 표시 중단 시각은 호스트가 별도 확인한다.
- 표준 입력은 UTF-8 JSON 객체 하나, 최대 768 KiB다. 다시 직렬화한 상품 목록은 최대 512 KiB다. 중복 키, 실수, 알 수 없는 명령 인자, 잘못된 입력은 `{"status":"hold"}`와 종료 코드 2로 끝난다. 종료 코드 0이어도 SKU별 상태를 확인한다. 입력과 출력에는 개인 견적이 포함될 수 있어 로컬에서만 다룬다.

## 판매자 시험 매장

이미 정확한 시각과 상품별 예상 배송료가 있으면 그 자료를 사용한다. 추가 실험은 판매자가 관리하는 별도 WooCommerce 시험 매장에서 진행한다. 신뢰한 배포본의 두 PHP 파일을 빈 폴더에서 꺼내 검토한다.

```sh
python3 -I -B - <<'PY'
import zipfile
with zipfile.ZipFile("CheckEnd.pyz") as package:
    for name in ("offerwatch_catch_notice.php", "offerwatch_catch_fare.php"):
        package.extract(name)
PY
```

시험 플러그인에서 두 파일을 한 요청에 한 번씩 등록한다. PHP 승인 목록은 **상품 ID → SKU** 순이다. 아래 빈 배열에 공개를 직접 승인한 상품만 넣는다.

```php
add_action('woocommerce_blocks_loaded', static function () {
    require_once __DIR__ . '/offerwatch_catch_notice.php';
    require_once __DIR__ . '/offerwatch_catch_fare.php';
    $public = []; // 예시 [46 => 'WX-1', 47 => 'WX-2']
    if ($public && (!OfferWatch_Notice::register($public) || !OfferWatch_Fare::register($public))) {
        error_log('OfferWatch registration incomplete');
    }
});
```

- `extensions.offerwatch_notice`는 할인 시작과 종료를 UTC 정수 **초**로 준다. `extensions.offerwatch_fare.kr_guest`는 정수 원이다. 0은 예상 무료이고 누락은 미확정이다. 한쪽만 등록되면 연동을 중단하고 두 등록을 모두 제거한다.
- 한국 단일 권역, 공개 비회원, 원화 단순 실물 한 개, 세금·쿠폰·배송 등급·추가 수수료 없음, 주문당 기본 정액과 최소 금액 무료배송, 무료일 때 유료 방식 숨김을 전제한다. 정체를 모르는 요금 필터, 주소별 예외나 회원 할인, 개인 카트가 개입하면 적용하지 않는다. 관리 계정, 쿠키, 인증 헤더와 카트 토큰을 공개 요청에 넣지 않는다.
- 두 확장은 공개 상품 응답의 다른 경로에도 보일 수 있다. 등록 전 공개 범위와 승인 목록을 확인한다. 배송료 설정이 요청 안에서 재사용되므로 요청을 넘어 콜백을 유지하는 워커는 피한다. 상품가는 그대로 두고 무료 기준만 양방향으로 바꿔 새 목록과 독립된 카트의 총액을 대조한다. 캐시 무효화와 철회가 확인되지 않으면 기존 값을 폐기하고 보류한다.
