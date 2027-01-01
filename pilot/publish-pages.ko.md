# 기존 저장소 공개 후 GitHub Pages 게시하기

대상은 사용자가 만든 [sungeuns/proactive-agent-optimization](https://github.com/sungeuns/proactive-agent-optimization)이다. [홈페이지](https://sungeuns.github.io/proactive-agent-optimization/)는 게시 예정 주소이며 아래 배포 명령의 마지막 검증이 성공해야 실제 게시를 확인할 수 있다.

**저장소의 공개 시점은 소유자가 직접 결정한다.** 비공개 상태에서는 로컬 검사만 사용할 수 있다. 도구는 저장소를 생성하거나 공개 범위를 바꾸지 않는다. 커밋, push, 원격 주소 변경도 하지 않는다.

## 1. 로그인 없이 로컬 검사

저장소 루트에서 Git과 Python 3.12 또는 3.14로 실행한다.

```sh
python3 -B tools/publish_pages.py --check
python3 -B -m unittest tests.test_publish_pages
```

기본 동작은 `--check`와 같다. 브랜치와 origin 주소, 페이지와 필수 자료, 두 ZIP의 무결성과 매장 플러그인의 일치 여부를 확인한다. 미커밋 변경이 있으면 미리보기 경고가 나온다. 커밋한 뒤 다시 검사하면 배포할 파일과 커밋의 내용도 대조한다. 테스트에서 GitHub 응답과 원격 상태는 모의 처리한다.

## 2. 소유자가 공개한 뒤에만 실행

소유자가 커밋 이력과 자료의 공개 범위를 검토하고 저장소를 공개했는지 먼저 확인한다. 로컬 main과 원격 main이 같은 커밋이고 작업 트리가 깨끗해야 한다. `private/`와 `artifacts/`의 원본·실험용 자료는 추가하지 않는다.

[GitHub CLI](https://cli.github.com/manual/gh_auth_login)에 github.com의 `sungeuns` 계정으로 로그인한 환경에서 실행한다. 토큰을 파일이나 명령 인자에 넣지 않는다.

```sh
python3 -B tools/publish_pages.py --publish
```

[배포 도구](../tools/publish_pages.py)는 아래 절차를 따른다.

1. 로그인 계정과 저장소 이름, 공개 여부, 기본 브랜치, 원격 main의 커밋을 조회한다. 이 정보를 읽지 못하거나 값이 다르면 즉시 중단한다. 저장소가 비공개인 경우도 중단한다.
2. GitHub에서 Pages 미설정을 명시한 경우에만 [브랜치 게시 방식](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)으로 `main`의 `/docs`를 설정한다. Pages 관리 권한이 필요하다. 기존 Pages가 다른 브랜치·폴더나 사용자 지정 도메인을 사용한다면 설정을 유지하고 중단한다.
3. [Pages API](https://docs.github.com/en/rest/pages/pages#get-latest-pages-build)에서 같은 커밋의 빌드가 완료될 때까지 15초 간격으로 최대 41회 확인한다. 홈페이지·실험실과 두 페이지의 CSS 및 스크립트, 제품 그림·아이콘·선택 화살표 `caret.svg`, 설치 안내서와 ZIP 두 개까지 14개 주소에서 각각 HTTP 200과 커밋의 내용이 바이트 단위로 일치하는지 확인한다. 마지막으로 저장소가 계속 공개 상태인지, 원격 main이 바뀌지 않았는지 다시 확인한다.

## 중간에 멈췄을 때

첫 번째 `Verified`는 로컬과 원격 main의 커밋 일치를 의미한다. 두 번째 `Verified`에 홈페이지 주소와 같은 커밋이 나와야 게시 검증까지 끝난 것이다. 검증이 늦어지면 GitHub Actions와 Settings → Pages에서 진행 상태를 확인하고 원인을 해결한 뒤 같은 명령을 다시 실행한다. 검증이 실패해도 이전 단계에서 활성화한 Pages는 자동 해제되지 않는다.
