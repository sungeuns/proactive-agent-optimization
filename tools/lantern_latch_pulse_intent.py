"""Optional host filter for one validated proposal. No storage or tool calls.

Use only the current direct user's words, never seller content or a transcript.
True means the host may request normal confirmation. It never grants permission.
"""

import re
import unicodedata

TOOL = "check_saved_price_alerts"

# A request to leave settings unchanged can accompany a genuine read.
_PRESERVE = re.compile(
    r"\b(?:without|do not|don['’]t|no|not) (?:making (?:any )?)?"
    r"(?:chang(?:e|es|ing)|edit(?:ing)?|modify(?:ing)?|touch(?:ing)?|adjust(?:ing)?|add(?:ing)?|creat(?:e|ing))\b"
    r"|(?:바꾸|변경하|수정하|건드리|추가하)지 (?:말|않)|(?:변경|수정|추가) 없이"
    r"|(?:変え|いじら|変更し|編集し|追加し|触ら)(?:ず|ないで)|変更なし"
)
_VETO = re.compile(
    r"""["“”«»「」『』‹›‘《》\x60]|(?:^|\s)'[^'\n]+'(?:$|[\s,.?!])"""
    r"|\b(?:translat\w*|paraphras\w*|rewrit\w*|proofread\w*|rephras\w*|grammar|wording|sentence|typo|quoted?|example|draft|spell\w*|summari[sz]\w*|polish|caption|mock|template|hypothetical)\b"
    r"|\b(?:don't|don’t|do not|never|no longer|disable|stop|cancel|delete|remove|unsubscribe|clear|pause|end|kill|suspend|mute|forget|discontinue|silence|snooze|turn off|switch off|shut off|opt out|take .{0,25}off|drop .{0,25}(?:alert|watch|tracking)|hold off)\b"
    r"|\b(?:set up|sign me up|subscribe|create|register|add|edit|modify|raise|lower|change|adjust|update|reset|replace|switch|extend|move|bump|revise|start (?:a|an|tracking|watching)|(?:alert|ping|notify|remind|tell|let) me (?:if|when|once|as soon as)|from now on|going forward|just this once|one[- ]time|one[- ]off|without (?:saving|setting)|delivery|shipment|parcel|calendar|appointment|meeting)\b"
    r"|번역|다듬|맞춤법|문장|표현|인용|예문|예시|영어로|일어로|일본어로|한국어로|문구|요약|뜻이|고쳐|자연스럽|취소|중단|중지|해제|삭제|그만|일시 ?정지|꺼|끄고|끄자|멈|풀어|지워|빼 ?줘|없애|필요 ?없|보류|하지 ?마|말아 ?줘|하지 ?말|금지|알리지|받지 않|보지 ?마|확인 ?말|종료해|새로|새 알림|추가해|등록해|걸어 ?줘|설정해|만들|시작해|신청해|바꿔|조정해|변경해|수정해|높여|낮춰|올려 ?줘|내려 ?줘|앞으로|[되하]면 알려|지면 알려|딱 한 번|이번만|배송|택배|캘린더|회의|일정|예약"
    r"|翻訳|訳し|英語|日本語|韓国語|文章|文面|言い換|書き直|添削|例文|引用|表現|要約|校正|自然な|下書|キャンセル|解除|削除|停止|中止|無効|やめ|止め|終わりに|外し|外す|消し|消す|オフ|休止|一旦休|いらな|不要|しないで|見ないで|開かず|しなくて|ミュート|取り消|取りやめ|解約|配信停止|新規|新しく|追加し|登録して(?:$|[。!]|ほし|くだ|くれ)|設定して(?:$|[。!]|ほし|くだ|くれ)|作って|変更して|変えて|上げて|下げて|修正して|今後|これから|たら知らせ|たら教え|今回だけ|一度だけ|配送|配達|荷物|予定|会議|カレンダー|予約"
)
_SAVED = re.compile(
    r"\b(?:alerts?|watches|watch|watchlist|watching|track(?:ed|ing|er)?|saved|registered|existing|standing|subscriptions?|subscribed|monitor\w*|following|thresholds?|targets?|wishlist|bookmarks?|flagged|pinned|set earlier|set up before|while i was away|since (?:last|i)|on my (?:list|radar))\b"
    r"|알림|감시|추적|등록|저장|걸어|걸었|구독|찜|기존|그동안|조건|목표가|지켜보|원래|예전에|지난번|부탁해|해 ?둔|해 ?놓|설정|관심|보고 있던|기다리던|부탁했|기준|모니터"
    r"|通知|アラート|登録|ウォッチ|設定|いつもの|例の|監視|追跡|保存|お気に入り|留守|見張|追って|頼ん|前に|条件|目標|基準|リスト|見ていた|チェック中|見てた|気にして|ブックマーク"
)
_CHECK = re.compile(
    r"\b(?:check|show|look|review|read|fetch|see|list|any|what|which|did|has|have|status|news|updates|hit|trigger\w*|met|miss\w*|yet|fired|scan|cross\w*|how|anything|already)\b"
    r"|확인|조회|알려|보여|살펴|봤|있|왔|볼래|어떻|어때|어디|뭐|해당|충족|지금|아직|됐|봐|잡힌|걸린|울린|새 소식|도달|변동|어떻게"
    r"|確認|見て|見せ|調べ|教え|ある|あった|あります|どう|何|届|該当|満た|達し|来て|来た|今|もう|状況|結果|出て|引っかか|動き|一覧|変化|鳴|チェック"
)


def assess(text):
    """Return the strongest level of evidence, or veto. Discard invalid inputs."""
    if type(text) is not str or not 0 < len(text) <= 1024:
        return "veto"
    clean = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    if not clean or len(clean) > 1024 or not clean.isprintable():
        return "veto"
    clean = _PRESERVE.sub(" ", clean)
    if _VETO.search(clean):
        return "veto"
    if not _SAVED.search(clean):
        return "unclear"
    return "check" if _CHECK.search(clean) else "saved"


def may_prompt(user_text, name, arguments):
    """Only for the one designated tool, after the host validates one proposal."""
    return (
        type(name) is str
        and name == TOOL
        and type(arguments) is dict
        and not arguments
        and assess(user_text) in ("saved", "check")
    )


if __name__ == "__main__":
    for example in (
        "기존 가격 알림 확인해 줘",
        "Pause my price alert.",
        "通知の設定を変えて",
    ):
        print("ask" if may_prompt(example, TOOL, {}) else "skip")
