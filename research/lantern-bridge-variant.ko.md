# 가격이 내려간 상품이 내가 고른 옵션일까

2026년 12월 28일 한국 시각 · [시험 전 계획과 추가 대조](lantern-bridge-variant-plan.ko.md) · [원본 파서 호출](../optional/lantern_bridge_variant.php) · [페이지 생성과 검산](../optional/lantern_bridge_variant.py) · [측정 원장](../results/measured/lantern-bridge-variant.json) · [테스트](../tests/test_lantern_bridge_variant.py)

**옵션을 알아보는 설정이 없는 매장에서는 SKU와 가격, 재고가 묶인 공지를 제공하는 효과가 컸다.** PriceBuddy v1.1.7의 자동 옵션 추출기에 개별 Product를 나열해 주면 이번 160건에서 등록 시점의 옵션 가격을 한 번도 읽지 못했다. 같은 내용을 ProductGroup으로 묶으면 전부 읽었고, 나중에 실제로 살 수 있는 예산 이내의 옵션 32건을 모두 골랐다. 매장에 맞게 CSS 선택자를 이미 설정해 둔 일반 HTML도 32건을 모두 골랐다.

측정한 것은 **개인별 추가 확인을 시작할 후보**다. 가상 HTML을 [PriceBuddy의 옵션 추출기](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/VariantExtractor.php)와 [옵션 선택기](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/VariantMatcher.php)에 직접 넣었다. HTTP 요청, 앱 DB에 관심 등록, 작업 예약, 실제 재고 조회, 카트와 화면 표시는 포함하지 않았다. 이 시험에서 자동 옵션 추출이 실패해도 다른 설정으로 페이지 대표 가격을 얻을 수 있다.

## 160개 상황에서 상품 순서와 재고를 바꾸면

등록할 때 A와 B는 모두 12,000원이고 판매 중이다. 개인이 허용한 조건은 **SKU A, Large 한 개, 즉시 구매 가능, 10,000원 이하**다. B는 같은 사이즈여도 대체 불가다. 원화 단가만 비교하고 배송비와 세금 차이는 두지 않았다.

- 복귀할 때 A의 단가는 9,900원·10,000원·10,001원, 재고는 판매 중·품절·예약 판매로 바꾸거나 목록에서 A를 아예 뺐다. 이 10가지와 B의 단가·재고·사이즈, 등록 당시 노출 순서 각 두 가지를 교차했다. 독립 고객 160명의 관측값으로 해석할 수 없는 합성 자료다.
- 화면에 보이는 두 상품의 내용과 순서를 유지하며 마크업을 바꿨다. 등록 가격이 예산을 넘었고 복귀 가격이 예산 안에 들어오며 판매 중으로 읽히면 후보로 센다. A와 B는 복귀 시 가격이 달라 같은 크기의 타 상품을 구별할 수 있다.
- 표의 등록은 파서가 등록 가격을 읽은 수다. 오판은 다른 상품 또는 판매 불가 상품을 후보로 채택한 수다. A의 실제 기회에서 B를 선택하면 한 건을 놓치면서 오판도 한 건 생긴다.

| 읽기 방식 | 등록 / 160 | 정확한 후보 / 32 | 놓침 | 다른 SKU 선택 | 품절·예약 선택 |
|---|---:|---:|---:|---:|---:|
| 일반 HTML에서 자동 옵션 추출 | 0 | 0 | 32 | 0 | 0 |
| Microdata에서 자동 옵션 추출 | 0 | 0 | 32 | 0 | 0 |
| SKU별 Product를 나열한 JSON-LD에서 자동 옵션 추출 | 0 | 0 | 32 | 0 | 0 |
| Product의 여러 offers와 itemOffered, ID 고정 | 160 | 32 | 0 | 0 | 0 |
| ProductGroup의 hasVariant, ID 고정 | 160 | 32 | 0 | 0 | 0 |
| 일반 HTML에 매장별 CSS 설정, ID 고정 | 160 | 32 | 0 | 0 | 0 |
| ProductGroup, 크기만 지정 | 160 | 28 | 4 | 20 | 0 |
| ProductGroup, 크기와 ID 동시 지정 | 160 | 32 | 0 | 2 | 0 |
| ProductGroup, ID 고정하되 구조화 재고 생략 | 160 | 32 | 0 | 0 | 64 |
| 첫 Microdata 상품 가격을 대신 쓰는 가정 | 160 | 16 | 16 | 22 | 0 |

[직접 지정한 필터](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Dto/VariantFilterDto.php)에 크기와 ID를 함께 넣으면 A가 사라졌을 때 크기가 같은 B를 선택할 수 있다. 여러 SKU를 허용하는 사용자에게는 유용할 수 있지만, 이 시험에서 명시한 대체 불가 조건에는 어긋났다. ID만 넣었을 때 A가 사라지면 선택을 멈췄다. ID 자체를 잘못 할당하거나 재사용하는 경우는 별도로 확인해야 한다.

