from __future__ import annotations

import json
from pathlib import Path
from typing import Any


RULES_PATH = Path(__file__).with_name("classification_rules.json")


def _load_rules() -> dict[str, Any]:
    with RULES_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


_RULES = _load_rules()

POSITIVE_WORDS: list[str] = list(_RULES["positive_words"])
NEGATIVE_WORDS: list[str] = list(_RULES["negative_words"])
SPECIAL_PHRASES: dict[str, str] = dict(_RULES["special_phrases"])
CAT1_RULES: list[tuple[str, list[str]]] = [
    (str(item["name"]), list(item["keywords"])) for item in _RULES["cat1_rules"]
]
CAT2_RULES: dict[str, list[tuple[str, list[str]]]] = {
    str(cat): [(str(item["name"]), list(item["keywords"])) for item in items]
    for cat, items in _RULES["cat2_rules"].items()
}
CAT3_RULES: dict[str, dict[str, list[tuple[str, list[str]]]]] = {
    str(cat1): {
        str(cat2): [(str(item["name"]), list(item["keywords"])) for item in items]
        for cat2, items in cat2_rules.items()
    }
    for cat1, cat2_rules in _RULES.get("cat3_rules", {}).items()
}


def classify_customer_voice(row: Any) -> tuple[str, str, str | None, str | None]:
    text = _content_text(row)
    evaluation_type = classify_eval_type(row)
    level1 = classify_cat_level1(text)
    level2 = classify_cat_level2(text, level1)
    level3 = classify_cat_level3(text, level1, level2)
    return evaluation_type, level1, level2, level3


def classify_eval_type(row: Any) -> str:
    text = _content_text(row)
    special = _special_sentiment(text)
    if special == "POS":
        return "正向"
    if special == "NEG":
        return "负向"

    pos_hits = sum(1 for word in POSITIVE_WORDS if word in text)
    neg_hits = sum(1 for word in NEGATIVE_WORDS if word in text)

    keyword_signal = _keyword_signal(pos_hits, neg_hits)
    score_signal = _score_signal(_get(row, "score"))
    sentiment_signal = _sentiment_signal(_get(row, "_sentiment_score", 0.5))

    signals = [signal for signal in (keyword_signal, score_signal, sentiment_signal) if signal]
    if not signals:
        return "中性"
    if "正向" in signals and "负向" in signals:
        return "正向" if pos_hits > neg_hits else "负向"
    return signals[0]


def classify_cat_level1(text: Any) -> str:
    text = str(text or "")
    for category, keywords in CAT1_RULES:
        if any(keyword in text for keyword in keywords):
            return category
    return "其他"


def classify_cat_level2(text: Any, cat1: str) -> str | None:
    text = str(text or "")
    for category, keywords in CAT2_RULES.get(cat1, []):
        if any(keyword in text for keyword in keywords):
            return category
    return None


def classify_cat_level3(text: Any, cat1: str, cat2: str | None) -> str | None:
    if not cat2:
        return None
    text = str(text or "")
    for category, keywords in CAT3_RULES.get(cat1, {}).get(cat2, []):
        if any(keyword in text for keyword in keywords):
            return category
    return None


def _content_text(row: Any) -> str:
    parts = [
        _get(row, "content_text", ""),
        _get(row, "after_sale_reason", ""),
        _get(row, "order_type", ""),
        _get(row, "content_status", ""),
        _get(row, "process_result", ""),
        _get(row, "eval_title", ""),
        _get(row, "eval_tags", ""),
    ]
    return " ".join(str(part or "") for part in parts if str(part or "").strip())


def _special_sentiment(text: str) -> str | None:
    for phrase, sentiment in SPECIAL_PHRASES.items():
        if phrase in text:
            return sentiment
    return None


def _keyword_signal(pos_hits: int, neg_hits: int) -> str | None:
    if pos_hits >= 2 and neg_hits >= 2:
        return "正向" if pos_hits > neg_hits else "负向"
    if pos_hits >= 2:
        return "正向"
    if neg_hits >= 2:
        return "负向"
    return None


def _score_signal(value: Any) -> str | None:
    numeric = _to_float(value)
    if numeric is None:
        return None
    if numeric >= 4:
        return "正向"
    if numeric <= 2:
        return "负向"
    return None


def _sentiment_signal(value: Any) -> str | None:
    numeric = _to_float(value)
    if numeric is None:
        numeric = 0.5
    if numeric > 0.6:
        return "正向"
    if numeric < 0.4:
        return "负向"
    return None


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        text = str(value).strip()
        if text.lower() in {"", "nan", "none", "null"}:
            return None
        return float(text)
    except (TypeError, ValueError):
        return None


def _get(row: Any, key: str, default: Any = None) -> Any:
    getter = getattr(row, "get", None)
    if callable(getter):
        return getter(key, default)
    try:
        return row[key]
    except Exception:
        return default
