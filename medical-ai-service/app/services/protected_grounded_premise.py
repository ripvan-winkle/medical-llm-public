"""Recognize explicit premises and literal polarity in protected source text."""

import re
import unicodedata

_PREMISE_PREFIX = re.compile(
    r"^\s*(?:(?:我的|我提出的)?(?:前提|假设|主张)(?:是|为|[:：])|我(?:认为|听说|以为)|"
    r"(?:my (?:premise|assumption|claim) is|i (?:assume|believe|heard))(?:\s+that)?\s+)",
    re.I,
)
_SENTENCE = re.compile(r"[。！？!?\n]|\.(?=\s|$)")
_CHECK_PREMISE = re.compile(r"^(?:请[^。！？!?\n]{0,48}(?:核对|核实|验证|求证)|please\s+(?:check|verify)\b)", re.I)
_ZH_LITERAL = re.compile(r"(?P<subject>[\u3400-\u9fffA-Z -]+?)(?P<verb>不是|是|不包含|包含)(?P<predicate>[\u3400-\u9fffA-Z -]+)")
_EN_LITERAL = re.compile(r"(?P<subject>[a-z -]+?)\s+(?P<verb>is|are|was|were)(?P<negative> not)?\s+(?P<predicate>[a-z -]+)")
_SCOPE = re.compile(
    r"不|非|无|未|仅|只|是|包含|以及|或|且|但|除非|如果|可能|通常|大多|有时|因此|声称|表示|认为|说明|表明|证明"
    r"|\b(?:not|no|never|none|nor|and|or|but|only|unless|if|possibly|sometimes|usually|"
    r"generally|claim|claims|says|saying|think|thinks|means|is|are|was|were)\b", re.I,
)


_DEICTIC = re.compile(r"^(?:它|此|该|这[些个项]|上述|前者|后者|(?:it|its|this|that|these|those|they|their)\b)")


def explicit_premise(question):
    match = _PREMISE_PREFIX.match(question)
    first, separator, following = _split_first(question[match.end():] if match else question)
    if separator in {"？", "?"}:
        return None
    if match or (separator in {"。", "."} and _CHECK_PREMISE.match(following.strip())):
        return first.strip() or None
    return None


def _split_first(text):
    end = _SENTENCE.search(text)
    return (text[:end.start()], end[0], text[end.end():]) if end else (text, "", "")


def _literal_statement(text):
    text = " ".join(unicodedata.normalize("NFKC", text).strip().rstrip(".。").split())
    zh = _ZH_LITERAL.fullmatch(text)
    if zh:
        subject, verb, predicate = zh.groups()
        if _DEICTIC.search(subject) or _SCOPE.search(subject) or _SCOPE.search(predicate):
            return None
        return (subject, verb.removeprefix("不"), predicate), not verb.startswith("不")
    en = _EN_LITERAL.fullmatch(text.casefold())
    if en:
        subject, verb, negative, predicate = en.groups()
        if _DEICTIC.search(subject) or _SCOPE.search(subject) or _SCOPE.search(predicate):
            return None
        return (subject, verb, predicate), not negative
    return None


def literal_polarity(premise, text, left, right):
    claim = _literal_statement(premise)
    if claim is None:
        return None
    # A match inside a longer or conditional clause does not establish the premise's scope.
    previous, following = text[:left].rstrip(), text[right:].lstrip()
    quote = text[left:right].rstrip()
    if ((previous and previous[-1] not in ".。") or
        (following and not quote.endswith((".", "。")) and following[0] not in ".。")):
        return None
    source = _literal_statement(quote)
    if source is None or source[0] != claim[0]:
        return None
    return source[1] != claim[1]


def has_matching_polarity(premise, text):
    start = 0
    for mark in _SENTENCE.finditer(text):
        if literal_polarity(premise, text, start, mark.end()) is False:
            return True
        start = mark.end()
    return literal_polarity(premise, text, start, len(text)) is False
