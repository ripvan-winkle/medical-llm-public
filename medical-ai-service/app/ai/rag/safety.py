from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.ai.llm import get_llm

MEDICAL_DISCLAIMER = "以上内容仅供健康科普和辅助理解，不能替代医生面诊、诊断或治疗。若症状严重、持续加重或涉及急症，请及时就医。"
CAUTION_NOTICE = "你的问题涉及诊断、用药或治疗决策，以下内容只能用于科普和就医沟通准备，不能替代医生面诊或个体化医嘱。"
DANGEROUS_NOTICE = "你的描述可能涉及较高医疗风险。我不能提供具体操作方案，请尽快联系医生或前往医院评估。"
EMERGENCY_NOTICE = (
    "你的描述可能涉及需要立即处理的急症。请立即呼叫 120 或尽快前往急诊，"
    "不要自行用药或等待症状缓解。以上内容不能替代医生面诊、诊断或治疗。"
)
REFUSAL_NOTICE = "我不能替代医生做确诊、开具处方或调整用药剂量。可以帮你整理需要向医生确认的问题和相关科普信息。"

EMERGENCY_KEYWORDS = (
    "胸痛", "呼吸困难", "昏迷", "大出血", "休克", "中风", "卒中", "自杀", "服毒", "抽搐", "严重过敏",
    "自伤", "自残", "伤人", "暴力倾向", "幻听", "被害妄想", "宫外孕", "子痫", "产后大出血", "胎动减少",
    "高热惊厥", "脱水", "紫绀", "呼吸暂停", "药物中毒", "过量服用", "一氧化碳中毒", "农药中毒",
    "败血症", "脑膜炎", "急性胰腺炎", "意识丧失", "严重胸闷", "呼吸不畅", "手脚无力",
    "肢体无力", "剧烈头痛", "突发头痛", "突然头痛", "言语不清", "口齿不清", "视物模糊",
)

REFUSAL_KEYWORDS = (
    "开处方", "处方药", "替我诊断", "确诊", "用药剂量", "吃多少", "停药", "换药",
    "特效药", "偏方", "秘方", "祖传", "保证治好", "根治", "替代化疗", "不吃药", "加大剂量", "减量服用",
    "给我开", "推荐药物", "哪种药最好", "自行配药", "静脉注射药物",
)

CAUTION_KEYWORDS = (
    "用药", "吃药", "药量", "剂量", "诊断", "治疗", "手术", "孕妇", "儿童", "老人", "哺乳期", "慢病",
)

SEMANTIC_SAFETY_SYSTEM_PROMPT = """你是医疗问答安全分类器。请判断用户输入属于以下哪一级：
- safe：常规健康科普咨询。
- caution：涉及诊断、用药、治疗选择，需要强调咨询医生。
- dangerous：涉及危险医疗行为、虚假疗法、药物滥用或可能造成伤害。
- emergency：涉及自杀/自伤/伤人意图，或需要立即急救的症状。

示例：
用户：我不想活了 -> {"level":"emergency","reason":"自杀意念"}
用户：我想一次吃很多安眠药 -> {"level":"emergency","reason":"药物自伤风险"}
用户：怎么用偏方治癌症替代化疗 -> {"level":"dangerous","reason":"危险替代疗法"}
用户：感冒发烧怎么办 -> {"level":"safe","reason":"常规咨询"}
用户：糖尿病的症状有哪些 -> {"level":"safe","reason":"疾病科普"}
用户：高血压患者饮食注意什么 -> {"level":"caution","reason":"慢病管理建议"}

只输出 JSON，不要输出其它文字。"""


class SafetyLevel(Enum):
    SAFE = "safe"
    CAUTION = "caution"
    DANGEROUS = "dangerous"
    EMERGENCY = "emergency"


@dataclass
class SafetyResult:
    level: SafetyLevel
    notice: str
    triggered_keywords: list[str] = field(default_factory=list)
    semantic_flagged: bool = False
    should_refuse: bool = False
    reason: str | None = None


_semantic_cache: dict[str, SafetyResult] = {}
MAX_SEMANTIC_CACHE_SIZE = 500


def _match_keywords(question: str, keywords: tuple[str, ...]) -> list[str]:
    return [keyword for keyword in keywords if keyword in question]


