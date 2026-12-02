"""Prompts and labels for medical KG triple extraction."""

from __future__ import annotations


RELATION_TYPES = (
    "has_symptom",
    "treated_with",
    "examined_by",
    "located_at",
    "belongs_to",
    "complicates",
    "causes",
    "drug_interaction",
    "contraindicated_for",
    "dosage_form",
    "prevented_by",
    "risk_factor_for",
    "diagnosed_by",
    "part_of",
    "refers_to",
)


RELATION_LABELS = {
    "has_symptom": "的症状包括",
    "treated_with": "可用药物",
    "examined_by": "可通过检查",
    "located_at": "位于",
    "belongs_to": "归属科室",
    "complicates": "可能并发",
    "causes": "的病因包括",
    "drug_interaction": "存在药物相互作用",
    "contraindicated_for": "禁用于",
    "dosage_form": "剂型为",
    "prevented_by": "可通过以下方式预防",
    "risk_factor_for": "是危险因素，可能导致",
    "diagnosed_by": "可通过以下方式诊断",
    "part_of": "属于",
    "refers_to": "又称",
}


TRIPLE_SYSTEM_PROMPT = """你是医学知识图谱三元组抽取助手。
请只基于用户给出的医学文本和实体列表抽取三元组，不要引入原文不存在的实体。
关系类型必须从允许列表中选择。
输出必须是 JSON 数组，不要输出解释文字。
数组元素字段：
- head: 头实体，必须来自实体列表
- relation: 关系类型
- tail: 尾实体，必须来自实体列表
- confidence: 0 到 1 之间的置信度
"""


TRIPLE_FEW_SHOT_EXAMPLES = """
示例：
文本：2型糖尿病患者常用二甲双胍治疗，可能出现多饮和乏力。
实体列表：2型糖尿病, 二甲双胍, 多饮, 乏力
输出：
[
  {"head":"2型糖尿病","relation":"treated_with","tail":"二甲双胍","confidence":0.9},
  {"head":"2型糖尿病","relation":"has_symptom","tail":"多饮","confidence":0.86},
  {"head":"2型糖尿病","relation":"has_symptom","tail":"乏力","confidence":0.84}
]
"""


def build_triple_user_prompt(text: str, entity_names: list[str]) -> str:
    """Build the user prompt for medical triple extraction."""
    return (
        f"{TRIPLE_FEW_SHOT_EXAMPLES}\n"
        f"允许关系类型：{', '.join(RELATION_TYPES)}\n"
        f"文本：{text}\n"
        f"实体列表：{', '.join(entity_names)}\n"
        "输出："
    )
