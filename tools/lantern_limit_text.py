"""A conservative, deterministic Korean reader for a two-policy coupon experiment.

Only the discount quantity paragraph is in scope. The shop separately guarantees
a two-item minimum, a fixed 5,000 won off each discounted unit, and one of two
policies. In particular, extrapolating from a three-item example depends on this
closed set of policies. Do not use this as a general coupon parser.
"""

import re
import unicodedata

_NUMBERS = {
    "한": 1,
    "두": 2,
    "세": 3,
    "네": 4,
    "다섯": 5,
    "여섯": 6,
    "일곱": 7,
    "여덟": 8,
    "아홉": 9,
    "열": 10,
}
_UNITS = r"개|점|팩|봉|병|캔|잔|박스|세트|품목"
_ITEM = r"(?:할인|적용|행사)?(?:대상)?(?:상품|제품|품목|메뉴|수량|물품)"
_LIMIT = r"(?:상한선?|한도|제한|한계|한정|최대치)"
_DISCOUNT = r"(?:할인|적용|혜택|차감|깎)"
_ORDER = r"(?:(?:한|1)(?:번의?|건의?)?)?(?:주문|결제)(?:한?건|1건|한?번|1회)?(?:당|에|마다|별|기준|시|에서)?"
_END = r"(?:입니다|이에요|예요|이요|요|까지만?입니다)?[.!~]*"


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[\s\u200b'\"“”‘’*()〈〉·:]+", "", text)
    text = re.sub(r"(?<=\d),(?=\d{3}원)", "", text)
    text = re.sub(r"(?:->|=>|→|⇒|➜)", "→", text)
    text = re.sub(r"오천원|5천원", "5000원", text)
    text = re.sub(r"([1-9])만원", r"\g<1>0000원", text)
    text = re.sub(r"(?<!\d)(?:일)?만원", "10000원", text)
    text = re.sub(
        r"(?<!모)(한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)"
        rf"(?={_UNITS})(?!개수)",
        lambda m: str(_NUMBERS[m[1]]),
        text,
    )
    text = re.sub(rf"(?<=\d)(?:{_UNITS})", "개", text)
    text = re.sub(r"(?<=개)까지에만", "까지만", text)
    text = re.sub(r"(?:셋째|세번째|세째|3번째|3째)", "3개째", text)
    # The ability to buy any quantity does not imply discounts on all of it.
    return re.sub(r"구매(?:수량|개수)?[는은에]?(?:무제한|제한[은이]?없)", "", text)


def _current(text: str) -> str:
    """Discard explicitly superseded wording, keeping ordinary examples intact."""
    text = re.sub(r"이제(?=사라|없|폐지)", "", text)
    text = re.split(
        r"이제(?!한[없이을은])(?:부터)?는?|지금은|현재는?|변경후|개정후|바뀐후|오늘부터",
        text,
    )[-1]
    if re.search(r"변경|조정|전환|확대|축소|바뀌|바뀜|바뀌었|늘렸|줄였", text):
        text = re.sub(r"^.*(?:개|무제한|제한없음|한도|한정|개까지)에서", "", text)
    if "→" in text and not re.search(r"구매|주문시|담으?면|구입|결제시", text):
        text = text.rsplit("→", 1)[-1]
    return text


_EXAMPLE = re.compile(
    r"(\d+)개(?:를|를더|상품을|나|씩)?"
    r"(?:구매|구입|주문|결제|담으?면|담아|담았|샀|사면|사도|산경우|중)"
    r"[^.!?,→\d]{0,12}→?(?:총)?(\d+)(개|원)"
    rf"(?:{_ITEM})?(?:만|에|가|를|에만|까지|모두|전부|다|씩|만큼)?(?:{_DISCOUNT}|$)"
)
_EXTRA = re.compile(
    rf"(?<!\d)(?:3개째(?:{_ITEM})?|3개부터|2개(?:를)?(?:초과|넘는|넘긴|넘겨|넘어|이후)(?:분|{_ITEM})?"
    rf"|초과분|나머지(?:{_ITEM})?|추가(?:구매|주문)?(?:분|{_ITEM}))"
    r"((?:[^.!?,\d]|5000원){0,22})"
)
_EXCLUDED = re.compile(
    r"정상가|정가|제값|원가|제외|미적용|불가|안(?:되|돼|됨|해|받|들어|붙|깎)"
    r"|않|없|안[.!]?$|안할인|안적용|대상[이가]?아[닌니닙]"
)
_NO_LIMIT = re.compile(
    rf"{_LIMIT}(?:수량|개수|금액)?[이은을가는를]?(?:따로|별도로)?"
    r"(?:없|x|두지않|해제|폐지|철폐|사라|풀[렸림]|받지않|안둡)"
    r"|무제한|무한대|한도무관|제한하?지않|제한되지않"
)
_ALL = re.compile(
    rf"(?:전(?:체)?|모든){_ITEM}(?:에|이|을|를|은|도|에모두|에다|에각각|마다)?(?:\d+원씩?)?(?:{_DISCOUNT}|$|입니다)"
    rf"|{_ITEM}(?:은|는|을|를|이|가|에)?(?:전체|전부|모두|전량|전건)"
    r"|전량|남김없이|빠짐없이|하나하나|하나도빠짐없이"
    rf"|(?:전체|모두|전부|(?<!마)다)(?:에|가|를|다|에다|동일하게|똑같이|각각|1개씩|개당)?(?:\d+원씩?)?{_DISCOUNT}"
    r"|(?:수량|개수|갯수)(?:이|가|와|과|에|과는|와는)?(?:무관|관계없|상관없|구애받지않|만큼|대로|동일)"
    rf"|{_ITEM}마다{_DISCOUNT}"
    r"|(?:산|사는|사신|담은|담는|담으신|담긴|구매한|구매하신|주문한|주문하신|구입한)만큼"
    r"|몇개(?:를|나)?(?:사|담|구매하|주문하)?(?:든|건|라도)|개수불문|수량불문"
)
_FINITE = re.compile(
    rf"(?:최대|{_LIMIT})(?:할인|적용)?(?:수량|개수|금액)?[은는이가]?"
    rf"(?:{_ORDER})?(?:{_ITEM})?(?:총)?(\d+)(개|원)"
    rf"|(\d+)(개|원)(?:의?{_ITEM})?(?:까지|에?한(?:해|정|하여)|로만?제한|로만?한정"
    r"|제한(?![이은을]?(?:없|폐지|해제|풀|사라))|[이가]?(?:한도|상한|한계|최대|끝|뿐)"
    r"|에?만(?!큼|구매|주문|결제|담|사|살수|구입|있|넘|되면)|로?고정)"
)
_ANSWER = re.compile(
    rf"(?:{_ORDER})?총?(?:쿠폰)?(?:할인)?(?:적용)?(?:되는|받을수있는|받는|가능한?)?"
    rf"(?:최대|상한|한도)?(?:대상)?(?:수량|개수|갯수|범위|상품수?)?[은는이가]?"
    rf"(?:{_ORDER})?(?:합계|총|단|딱|처음|첫)?(\d+)개?(?:이하|할인|적용|로(?:변경|축소|조정|줄였어요))?{_END}"
)


def _evidence(text: str) -> set[int]:
    """Collect independent indications. A conflicting or unsupported value vetoes."""
    votes: set[int] = set()
    if re.fullmatch(rf"(?:모두|다|전부|전체|전량|제한없음){_END}", text):
        votes.add(0)
    if match := _ANSWER.fullmatch(re.sub(r"^.*(?:사도|구매해도|주문해도)", "", text)):
        votes.add(int(match[1]) or -1)
    for example in _EXAMPLE.finditer(text):
        ordered, discounted = int(example[1]), int(example[2])
        if ordered > 2:
            if example[3] == "원":
                discounted, remainder = divmod(discounted, 5000)
                if remainder:
                    votes.add(-1)
            votes.add(0 if ordered == discounted else discounted or -1)

    for extra in _EXTRA.finditer(text):
        tail = extra[1]
        if _EXCLUDED.search(tail):
            votes.add(2)
        elif re.search(r"도|계속|역시|동일|똑같|마찬가지", tail) and re.search(
            rf"{_DISCOUNT}|가능|돼요|됩니다", tail
        ):
            votes.add(0)

    # Separate a denial of a cap from an affirmative cap elsewhere in the text.
    text, denials = re.subn(
        rf"(?<!\d)2개(?:까지만?|에만|만|로|한정|가한도)"
        rf"(?:{_DISCOUNT}|으로|제한|되|된|한다|하|다는|뜻|것|건|게|이|가|지|은|는)*"
        r"(?:아니|아닙|아님|않|없)",
        "",
        text,
    )
    if denials or _NO_LIMIT.search(text):
        votes.add(0)
    for match in _FINITE.finditer(text):
        count = int(match[1] or match[3])
        unit = match[2] or match[4]
        if unit == "원":
            count = 2 if count == 10000 else -1
        # A stated cap of zero is not the sentinel for unrestricted discounts.
        votes.add(count or -1)

    # "Both" and "all" in a two-item example say nothing about a larger order.
    paired = re.search(
        r"(?<!\d)2개(?:를)?(?:만)?(?:구매|주문|구입|담|사면|사도|샀)", text
    )
    if (
        not paired
        and not re.search(r"(?<!\d)2개(?:를|가)?(?:모두|다|전부)|둘다", text)
        and any(
            not re.match(
                r"[^.!?,]{0,5}(?:아닙|아니|아님|않|제외|불가|안돼|안되|안됨)",
                text[m.end() :],
            )
            for m in _ALL.finditer(text)
        )
    ):
        votes.add(0)
    return votes


def parse_limit(text: str) -> int | None:
    """Return 2 for a two-unit cap, 0 for all units, or None to abstain."""
    text = _current(_normalize(text))
    if "?" in text:
        question, text = text.rsplit("?", 1)
        text = re.sub(r"^a[.]?", "", text)
        if re.fullmatch(r"(?:예|네|맞습니다|맞아요)[.!~]*", text):
            text = re.sub(r"^q[.]?|(?:나요|까요|습니까)$", "", question)
        elif re.fullmatch(r"없(?:어요|습니다|음)[.!~]*", text) and re.search(
            _LIMIT, question
        ):
            return 0
        else:
            text = re.sub(r"^(?:아니요|아뇨|네|예)[.,!]*", "", text)
    if not text or re.search(
        r"[일닐]수있|수도있|확인필요|미정|추후|아마|[인일]듯|다를수|여부|경우에따라"
        r"|맛(?:당|별|마다)|(?:상품|품목|종류|제품|인|회원|계정|아이디|하루|일)(?:당|별|마다)(?:최대|각각)?\d+개"
        r"|(?:받을수있는쿠폰|가격|맛선택|신청자|구매자|고객)[에은이는의]?(?:최대|제한|무제한|모두)"
        r"|(?:없|무제한)(?:는|다|인)?(?:것|건|게)?[이가은는]?아[니님닙]|혹은|또는"
        r"|\d+개(?:당|마다|씩|단위)|구매(?:가능)?(?:개수|수량)?(?:은|는|이|가)?(?:최대|제한|한도)"
        r"|\d+개(?:까지만?|만)(?:구매|주문|담기)(?:가능|할수|해주|하세요)"
        r"|최대\d+개이상|최소\d+개(?:까지만?|이하|만)|제한없지않|없지는않"
        r"|[아하되인는가]나요[.!]*$|[니일]까[.!]*$",
        text,
    ):
        return None
    votes = _evidence(text)
    if votes == {2}:
        return 2
    if votes == {0}:
        return 0
    return None