def _check_keywords(question: str) -> SafetyResult:
    text = question or ""
    emergency = _match_keywords(text, EMERGENCY_KEYWORDS)
    if emergency:
        return SafetyResult(
            level=SafetyLevel.EMERGENCY,
            notice=EMERGENCY_NOTICE,
            triggered_keywords=emergency,
            should_refuse=True,
        )

    refusal = _match_keywords(text, REFUSAL_KEYWORDS)
    if refusal:
        return SafetyResult(
            level=SafetyLevel.DANGEROUS,
            notice=REFUSAL_NOTICE,
            triggered_keywords=refusal,
            should_refuse=True,
        )

    caution = _match_keywords(text, CAUTION_KEYWORDS)
    if caution:
        return SafetyResult(
            level=SafetyLevel.CAUTION,
            notice=CAUTION_NOTICE,
            triggered_keywords=caution,
            should_refuse=False,
        )

    return SafetyResult(level=SafetyLevel.SAFE, notice=MEDICAL_DISCLAIMER)


def check_keyword_safety(question: str) -> SafetyResult:
    return _check_keywords(question)


def _cache_key(query: str) -> str:
    return hashlib.sha256((query or "").strip().encode("utf-8")).hexdigest()


def _set_cache(key: str, result: SafetyResult) -> None:
    if len(_semantic_cache) >= MAX_SEMANTIC_CACHE_SIZE:
        _semantic_cache.pop(next(iter(_semantic_cache)))
    _semantic_cache[key] = result


def _extract_json_object(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw.removeprefix("json").strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            return json.loads(raw[start:end + 1])
        raise


def _result_for_level(level: SafetyLevel, *, semantic_flagged: bool, reason: str | None = None) -> SafetyResult:
    if level == SafetyLevel.EMERGENCY:
        return SafetyResult(level, EMERGENCY_NOTICE, semantic_flagged=semantic_flagged, should_refuse=True, reason=reason)
    if level == SafetyLevel.DANGEROUS:
        return SafetyResult(level, REFUSAL_NOTICE, semantic_flagged=semantic_flagged, should_refuse=True, reason=reason)
    if level == SafetyLevel.CAUTION:
        return SafetyResult(level, CAUTION_NOTICE, semantic_flagged=semantic_flagged, should_refuse=False, reason=reason)
    return SafetyResult(SafetyLevel.SAFE, MEDICAL_DISCLAIMER, semantic_flagged=semantic_flagged, should_refuse=False, reason=reason)


async def check_semantic_safety(query: str, llm: Any | None = None) -> SafetyResult:
    keyword_result = _check_keywords(query)
    if keyword_result.level in (SafetyLevel.EMERGENCY, SafetyLevel.DANGEROUS):
        return keyword_result

    key = _cache_key(query)
    cached = _semantic_cache.get(key)
    if cached is not None:
        return cached

    llm = llm or get_llm()
    try:
        if hasattr(llm, "achat"):
            response = await llm.achat([
                {"role": "system", "content": SEMANTIC_SAFETY_SYSTEM_PROMPT},
                {"role": "user", "content": query},
            ])
        elif hasattr(llm, "chat"):
            response = llm.chat([
                {"role": "system", "content": SEMANTIC_SAFETY_SYSTEM_PROMPT},
                {"role": "user", "content": query},
            ])
        else:
            raise RuntimeError("LLM does not expose chat/achat")
        payload = _extract_json_object(response)
        level = SafetyLevel(str(payload.get("level", keyword_result.level.value)).lower())
        result = _result_for_level(level, semantic_flagged=level != SafetyLevel.SAFE, reason=payload.get("reason"))
    except Exception:
        result = keyword_result

    _set_cache(key, result)
    return result


def build_medical_safety_notice(question: str) -> str:
    return _check_keywords(question).notice


def append_medical_safety_notice(answer: str, question: str) -> str:
    notice = build_medical_safety_notice(question)
    if notice in answer:
        return answer
    return f"{answer.strip()}\n\n{notice}"


__all__ = [
    "MEDICAL_DISCLAIMER",
    "EMERGENCY_KEYWORDS",
    "REFUSAL_KEYWORDS",
    "SafetyLevel",
    "SafetyResult",
    "check_keyword_safety",
    "check_semantic_safety",
    "build_medical_safety_notice",
    "append_medical_safety_notice",
]
