# 개인 비서 화면에서 사라져야 할 할인까지 세지 않으려면

2026년 12월 30일 UTC. **첫 대상은 이미 개인용 OpenClaw를 쓰는 사람과 정기적으로 상품 파일을 만드는 WooCommerce 매장 한 곳이다.** 매장에는 기존 원화 상품 파일과 확인한 배송 조건만 요청한다. 개인 비서에 여러 할인을 한 번에 보여 주는 카드 한 장을 시범 제공한다. 먼저 판매자가 직접 계산한 상품 범위에서 고객에게 보내지 않고 검산한다. 이번 조사는 문서와 로컬 실험으로 한정했고 실제 계정 설정이나 알림 발송은 없었다.

## 왜 개인 비서의 한 화면인가

- [Google 가격 추적](https://support.google.com/googleshopping/answer/13971184?hl=en)은 지원 시장에서 목표가와 푸시·이메일을 제공한다. 안내한 5개 국가에 한국은 없었다. [Klaviyo](https://help.klaviyo.com/hc/en-us/articles/4404249033755)도 WooCommerce의 재고 표시, 가격 인하 폭, 고객 행동 조건을 활용한다. 매장에서는 [기존 보고서 대조](../pilot/renew-shelfstart-overlap.ko.md)를 먼저 한다.
- [ChatGPT 쇼핑](https://help.openai.com/en/articles/11128490-shopping-with-chatgpt-search)은 상품 저장을 지원하고 가격·배송 변경 반영에 지연될 수 있다고 안내한다. [예약 작업과 모니터링](https://help.openai.com/en/articles/10291617-tasks-in-chatgpt)은 이전 결과를 참고할 수 있으며 지원 유료 요금제의 정기 실행은 시간당 한 번까지다. 지정 시각 전후 5분에 예약될 수 있고 시작과 알림이 더 늦어질 수도 있다. 지원 앱에서 발생한 이벤트로 실행하는 경로는 따로 있다. 단기 행사마다 정시에 깨워 주는 것으로 가정하지 않는다.
- [Adobe의 Personal Agent Optimization 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 에이전트의 탐색, 작업 중 마찰, 거래할 상품과 가격의 판매자 통제를 설명한다. 위 자료에서 **구역별 구매 가능 합계를 재확인하고 마감 전 실제 화면에 맞는 상품을 한 번만 표시한 비율**을 같은 조건으로 대조한 결과를 찾지 못했다. 이 지표를 먼저 검증한다.

## 첫 연동의 책임과 한계

1. **매장**은 [기존 파일](../pilot/renew-shelfstart.ko.md)에서 승인한 단품과 구역만 고른다. 한 장이면 후보 등록부터 시작한다. 과거 배송료·추가비용이나 보류 재고를 알 수 없으면 과거 구매 가능 합계를 미상으로 둔다. 중간 증거가 필요한 상품만 [격리한 매장의 관측](../pilot/renew-shelfstart-batch.ko.md)을 추가한다. 매장에 새 고객 목록, 개인 예산, OpenClaw 계정을 요청하지 않는다.
2. **항상 실행되는 개인 호스트**가 기기 동의, 예산, 중복 판정과 시한을 관리한다. 기존 [Cart Checks](../pilot/renew-roster.ko.md)는 카트를 다시 확인할 후보를 읽는 리소스다. 내장 화면과 검산을 추가해야 한다. [기존 호스트 실험](catch-renew-roster.ko.md)에서 관찰한 650ms 동안 자발적 재조회는 없었다. [지속 서비스의 예약 실험](wirehost.ko.md)은 확인 콜백을 예약했다. 두 결과를 합쳐 이미 자동 표시된다고 볼 수 없다. 기기 프로그램이 허용된 시점에 단품별 장바구니를 확인하고 한 카드에 남은 유효 항목만 제공하는 방식을 시험한다.
3. **OpenClaw Control UI**에서는 [MCP App](https://docs.openclaw.ai/cli/mcp/apps) 지원과 권한을 확인해 사용자가 열어 둔 패널에 목록 전체를 반영한다. [MCP Apps 규약](https://apps.extensions.modelcontextprotocol.io/api/documents/Overview.html)에 따라 호스트가 앱 기능을 광고하는지 확인한다. 첫 도구가 `ui://` 화면을 열고 이후 허용된 동일 서버 리소스 한 개가 검산된 목록을 제공하는 설계다. 화면 새로 고침마다 재검산이나 카트 변경을 일으키지 않는다. 세션에는 예산과 개인 식별자를 넣지 않는다. 관심 SKU로도 취향이 드러나므로 [여러 기기에 보이는 대시보드](https://docs.openclaw.ai/web/dashboards) 고정은 초기 시험에서 제외한다.
4. **재접속과 철회**를 먼저 시험한다. 이 환경의 OpenClaw 2026.12.12 배포 문서 `docs/cli/mcp/apps.md` 및 [공식 안내](https://docs.openclaw.ai/cli/mcp/apps)에 따르면 앱은 선택 기능이다. 승인이 필요한 도구에 준 창 단위 임시 승인은 최대 10분이며 게이트웨이 재시작 이후 과거 대화의 앱에는 재실행이 필요할 수 있다. [Gateway 연결 규약](https://docs.openclaw.ai/gateway/protocol/transport)은 재연결 후 세션 재구독을 안내한다. 상품 이력 복구는 별도로 구현한다. 연결 불명·권한 상실·탭 복귀에는 과거 카드를 먼저 지우고 동의와 현재 장바구니를 다시 확인한다. 한 상품이 만료되면 해당 줄만 빼고 전부 사라지면 카드를 닫는다. 가려진 중간에 만료되면 복귀 전에 지우는지 시험한다.
5. **브라우저 푸시와 앱 표시를 분리한다.** [기본 알림 안내](https://docs.openclaw.ai/web/notifications)의 브라우저 푸시는 권한과 활성화한 범주에 의존한다. 앱이 닫힌 상태에서 임의 상품 정보를 푸시하는 권한이 생긴다고 볼 근거는 없다. 기기를 깨울 수 없거나 앱이 닫힌 동안 발생한 기회도 분모에 포함한다. 장부에 기록한 뒤 다음 접속 시 보여 준 결과는 마감 내 표시와 따로 센다.

## 호출 한도 안에서 얼마만큼 볼 수 있나

[OpenClaw의 앱 제한](https://docs.openclaw.ai/cli/mcp/apps)은 앱당 동시 요청 4개, 분당 요청 120회, 그중 도구 호출 30회다. 16개 상품을 개별 도구로 두 번만 읽어도 32회다. 이 제한은 앱 경로이며 별도 기기 서비스의 파일 조회나 매장 요청 한도와 구분한다. 다음은 지속적으로 새로 고칠 때의 **계산상 기회**다. 호스트의 실측 처리율이나 API 허용을 검증한 값이 아니다.

[기존 두 회차의 자료](../results/measured/catch-renew-roster-wake-guard.json)에서 게시 완료 뒤 종료 1초 전까지 확인할 수 있던 12개 구간은 399~509ms다. 구간마다 조회 주기의 시작 위상을 1ms 간격으로 전부 바꿔, 처음 읽기 시작한 뒤에도 1초를 초과해 남기는 경우를 셌다. 지연 250ms는 민감도 분석을 위한 가정이다.

| 한 목록을 읽는 간격 | 분당 지속 호출 | 추가 지연 0ms | 추가 지연 250ms |
| --- | ---: | ---: | ---: |
| 2,500ms · 도구 하나 | 24 | 5,474 / 30,000 | 2,474 / 30,000 |
| 1,000ms · 리소스 하나 | 60 | 5,474 / 12,000 | 2,474 / 12,000 |
| 600ms · 리소스 하나 | 100 | 5,474 / 7,200 | 2,474 / 7,200 |
| 250ms · 지속 시 요청 상한 초과 | 240 | 3,000 / 3,000 | 2,456 / 3,000 |

600ms 간격과 처리 지연 250ms면 34.36%다. 이 가정에서 최악의 대기 600ms와 처리 250ms, 표시 1초를 모두 빼면 **남은 시간이 1.85초를 넘어야** 여유가 생긴다. 재연결, 여러 상품의 순차 검산, 타이머 지연은 더 불리하다. 따라서 패널은 긴 행사부터 검토하고 짧은 행사는 호스트에서 변경에 맞춰 확인한 뒤 독립 화면까지 재는 편이 낫다. 실제로 [300ms 간격의 별도 기기 검사도 12건을 모두 찾았다](catch-renew-roster-wake.ko.md). 같은 정확도에서 비용을 함께 비교한다.

## 새로 확인한 오류 가능성

[브라우저 가시성 동작](https://developer.mozilla.org/en-US/docs/Web/API/Page_Visibility_API)에는 부모가 iframe을 CSS로 숨겨도 내부 문서의 가시성 상태가 바뀌지 않는 경우가 있다. 이를 오프라인 Chromium 151.0.7922.34에서 합성 카드로 시험했다. 320·390·720·820·1,280px 창에 각각 정상, 투명, 완전 잘림, 클릭을 통과시키는 흰색 덮개, 표시 해제, 복원 순으로 6장씩 관찰했다. 매번 카드 자리 240×64픽셀을 캡처했다.

| 확인법 | 표시됐다고 센 장면 / 30 | 흰색 화면을 잘못 포함 |
| --- | ---: | ---: |
| 내부 문서의 `visibilityState` | 30 | 20 |
| 내부 요소의 가시성·좌표 검사까지 | 25 | 15 |
| 부모 요소의 가시성·좌표 검사까지 | 15 | 5 |
| 합성 카드 자리에서 흰색 이외의 픽셀 관측 | 10 | 0 |

마지막 5건에는 불투명한 덮개가 있었다. 포인터 검사는 덮개 뒤의 카드를 찾지만 화면에는 아무 픽셀도 남지 않았다. 이 검사는 같은 합성 카드가 완전히 가려진 경우만 구별한다. 문구의 정확성, 계속 보인 시간, 이용자의 열람은 확인하지 못한다. 실제 OpenClaw의 중첩 프레임을 실행하지 않았고, [기존 최상위 문서 실험](catch-renew-shelfstart-paired.ko.md)과도 다른 조건이다.

## 두 번째 행사까지 진행할 기준

개인용 호스트 한 대와 매장 한 곳에서 시작한다. 첫 행사에 가입과 철회를 직접 해 보고, 두 번째 행사에는 매장 담당자가 도움 없이 기존 상품 파일로 다시 준비하는지 잰다. 아래 조건은 도입 시험 제안이다.

- 동일한 상품·구역·예산·시작 상태에서 **한 건씩 알림**과 **한 카드에 갱신**을 같은 장바구니 호출 수와 조회 일정으로 비교한다. 같은 기기에 두 방식의 실제 푸시를 겹쳐 보내지 않는다. 기존 매장 자동화 결과는 별도 대조한다.
- 한 기회는 등록과 상품·행사 구간의 조합이다. 계정이나 한도를 저장하지 않는 임의 실험 번호별로 게시 완료, 카트 응답, 첫 정상 화면과 사라진 시각, 종료, 철회, 중복 횟수, 미확인 사유를 기록한다. 화면 밖으로 넘친 줄은 성공에서 뺀다. 표시를 별도로 계측할 수 없다면 미확인으로 남긴다.
- 고유 적격 기회 중 기한 전에 상품과 합계가 맞게 한 번만 1초 연속 표시된 비율을 비교한다. 사용자의 주의를 끄는 새 알림 수, 알고리즘이 표시하지 못한 수, 철회 뒤 노출, 준비 시간, 두 번째 행사에서 자력 재사용 여부도 함께 공개한다. 오가격·철회 뒤 노출이 한 건이라도 확인되면 실사용 확대를 중단한다. 단건 방식보다 정확한 표시가 줄거나 방해가 줄지 않으면 묶음을 기본값으로 채택하지 않는다.

## 재현

첫 계산은 저장소 루트에서 실행한다. 두 번째는 Node.js 24.19.0과 Playwright, Chromium, pngjs로 실행했다. 뷰포트마다 상태 순서대로 내부 문서, 내부 요소, 외부 요소, 캡처 픽셀의 참·거짓을 네 자리로 출력한다. 다섯 폭 모두 `1111 1100 1100 1110 1000 1111`이었다.

```sh
python3 -B -S - <<'PY'
from optional.catch_renew_roster import read
runs = read("wake-guard")["tests"]
windows = [
    (done - t["base"], end - 1000 - t["base"])
    for t in runs
    for _, sku, _, done, end, _ in t["edits"] if sku < 6
]
assert len(windows) == 12
for period in (2500, 1000, 600, 250):
    for delay in (0, 250):
        hits = sum(a + (phase - a) % period + delay < b
                   for phase in range(period) for a, b in windows)
        print(period, delay, hits, len(windows) * period)
PY
```

```sh
node <<'JS'
const {chromium}=require("playwright"), {PNG}=require("pngjs");
(async()=>{
  const b=await chromium.launch();
  try {
    console.log("Chromium",b.version());
    for(const width of [320,390,720,820,1280]){
      const p=await b.newPage({viewport:{width,height:300},offline:true});
      await p.setContent('<style>body{margin:0}iframe,#cover{position:absolute;inset:0;width:240px;height:64px;border:none}#cover{background:white;pointer-events:none}</style><iframe sandbox="allow-scripts" srcdoc="<style>body{margin:0}p{margin:0;background:#093;color:white;font:20px/64px sans-serif}</style><p>OW-A 100000 KRW</p>"></iframe><div id="cover" hidden></div>');
      const child=p.mainFrame().childFrames()[0];
      const report=[];
      for(const mode of ["","opacity:0","clip-path:inset(100%)","cover","display:none",""]){
        const outer=await p.evaluate(m=>{
          const el=document.querySelector("iframe");
          el.style.cssText=m==="cover"?"":m;
          document.querySelector("#cover").hidden=m!=="cover";
          return el.checkVisibility({opacityProperty:true,visibilityProperty:true})&&document.elementFromPoint(10,10)===el;
        },mode);
        const inside=await child.evaluate(()=>{
          const el=document.querySelector("p");
          return [document.visibilityState==="visible",el.checkVisibility({opacityProperty:true,visibilityProperty:true})&&document.elementFromPoint(10,10)===el];
        });
        const {data}=PNG.sync.read(await p.screenshot({clip:{x:0,y:0,width:240,height:64}}));
        const pixels=data.some((v,i)=>i%4!==3&&v!==255);
        report.push([...inside,outer,pixels].map(Number).join(""));
      }
      console.log(width,report.join(" "));
      await p.close();
    }
  } finally {await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
JS
```
