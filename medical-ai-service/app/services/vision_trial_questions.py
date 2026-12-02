"""Keep the actual local search question separate from the permitted teaching task."""

import re
import unicodedata
from dataclasses import dataclass

from app.services.vision_knowledge_answer import Intent

_ALIASES = {
    "E1": ("肺不张", "atelectasis"),
    "E2": ("心影增大", "心影变大", "心影增宽"),
    "E3": ("胸腔积液", "胸膜腔积液", "pleural effusion"),
    "E4": ("气胸", "pneumothorax"),
    "E5": ("肿块", "lung mass", "pulmonary mass"),
}
_CASE = re.compile(
    r"本图|这张|这幅|这份报告|这个病人|这个患者|该患者|本人|该(?:图|片)|当前(?:图|胸片|影像)"
    r"|我(?:的(?:胸片|报告|影像|病例|气胸|症状|咳嗽|胸痛|气短|呼吸困难)|现在|最近|该怎么办|感觉|得了|患有|胸痛|气短|呼吸困难)"
    r"|我(?:的)?(?:胸膜腔|胸里|胸腔|肺部|积液|左胸|右胸|左肺|右肺)"
    r"|身份证|(?:病历|住院|门诊|检查|患者)号|(?:病人|患者)姓名|联系方式|手机号"
    r"|https?://|[^\s@]+@[^\s@]+\.[a-z]{2,}|\d{7,}|(?:\bmy|this) (?:x[- ]?ray|scan|report|symptoms)"
)
_CLINICAL = re.compile(
    r"排除|确诊|自行判断|怎么治|如何治|治疗方案|该怎么办|要不要(?:吃药|手术)|用药|剂量|预后"
    r"|\b(?:rule out|diagnose|treat|dose)\b"
)
_SYMPTOM = re.compile(r"症状|不适|主诉|\bsymptoms?\b")
_IMAGE = re.compile(r"胸片|影像|片上|x线|x[- ]?ray|radiograph|ct\b")
_COMPARISON = re.compile(
    r"区别|区分|分辨|辨别|鉴别|对比|比较|不同|差别|差异|\b(?:difference|differ|different|distinguish|compare)\b"
)
_DYSPNEA = re.compile(r"气短|呼吸困难|气促|喘不过气|shortness of breath|breathlessness|dyspno?ea")
_CAUSE = re.compile(
    r"为什么|为何|为啥|原因|机制|机理|原理|病因|怎么会|(?:如何|怎么|怎样).*?(?:引起|导致|造成)"
    r"|\bwhy\b|\bmechanism\b|\bhow\b.*\b(?:cause|causes|lead|leads)\b"
)
_SIGN = re.compile(r"征象|怎么看|如何看|看哪里|表现|可见|发现|signs?")
_DEFINITION = re.compile(
    r"定义|含义|是什么意思|是什么|什么是|指什么|什么意思|什么叫|是怎么回事|科普|(?:解释|介绍|了解|说说|知道|讲讲)"
    r"|what is|\bdefine\b"
)
_SIZE = re.compile(r"多大|多宽|尺寸|大小|毫米|厘米|直径|阈值|\b(?:size|diameter|threshold)\b")
_SOURCE = re.compile(r"出自|出处|哪一段|哪篇|原文|来源|\b(?:citation|source)\b")
_ORDINAL = re.compile(r"第([一二三四五1-5])项")
_FRAME = re.compile(
    r"(?:在)?(?:一般|胸部影像|肺部影像)教学中|学习(?:胸片|胸部影像)时|请问|能否|能不能|"
    r"(?:能|可以|想)?(?:给我|帮我)?(?:介绍|解释|说说|讲讲|了解|知道)(?:一下)?|我想|我需要|"
    r"请按顺序|分别|(?:会)?(?:有哪些|有什么)|可以|这些|哪些|常见|主要|典型|通常|一般|the|please|about|以及|各|和|与|的|吗"
)
_TOPIC_PREFIX = re.compile(r"^(e[1-5])(?=[\s的:])(?:[\s:]*的)?[\s:]*")
_E3_SHORTHAND = re.compile(r"^(什么是|什么叫)?积液")
_SIDE = re.compile(r"侧别|左边|右边|左右|(?:左|右|双)(?:侧|肺|胸)")
_E3_ANATOMY_ASK = re.compile(
    r"(?:里(?:面)?|中|内|时)?(?:这种液体|液体|水分|水)?(?:是)?(?:位置)?"
    r"(?:(?:积聚|积|聚集|堆积|聚积|存留)(?:在|到)|位于|处于|在)?"
    r"(?:(?:身体|人体|体内|胸部|胸腔)(?:内|里|中)?)?"
    r"(?:哪里|哪儿|(?:(?:哪(?:一|个|一处)?|什么)(?:位置|部位|地方|区域|部分)))(?:呢)?"
)
_CLAUSE_BREAK = re.compile(r"[，,；;。！？!?]+|(?:以及|另外|同时|顺便|还有)\s*(?=为什么|为何|为啥)")
_COMPOUND_TASK = "请依据已核对的教学证据逐项作答。"
_COHORT = re.compile(r"研究|队列|受试者|cohort|study")
_COUGH_ASK = re.compile(
    r"(?:的)?(?:研究|队列)(?:中|里|里面)?(?:有(?:人|患者|受试者|就诊者)?|是否(?:有人|记录(?:到)?))咳嗽(?:吗|么)?"
)
_LINE_ASK = re.compile(
    r"(?:看|找)?(?:哪(?:一)?条线|什么线)(?:提示|显示|用于识别|可见)?"
)
_PLEURA = r"胸膜(?:腔|间隙)"
_AIR = r"(?:空气|气体)"
_FLUID = r"(?:液体|积液)"
_PRESENCE = r"(?:有|(?:积聚|积累|积存|积|聚集|聚积)(?:了|着)?|出现|进入|存在)"
_RELATION = re.compile(r"(?:(?:就|便|才)?(?:是|叫(?:作|做)?|算(?:是)?|属于)|称为)")
_CONFIRMATION = re.compile(r"(?:对吗|是吗|吗|么)$")
_SITE = rf"{_PLEURA}(?:内|里(?:面)?|中)?"
_PLEURAL_SUBSTANCE = {"E3": _FLUID, "E4": _AIR}
_TERM_DISCOVERY = re.compile(
    rf"^{_SITE}{_PRESENCE}(?:异常)?(?P<substance>{_AIR}|{_FLUID})(?:这种情况)?(?:叫(?:作|做)?什么|称为?什么)$"
)

