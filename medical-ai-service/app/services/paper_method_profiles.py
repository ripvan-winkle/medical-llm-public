from __future__ import annotations

from dataclasses import dataclass
from typing import Any


COMMON_METHOD_DIMENSIONS = (
    "data_and_source",
    "sample",
    "study_design",
    "task_and_method",
    "comparators",
    "training_and_validation",
    "metrics_and_boundaries",
    "risks_and_reuse",
)


@dataclass(frozen=True)
class MethodDimension:
    key: str
    label: str


@dataclass(frozen=True)
class MethodProfile:
    id: str
    label: str
    template_version: str
    dimensions: tuple[MethodDimension, ...]


_COMMON = (
    MethodDimension("data_and_source", "数据与来源"),
    MethodDimension("sample", "样本"),
    MethodDimension("study_design", "研究设计"),
    MethodDimension("task_and_method", "任务与方法"),
    MethodDimension("comparators", "对照与基线"),
    MethodDimension("training_and_validation", "训练与验证"),
    MethodDimension("metrics_and_boundaries", "指标与结果边界"),
    MethodDimension("risks_and_reuse", "风险与复用"),
)


UNKNOWN_PROFILE = MethodProfile("unknown", "待确认类型", "v4.10", _COMMON)
CLINICAL_PROFILE = MethodProfile("clinical", "临床研究", "v4.10", _COMMON + (
    MethodDimension("population_and_eligibility", "人群与纳排标准"),
    MethodDimension("outcomes", "临床结局"),
))
MEDICAL_IMAGING_PROFILE = MethodProfile("medical_imaging", "医学影像研究", "v4.10", _COMMON + (
    MethodDimension("imaging_protocol", "成像协议"),
    MethodDimension("annotation_and_reference", "标注与参考标准"),
))
PHARMACOLOGY_PROFILE = MethodProfile("pharmacology", "药学研究", "v4.10", _COMMON + (
    MethodDimension("compound_and_exposure", "化合物与暴露"),
    MethodDimension("efficacy_and_safety", "药效与安全性"),
))
REVIEW_OR_REANALYSIS_PROFILE = MethodProfile("review_or_reanalysis", "综述或重分析", "v4.10", _COMMON + (
    MethodDimension("search_and_inclusion", "检索与纳入"),
    MethodDimension("evidence_synthesis", "证据整合或重分析"),
))

_PROFILES = {profile.id: profile for profile in (UNKNOWN_PROFILE, CLINICAL_PROFILE, MEDICAL_IMAGING_PROFILE, PHARMACOLOGY_PROFILE, REVIEW_OR_REANALYSIS_PROFILE)}
_ALIASES = {
    "clinical": "clinical", "临床": "clinical", "medical imaging": "medical_imaging", "imaging": "medical_imaging", "影像": "medical_imaging",
    "pharmacy": "pharmacology", "pharmacology": "pharmacology", "药学": "pharmacology", "review": "review_or_reanalysis", "reanalysis": "review_or_reanalysis", "综述": "review_or_reanalysis", "重分析": "review_or_reanalysis",
}


def resolve_method_profile(raw_type: str | None) -> MethodProfile:
    normalized = (raw_type or "").strip().casefold()
    key = normalized if normalized in _PROFILES else _ALIASES.get(normalized, "unknown")
    return _PROFILES[key]


def project_method_content(content: dict[str, Any] | None, profile: MethodProfile) -> dict[str, dict[str, Any]]:
    source = content if isinstance(content, dict) else {}
    projected: dict[str, dict[str, Any]] = {}
    for dimension in profile.dimensions:
        candidate = source.get(dimension.key)
        item: dict[str, Any] = candidate if isinstance(candidate, dict) else {}
        evidence = item.get("evidence") if isinstance(item.get("evidence"), list) else []
        fact = item.get("fact") if isinstance(item.get("fact"), str) and item["fact"].strip() else None
        reason = item.get("reason") if isinstance(item.get("reason"), str) and item["reason"].strip() else None
        if item.get("state") == "not_applicable" and reason:
            projected[dimension.key] = {"label": dimension.label, "state": "not_applicable", "reason": reason, "fact": None, "interpretation": None, "evidence": []}
        elif fact and evidence:
            projected[dimension.key] = {"label": dimension.label, "state": "supported", "reason": None, "fact": fact, "interpretation": item.get("interpretation") if isinstance(item.get("interpretation"), str) else None, "evidence": evidence}
        else:
            projected[dimension.key] = {"label": dimension.label, "state": "not_found", "reason": None, "fact": "原文未找到", "interpretation": None, "evidence": []}
    return projected
