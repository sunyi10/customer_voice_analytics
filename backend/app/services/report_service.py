from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Iterable

import pandas as pd
from sqlalchemy.orm import Session

from backend.app.schemas.report import KeyMetricsResponse, ReportMetricCard, TypicalReviewItem, TypicalReviewsResponse
from backend.app.services.dashboard_service import load_filtered_frame


def _normalize(values: Iterable[str] | None) -> list[str]:
    if not values:
        return []
    return [str(item).strip() for item in values if str(item).strip()]


def _compute_delta(current: float, previous: float) -> tuple[float | None, str]:
    if previous == 0:
        return (0.0 if current == 0 else None), ("0.0%" if current == 0 else "新周期")
    delta = ((current - previous) / previous) * 100
    return delta, f"{delta:+.1f}%"


def _direction(delta: float | None) -> str:
    if delta is None:
        return "flat"
    if delta > 0.01:
        return "up"
    if delta < -0.01:
        return "down"
    return "flat"


def _safe_int(value, default: int = 0) -> int:
    if value is None or pd.isna(value):
        return default
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


def _safe_float(value) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def _nps(df: pd.DataFrame) -> float:
    if df.empty:
        return 0.0

    def segment(value) -> str:
        if pd.isna(value):
            return "未知"
        value = float(value)
        if value > 5:
            return "推荐者" if value >= 9 else "中立者" if value >= 7 else "贬损者"
        return "推荐者" if value >= 4.5 else "中立者" if value >= 3.5 else "贬损者"

    segments = df["score"].apply(segment)
    promoters = (segments == "推荐者").mean() * 100
    detractors = (segments == "贬损者").mean() * 100
    return round(float(promoters - detractors), 2)


def _avg_response_hours(df: pd.DataFrame) -> float:
    if df.empty:
        return 0.0
    responded = df[df["response_hours"] > 0]
    return round(float(responded["response_hours"].mean()), 2) if not responded.empty else 0.0


def _clean_text(value) -> str:
    return "" if value is None or pd.isna(value) else str(value).strip()


def _agent_name(row) -> str:
    for key in ("last_operator", "after_sale_creator_id", "after_sale_creator_name"):
        value = _clean_text(row.get(key))
        if value and value not in {"\\N", "None", "nan", "null"}:
            return value
    return "未标注客服"


def _category_path(row) -> str:
    parts = [_clean_text(row.get(key)) for key in ("ai_cat_level1", "ai_cat_level2", "ai_cat_level3")]
    return " > ".join([part for part in parts if part and part not in {"未分类", "None", "nan"}]) or "未分类"


def _suggested_department(category: str) -> str:
    if "售后" in category or "服务" in category:
        return "客服部"
    if "商品" in category or "质量" in category or "新鲜" in category:
        return "商品部"
    return "运营部"


def _ai_confidence(row) -> float | None:
    score = _safe_float(row.get("sentiment_score"))
    if score is None:
        return None
    return round(max(score, 1 - score), 3)


def _pending_mask(df: pd.DataFrame) -> pd.Series:
    if df.empty:
        return pd.Series(False, index=df.index)
    status = df["process_status"].fillna("").astype(str)
    completed = status.str.contains("已处理|已完成|完成|关闭|closed|completed|done", case=False, regex=True, na=False)
    return ~completed


