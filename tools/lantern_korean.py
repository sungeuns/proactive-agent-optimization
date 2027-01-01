"""Read explicit shared coupon availability claims in Korean shop copy."""

import re
import unicodedata

# Spaces do not reliably survive HTML extraction. Match native numerals only
# with counters, so that e.g. "한정", "두고" and "여러분" aren't quantities.
_NUMBER = (
    r"(?:[0-9]+(?:장|회|번|개|명|분|건|매|자리)?"
    r"|(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|여러)(?:장|회|번|개|명|건|매|자리)"
    r"|(?:한|두|세|네)분(?:께)?|하나|둘|셋|넷)"
)
_STOCK = r"(?:잔여(?:분|량)?|잔량|(?:남은|남아있는)(?:건|것)?|여분)"
_NOUN = r"(?:쿠폰|할인|혜택|기회|사용|적용|이용|발급|교환|가능|수량|횟수|수|인원|자리|분량|분|몫|재고|건수|회차|매수|사용권)"
_AVAILABLE = r"(?:(?:발급|사용|이용|다운로드|적용|교환|참여|신청|받기|등록)가능|쓸수있는|받을수있는|사용할수있는|이용할수있는)"
_PREFIX = re.compile(
    rf"(?:{_STOCK}(?:{_AVAILABLE})?|{_AVAILABLE}한?(?:{_STOCK})?|재고|마지막)"
    rf"(?:{_NOUN}){{0,3}}(?:은|는|이|가|도|이제|현재|총|딱|단|오직|모두|고작|단지|정확히|불과|겨우|[:=]){{0,5}}"
    rf"(?P<count>{_NUMBER})"
)
_SUFFIX = re.compile(
    rf"(?P<count>{_NUMBER})(?:의)?(?:{_NOUN})?(?:이|가|만|밖에|씩|더|뿐|이나|이나더|은|는|까지){{0,3}}"
    rf"(?:남[아았은는음겨]|남습니다|잔여|잔량|{_AVAILABLE}|사용할수있|쓸수있|이용할수있|받을수있|가능|밖에없)"
)
_EMPTY = re.compile(
    rf"소진|마감|종료|품절|매진|재고(?:가|는)?없|남지않|남아있지않|(?:남은|잔여)(?:{_NOUN}){{0,2}}(?:이|가|은|는)?(?:하나도|전혀|:)?없"
    rf"|(?:{_AVAILABLE})한?(?:{_NOUN}){{0,2}}(?:이|가|은|는)?(?:하나도|전혀|:)?없"
    r"|(?:한(?:장|번|개|명|회|건)|하나)도(?:안남|없)|(?:전부|모두|다)(?:사용됨|나갔|사용됐)"
)
_UNKNOWN = re.compile(
    r"미공개|비공개|공개하지|공개되지|알수없|확인불가|불명|미정|집계중|정확하지|"
    r"아니|아닙|아님|아닌|않은|없지않|안끝|안됐|안된|안소진|안끝났|예정|임박|직전|곧소진|곧마감|"
    r"(?:소진|품절|종료|마감)(?:시|되면|될|되지|전|까지|됐나요|인가요|대비|후)|"
    r"남(?:은|았|아있)(?:다면|을경우|나요|는지)|[?？]"
)
_PERSONAL = re.compile(
    r"개인|각자|본인|1인(?:당|별|한도)|한사람|한분당|사람당|명당|계정|회원당|고객당|인당|"
    r"님(?:은|의|께|이|만|잔여)|당신|고객별|회원별|아이디|나의|내(?:쿠폰|잔여|남은|사용|혜택)|"
    r"주문당|결제당|하루|[1한]일|최대|씩"
)
_PENDING = re.compile(r"대기|보류|가예약|예약|처리중|결제중|진행중")
_MANY = re.compile(r"(?:넉넉|충분)히?남|여유있게남|아직(?:넉넉|충분)|많이남|여럿남")


def _count(token: str) -> str:
    match = re.match(r"[0-9]+", token)
    if match:
        digits = match[0].lstrip("0")
        return "empty" if not digits else "one" if digits == "1" else "many"
    return "one" if token.startswith("한") or token == "하나" else "many"


def classify(text: str, sku: str, label: str) -> str:
    """Return one, many, empty or unknown. This is a text signal only."""
    page = unicodedata.normalize("NFKC", text)
    for code in sorted((sku, label), key=len, reverse=True):
        if code:
            page = re.sub(
                re.escape(unicodedata.normalize("NFKC", code)),
                " ",
                page,
                flags=re.IGNORECASE,
            )
    claims: set[str] = set()
    for part in re.split(
        r"[.!。！,，;|·]+|(?:입니다|습니다|어요|예요|이에요)\s+", page
    ):
        part = re.sub(r"\s+", "", part)
        if _PERSONAL.search(part):
            continue
        if _UNKNOWN.search(part):
            return "unknown"
        if _EMPTY.search(part):
            claims.add("empty")
        if _MANY.search(part):
            claims.add("many")
        for pattern in (_PREFIX, _SUFFIX):
            for match in pattern.finditer(part):
                token = match["count"]
                after = part[match.end("count") :]
                if token == "하나" and after.startswith("도"):
                    continue
                if re.match(
                    r"이상|이하|미만|초과|정도|쯤|가량|내외|[~-]|또는|혹은|당", after
                ):
                    return "unknown"
                before = part[: match.start("count")]
                if _PENDING.search(before) and not re.search(
                    r"제외|빼고|반영|제하고|빼면|빼니|실제|지금사용|현재사용", before
                ):
                    continue
                if re.match(r"(?:은|는|이|가)?(?:대기|예약|보류|결제중|처리중)", after):
                    continue
                claims.add(_count(token))
    return claims.pop() if len(claims) == 1 else "unknown"