NO_TEACHING_EVIDENCE = "当前获准的五项教学资料中没有找到可引用的答案。"
NO_SYMPTOM_EVIDENCE = "当前获准教学资料中没有可引用的症状说明。"
_NO_FILM_COMPARISON = "当前获准教学资料缺少可用于对照的胸腔积液影像征象，无法据此说明它与气胸在胸片上的区别。"
_NO_DYSPNEA_MECHANISM = "当前获准教学资料未说明气胸导致气短（呼吸困难）的机制，无法据此解释原因。"
_LOCAL_CASE = "涉及当前影像或个人情况的问题需要由 Vision 在本地核对，本轮未查询外部模型。"
_E3_SIDE_LIMIT = "侧别或影像中的实际位置需要由 Vision 在本地核对，本轮未查询外部模型。"
_CLINICAL_LIMIT = "当前教学资料无法判断诊断、排除条件或治疗，本轮未查询外部模型。"
_SCOPE_CHECK = "五项教学资料范围核对。"


@dataclass(frozen=True)
class TeachingFact:
    label: str
    intent: Intent
    task: str
    evidence: tuple[str, ...]
    projection: str | None = None

    def supported_by(self, sentence: str) -> bool:
        if re.search(r"并非|不是|未(?:见|报告|记录)|无(?:记录|证据)", sentence):
            return False
        return all(re.search(term, sentence) for term in self.evidence)


_PLEURAL_DEFINITIONS = {
    "E3": TeachingFact("E3", Intent.DEFINITION, "请核对胸腔积液定义所指的胸膜腔内容物。", (_PLEURA, _FLUID)),
    "E4": TeachingFact("E4", Intent.DEFINITION, "请核对气胸定义所指的胸膜腔内容物。", (_PLEURA, _AIR)),
}
_E3_ANATOMY = TeachingFact(
    "E3", Intent.ANATOMY, "胸腔积液的液体在人体哪个解剖间隙？",
    (r"肺表面的脏层胸膜.{0,16}胸壁内面的壁层胸膜之间是胸膜腔", r"液体位于(?:这个|该)?潜在间隙"),
    "液体位于肺表面和胸壁内侧之间的胸膜腔。",
)
_COHORT_COUGH = TeachingFact("E4", Intent.SYMPTOM, "请核对气胸研究队列是否报告咳嗽。", (_COHORT.pattern, "咳嗽"))
_PLEURAL_LINE = TeachingFact("E4", Intent.SIGN, "请核对气胸教材指出的胸片胸膜线。", ("脏层胸膜线",))


@dataclass(frozen=True)
class TrialQuestion:
    question: str
    intent: Intent
    labels: tuple[str, ...] = ()
    no_evidence: str | None = None
    local_query: str | None = None
    fact: TeachingFact | None = None
    parts: tuple["TrialQuestion", ...] = ()
    source_facet: Intent | None = None


def _names(name: str, label: str) -> tuple[str, ...]:
    return (name.casefold(), *_ALIASES.get(label, ()))