def _build_realtime_dashboard(df: pd.DataFrame) -> dict:
    if df.empty:
        return {
            "business_date": None,
            "pending": {"urgent": 0, "ordinary": 0, "total": 0},
            "timeout_warning_24h": {"count": 0, "items": []},
            "agent_online": {"online_count": 0, "agents": []},
            "hot_issues_top5": [],
        }
    latest = df["data_date"].max()
    today_df = df[df["data_date"].dt.date == latest.date()].copy() if not pd.isna(latest) else df.iloc[0:0].copy()
    pending = today_df[_pending_mask(today_df)] if not today_df.empty else today_df
    urgent_mask = (pending["ai_eval_type"] == "负向") | pending["after_sale_reason"].fillna("").astype(str).ne("") | (pending["response_hours"] >= 24)
    timeout_warning = pending[(pending["response_hours"] >= 24) & (pending["response_hours"] < 48)].copy()
    timeout_items = [
        {
            "声音ID": int(row.get("id") or 0),
            "客服": _agent_name(row),
            "问题": _category_path(row),
            "已等待小时": round(float(row.get("response_hours") or 0), 1),
            "门店": _clean_text(row.get("store_name")) or "-",
        }
        for _, row in timeout_warning.sort_values("response_hours", ascending=False).head(10).iterrows()
    ]
    agent_counts = Counter(_agent_name(row) for _, row in today_df.iterrows() if _agent_name(row) != "未标注客服")
    hot_issues = [
        {"问题": str(name), "数量": int(count)}
        for name, count in today_df["ai_cat_level2"].fillna("未分类").astype(str).value_counts().head(5).items()
        if str(name).strip()
    ]
    return {
        "business_date": latest.date().isoformat() if not pd.isna(latest) else None,
        "pending": {"urgent": int(urgent_mask.sum()), "ordinary": int(len(pending) - urgent_mask.sum()), "total": int(len(pending))},
        "timeout_warning_24h": {"count": int(len(timeout_warning)), "items": timeout_items},
        "agent_online": {
            "online_count": len(agent_counts),
            "agents": [{"客服": name, "今日处理量": int(count), "状态": "在线"} for name, count in agent_counts.most_common(10)],
        },
        "hot_issues_top5": hot_issues,
    }


def _after_sale_mask(df) -> pd.Series:
    text = pd.Series("", index=df.index, dtype="object")
    for column in (
        "data_source",
        "order_type",
        "after_sale_reason",
        "content_status",
        "content_text",
        "category",
        "sub_category",
        "eval_type",
        "raw_eval_type",
    ):
        if column in df.columns:
            text = text + " " + df[column].fillna("").astype(str)
    return text.str.contains("订单售后|售后订单|售后|退货|退款|退换货|退[0-9一二三四五六七八九十百千万.%￥元]|虹包|赔付|补偿|质量问题|坏损|坏了|坏掉|变质|异物|催处理|要求处理|上门取回", regex=True, na=False)


