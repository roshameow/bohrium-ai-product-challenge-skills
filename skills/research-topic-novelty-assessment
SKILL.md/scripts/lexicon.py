#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bilingual cue lexicon for research-topic and novelty assessment.

The lexicon is deliberately small, explicit and auditable.  It is used to tag
sentences (novelty claims, method/data/evaluation/scenario elements, contrast
and limitation statements, feasibility constraints), never to decide a verdict
on its own: every verdict also needs retrieved evidence with a locator.
"""

from __future__ import annotations

import re

# --- sentence roles --------------------------------------------------------

NOVELTY_CUES = [
    "novel", "new", "first", "unprecedented", "unlike", "in contrast",
    "we propose", "we introduce", "we present", "we develop", "we design",
    "we show", "we find", "we report", "we establish",
    "our approach", "our method", "our work", "contribution", "we argue",
    "this paper proposes", "this study proposes", "for the first time",
    "hitherto", "previously unexplored", "remains unexplored", "no prior",
    "existing methods", "state of the art", "gap in the literature",
    "contradict", "refute", "challenge", "revise",
    "创新", "新颖", "首次", "提出", "本文", "本研究", "贡献", "尚未",
    "空白", "不同于", "相比", "现有方法", "已有工作", "新方法",
    "新框架", "新数据集", "我们",
]

CONTRIBUTION_TYPES = {
    "method": [
        "method", "algorithm", "model", "architecture", "framework",
        "objective", "loss", "estimator", "procedure", "pipeline", "scheme",
        "formulation", "operator", "regularis", "regulariz", "training",
        "inference", "sampler", "protocol", "network", "neural", "graph",
        "contrastive", "encoder", "transformer", "attention", "causal",
        "directed", "mechanism", "regulariz", "structure",
        "方法", "算法", "模型", "框架", "网络", "图", "对比", "因果", "机制",
        "目标函数", "损失", "估计", "流程", "方案", "公式", "训练", "推理",
    ],
    "data": [
        "dataset", "corpus", "benchmark", "annotation", "label", "sample",
        "cohort", "database", "collection", "measurement", "instrument",
        "data", "数据", "数据集", "语料", "标注", "样本", "队列", "测量",
        "数据库", "采集",
    ],
    "evaluation": [
        "evaluation", "metric", "ablation", "baseline", "experiment",
        "validation", "statistical test", "error analysis", "user study",
        "comparison", "compare", "generalisation", "generalization",
        "评估", "指标", "消融", "基线", "实验", "验证", "统计检验", "误差分析",
    ],
    "scenario": [
        "application", "domain", "setting", "scenario", "use case", "task",
        "field", "industry", "clinical", "deployment", "transfer",
        "应用", "领域", "场景", "用例", "任务", "临床", "部署", "迁移",
    ],
    "conclusion_revision": [
        "we show that", "we find", "contrary to", "challenge the",
        "revise", "correct", "reassess", "reinterpret", "overturn",
        "contradict", "refute", "我们发现", "结果表明", "相反", "修正",
        "重新", "推翻", "矛盾", "反驳",
    ],
}

# --- evidence polarity -----------------------------------------------------

CONTRAST_CUES = [
    "however", "but", "although", "though", "yet", "nevertheless",
    "nonetheless", "whereas", "in contrast", "on the contrary", "conversely",
    "unlike", "instead", "rather than", "fails to", "failed to", "does not",
    "do not", "did not", "cannot", "limited", "limitation", "weakness",
    "drawback", "criticis", "criticiz", "contradict", "challenge", "at odds",
    "no significant", "not significant", "underperform", "worse",
    "但是", "然而", "不过", "尽管", "虽然", "相反", "反之", "未能",
    "不能", "无法", "局限", "不足", "缺陷", "批评", "矛盾", "不显著",
    "下降", "较差", "并未", "没有",
]

SUPPORT_CUES = [
    "we show", "we demonstrate", "results show", "results indicate",
    "consistent with", "in line with", "confirm", "replicate", "supports",
    "evidence that", "significantly", "outperform", "improve",
    "表明", "显示", "证明", "一致", "支持", "显著", "优于", "提升", "验证",
]

HEDGE_CUES = [
    "may", "might", "could", "suggest", "seems", "appears", "likely",
    "probably", "possibly", "preliminary", "potential", "remains unclear",
    "unclear", "unknown", "we hypothesise", "we hypothesize", "assume",
    "可能", "或许", "推测", "似乎", "初步", "潜在", "尚不清楚", "未知",
    "假设", "有待",
]

# --- feasibility premise cues ---------------------------------------------

PREMISE_PATTERNS = {
    "personnel": [
        r"\bteam\b", r"\bstaff\b", r"\bexpertise\b", r"\bannotators?\b",
        r"\bpersonnel\b", r"\bstudents?\b", r"\bcollaborat", r"人员", r"团队",
        r"专家", r"标注员", r"人力", r"协作", r"两名", r"人工",
    ],
    "access": [
        r"\bpermission\b", r"\blicen[cs]e\b", r"\bethic", r"no access",
        r"cannot access",
        r"\birb\b", r"\bconsent\b", r"\bnda\b", r"\bproprietary\b",
        r"权限", r"授权", r"许可", r"伦理", r"知情同意", r"保密", r"专有",
    ],
    "instrument": [
        r"\binstrument\b", r"\bapparatus\b", r"\bsequenc", r"\bmicroscope\b",
        r"\bsensor\b", r"\breagent\b", r"\blab\b", r"仪器", r"设备", r"试剂",
        r"实验室", r"传感器", r"测序",
    ],
    "compute": [
        r"\bgpu\b", r"\bcpu\b", r"\bcompute\b", r"\bcluster\b", r"\bmemory\b",
        r"\bhours? of (training|compute)", r"\bflops?\b", r"\bparameters?\b",
        r"算力", r"显卡", r"集群", r"内存", r"训练时长", r"参数",
    ],
    "data": [
        r"\bdata(set)?\b", r"\bcorpus\b", r"\bsamples?\b", r"\bcohort\b",
        r"\brecords?\b", r"\bmeasurements?\b", r"\bspecimens?\b",
        r"数据", r"样本", r"语料", r"标注", r"队列", r"记录", r"测量",
    ],
    "time": [
        r"\bmonths?\b", r"\bweeks?\b", r"\bdays?\b", r"\btimeline\b",
        r"\bdeadline\b", r"\bsemester\b", r"\byears?\b", r"时间", r"周期",
        r"月", r"周", r"期限", r"进度",
    ],
    "data": [
        r"\bdata(set)?\b", r"\bcorpus\b", r"\bsamples?\b", r"\bcohort\b",
        r"\brecords?\b", r"\bmeasurements?\b", r"\bspecimens?\b",
        r"数据", r"样本", r"语料", r"标注", r"队列", r"记录", r"测量",
    ],
}

AVAILABILITY_POSITIVE = [
    "available", "we have", "we collected", "provided", "publicly available",
    "released", "obtained", "granted", "in hand", "already", "existing",
    "contains", "includes", "comprises", "provides", "accessible",
    "已获得", "已收集", "公开可用", "已提供", "现有", "已有", "可用",
    "包含", "包括",
]
POSITIVE_RE = r"\b(has|have|contain(?:s|ing)?|includ(?:es?|ing)|compris(?:es?|ing)|provid(?:es?|ing)|released|granted|accessible|available)\b"
NEGATIVE_RE = r"\b(no|not|never|without|restricted|unavailable|cannot|none)\b"
AVAILABILITY_NEGATIVE = [
    "not available", "unavailable", "no access", "cannot access", "lack of",
    "insufficient", "missing", "restricted", "proprietary", "not released",
    "no held-out", "without a", "requires a separate", "not accessible",
    "尚未", "无法获取", "不可用", "缺乏", "不足", "受限", "专有", "未公开",
]

# --- study design / comparison dimensions ---------------------------------

DIMENSIONS = [
    ("task", [
        "task", "problem", "objective", "goal", "question", "prediction",
        "classification", "regression", "segmentation", "generation",
        "estimation", "detection", "ranking", "retrieval", "forecast",
        "任务", "问题", "目标", "预测", "分类", "回归", "分割", "生成",
        "估计", "检测", "排序", "检索", "预报",
    ]),
    ("method", [
        "method", "model", "algorithm", "architecture", "framework",
        "approach", "estimator", "pipeline", "training", "objective",
        "方法", "模型", "算法", "架构", "框架", "途径", "流程", "训练",
    ]),
    ("data", [
        "data", "dataset", "corpus", "cohort", "sample", "records",
        "benchmark", "annotation", "data", "数据", "数据集", "语料", "队列",
        "样本", "记录", "基准", "标注",
    ]),
    ("evaluation", [
        "metric", "evaluation", "baseline", "ablation", "benchmark",
        "accuracy", "f1", "auc", "rmse", "mae", "precision", "recall",
        "error", "validation", "评估", "指标", "基线", "消融", "准确率",
        "误差", "验证", "召回", "精确",
    ]),
    ("conclusion", [
        "conclude", "conclusion", "we find", "results show", "suggest that",
        "indicate that", "demonstrate", "结论", "表明", "显示", "说明", "发现",
    ]),
]

# --- hedges that must never become absolute novelty -----------------------

ABSOLUTE_NOVELTY_PHRASES = [
    "first", "for the first time", "no one has", "nobody has", "never been",
    "unprecedented", "unique", "the only", "首创", "首次", "尚无人", "无人",
    "从未", "唯一", "开创性",
]

_compiled = {}


def has_cue(text, cues, case_sensitive=False):
    low = text if case_sensitive else text.lower()
    for cue in cues:
        if cue in low:
            return cue
    return None


def regex_hits(text, patterns):
    hits = []
    low = text.lower()
    for pat in patterns:
        m = re.search(pat, low)
        if m:
            hits.append(m.group(0))
    return hits


def tag_premises(text):
    """Return the premise categories mentioned in a sentence."""
    out = []
    for cat, patterns in PREMISE_PATTERNS.items():
        if regex_hits(text, patterns):
            out.append(cat)
    return out


_TYPE_PRIORITY = ("conclusion_revision", "data", "method", "scenario",
                  "evaluation")


def classify_contribution(text):
    """Score the contribution categories of one sentence (deterministic)."""
    low = text.lower()
    scores = {}
    for cat, cues in CONTRIBUTION_TYPES.items():
        score = 0
        for cue in cues:
            if cue in low:
                score += 1
        if score:
            scores[cat] = score
    return scores


def dominant_contribution(scores):
    """Pick one category: highest score, ties broken by an explicit priority."""
    if not scores:
        return "other"
    best = max(scores.values())
    for cat in _TYPE_PRIORITY:
        if scores.get(cat) == best:
            return cat
    return max(scores, key=lambda k: (scores[k], k))


def tag_dimensions(text):
    low = text.lower()
    out = []
    for dim, cues in DIMENSIONS:
        for cue in cues:
            if cue in low:
                out.append(dim)
                break
    return out


def sentence_roles(text):
    low = text.lower()
    roles = []
    if has_cue(low, NOVELTY_CUES):
        roles.append("novelty_claim")
    if has_cue(low, CONTRAST_CUES):
        roles.append("contrast")
    if has_cue(low, SUPPORT_CUES):
        roles.append("support")
    if has_cue(low, HEDGE_CUES):
        roles.append("hedged")
    if regex_hits(low, PREMISE_PATTERNS["data"]) or regex_hits(
            low, PREMISE_PATTERNS["compute"]):
        roles.append("resource")
    return roles
