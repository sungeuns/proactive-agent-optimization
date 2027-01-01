# 휴대전화의 알림 권한을 허용하면 할인 감시까지 시작될까

2026년 12월 26일 · [실습 앱](../examples/mobile/AndroidManifest.xml) · [시험 12개](../optional/mobile_shadow/MobileShadow.java) · [실행기](../optional/mobile_shadow/__main__.py) · [의존 파일 목록](../optional/mobile_shadow/deps.sha256)

**알림 권한만 허용한 상태에는 예약이 없었다.** 사용자가 앱의 승인 버튼을 다시 눌러야 모의 할인 한 건이 예약됐다. 승인한 뒤 앱 화면을 닫아도 알람 수신기가 시작되면 모의 견적을 확인했다. 발송 전에 앱의 알림을 비활성화하면 등록을 보류했다.

## 무엇을 확인했나

[Robolectric](https://robolectric.org/) 4.16.1과 JUnit 4.13.2로 Android 13, 15, 16의 프레임워크를 모의 실행했다. 각각 API 33, 35, 36이다. 환경별로 같은 12개 시험을 실행해 총 **36개가 통과**했다. 사용자 36명이나 실제 기기 36대를 조사한 수치로 해석할 수 없다.

| 조건 | 확인한 결과 |
|---|---|
| 첫 승인 시 권한 없음 | 앱이 시스템에 `POST_NOTIFICATIONS`를 요청했다. 예약과 등록이 모두 0건이었다. |
| 권한을 준 직후 | 여전히 승인 전이었다. 다시 버튼을 눌렀을 때만 불변의 명시적 알람이 생겼고 재요청해도 하나였다. |
| 시작 1.2초 뒤 수신기 호출 | 제목의 두 자리 번호, 배송비 포함 90,000원, 잠금 화면 비공개 설정과 요청한 만료 시간 57.3초가 맞았다. 같은 호출을 다시 전달해도 등록 목록은 1건이었다. 앱이 맞는 번호를 처리하면 등록이 사라졌다. |
| 화면을 정지한 뒤 시작 5초 후 호출 | 모의 알림이 등록됐고 철회하자 사라졌다. |
| 철회 후 재승인 | 이전 알람을 뒤늦게 전달해도 새 요청이 소진되지 않았다. 새 알람으로 등록됐다. |
| 배송비 포함 105,000원 | 한도를 넘어 등록하지 않았다. |
| 예약 뒤 철회 | 예약이 없어졌고 이전 알람을 직접 재전달해도 등록하지 않았다. |
| 발송 전 앱 알림 비활성화 | 수신기가 거부 상태로 종료해 등록이 없었다. |
| 기기 재시작 횟수 변경 | 이전 승인이 만료됐다. |
| 잘못된 번호 후 맞는 번호 재입력 | 처음의 실패 결과가 유지됐다. |
| 마감까지 2.2초 남은 시점 | 알림을 생략했다. |
| 이미 등록한 뒤 유효기간 경과 | 앱의 만료 처리를 호출하자 등록이 사라졌다. |

## 관측 범위

[활동 화면](../examples/mobile/src/org/offerwatch/lab/MainActivity.java), [알람 수신기](../examples/mobile/src/org/offerwatch/lab/Wake.java), [가격과 시간 규칙](../examples/mobile/src/org/offerwatch/lab/Rule.java)을 JVM에서 다시 컴파일하고, 서명한 실습 APK의 매니페스트와 리소스를 읽었다. `targetSdkVersion`은 세 환경에서 모두 35였다. [Android 알림 권한 설명](https://developer.android.com/develop/ui/compose/notifications/notification-permission)에 맞춰 권한이 없는 상태를 먼저 설정했다. 시험 코드가 권한과 알림 활성화 여부, 재시작 횟수와 시간을 바꾸며 일부 경우에는 수신기를 직접 호출했다. 시스템 권한 창에서 사람이 실제로 어떤 선택을 했는지는 확인하지 않았다.

앱은 [정확한 실행 시각이 보장되지 않는 알람](https://developer.android.com/develop/background-work/services/alarms)을 요청한다. 모의 시험은 예정한 시각에 알람을 직접 발생시켰다. 운영체제가 실제로 깨우는 시각, 절전 상태, 프로세스 강제 종료, 패널의 픽셀과 실제 사용자 열람은 이 방법으로 평가하지 않았다. 같은 식별자의 등록 수가 한 건이어도 화면에 몇 번 나타났는지 알 수 없다. 번호 검사는 테스트가 앱의 저장값을 알고 진행했다.

## 다시 실행하기

Ubuntu 26.04 x86-64, JDK 25, Python 3.11 이상, curl, dpkg-deb, libprotobuf32t64 환경에서 점검했다. [APK 빌드 명령](../optional/mobile_build.py)은 공개 패키지를 프로젝트의 `artifacts` 아래에만 저장한다. 키는 빌드마다 새로 생성하고 폐기하므로 기존 설치를 업데이트하는 용도로 쓸 수 없다.

```sh
python3 -B -m optional.mobile_build --fetch
python3 -B -m optional.mobile_build --build
python3 -B -m optional.mobile_build --check
python3 -B -m optional.mobile_shadow --fetch
python3 -B -m optional.mobile_shadow --check
```

검증할 APK가 이미 `artifacts/OfferWatch-Mobile.apk`에 있으면 두 번째 줄을 건너뛴다. 빌드 검사는 서명과 원본에서 다시 만든 실행 코드·리소스의 일치 여부를 확인한다. 테스트 의존 파일 39개의 출처는 [Maven Central](https://repo.maven.apache.org/maven2/)과 [Google Maven](https://dl.google.com/dl/android/maven2/)이다. 파일을 준비한 뒤 마지막 명령은 인터넷이나 기기 연결 없이 실행한다.
