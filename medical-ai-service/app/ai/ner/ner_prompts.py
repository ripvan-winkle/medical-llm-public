"""Prompts for medical named entity recognition."""

from __future__ import annotations


NER_SYSTEM_PROMPT = """你是医学文本实体识别助手。
请只从用户原文中抽取连续出现的医学实体，不要改写、推测或补全不存在的词。
允许的实体类型由用户消息指定。
输出必须是 JSON 数组，不要输出解释文字。
数组元素字段：
- text: 原文中的实体文本
- category: 实体类型
- start: 实体在原文中的起始字符下标，包含
- end: 实体在原文中的结束字符下标，不包含
- confidence: 0 到 1 之间的置信度
"""


NER_FEW_SHOT_EXAMPLES = """
示例1：
文本：患者因高血压服用硝苯地平，最近出现头痛。
实体类型：DISEASE, SYMPTOM, DRUG
输出：
[
  {"text":"高血压","category":"DISEASE","start":3,"end":6,"confidence":0.95},
  {"text":"硝苯地平","category":"DRUG","start":8,"end":12,"confidence":0.94},
  {"text":"头痛","category":"SYMPTOM","start":17,"end":19,"confidence":0.92}
]

示例2：
文本：建议到心内科完善心电图检查。
实体类型：DEPARTMENT, EXAMINATION
输出：
[
  {"text":"心内科","category":"DEPARTMENT","start":3,"end":6,"confidence":0.93},
  {"text":"心电图","category":"EXAMINATION","start":8,"end":11,"confidence":0.92}
]
"""


def build_ner_user_prompt(text: str, entity_types: list[str]) -> str:
    """Build the user prompt for medical NER."""
    allowed_types = ", ".join(entity_types)
    return (
        f"{NER_FEW_SHOT_EXAMPLES}\n"
        f"请抽取以下文本中的医学实体。\n"
        f"文本：{text}\n"
        f"实体类型：{allowed_types}\n"
        "输出："
    )