def get_key_metrics(
    db: Session,
    start_date: date | None = None,
    end_date: date | None = None,
    channels: Iterable[str] | None = None,
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: Iterable[str] | None = None,
    ai_eval_type: str | None = None,
) -> KeyMetricsResponse:
    current = load_filtered_frame(db, start_date, end_date, channels, region, store_name, business_type, member_levels, ai_eval_type)
    end = end_date or date.today()
    start = start_date or (end - timedelta(days=29))
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=max((end - start).days, 0))
    previous = load_filtered_frame(db, prev_start, prev_end, channels, region, store_name, business_type, member_levels, ai_eval_type)
    current_total = float(len(current))
    prev_total = float(len(previous))
    current_positive_rate = float(((current["ai_eval_type"] == "正向").mean() * 100) if not current.empty else 0)
    prev_positive_rate = float(((previous["ai_eval_type"] == "正向").mean() * 100) if not previous.empty else 0)
    current_nps = _nps(current)
    prev_nps = _nps(previous)
    current_avg_response = _avg_response_hours(current)
    prev_avg_response = _avg_response_hours(previous)
    current_store_coverage = float(current["store_name"].fillna("").astype(str).replace("", None).dropna().nunique()) if not current.empty else 0
    prev_store_coverage = float(previous["store_name"].fillna("").astype(str).replace("", None).dropna().nunique()) if not previous.empty else 0
    current_product_coverage = float(current["product_name"].fillna("").astype(str).replace("", None).dropna().nunique()) if not current.empty else 0
    prev_product_coverage = float(previous["product_name"].fillna("").astype(str).replace("", None).dropna().nunique()) if not previous.empty else 0
    total_delta, total_delta_text = _compute_delta(current_total, prev_total)
    response_delta, response_delta_text = _compute_delta(current_avg_response, prev_avg_response)
    store_delta, store_delta_text = _compute_delta(current_store_coverage, prev_store_coverage)
    product_delta, product_delta_text = _compute_delta(current_product_coverage, prev_product_coverage)
    metrics = [
        ReportMetricCard(key="total_volume", label="声音总量", value=current_total, display_value=f"{int(current_total):,}", delta_value=total_delta, delta_text=total_delta_text, direction=_direction(total_delta), accent="blue"),
        ReportMetricCard(key="positive_rate", label="正向率", value=round(current_positive_rate, 2), display_value=f"{current_positive_rate:.1f}%", delta_value=round(current_positive_rate - prev_positive_rate, 2), delta_text=f"{current_positive_rate - prev_positive_rate:+.1f}pct", direction=_direction(current_positive_rate - prev_positive_rate), accent="green"),
        ReportMetricCard(key="nps_score", label="NPS得分", value=current_nps, display_value=f"{current_nps:+.0f}", delta_value=round(current_nps - prev_nps, 2), delta_text=f"{current_nps - prev_nps:+.1f}", direction=_direction(current_nps - prev_nps), accent="purple"),
        ReportMetricCard(key="avg_response_hours", label="平均响应时效", value=current_avg_response, display_value=f"{current_avg_response:.1f}h", delta_value=response_delta, delta_text=response_delta_text, direction=_direction(-(response_delta or 0)), accent="orange"),
        ReportMetricCard(key="store_coverage", label="门店覆盖数", value=current_store_coverage, display_value=f"{int(current_store_coverage):,}", delta_value=store_delta, delta_text=store_delta_text, direction=_direction(store_delta), accent="purple"),
        ReportMetricCard(key="product_coverage", label="商品涉及数", value=current_product_coverage, display_value=f"{int(current_product_coverage):,}", delta_value=product_delta, delta_text=product_delta_text, direction=_direction(product_delta), accent="gray"),
    ]
    return KeyMetricsResponse(metrics=metrics, realtime=_build_realtime_dashboard(current))


def get_typical_reviews(
    db: Session,
    start_date: date | None = None,
    end_date: date | None = None,
    channels: Iterable[str] | None = None,
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: Iterable[str] | None = None,
    ai_eval_type: str | None = None,
) -> TypicalReviewsResponse:
    df = load_filtered_frame(db, start_date, end_date, channels, region, store_name, business_type, member_levels, ai_eval_type)
    if df.empty:
        return TypicalReviewsResponse(positive_reviews=[], negative_reviews=[])
    working = df.copy()
    working["content_len"] = working["content_text"].fillna("").astype(str).str.len()
    working = working[working["content_len"] > 20]
    working = working.drop_duplicates(subset=["content_text"])
    positive_source = working[(working["ai_eval_type"] == "正向") & ~_after_sale_mask(working)]
    positive = positive_source.sort_values(["sentiment_score", "data_date"], ascending=[False, False]).head(3)
    negative = working[working["ai_eval_type"] == "负向"].sort_values(["sentiment_score", "data_date"], ascending=[True, False]).head(3)
    category_counts = working.apply(_category_path, axis=1).value_counts().to_dict()
    def _to_items(frame):
        return [
            TypicalReviewItem(
                review_id=_safe_int(row.get("id")),
                content_text=str(row["content_text"]),
                store_name=row.get("store_name"),
                channel=row.get("channel"),
                data_date=row["data_date"].date() if row.get("data_date") is not None and not pd.isna(row.get("data_date")) else None,
                sentiment_score=_safe_float(row.get("sentiment_score")),
                score=_safe_float(row.get("score")),
                ai_eval_type=row.get("ai_eval_type"),
                category_path=_category_path(row),
                ai_confidence=_ai_confidence(row),
                suggested_department=_suggested_department(_category_path(row)),
                similar_review_count=int(category_counts.get(_category_path(row), 0)),
            )
            for _, row in frame.iterrows()
        ]
    return TypicalReviewsResponse(positive_reviews=_to_items(positive), negative_reviews=_to_items(negative))
