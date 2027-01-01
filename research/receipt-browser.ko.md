# 브라우저가 알림을 교체하고 기억한 범위

[브라우저 실행 코드](../optional/receipt_browser.cjs) · [격리와 재검산](../optional/receipt_browser.py) · [관측 원본](../results/receipt-browser.json) · [검증 테스트](../tests/test_receipt_browser.py)

**브라우저에 같은 태그의 알림을 한 건만 남길 수 있었다. 다만 늦게 도착한 옛 가격도 최신 가격을 덮어썼다.** 발신 탭을 닫고 서비스 워커를 갱신해도 알림을 조회할 수 있었다. 브라우저 전체를 종료하고 같은 프로필로 다시 열면 목록이 비었다.

여기서 센 것은 격리한 브라우저가 API로 돌려준 알림 객체다. 실제 화면 픽셀, 사람의 수신·열람, 알림 소리, 표시 횟수는 측정하지 않았다. 가상 화면의 픽셀을 판정한 [기존 매장 실험](personal.ko.md)과 성공 수를 합산할 수 없다.

## 관측 방식

같은 빌드 153.0.8010.12의 Chromium 전체 실행 파일을 헤드리스 모드로 구동하고, 별도 실행 파일인 Chrome Headless Shell과 비교했다. Playwright 1.64.1로 각각 일회용 프로필 세 개를 사용했다. 프로필당 21단계, 총 126단계다. 각 실행에서는 같은 프로필로 브라우저를 한 번 다시 열었다.

- Bubblewrap으로 네트워크와 프로세스 공간을 분리했다. 임시 홈, 격리된 루프백 HTTP 서버와 합성 금액만 사용했다. 실제 사용자 프로필, 데스크톱, 시스템 알림 버스, 외부 푸시 서비스는 연결하지 않았다.
- [Chrome DevTools Protocol의 권한 설정](https://chromedevtools.github.io/devtools-protocol/tot/Browser/#method-setPermission)으로 실험 출처의 허용과 거부를 요청했다. 실제 사람이 동의하는 과정은 시험하지 않았다. 등록할 때마다 권한 조회 결과와 `Notification.permission`을 별도로 기록했다. 가격 감시에 대한 사용자 동의도 별도로 필요하다.
- 서비스 워커가 [showNotification](https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerRegistration/showNotification)을 호출했다. 알림 소리는 끄고 상호작용까지 유지하도록 요청했다. 워커가 즉시 조회한 목록, 변경 요청 후 약 100ms 뒤의 목록, 태그로 거른 목록과 페이지가 [getNotifications](https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerRegistration/getNotifications)로 다시 읽은 목록을 대조했다. 타임스탬프는 같은 장비의 Unix 밀리초다.

## 전체 Chromium에서 반복된 결과

각 행은 서로 다른 프로필 세 개에서 같은 결과를 얻었다.

| 조건 | 등록 목록이나 호출 결과 |
|---|---|
| 처음부터 권한 거부 | 등록 요청이 TypeError로 거절되고 목록은 비었다 |
| 권한 허용 뒤 A 90,000원과 B 75,000원을 등록하고 발신 탭 교체 | 새 탭에서도 A와 B를 각각 한 건씩 조회했다 |
| A 88,000원으로 정정하고 같은 내용 재시도 | A는 88,000원 한 건, B는 75,000원 그대로였다 |
| 같은 범위의 서비스 워커를 1판에서 2판으로 갱신 | 새 워커도 A와 B를 읽었다 |
| 워커에 요청을 넘긴 후 발신 탭을 먼저 닫음 | 같은 출처의 창이 0개인 동안 A가 87,000원으로 교체됐다 |
| 이전 90,000원 요청을 뒤늦게 넣음 | A가 다시 90,000원 한 건으로 바뀌었다. 최신 상태를 재적용해 87,000원으로 되돌렸다 |
| B만 닫음 | B는 없어지고 A는 남았다 |
| 600ms 기한을 둔 C의 만료 | 기한 후 152~157ms에 C가 조회됐다. 앱이 만료된 신규 요청을 막아도 기존 C는 남았다. 명시적으로 닫자 사라졌다 |
| 같은 프로필로 브라우저 재실행 | 워커 등록은 남았다. 권한을 다시 허용하고 곧바로 확인했을 때와 약 0.5초 후 모두 기존 A가 없었다 |
| A 85,000원을 등록한 뒤 권한 거부 | 새 84,000원 요청은 거절되고 조회 목록이 비었다. 재허용하자 이전 85,000원이 다시 보였다. 마지막에 닫았다 |

[Notifications 표준의 교체 절차](https://notifications.spec.whatwg.org/#showing-a-notification)는 출처와 비어 있지 않은 태그를 사용한다. 이 실험에서 태그만으로는 두 가격의 선후관계를 구분할 수 없었다. 수정본을 보내기 전 감시별 최신 버전과 기한을 확인할 필요가 있다.

발신 탭이 사라진 사례에서는 탭을 닫기 전에 이미 워커가 요청을 받았다. [waitUntil](https://developer.mozilla.org/en-US/docs/Web/API/ExtendableEvent/waitUntil)로 진행 중인 이벤트를 유지하고, 창이 없을 때의 관측을 루프백 서버에 남긴 후에만 새 탭을 열었다. 워커가 실제로 알림 등록을 시작한 시각은 탭 종료 493~496ms 뒤였다. 브라우저가 닫혀 있을 때 에이전트가 스스로 깨어나거나 예약 작업을 정확한 시각에 처리한다는 근거는 없다.

## 같은 버전의 다른 실행 파일

허용을 요청하고 만료 전 실제 호출까지 진행한 27건에서 전체 Chromium은 27건 모두 등록 요청을 완료했다. Headless Shell에서는 `navigator.permissions.query`가 허용을 반환했지만 `Notification.permission`은 거부였고 27건 모두 TypeError로 끝났다. 첫 거부와 도중 거부는 각 실행 파일에서 6건씩 모두 거절됐다. 별도의 만료 요청은 애플리케이션이 직접 거른 것으로, 브라우저의 거부나 자동 만료 통계에 넣지 않았다.

**운영 적용 시** 감시별 승인과 최신 견적, 처리 이력을 브라우저 목록 밖에 보관한다. 알림에 저장한 `data.until`은 이 실험에서 정한 메타데이터다. 기한이 지나거나 철회되면 새 등록을 막고, 실행이 가능한 시점에 남아 있는 알림을 확인해 닫는다. 앱이 실행되지 않는 동안의 즉시 회수나 표시 보장은 검증되지 않았다. 권한을 거부한 뒤 목록이 비어 있다는 사실만으로 삭제나 전달 성공을 판정할 수 없다.

## 재현

저장 기록의 시각과 권한, 알림 순서, 금액, 종료, 탭과 워커 변경을 표준 라이브러리로 재검산한다.

```sh
python3 -B -m optional.receipt_browser --check
python3 -B -m unittest discover -s tests -p test_receipt_browser.py
```

같은 Linux 실험 환경에서는 `python3 -B -m optional.receipt_browser --save`로 새 관측을 저장할 수 있다. 로컬 Node, OpenClaw에 포함된 Playwright Core와 Acorn, Chromium 빌드 1243의 두 실행 파일 및 격리 공간을 만들 수 있는 Bubblewrap이 필요하다. 검증기는 이 빌드에서 관측한 동작을 고정해 두었다. 다른 환경에서는 결과가 달라질 수 있다.
