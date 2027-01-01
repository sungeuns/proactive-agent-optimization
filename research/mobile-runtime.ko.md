# 임시 Android 화면 실험 환경

2026년 12월 26일. [가상 기기 실행기](../optional/mobile_runtime.py)는 개발자 컴퓨터의 물리 단말에 접근하지 않는다. Android-x86 9.0-r2의 라이브 부팅으로 메모리 안에서만 실행한 환경이다. 실제 구매자, 최신 Android 권한이나 휴대전화 배터리 관리 정책을 대표하지 않는다.

## 출처와 무결성

[Android-x86 공식 릴리스](https://www.android-x86.org/releases/releasenote-9-0-r2.html)가 게시한 64비트 ISO 파일명과 SHA-1을 [SourceForge 배포본](https://sourceforge.net/projects/android-x86/files/Release%209.0/android-x86_64-9.0-r2.iso/download)과 대조했다. 이 표의 SHA-256은 이번 내려받기에서 계산한 재현용 값이다.

| 파일 | 확인한 값 |
|---|---|
| android-x86_64-9.0-r2.iso | 965,738,496바이트 |
| 공식 SHA-1 | `1cc85b5ed7c830ff71aecf8405c7281a9c995aa0` |
| 실측 SHA-256 | `f7eb8fc56f29ad5432335dc054183acf086c539f3990f0b6e9ff58bd6df4604e` |
| kernel SHA-256 | `3223e44c7ec14d6744215889fae1e53366fd2519835c8305a787124fb3294ae1` |
| initrd.img SHA-256 | `3e64900092f6eb9a910cd1900277481b4346bb13613510d41855cf97912290f0` |

ISO와 부팅 파일은 배포 패키지에 포함하지 않는다. 첫 시도에서 16비트 화면과 Android의 32비트 출력이 맞지 않아 글자와 색이 깨졌다. 해당 시도는 끝내고 32비트 VESA 화면에서 다시 시작했다. 첫 시도에는 외부 통신을 제한한 루프백 포트 한 개를 썼으나 ADB 연결은 성립하지 않았다. 본 환경에서는 네트워크 장치를 두지 않는다. 조작은 이 가상 기기만 사용하는 직렬 콘솔, 관찰은 QEMU의 별도 모니터 소켓으로 분리했다. 호스트 ADB 서버나 Android 계정 설정은 필요 없다.

## 재현

Linux에서 Python 3.11 이상, QEMU x86_64, bsdtar, GNU cpio, ffmpeg를 쓴다. `artifacts/mobile-lab`을 소유자 전용 권한인 0700으로 새로 만들고, 위 배포 파일을 `artifacts/mobile-lab/mobile.iso`로 둔다. `python3 -B -m optional.mobile_runtime`은 SHA-256 검증 후 새 작업 폴더에서 부팅한다. 기존 가상 기기의 자료를 덮어쓰지 않는다. 같은 사용자의 별도 터미널에서만 제어한다. 부팅할 때 내장 애플리케이션 최적화로 수 분 이상 걸릴 수 있다.

- QEMU 10.2.1, TCG 소프트웨어 가상화, 가상 CPU 두 개와 2,160MiB RAM을 썼다.
- 화면은 640×480, 32비트, 물리 밀도 120dpi였다. 화면 저장 시 현재 RGB 표본을 그대로 PNG로 변환한다. 디스플레이의 픽셀은 사람의 열람이나 구매를 증명하지 않는다.
- 전용 콘솔에서 APK를 나누어 전송하고 양쪽 SHA-256이 일치해야 설치 명령을 낸다. `Device.install()`은 `artifacts/OfferWatch-Mobile.apk`만 받는다. 이미 설치했다면 매번 다시 설치하지 않는다. `Device.close()`는 직렬 연결만 닫고 `Device.shutdown()`이 게스트를 끝낸다.

## 실제 시험 준비 상황

첫 측정 기기인 `run2`는 위 원본 ISO에서 실행했다. 소프트웨어 가상화에서는 부팅 완료 표시가 곧바로 사용 가능하다는 뜻이 아니었다. 부팅 후 약 11분에 `sys.boot_completed=1`이 관찰된 뒤에도 Google Play 서비스의 최적화 작업이 이어졌다. 시스템 서비스가 두 번 재시작했고 첫 설치 시도 중 패키지 관리자 연결도 끊어졌다. 기기를 재부팅하지 않고 기다려 부팅 약 22분 뒤 설치 성공과 패키지 경로를 모두 확인했다. 시스템 UI 응답 지연 창에서 ‘기다리기’를 선택했고, 창이 사라진 뒤 OfferWatch 첫 화면에 예약이 없음을 확인했다.

`run2`에서는 이 가상 기기의 사용자 0에서 Google 검색, Play 스토어, Android-x86 분석 서비스, Google Play 서비스를 비활성화했다. 홈은 Quickstep으로 지정하고 화면 꺼짐은 1시간으로 설정했다. 따라서 화면을 켜 둔 구형 Android의 로컬 알림을 확인한 실험이다. 일반 스마트폰의 백그라운드 동작, 푸시 서비스 전달률이나 절전 모드 성능으로 일반화할 수 없다. 별도 예비 가상 기기는 임시 메모리에서 선택 앱을 제외하고 부팅을 시도했으나 원래 기기의 설치가 끝나 종료했다. 예비 기기의 결과는 측정에 쓰지 않았다.

`run2`는 후속 실험 도중 호스트 실행기가 QEMU에 종료 신호를 보내 중단됐다. QEMU가 남긴 문구는 `terminating on signal 15 ... (/usr/lib/chatgpt/resources/codex)`였다. 중단 직전 게스트의 경과 시간은 약 1,568초였다. 종료 신호가 발생한 이유는 확인할 수 없다. 게스트 화면의 배터리 표시는 종료 원인을 판단할 증거가 아니다. 중단된 구간은 확인할 수 없다. 복구 기기의 화면은 별도 실행으로 구분한다.

복구 기기인 `run4`는 동일한 읽기 전용 ISO로 부팅한다. 초기 RAM 디스크 뒤에 가상 기기 전용 시작 스크립트를 담은 아카이브를 덧붙인다. 이 스크립트는 Google 서비스, Play 스토어, Chrome, 추가 런처 등 선택 앱 17개의 경로에 일시적으로 빈 폴더를 겹쳐 부팅 시 해당 앱을 읽지 않도록 한다. ISO를 변경하지 않는다. [실행기](../optional/mobile_runtime.py)의 `_make_ram_overlay`에서 전체 목록을 확인할 수 있다. 기본값은 `run4`다. `run2` 설정으로 재현하려면 양쪽 터미널에서 먼저 `export OFFERWATCH_ANDROID_FULL=1`을 실행한다.

복구 기기에서는 부팅 경과 약 167초에 완료 표시를 확인했다. 같은 APK를 전송해 양쪽 해시 일치와 설치 성공을 확인하고, 부팅 약 4분 안에 앱의 첫 화면을 확인했다. 화면 꺼짐 시간은 1시간이다. 두 기기의 준비 시간은 각 1회의 대략적인 경과 시간이다. 여러 앱의 활성이 달랐고 호스트 부하도 통제하지 않아 속도 개선의 인과적 근거로 쓸 수 없다.

### 복구 기기의 홈 화면 문제

`run4`는 앱을 처음 열었을 때 정상 화면을 보였다. 이후 홈으로 이동하자 Google 초기 설정 앱 오류가 반복됐고 시스템 UI도 응답하지 않는 구간이 생겼다. 이 임시 기기 안에서만 Google 초기 설정 앱과 터치스크린 보정 앱을 비활성화하고 기기 및 사용자의 초기 설정 완료 상태를 지정했다. 계정이나 별도 프로필은 생성하지 않았다. 조치 직후 잠금 화면이 없는 상태에서도 포커스가 비어 있고 화면이 그려지지 않은 시점이 있었다. 이때 기록한 `mCurrentFocus=null`, `NO_SURFACE`나 앱의 내부 상태로는 사람에게 알림이 표시됐는지 판정할 수 없다.

마지막 사례를 시험하기 전 같은 `run4` 가상 기기에서 Android 서비스만 `stop`, `start` 순서로 다시 시작했다. 복구 중 응답 지연 창에서는 ‘기다리기’를 선택했다. 이 조치 전후 관찰은 서로 다른 실행 조건이다. 전체 시험 종료 후 `Device().shutdown()`으로 해당 기기를 종료했고, QEMU 종료 코드 0과 두 전용 소켓이 사라진 것을 확인했다.

### 설치와 화면 확인

[APK 생성과 확인](mobile-shadow.ko.md)을 마친 뒤 가상 기기 전용 `artifacts/mobile-lab/run4/boot.log` 또는 원래 설정의 `artifacts/mobile-lab/run2/boot.log`에 `console:/ #`가 나타나면 아래 코드를 프로젝트 루트에서 실행할 수 있다. 기기 한 대에는 터미널 하나만 연결한다. 이 코드는 앱에서 동의하거나 알림을 예약하지 않는다.

```python
from optional.mobile_runtime import Device, FULL, RUN

with Device() as d:
    d.wait_ready()
    if FULL:
        for package in (
            "com.google.android.googlequicksearchbox",
            "com.android.vending",
            "org.android_x86.analytics",
            "com.google.android.gms",
        ):
            print(d.shell("cmd package disable-user --user 0 " + package, timeout=300))
    if "package:" not in d.shell("cmd package path org.offerwatch.lab"):
        print(d.install())
    print(d.shell("settings put system screen_off_timeout 3600000"))
    if FULL:
        print(d.shell("cmd package set-home-activity --user 0 com.android.launcher3/.Launcher"))
    print(d.shell("am start -W -n org.offerwatch.lab/.MainActivity", timeout=90))
    d.capture(RUN / "initial.png")
```

아래는 `run4`에서 홈 화면 오류 이후 적용한 설정이다. 먼저 이 가상 기기의 초기 화면을 기록한 뒤에만 별도로 적용한다.

```python
from optional.mobile_runtime import Device, FULL

if not FULL:
    with Device() as d:
        for package in ("com.google.android.setupwizard", "org.zeroxlab.util.tscal"):
            print(d.shell("cmd package disable-user --user 0 " + package))
        print(d.shell("settings put global device_provisioned 1"))
        print(d.shell("settings put secure user_setup_complete 1"))
```

패키지 관리자가 응답하지 않으면 최적화가 끝난 뒤 같은 기기에서 상태를 다시 확인한다. 원래 설정에서는 `disabled-user` 상태를 확인한다. 두 설정 모두 설치 경로, 모달 창이 없는 첫 화면을 확인하고 나서 측정한다. 앞선 기기의 로그와 화면은 프로젝트에서 추적하지 않는 `artifacts`에만 남는다. 테스트가 끝나면 전용 콘솔에서 `Device().shutdown()`으로 이 게스트만 종료한다.
