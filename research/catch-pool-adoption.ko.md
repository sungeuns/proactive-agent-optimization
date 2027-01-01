# 여러 개인 비서가 같은 가격표를 함께 읽어도 되는 조건

2026년 12월 29일 · [검증 계획](catch-pool-plan.ko.md) · [공개 목록 판독기](../tools/offerwatch_catch_notice.py) · [공동 조회 코드](../tools/offerwatch_catch_pool.py) · [기존 매장 연동](../pilot/catch-notice.ko.md)

**같은 매장의 공개 상품을 짧은 간격으로 확인하는 비서가 이미 한 서비스 안에 여럿 있을 때 먼저 시험한다.** 상품별로 새 장바구니 견적을 받은 뒤, 매장에 목록을 요청하기 직전에 참여자를 확정한다. 요청을 보낸 뒤 도착한 비서는 다음 조회에 넣는다. 응답이 아직 오지 않았더라도 매장은 이미 가격표를 읽었을 수 있다.

## 어떤 기능을 먼저 쓸까

| 필요한 일 | 기존 선택지와 도입 판단 |
|---|---|
| 한 사람이 원하는 가격까지 기다리기 | [Google 쇼핑 가격 추적](https://support.google.com/googleshopping/answer/13971184?hl=en)은 지원 시장에서 상품 옵션과 목표 가격을 정해 앱 알림·메일을 받을 수 있다. 해당 조건이면 이미 쓸 수 있는 선택지다. |
| 브랜드가 비서의 행동을 파악하고 맞춤 할인을 제시하기 | [Adobe 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 변경 기록](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)은 방문과 작업 분석, 판매자·사용자 동의에 따른 상품과 판촉 제안 경로를 설명한다. 이 두 자료에서 견적 이후의 후발 요청을 어떻게 묶고 마감 전 오표시를 얼마나 줄였는지 비교한 수치는 찾지 못했다. |
| 한 구매자의 여러 상품을 함께 조회하기 | UCP는 [REST의 `POST /catalog/lookup`](https://ucp.dev/latest/specification/shopping/catalog/rest/)과 [MCP의 `lookup_catalog`](https://ucp.dev/latest/specification/shopping/catalog/mcp/)를 정의한다. [Catalog 명세](https://ucp.dev/latest/specification/shopping/catalog/)는 가격·재고가 세션에 따라 다를 수 있어 재검증 없이 다른 세션에서 재사용하지 않도록 권고하며 결제 단계의 확인을 최종 기준으로 둔다. 개별 구매자 문맥의 일괄 조회에 적합하다. |
| 서로 다른 구매자의 비서가 같은 공개 할인 마감을 재확인하기 | [WooCommerce 공개 상품 API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)는 SKU 여러 개를 한 요청에 받는다. 판매자가 신선한 할인 기간과 동일한 비회원 가격을 보장하는 경로에만 아래 방식을 적용한다. [장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)는 현재 세션 또는 로그인 사용자별로 분리한다. |

로그아웃 상태를 공유의 근거로 삼으면 안 된다. [WooCommerce Store API](https://developer.woocommerce.com/docs/apis/store-api/)는 인증 없이도 쿠키로 고객 상태를 반영한다. [Personal Agent Protocol 1.0의 세션 규칙](https://personalagentprotocol.org/docs/1.0/spec)은 로그아웃한 비서의 회사 API 요청에도 `Poppy-Session`을 보낸다. 이 프로토콜을 쓰는 요청은 세션별로 유지한다. 세션을 지워서 다른 비서와 합치지 않는다. 판매자가 별도로 공개한 공통 데이터 경로만 사용한다.

## 운영자가 가장 적은 변경으로 시작하는 방법

1. **기존 호스트 안에서만 모은다.** 기존 상품 목록에 SKU별 정확한 시작·종료가 있으면 그것을 우선한다. 이 실험의 WooCommerce 판독기는 `extensions.offerwatch_notice`에 UTC 초 두 개가 있어야 한다. 한 이벤트 루프에서 매장·승인된 ID와 SKU 묶음·가격 조건별로 `PublicGroup` 인스턴스 하나를 둔다. 미리 승인한 그룹은 최대 100개 상품이다. 최초 비교에서는 추가 대기 시간을 0으로 둔다. 여러 프로세스나 별도 사용자 기기는 자동으로 합쳐지지 않는다.
2. **공개 자료와 사적 계산을 분리한다.** 공유 전송 함수에는 고정 목록의 경로만 준다. 쿠키 저장소·로그인·장바구니 토큰·회원 할인·주소별 가격이 섞이면 분리한다. 통화·세금 표시·출고 지점이나 지역별 재고가 달라질 때도 같은 결론이다. 비서마다 동의, 한도, 총액, 장바구니, 발송 이력은 독립 관리한다. 고정 목록도 매장에 그룹과 조회 시각을 드러낸다. 특정 관심사를 드러내는 그룹이거나 한 명만 쓰는 그룹은 익명성을 보장하지 않는다.
3. **각 견적마다 새로 참여한다.** `check`에 방금 끝난 견적과 해당 비서의 동의·유효성 확인 함수를 넘긴다. 대기자를 확정한 뒤 원본을 읽는다. 같은 밀리초라도 참여가 마감된 요청에는 추가하지 않는다. 도착한 값은 각 비서가 다시 확인한다. 대기 후 제시간에 표시할 수 없다면 보류한다. `matched`는 자료가 맞았다는 뜻이며 사용자에게 보였다는 증거는 아니다.
4. **앞선 참여자도 보호한다.** 매장이 첫 읽기 직후 할인을 철회하면 첫 결과도 낡는다. 신뢰한 변경 통지가 오면 `invalidate()`로 진행 중인 읽기와 이미 받은 결과를 폐기한다. 공개 범위가 바뀌면 기존 그룹을 닫고 새로 만든다. 이미 표시한 알림을 거두고 사용자 동의를 다시 확인하는 책임은 호스트에 있다. 통지나 추가 재확인이 없으면 이 구간에 생긴 변경은 놓칠 수 있다.

## 두 번째 호출이 실제로 매장까지 도착했는가

- [HTTP 캐시 규칙 §4](https://www.rfc-editor.org/rfc/rfc9111.html#section-4)는 조건이 맞으면 여러 요청을 하나의 원본 조회로 병합할 수 있게 한다. [요청의 `no-store`](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.1.5)는 이미 저장된 응답의 사용까지 금지하지 않는다. [초 단위 변경 시각](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.8.1)은 같은 초에 여러 번 변경된 표현을 구분하지 못할 수 있다. HTTP 200과 도착 시각만으로 `fresh=True`를 부여하지 않는다.
- 예를 들어 [CloudFront의 요청 병합](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/RequestAndResponseBehaviorCustomOrigin.html)은 같은 키의 후발 요청을 첫 원본 응답으로 처리한다. [클라이언트가 보낸 캐시 지시](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/Expiration.html)로 새 조회를 강제할 수도 없다. 운영자와 검산 경로를 별도로 정하고 [CachingDisabled](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-managed-cache-policies.html)로 병합을 끈 경우에도 [원본 요청 정책](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/controlling-origin-requests.html)에서 `sku`, `per_page`, `catalog_visibility`, `_fields`의 전달을 확인한다. 이 정책의 캐시 키에 쿼리는 기본 포함되지 않는다.
- 시험 매장에서 **첫 조회 후 응답 전달만 지연 → 가격은 유지하고 마감 단축 → 후발 요청 → 첫 응답 해제**를 재현한다. 첫 번째와 두 번째 읽기에 각기 다른 비개인용 시험 번호를 붙여 원본의 실제 읽기 순서와 두 본문을 대조한다. 번호를 캐시 키에 넣으면 시험하려는 병합이 사라질 수 있다. [`Cache-Status`의 `collapsed`](https://www.rfc-editor.org/rfc/rfc9211.html#section-2.6)는 이를 제공하는 프록시에서 병합을 진단할 단서다. 모든 계층이 이 헤더를 주리라고 가정하지 않는다. CDN을 실제로 시험한 결과는 아니다.

## 재현한 반례

[Go의 singleflight](https://pkg.go.dev/golang.org/x/sync/singleflight)는 같은 키에 이미 실행 중인 호출이 있으면 그 결과를 후발 호출에도 돌려준다. Go 1.26.8과 `x/sync v0.22.0`에서 첫 호출을 멈추고 후발 호출 99개를 등록한 뒤 풀었다. 각 조건 100회에 **같은 키는 후발 9,900개가 전부 첫 값을 받았다.** 새 묶음에만 다른 키를 쓰면 후발 9,900개가 전부 다음 값을 받았다. 키 변경은 호스트 내부에서만 했다. 순서를 고정한 라이브러리 동작 시험이며 현장에서 발생하는 빈도를 추정하지 않는다.

별도로 [첫 번째](../results/measured/catch-notice.json)와 [두 번째](../results/measured/catch-notice-repeat.json) 매장 기록의 변경 전·후 응답을 기존 검사기에 넣었다. 각 회차에서 변경 전 원문을 새 요청으로 잘못 표시하면 6개 모두 일치 판정을 받았다. 3번 철회, 4번 마감 단축, 5번 가격 변경을 놓쳤다. 처음 읽은 시각을 유지하면 6개 모두 오래된 자료로 보류했다. 변경 후 원문에 실제 요청 시각을 적용하면 유효한 1·2·6번만 일치했다. 이 자료의 첫 목록은 견적 전이었다. [새 화면 시험](catch-pool-plan.ko.md)은 첫 목록까지 견적 뒤로 옮겨서 요청 시작 순서의 효과를 따로 본다.

### 오프라인 재현

저장소 루트에서 실행한다. Go 모듈 캐시에 위 버전이 이미 있는 환경을 사용한다. 임시 폴더에만 예제를 쓰고 두 검사 사이에 외부 요청이나 실제 발송은 없다.

```sh
python3 -B - <<'PY'
import json, os, subprocess, tempfile
from pathlib import Path
from optional.catch_notice import example
from tools.offerwatch_catch_notice import review
go = """package main
import ("fmt"; "golang.org/x/sync/singleflight")
func main() {
    for _, key := range []string{"A","B"} {
        var n [2]int
        for range 100 {
            var g singleflight.Group
            ready, release := make(chan struct{}), make(chan struct{})
            old := g.DoChan("A",func()(any,error){
                close(ready); <-release; return 0,nil
            })
            <-ready
            var later [99]<-chan singleflight.Result
            for i := range later {
                later[i] = g.DoChan(key,func()(any,error){ <-release; return 1,nil })
            }
            close(release)
            <-old
            for _, c := range later { n[(<-c).Val.(int)]++ }
        }
        fmt.Println(key, n)
    }
}"""
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    path = subprocess.check_output(["go","env","GOMODCACHE"],text=True).strip()
    lib = Path(path) / "golang.org/x/sync@v0.22.0"
    assert lib.is_dir()
    (p / "go.mod").write_text(f"""module example.invalid/check
go 1.26
require golang.org/x/sync v0.22.0
replace golang.org/x/sync => "{lib}"
""")
    (p / "main.go").write_text(go)
    output = subprocess.check_output(["go","run","."],cwd=p,text=True,
        env={**os.environ,"GOPROXY":"off","GOTOOLCHAIN":"local","GOWORK":"off",
             "GOMAXPROCS":"2","GOCACHE":str(p/"cache")})
    print(output.strip())
    assert output.splitlines() == ["A [9900 0]","B [0 9900]"]
for suffix in ("","-repeat"):
    doc = json.loads(Path(f"results/measured/catch-notice{suffix}.json").read_bytes())
    before, after = doc["lists"]
    fresh = example(doc)
    wrong = fresh | {"products":json.loads(before["raw"])}
    original = wrong | {"requested_ms":before["requested_ms"]}
    for case in (wrong, original, fresh):
        print(" ".join(r["status"] for r in review(**case).values()))
PY
```

## 채택 기준

[기존 공개 캐시 실험](pool-cache.ko.md)에서는 공개 요청만 세면 100배였지만 개인 견적까지 세면 3.88배였다. 이번에도 **같은 기회·동일한 견적 예산**에서 유효 표시 수, 오표시, 마감 전 철회, 제시간에 확인하지 못한 수를 기록한다. 비용은 비서 요청, 원본 조회, 개인 견적과 전송량으로 나눈다. [실제 구매 조합을 이용한 수요 가정](catch-pool-history-plan.ko.md)과 [도착 시각별 비교](catch-pool-timing-plan.ko.md)도 따로 본다. 기존 일괄 조회보다 원본 비용이 줄고 오표시와 기한 초과가 늘지 않는 그룹부터 제한적으로 적용한다. 관심이 흩어진 그룹, 개인화된 가격, 원본 조회 시점을 확인할 수 없는 경로에는 적용을 보류한다.
