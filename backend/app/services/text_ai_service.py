from __future__ import annotations

import json
import re
from typing import Any, List, Tuple

import jieba
import jieba.analyse
import pandas as pd

try:  # pragma: no cover
    from snownlp import SnowNLP
except Exception:  # pragma: no cover
    SnowNLP = None


POSITIVE_WORDS = ["满意", "很好", "不错", "热情", "感谢", "方便", "推荐", "新鲜", "干净", "赞", "表扬"]
NEGATIVE_WORDS = ["差", "慢", "贵", "投诉", "退货", "脏", "失望", "问题", "排队", "过期", "态度差", "麻烦"]

CATEGORY_RULES = {
    "服务体验": {
        "员工态度": ["态度", "热情", "专业", "服务员", "店员", "表扬", "感谢"],
        "收银效率": ["收银", "结账", "排队", "支付", "效率"],
        "入口引导": ["指示牌", "引导", "入口", "动线", "导购"],
    },
    "商品质量": {
        "新鲜度": ["新鲜", "保质", "过期", "变质", "生鲜"],
        "质量稳定性": ["质量", "包装", "破损", "不一致", "溯源"],
        "品牌齐全": ["缺货", "补货", "种类", "品牌", "齐全"],
    },
    "环境设施": {
        "停车体验": ["停车", "车位", "收费", "停车场", "智能化"],
        "动线设计": ["布局", "指引", "通道", "动线"],
        "卫生清洁": ["卫生", "干净", "厕所", "空气", "清洁"],
        "休息区域": ["座位", "休息", "舒适"],
    },
    "价格促销": {
        "价格合理性": ["价格", "贵", "便宜", "性价比"],
        "促销真实度": ["促销", "活动", "优惠", "折扣"],
        "会员价清晰度": ["会员价", "会员", "标识", "价格牌"],
    },
    "售后服务": {
        "退换货响应": ["退货", "换货", "退款"],
        "问题解决": ["投诉", "跟进", "补偿", "解决"],
        "响应时效": ["回复", "响应", "时效", "处理慢"],
    },
}

def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    return str(value).strip()


def normalize_score(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        numeric = float(value)
    except Exception:
        return None
    if numeric <= 0:
        return None
    return numeric


def _rule_sentiment_score(text: str, score: float | None = None) -> float:
    text = _safe_text(text)
    if SnowNLP is not None and text:
        try:
            base = float(SnowNLP(text).sentiments)
        except Exception:  # pragma: no cover
            base = 0.5
    else:
        pos = sum(1 for word in POSITIVE_WORDS if word in text)
        neg = sum(1 for word in NEGATIVE_WORDS if word in text)
        base = 0.5 + (pos - neg) * 0.08
    if score is not None:
        if score > 5:
            base = (base + score / 10.0) / 2
        else:
            base = (base + score / 5.0) / 2
    return round(max(0.01, min(0.99, base)), 4)


def _rule_keywords(text: str, top_k: int = 10) -> List[str]:
    text = _safe_text(text)
    if not text:
        return []
    try:
        keywords = jieba.analyse.extract_tags(text, topK=top_k)
        return [item for item in keywords if item]
    except Exception:  # pragma: no cover
        tokens = [item.strip() for item in jieba.lcut(text) if len(item.strip()) >= 2]
        return tokens[:top_k]


def _rule_categories(text: str) -> Tuple[str, str, str]:
    text = _safe_text(text)
    for level1, level2_map in CATEGORY_RULES.items():
        for level2, keywords in level2_map.items():
            if any(keyword in text for keyword in keywords):
                level3 = next((keyword for keyword in keywords if keyword in text), "综合")
                return level1, level2, level3
    return "服务体验", "员工态度", "综合"


def sentiment_score(text: str, score: float | None = None) -> float:
    return _rule_sentiment_score(text, score)


def sentiment_label(score_value: float) -> str:
    if score_value >= 0.65:
        return "正向"
    if score_value <= 0.4:
        return "负向"
    return "中性"


def extract_keywords(text: str, top_k: int = 10) -> List[str]:
    return _rule_keywords(text, top_k)


def classify_eval_type(text: str, score: float | None = None) -> str:
    return sentiment_label(sentiment_score(text, score))


def classify_categories(text: str) -> Tuple[str, str, str]:
    return _rule_categories(text)


def compute_freshness_score(text: str) -> float:
    text = _safe_text(text)
    positive = sum(1 for item in ["新鲜", "保质期好", "品质稳定"] if item in text)
    negative = sum(1 for item in ["过期", "不新鲜", "变质"] if item in text)
    base = 3.0 + positive * 0.7 - negative * 1.0
    return round(max(1.0, min(5.0, base)), 2)


def praise_employee(text: str, fallback_name: str | None = None) -> str | None:
    text = _safe_text(text)
    patterns = [
        r"(表扬|感谢|点赞)(?P<name>[\u4e00-\u9fa5]{2,4})",
        r"(?P<name>[\u4e00-\u9fa5]{2,4})(服务很好|态度很好|值得表扬)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group("name")
    return fallback_name


def parse_keywords_json(value: str | None) -> List[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    except Exception:
        pass
    return [item.strip() for item in str(value).replace("；", ",").replace("、", ",").split(",") if item.strip()]
