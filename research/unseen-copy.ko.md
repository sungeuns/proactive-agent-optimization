# 처음 보는 판매 문구를 위한 평가 자료

[`optional/unseen_copy.py`](../optional/unseen_copy.py)의 32문장은 독립 평가용으로 새로 쓴 **합성 데이터**다. 작성자는 기존 판독 코드와 평가 자료, 결과를 열람하지 않았다. 각 문장에는 한 상품의 품번, 공개 행사 번호, 판매 금액, 통화, 적용 시작과 종료 시각이 한 번씩 들어간다. 행사 번호는 고객이 입력할 쿠폰 코드와 구분한다.

[바닐라슈 상품 목록](https://m.vanillashu.co.kr/)에서는 판매가와 할인 기간을 항목별로 안내하고, [일본 유니클로의 기간 한정 상품 목록](https://www.uniqlo.com/jp/ja/feature/limited-offers/women)에서는 가격 옆에 종료일을 표시한다. 상품과 행사를 연결하는 방식은 Google 판매자 센터의 [프로모션 ID 안내](https://support.google.com/merchants/answer/7050148?hl=ko)를, 시각과 시간대 표기는 [할인가 적용일 안내](https://support.google.com/merchants/answer/6324460?hl=ko)를 참고했다.

한국어 16문장과 다른 언어 16문장에 같은 원화 금액과 UTC 시각을 넣어 표현이 달라질 때의 영향을 비교할 수 있다. 실제 판매자별 표기 빈도나 여러 통화·현지 시각을 해석하는 능력은 이 자료로 추정할 수 없다.
