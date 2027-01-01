# 할인 알림을 호출한 뒤 무엇을 기억해야 할까

2026년 12월 29일 · [격리 화면 실험 계획](catch-seen-plan.ko.md) · [표시 이력 모형](catch-seen-bounds-plan.ko.md) · [행사 이력 재생 계획](catch-seen-history-plan.ko.md)

**처음 도입할 곳은 같은 상품을 반복해서 검산하는 비서 중 앱 안의 할인 카드를 직접 관리할 수 있는 곳이다.** 이전에 같은 조건이 충분한 시간 동안 정확하게 표시됐다는 근거가 있을 때만 다음 검산 순서를 뒤로 미룬다. 전송 성공만 확인한 경우에는 표시 여부를 미확인으로 남긴다. 이 연구에서 표시를 확인해도 사용자의 수신·열람·이해는 알 수 없다.

## 바로 쓸 수 있는 근거와 한계

| 환경 | 확인할 수 있는 사실 | 표시 이력에 넣기 어려운 이유 |
|---|---|---|
| Linux 데스크톱 | [freedesktop.org D-Bus 규격](https://specifications.freedesktop.org/notification/latest/protocol.html)에서 `Notify`는 알림 ID를 반환한다. `NotificationClosed`에는 만료·사용자 닫기·프로그램 닫기 등의 사유가 있고 `ActionInvoked`는 동작 선택을 보고한다. | 표시 시작과 본문 내용, 연속 표시 시간을 돌려주는 표준 신호는 없다. 반환부터 닫힘까지는 대기 시간도 포함할 수 있다. ID와 대체 요청을 이용해 한 알림을 관리하되 표시 횟수는 따로 센다. |
| 브라우저 | 일반 [Notification의 show 이벤트](https://developer.mozilla.org/en-US/docs/Web/API/Notification/show_event)는 브라우저의 표시 신호다. [표준의 showNotification 처리](https://notifications.spec.whatwg.org/#dom-serviceworkerregistration-shownotification)에서는 표시 단계를 실행한 뒤 Promise를 완료한다. | 이벤트 또는 Promise 완료만으로 화면의 실제 금액, 가림, 연속 3초를 검증할 수 없다. 서비스 워커가 시스템 알림을 등록한 경우와 페이지 안에서 직접 그린 카드를 구분한다. |
| Android | [NotificationManager](https://developer.android.com/reference/android/app/NotificationManager)의 `getActiveNotifications()`는 게시한 뒤 아직 지워지지 않은 알림을 돌려준다. 같은 태그와 ID로 내용을 갱신할 수도 있다. | [상단에 잠깐 뜨는 알림](https://developer.android.com/develop/ui/compose/notifications)과 목록에 남은 항목은 상태가 다르다. 활성 목록에 있었다는 사실만으로 화면에 뜬 시간이나 당시 금액을 알 수 없다. 다른 앱의 알림을 읽는 권한은 이 비교에 필요하지 않다. |

[OfferWatch의 기존 Dunst 실험](receipt-native.ko.md)에서 표시를 잠시 멈추면 최초 요청을 한 번만 했어도 행사 종료 뒤에 가격이 보였다. 같은 태그로 갱신해도 이미 사라진 알림은 세 번 모두 다시 나타났다. 종료 신호가 없다는 이유로 즉시 중복 전송하면 이런 경우를 피하기 어렵다.

## 별도 브라우저 시험에서 보인 두 가지 오판

알림 권한을 요청하지 않고 임시 오프라인 Chromium 151.0.7922.34와 Playwright 1.62.1에서 **HTML 카드만** 시험했다. 사용자 화면·D-Bus 연결을 제거하고 서비스 워커와 외부 요청을 차단했다. 두 화면 폭 375·1,150px, 높이 720px, 배율 1에서 일곱 장면의 순서를 바꿔 각각 10회씩 렌더링했다. 요청 가로채기 기록 0건, 시스템 알림 호출 0건이었다.

기본 검사는 문서가 보임, 카드 교차 비율 1, CSS 가시성과 불투명도 검사 통과, 가운데 점의 클릭 대상이 카드, DOM에 정확한 95,000원이라는 다섯 조건을 모두 요구했다. 추가 검사에는 `IntersectionObserver`의 `trackVisibility: true, delay: 100`에서 반환한 `isVisible`도 요구했다. 각 장면에서 카드 영역의 디코딩된 RGBA 값을 같은 브라우저의 정상·공백·오금액 기준 화면과 비교했다.

| 장면별 20회 | 기본 검사 통과 | 가림 추적까지 통과 | 실제 카드 영역 |
|---|---:|---:|---|
| 정상 금액 | 20 | 20 | 95,000원 일치 |
| 불투명 요소가 전부 가림 | 20 | 0 | 공백 일치 |
| 불투명 요소가 일부 가림 | 20 | 0 | 금액 일부 가림 |
| 카드 투명도 0 | 0 | 0 | 공백 일치 |
| DOM 금액 자체가 99,000원 | 0 | 0 | 99,000원 일치 |
| 카드 숨김 | 0 | 0 | 공백 일치 |
| 카드의 CSS 생성 내용으로 99,000원을 덮어씀 | 20 | 20 | 99,000원 일치 |

**기본 검사를 통과한 80회 중 20회, 가림 추적까지 통과한 40회 중 20회가 정확한 금액 화면과 일치했다.** 가림 추적은 일반 가림 40회를 모두 걸렀지만 같은 카드가 다른 금액을 그린 20회는 통과시켰다. [checkVisibility](https://developer.mozilla.org/en-US/docs/Web/API/Element/checkVisibility)는 가려진 요소에서도 참일 수 있다. [elementFromPoint](https://developer.mozilla.org/en-US/docs/Web/API/Document/elementFromPoint)는 포인터 이벤트를 받지 않는 요소를 건너뛴다. [trackVisibility](https://developer.mozilla.org/en-US/docs/Web/API/IntersectionObserver/trackVisibility)는 브라우저 지원 범위가 제한되고 보수적으로 판정한다. 금액 판독 기능은 없다.

140회는 오류를 드러내도록 설계한 반복이다. 사이트에서 이 오류가 얼마나 생기는지 추정할 수 없다. 각 장면의 한 시점만 검사했으며 3초 연속 표시 여부와 물리 화면의 상태도 측정하지 않았다. 아래 코드로 같은 조건을 한 번 더 실행해 두 폭 모두 같은 결과를 확인했다. 기준 화면을 만들기 위한 캡처와 재실행은 표의 분모에서 제외했다. Playwright, Chromium과 pngjs를 이미 설치한 별도 시험 환경에서 사용한다. 화면 파일을 남기지 않는다.

```js
const { chromium } = require("playwright");
const { PNG } = require("pngjs");
(async () => {
  const env = { ...process.env };
  for (const key of ["DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"]) delete env[key];
  const browser = await chromium.launch({ headless: true, env, args: [
    "--disable-background-networking", "--disable-component-update", "--disable-sync",
    "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND"
  ] });
  try {
    for (const width of [375, 1150]) {
      const ctx = await browser.newContext({ viewport: { width, height: 720 },
        deviceScaleFactor: 1, offline: true, serviceWorkers: "block", permissions: [] });
      const page = await ctx.newPage();
      let requests = 0;
      await ctx.route("**/*", r => { requests++; return r.abort(); });
      await page.setContent(`<style>
        body{margin:0;background:white}
        #card,#mask{position:absolute;top:20px;left:20px;width:280px;height:72px}
        #card{background:#143356;color:white;text-align:center;font:24px/72px monospace}
        #mask{pointer-events:none;background:white;display:none}
        .full #mask,.part #mask{display:block}.part #mask{left:125px;width:95px}
        .zero #card{opacity:0}.blank #card{display:none}
        .pseudo #card::after{content:"WX-1 KRW 99,000";position:absolute;inset:0;
          background:#143356;pointer-events:none}
        </style><div id="card"></div><div id="mask"></div>`);
      async function sample(mode) {
        const flags = await page.evaluate(async mode => {
          document.body.className = mode;
          const card = document.getElementById("card");
          card.textContent = mode === "wrong" ? "WX-1 KRW 99,000" : "WX-1 KRW 95,000";
          const e = await new Promise(done => {
            const o = new IntersectionObserver(([e]) => { o.disconnect(); done(e); },
              { trackVisibility: true, delay: 100 });
            o.observe(card);
          });
          return [document.visibilityState === "visible", e.intersectionRatio === 1,
            card.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }),
            document.elementFromPoint(160, 56) === card,
            card.textContent === "WX-1 KRW 95,000", e.isVisible].map(Number).join("");
        }, mode);
        const clip = { x: 20, y: 20, width: 280, height: 72 };
        return { flags, rgba: PNG.sync.read(await page.screenshot({ clip })).data };
      }
      const refs = {}, counts = {};
      for (const mode of ["ok", "wrong", "blank"]) refs[mode] = (await sample(mode)).rgba;
      const modes = ["ok", "full", "part", "zero", "wrong", "blank", "pseudo"];
      for (let i = 0; i < 10; i++) for (const j of modes.keys()) {
        const mode = modes[(i + j) % modes.length];
        const { flags, rgba } = await sample(mode);
        const match = Object.keys(refs).find(k => refs[k].equals(rgba)) || "other";
        const key = [mode, flags, match].join(" ");
        counts[key] = (counts[key] || 0) + 1;
      }
      console.log(width, requests, counts);
      await ctx.close();
    }
  } finally { await browser.close(); }
})();
```

## 비서가 기억할 최소 정보

1. **화면을 통제할 수 있는 시험 환경**에서는 [호출과 화면을 따로 수집하는 코드](../optional/catch_signal_screen.py)처럼 정상·다른 금액·빈 화면을 먼저 구분한다. 최초 정확한 표시, 연속 3초 이상, 마감 전 소거, 1회만 표시, 표본 간격과 미판독 여부를 함께 확인한다. [기존 연속 표시 시험](catch-span-dwell.ko.md)은 관측 간격까지 보고했다. 표본 사이의 순간적인 변화는 놓칠 수 있다.
2. **운영 기기**에서는 다른 앱 화면과 알림 본문을 수집하지 않는다. 비서가 직접 그리는 카드에 한해 상품·금액과 실제 렌더링을 연결하고 가림·숨김·정지 때 연속 시간을 끊는다. [기기 내 기록 코드](../tools/offerwatch_catch_ledger_watch.py)의 `begin`과 `receipt`는 카드 일치, 시간, 기한을 검사한다. 호스트가 허위 표시 시각을 넣으면 자체적으로 픽셀을 판독할 수 없다. 근거가 부족하면 미확인으로 남긴다.
3. **다음 검산**에서는 [목록에서 이미 발견한 SKU](../tools/offerwatch_catch_gap_device.py)와 [직전 표시 조건](../tools/offerwatch_catch_echo_priority.py)을 분리한다. 신청·기기·매장·배송 조건별로 기록을 나누고, SKU별 최근 상품 ID, 단가, 배송료, 시작·종료, 확인한 표시 시각만 둔다. 같은 금액이어도 배송료·단가·기간이 바뀌면 새 후보로 다시 확인한다. 개인 주소, 카트 토큰, 화면 원본, 클릭 이력은 순위 계산에 필요하지 않다.
4. **확인 유실**은 표시 실패로 단정하지 않는다. 같은 기회에 진행 중인 호출이 있으면 추가 전송을 막고, 근거가 없는 후보는 마감과 최근 시도 순서로 검산 기회를 나눈다. 표시가 확인된 동일 조건은 순위만 내린다. 만료·철회·계정 변경 시 관련 기록을 지우고 판매자에게 개인 이력을 전송하지 않는다.

도입 여부는 같은 검산 횟수에서 처음 정확하게 표시된 고유 조건, 반복 검산, 중복 표시, 오금액, 미확인과 누락을 나눠 판단한다. 표시 확인을 얻을 수 없거나 대부분 처음 보는 행사라면 마감순과 순환 검산부터 쓴다. 공개 상품 정보만으로 이용자의 과거 표시 여부를 정확히 복원할 수 없다.
