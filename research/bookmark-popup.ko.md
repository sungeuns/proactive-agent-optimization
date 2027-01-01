# 관심 상품을 확인한 뒤에만 파일을 남기는가

WooCommerce 11.4.1과 WordPress 7.2의 임시 매장에서 테마 `ipsum`으로 단순 상품 하나를 렌더링했다. Chromium 153.0.8010.12에서 같은 탭에 확장 팝업을 세 번 열었다. 매번 출처, REST 루트, 상품 주소, 상품 ID 10, SKU `L-ASCII`가 매장 원본과 맞는지 확인했다. [측정 기록](../results/measured/bookmark-popup.json)

| 팝업에서 수행한 동작 | 다운로드 시작 | 디스크에 남은 파일 |
|---|---:|---:|
| 동의하지 않고 비활성 저장 버튼 클릭 | 0 | 0 |
| 동의 후 같은 주소에서 화면과 JSON-LD의 SKU를 함께 바꾸고 저장 | 0 | 0 |
| 상품을 복구한 뒤 다시 열어 동의하고 저장 | 1 | 1 |

두 번째에는 변경 경고가 표시되고 검토 영역이 닫혔다. 마지막에는 실제로 내려받은 `offerwatch-item.json`을 읽어 위 다섯 필드만 정확히 들어 있는지 확인했다. 이 동의는 로컬 파일 저장에만 적용된다. 추적 등록, 가격 조회, 알림 발송은 측정하지 않았다.

## 실제 브라우저에서 발견한 차이

초기 패키지에서는 Chromium이 `bookmark.cjs` 주입을 거부했다. 같은 파일을 `bookmark.js`라는 이름으로 패키징하고 [scripting.executeScript](https://developer.chrome.com/docs/extensions/reference/api/scripting)에서 이 이름을 참조하도록 고쳤다. [activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) 권한은 [CDP의 Extensions.triggerAction](https://chromedevtools.github.io/devtools-protocol/tot/Extensions/#method-triggerAction)에 탭 대상을 지정해 실제 팝업을 열면서 부여했다. 체크박스와 저장 버튼은 팝업 좌표에 마우스 입력을 보냈다.

## 재현 범위

[측정 코드](../optional/bookmark_popup.cjs)는 [Playwright](https://playwright.dev/docs/chrome-extensions)의 임시 영구 컨텍스트에 테스트 확장만 올리고 종료 시 프로필과 파일을 폐기한다. 로컬에서 만든 HTML을 `https://offerwatch.invalid/product/lamp-42/` 요청에 직접 응답했다. 오프라인 모드와 콘텐츠 보안 정책으로 외부 리소스와 페이지 스크립트 실행을 차단했다. 운영 매장 스크립트와의 상호 작용, 사람의 동의율, 다른 브라우저 호환성은 별도 확인이 필요하다.

- `node optional/bookmark_popup.cjs`로 저장된 결과와 소스 지문을 점검한다.
- 로컬 WooCommerce 실험 환경과 Playwright Chromium이 있으면 `node optional/bookmark_popup.cjs --measure`로 다시 측정한다. 확장 디버깅은 전용 임시 프로필에 한정한다.
- `node --test tests/bookmark-extension.test.cjs`로 [탭 전환, 문서 교체 등 추가 조건](../tests/bookmark-extension.test.cjs)을 모의 시험한다.