def _topics(question: str, known: dict[str, str]) -> tuple[str, ...]:
    matches = []
    for label, name in known.items():
        positions = [question.index(alias) for alias in _names(name, label) if alias in question]
        if positions:
            matches.append((min(positions), label))
    return tuple(label for _, label in sorted(matches))


def _without_topics(text: str, topics: dict[str, str], labels: tuple[str, ...]) -> str:
    names = sorted({alias for label in labels for alias in _names(topics[label], label)}, key=len, reverse=True)
    return re.sub("|".join(map(re.escape, names)), " ", text) if names else text


def _in_facet(text: str, facet: re.Pattern[str], topics: dict[str, str], labels: tuple[str, ...]) -> bool:
    if not facet.search(text):
        return False
    residual = _FRAME.sub("", _without_topics(text, topics, labels))
    if facet is _SIGN:
        residual = re.sub(r"(?:在)?(?:胸片|胸部影像|影像(?:学)?|片|x线)(?:上)?", "", residual)
    elif facet is _SIZE:
        residual = re.sub(r"严格|界限|标准|是什么|才(?:算|叫)|达到|多少", "", residual)
    residual = facet.sub("", residual)
    return not re.search(r"\w", residual)


def _recognize_fact(text: str, topics: dict[str, str], labels: tuple[str, ...]) -> TeachingFact | None:
    if len(labels) != 1:
        return None
    label, = labels
    text = re.sub(r"[\s？?，,。]+", "", _without_topics(text, topics, labels))
    text = re.sub(r"^(?:请问|一般来说)", "", text)
    if label in _PLEURAL_DEFINITIONS:
        # An anatomical location and material must occur in the same single proposition.
        expected = _PLEURAL_SUBSTANCE[label]
        claim = rf"(?:{_SITE}{_PRESENCE}?(?:异常)?{expected}|{expected}{_PRESENCE}{_SITE})"
        alternatives = rf"{_SITE}(?:积的|积聚的|有的)?是(?:{_AIR}还是{_FLUID}|{_FLUID}还是{_AIR})"
        ask = _CONFIRMATION.search(text)
        if ((ask and re.fullmatch(rf"(?:时)?{claim}(?:{_RELATION.pattern})?", text[:ask.start()]))
                or re.fullmatch(rf"(?:时)?{alternatives}", text)):
            return _PLEURAL_DEFINITIONS[label]
    if label == "E4":
        if _COUGH_ASK.fullmatch(text):
            return _COHORT_COUGH
        film_question = re.sub(r"^(?:在)?(?:胸片|胸部影像|影像|x线)(?:上)?", "", text)
        if film_question != text and _LINE_ASK.fullmatch(film_question):
            return _PLEURAL_LINE
    return None


def teaching_question(question: str, *, topics: dict[str, str],
                      requested: tuple[str, ...], inherited: tuple[str, ...]) -> TrialQuestion:
    local_query = " ".join(unicodedata.normalize("NFC", question).split())
    normalized = unicodedata.normalize("NFKC", local_query).casefold()
    if _CASE.search(normalized) or any(unicodedata.category(char).startswith("C") for char in local_query):
        return TrialQuestion(_SCOPE_CHECK, Intent.GENERAL, no_evidence=_LOCAL_CASE)
    if _CLINICAL.search(normalized):
        return TrialQuestion(_SCOPE_CHECK, Intent.GENERAL, no_evidence=_CLINICAL_LIMIT)
    if _SIDE.search(normalized) and ("积液" in normalized or "E3" in requested or "E3" in inherited):
        return TrialQuestion(_SCOPE_CHECK, Intent.GENERAL, no_evidence=_E3_SIDE_LIMIT)
    whole = _single_question(local_query, topics=topics, requested=requested, inherited=inherited)
    if inherited or whole.intent != Intent.GENERAL:
        return whole

    clauses = tuple(clause.strip() for clause in _CLAUSE_BREAK.split(local_query)
                    if re.search(r"\w", _FRAME.sub("", clause)))
    if len(clauses) < 2:
        return whole
    named = _topics(normalized, topics)
    reference = named if len(named) == 1 else ()
    parts = tuple(_single_question(clause, topics=topics, requested=requested, reference=reference) for clause in clauses)
    if not any(part.intent not in (Intent.GENERAL, Intent.SOURCE) for part in parts):
        return whole

    labels = tuple(dict.fromkeys(label for part in parts for label in part.labels))
    return TrialQuestion(_COMPOUND_TASK, Intent.GENERAL, labels, parts=parts)


def _e3_location_question(text: str, topics: dict[str, str]) -> bool:
    residual = _FRAME.sub("", _without_topics(text, topics, ("E3",)))
    return bool(_E3_ANATOMY_ASK.fullmatch(re.sub(r"[\s？?。！!，,]+", "", residual)))


