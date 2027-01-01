# 공개 기업 소식에서 WebSub 경로가 보이는지 확인할 계획

2026년 12월 26일. [WebSub의 발견 순서](https://www.w3.org/TR/websub/#discovery)와 편집된 공개 페이지 일부, [WordPress.com의 RSS 예시](https://wordpress.com/support/wordpress-editor/blocks/rss-block/)를 확인한 뒤 원본 헤더와 XML을 읽기 전 범위를 정한다.

- [WooCommerce 개발자 소식](https://developer.woocommerce.com/), [Shopify 개발자 변경 기록](https://shopify.dev/changelog), [WordPress.com 블로그](https://wordpress.com/blog/), [GitHub 변경 기록](https://github.blog/changelog/), [Google 검색 개발자 블로그](https://developers.google.com/search/blog)의 공개 HTML 한 건씩을 확인한다. 판매자 통합과 관련된 제품 소식의 목적 표본이다. 검색 모집단이나 상점 표본은 없다.
- HTML 머리말에 RSS·Atom 대체 문서가 명시되면 각 페이지의 첫 일반 소식 피드 한 건만 추가로 본다. 댓글, 이용자 페이지는 제외한다. 주소를 추측하지 않는다. 연결이 안 되면 누락을 밝힌다. 중계 서버·구독·콜백·본문 상품 링크·관련 사이트에 추가 요청하지 않는다.
- 최종 응답의 HTTP Link, HTML head, XML의 피드 또는 채널 바로 아래 Atom 링크를 각각 센다. hub 하나 이상과 self 하나가 **같은 출처 층**에 있어야 쌍으로 본다. 요청 주소와 self 일치, HTTPS 조건, 대체 피드 유무, HTTP Link가 있을 때 본문으로 넘어갈지에 따른 민감도를 나눈다. HTML·피드·발행처 분모를 따로 표시한다. 전달 가능 여부나 실제 작동은 시험하지 않는다.
- 읽은 문서의 발견 관련 구조만 집계한다. 저장소에 실제 본문·쿠키·개인 데이터·전체 응답 헤더를 남기지 않는다. 추출기는 네트워크에 연결하지 않는다. 자료가 변하면 관측 당시 기록을 덮어쓰지 않는다.
