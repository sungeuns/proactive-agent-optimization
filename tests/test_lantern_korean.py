import unittest

from tools.lantern_korean import classify


class KoreanReaderTests(unittest.TestCase):
    def test_shop_copy(self):
        for expected, examples in {
            "one": [
                "전체 잔여 수량은 딱 한 장입니다.",
                "두 건의 예약을 제외하고 1회만 남았습니다.",
                "마지막 한 장!",
                "매장 전체에서 남은 사용 가능 횟수는 1회입니다.",
                "한 장밖에 없어요.",
                "잔여\n쿠폰\n: １매",
                "1인당 한 번. 남아 있는 쿠폰은 1장.",
                "사용 가능 횟수 01회",
            ],
            "many": [
                "세 번 더 사용할 수 있습니다.",
                "쿠폰이 아직 넉넉히 남아 있어요.",
                "전체 12장 남음",
                "남은 수량 2장. 결제 대기 1건.",
                "개인별로 한 번씩. 현재 두 분께만 남았습니다.",
            ],
            "empty": [
                "오늘 준비한 쿠폰이 모두 소진됐습니다.",
                "남은 수량은 0개",
                "한 장도 안 남았습니다.",
                "남은 혜택이 없어요.",
                "현재 사용할 수 있는 쿠폰이 없습니다.",
                "이벤트 종료",
                "쿠폰은 남아 있지 않습니다.",
                "남은 쿠폰은 하나도 없어요.",
            ],
            "unknown": [
                "신규 쿠폰",
                "전체 회원 1인당 1회 사용 가능",
                "소진되지 않았어요.",
                "쿠폰이 한 장 남았는지 알 수 없습니다.",
                "잔여 수량 비공개",
                "재고 소진 임박!",
                "전체 1장 남았나요?",
                "남은 수량은 한 장이 아닙니다.",
                "1인당 1회 사용 가능",
                "회원님의 잔여 수량 1장",
                "결제 대기 중인 쿠폰이 한 장 남았습니다.",
                "잔여 수량 한 장 이상",
                "잔여 1장. 두 장 남음.",
                "1회 남음. 발급 마감.",
            ],
        }.items():
            for copy in examples:
                with self.subTest(copy=copy):
                    text = f"SPRING-01 {copy} ITEM-123"
                    self.assertEqual(classify(text, "ITEM-123", "SPRING-01"), expected)