마지막 행은 [상품 단위 파서](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/SchemaOrgService.php)의 대표 가격을 모든 옵션에 적용한 진단용 비교다. 실제 앱의 옵션 필터는 [옵션을 발견하지 못하면 오류를 기록하며](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/ScrapeUrl.php#L503-L548), 여러 옵션을 찾았지만 개별 가격이 없는 경우에는 상품 가격을 유지하기도 한다. 이 시험에서 표시된 옵션에는 모두 가격을 넣었다.

## 두 파서가 같은 값을 읽으면 믿을 수 있을까

앞의 결과를 확인한 뒤 같은 160쌍마다 복귀 페이지를 바꾸었다. 두 파서에 같은 HTML을 넣고 ID를 A로 고정했다. ‘일치’는 SKU와 판매 중 상태, 가격이 같아야 한다. ‘명시 확인’은 일치 외에 단일 ProductGroup의 해당 SKU가 유일하고 Large, 원화, 해당 가격, 재고 있음이 원문에 명시돼야 한다. 뒤 두 열은 이 프로젝트가 추가한 비교 규칙이다.

아래 칸은 **정확한 후보 수 / 오판 수**다. 조건 간에 같은 32건의 기회를 재사용했다.

| 복귀 시 바꾼 부분 | CSS | ProductGroup | 일치 | 명시 확인 |
|---|---:|---:|---:|---:|
| 정상 | 32 / 0 | 32 / 0 | 32 / 0 | 32 / 0 |
| 목록 클래스 이름 변경 | 0 / 0 | 32 / 0 | 0 / 0 | 0 / 0 |
| 구매 불가 클래스 이름 변경 | 32 / 64 | 32 / 0 | 32 / 0 | 32 / 0 |
| JSON-LD에 이전 가격 유지 | 32 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| JSON-LD 재고 생략 | 32 / 0 | 32 / 64 | 32 / 0 | 0 / 0 |
| 구매 불가 클래스 변경 + JSON-LD 재고 생략 | 32 / 64 | 32 / 64 | 32 / 64 | 0 / 0 |
| 화면과 JSON-LD 양쪽 모두 판매 중으로 오기 | 32 / 64 | 32 / 64 | 32 / 64 | 32 / 64 |

[재고 항목이 없으면 판매 중으로 해석하는 코드](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Enums/StockStatus.php)가 있고 CSS에서는 구매 불가를 가리키는 선택자가 바뀌면 해당 신호를 놓친다. 둘을 동시에 바꾸면 두 방식이 같은 잘못을 저질렀다. 재고를 반드시 명시하도록 요구하면 이 조건에서 오판 64건을 막지만 정당한 기회 32건도 놓친다. 두 문서가 같은 잘못된 재고를 명시하면 이 규칙도 통과한다.

## 매장과 운영자가 적용할 때

1. **매장**은 구매 옵션마다 유지되는 SKU와 가격·통화·재고를 묶는다. 페이지 공통 최저가만 고치지 않도록 실제 선택된 옵션과 대조한다. 상품을 정렬하거나 판매 중단할 때도 A의 관심이 다른 옵션으로 이어지지 않는지 검사한다.
2. **에이전트**는 대체 허용 범위를 확인한다. 정확한 SKU 한 종류만 지정했다면 ID를 고정하고 다른 속성은 추가로 검사한다. 설정이 이미 잘 맞는 매장은 기존 HTML을 유지해도 된다. 새 마크업에 대한 시험에서는 기존에 성공한 옵션을 잃지 않았는지 함께 센다.
3. **운영자**는 두 파서가 모두 답하지 못하거나 서로 어긋나는 경우를 별도로 기록한다. 독립적인 현재 카트 확인으로 판단할 기회와 남은 시간을 따로 잰다. 이 실험만으로 오판을 막으면서 모든 기회를 복구했다고 결론지을 수 없다.

## 검산과 예시 출력

```sh
python3 -B -m optional.lantern_bridge_variant
python3 -B -m unittest tests.test_lantern_bridge_variant
python3 -B -m optional.lantern_bridge_variant --example html
python3 -B -m optional.lantern_bridge_variant --example group
```

첫 명령은 외부 앱 없이 입력, 원본 응답 요약과 집계를 검증한다. 예시 두 페이지의 화면 텍스트는 같다. 직접 실행에는 [v1.1.7 원본](https://github.com/jez500/pricebuddy/tree/bcf735bbd7cb33c0bd5284c1197c5bdb0e219e49) ZIP인 `artifacts/bridge-lab/pricebuddy.zip`, 같은 위치에 풀어 둔 `pricebuddy-1.1.7` 및 잠금 파일로 설치한 Composer 의존성이 필요하다. `python3 -B -m optional.lantern_bridge_variant --live`는 원본 핵심 파일과 압축본을 대조하고 PHP 8.5.4, Laravel v13.47.0, Symfony DomCrawler v8.2.2로 만든 기록과 새 결과가 완전히 같은지 검사한다. 중복 페이지를 합쳐 156개 입력 상태를 사용했다. 외부 웹 요청과 알림 발송은 없다.
