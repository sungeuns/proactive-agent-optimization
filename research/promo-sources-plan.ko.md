# 기존 판매자 피드에서 자동 판단할 수 있는 범위

2026년 12월 26일. [Google 판매자 프로모션 사양](https://support.google.com/merchants/answer/2906014?hl=en)과 [Merchant API 가이드](https://developers.google.com/merchant/api/guides/promotions/overview)를 확인했다. 공개 예제의 첫 탭 3개 행과 4개 탭 머리글, API 안내의 삽입 예시 2건, API 필드 목록을 미리 보았다. 확인한 예시의 시각 표기 문제를 포함해 아래 검사를 정한다. 실판매자 보급률이나 효과를 추정하는 실험이 아니다.

- 사양에 연결된 [공개 예제](https://docs.google.com/spreadsheets/d/1t1-MCPKjfectLjzziZzNnxEQX6OpMoSQCOKBLZ_pzgY/edit)에서 온라인·매장·판매 행사·상품 매핑 탭을 분리한다. 프로모션 ID와 적용 범위가 있는 예시 행만 비교한다. 반복 열은 보존한다. SKU의 ID 포함 여부와 역방향 연결, 여러 행사 동시 기재를 세고 자동 중복 적용 허용 여부와 구분한다.
- 실제 적용 기간과 공개 기간, 채널, 공용 코드 필요 여부와 필드 충족, 최소 수량·최소 금액·배송 혜택·정률·정액·제한 표현의 존재를 구조화 필드 위주로 센다. 사람이 읽는 제목에서 조건을 추론하지 않는다. 명시된 두 기간의 교집합을 구하되 타임존이 없는 값은 확정하지 않는다.
- [공식 API 필드 정의](https://merchantapi.googleapis.com/$discovery/rest?version=promotions_v1)와 가이드의 구체적인 생성 요청 예시 두 건을 별도로 비교한다. 엄격한 형식의 직접 사용 가능성과 예시가 설명하는 의미를 구분한다. 버전·중복·재고·배송 요금·공용 코드 사용 권한처럼 추가 확인이 필요한 부분을 기록한다.
- 원문과 코드가 들어간 예시 파일은 저장소 밖에서 읽는다. 필드 목록과 수치만 남긴다. 실매장·관리자·주문·개인 데이터에 접근하지 않는다. 서로 다른 자료의 빈도를 합산하지 않는다.