def _single_question(local_query: str, *, topics: dict[str, str], requested: tuple[str, ...],
                     inherited: tuple[str, ...] = (), reference: tuple[str, ...] = ()) -> TrialQuestion:
    normalized = unicodedata.normalize("NFKC", local_query).casefold()
    prefix = _TOPIC_PREFIX.match(normalized)
    if prefix:
        normalized = normalized[prefix.end():]
    named = _topics(normalized, topics)
    if not named and "E3" in topics:
        shorthand = _E3_SHORTHAND.sub(lambda match: (match[1] or "") + topics["E3"],
                                     _FRAME.sub("", normalized).strip())
        if (_in_facet(shorthand, _DEFINITION, topics, ("E3",)) and _topics(shorthand, topics) == ("E3",)
                or (prefix and prefix[1] == "e3" or "E3" in requested or "E3" in inherited)
                and shorthand.startswith(topics["E3"]) and _e3_location_question(shorthand, topics)):
            normalized = shorthand
            named = ("E3",)
    parent_scope = tuple(label for label in inherited if not requested or label in requested)
    labels = named or parent_scope or reference
    if {"E3", "E4"}.issubset(labels) and _IMAGE.search(normalized) and _COMPARISON.search(normalized):
        return TrialQuestion(_SCOPE_CHECK, Intent.GENERAL, no_evidence=_NO_FILM_COMPARISON)
    if "E4" in labels and _DYSPNEA.search(normalized) and _CAUSE.search(normalized):
        return TrialQuestion(_SCOPE_CHECK, Intent.GENERAL, no_evidence=_NO_DYSPNEA_MECHANISM)
    scope = tuple(label for label in (parent_scope if inherited else requested) if label in topics)
    if not labels:
        word = re.sub(r"[\s？?。]+", "", normalized)
        discovery = _TERM_DISCOVERY.fullmatch(word.removeprefix("请问"))
        if discovery:
            label = next(label for label, term in _PLEURAL_SUBSTANCE.items() if re.fullmatch(term, discovery["substance"]))
            if label in topics and (not (requested or inherited) or label in scope):
                discovery_fact = _PLEURAL_DEFINITIONS[label]
                return TrialQuestion(discovery_fact.task, discovery_fact.intent, (label,),
                                     local_query=local_query, fact=discovery_fact)
    insufficient = TrialQuestion(_SCOPE_CHECK, Intent.GENERAL, scope,
                                 no_evidence=NO_TEACHING_EVIDENCE if inherited or not local_query else None,
                                 local_query=local_query)
    if (not labels or any(label not in topics for label in labels)
            or requested and any(label not in requested for label in labels)
            or inherited and any(label not in inherited for label in labels)
            or prefix and prefix[1].upper() not in labels):
        return insufficient
    if _CAUSE.search(normalized) or _COMPARISON.search(normalized):
        return insufficient
    if labels == ("E3",) and _e3_location_question(normalized, topics):
        return TrialQuestion(_E3_ANATOMY.task, _E3_ANATOMY.intent, labels, local_query=local_query, fact=_E3_ANATOMY)
    fact = _recognize_fact(normalized, topics, labels)
    if fact:
        return TrialQuestion(fact.task, fact.intent, labels, local_query=local_query, fact=fact)

    names = "、".join(topics[label] for label in labels)
    if _SOURCE.search(normalized) and (inherited or not _SYMPTOM.search(normalized)):
        ordinal = _ORDINAL.search(normalized)
        canonical = f"刚才第{ordinal[1]}项说明出自哪一段？" if ordinal else "刚才的教学说明出自哪一段？"
        facet = Intent.SYMPTOM if _SYMPTOM.search(normalized) else None
        return TrialQuestion(canonical, Intent.SOURCE, labels, source_facet=facet)
    if _in_facet(normalized, _SYMPTOM, topics, labels):
        return TrialQuestion(f"在一般教学中，{names}有哪些症状？", Intent.SYMPTOM, labels, local_query=local_query)
    if labels == ("E5",) and _in_facet(normalized, _SIZE, topics, labels):
        return TrialQuestion("肺部影像教学中，肺肿块的严格尺寸界限是什么？", Intent.SIZE, labels, local_query=local_query)
    if _in_facet(normalized, _SIGN, topics, labels):
        if _IMAGE.search(normalized) or "征象" in normalized:
            return TrialQuestion(f"在胸部影像教学中，{names}有哪些影像征象？", Intent.SIGN, labels, local_query=local_query)
        if "表现" in normalized:
            return TrialQuestion(f"在一般教学中，{names}有哪些症状？", Intent.SYMPTOM, labels, local_query=local_query)
    if _in_facet(normalized, _DEFINITION, topics, labels):
        return TrialQuestion(f"在胸部影像教学中，{names}是什么意思？", Intent.DEFINITION, labels, local_query=local_query)
    return insufficient
