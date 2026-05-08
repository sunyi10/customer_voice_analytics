from __future__ import annotations

import glob
import json
from collections import Counter
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.config import BASE_DIR
from backend.app.services.text_ai_service import parse_keywords_json, praise_employee


def _normalize_date(value: date | str | None) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _normalize_values(values: Iterable[str] | None) -> list[str]:
    if not values:
        return []
    return [str(item).strip() for item in values if str(item).strip()]


def _blank_to_none(value: Any) -> Any:
    if value is None:
        return None
    text_value = str(value).strip()
    return None if text_value in {"", "\\N", "nan", "None", "null"} else value


def _sentiment_to_cn(value: Any) -> str | None:
    text_value = str(value or "").strip().lower()
    if text_value in {"positive", "pos", "积极", "正向", "正面", "好评"}:
        return "正向"
    if text_value in {"negative", "neg", "消极", "负向", "负面", "差评"}:
        return "负向"
    if text_value in {"neutral", "中性"}:
        return "中性"
    return str(value).strip() if str(value or "").strip() else None


def _after_sale_mask(df: pd.DataFrame) -> pd.Series:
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


@lru_cache(maxsize=1)
def _json_cleaned_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    result_dir = BASE_DIR / "output" / "import_results"
    for file_path in sorted(glob.glob(str(result_dir / "*_cleaned.json"))):
        try:
            payload = json.loads(Path(file_path).read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(payload, list):
            continue
        task_id = Path(file_path).name.replace("_cleaned.json", "")
        for item in payload:
            if isinstance(item, dict):
                row = dict(item)
                row.setdefault("task_id", task_id)
                rows.append(row)
    return rows


def _prepare_frame(df: pd.DataFrame, expected_columns: list[str]) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=expected_columns + ["month", "week", "quarter"])
    df = df.copy()
    df = df.where(pd.notna(df), None)
    for column in df.select_dtypes(include=["object"]).columns:
        df[column] = df[column].map(_blank_to_none)
    alias_map = {
        "ai_eval_type": ["ai_eval_type", "sentiment_label", "sentiment", "eval_type"],
        "ai_cat_level1": ["ai_cat_level1", "category_level_1", "cat_level1"],
        "ai_cat_level2": ["ai_cat_level2", "category_level_2", "cat_level2"],
        "ai_cat_level3": ["ai_cat_level3", "category_level_3", "cat_level3"],
        "business_type": ["business_type", "merchant_type"],
        "store_name": ["store_name", "shop_name"],
        "channel": ["channel", "order_channel"],
    }
    for target, sources in alias_map.items():
        if target not in df.columns:
            df[target] = None
        for source in sources:
            if source in df.columns:
                df[target] = df[target].where(df[target].notna(), df[source])
    df["ai_eval_type"] = df["ai_eval_type"].map(_sentiment_to_cn)
    for column in expected_columns:
        if column not in df.columns:
            df[column] = None
    after_sale_rows = _after_sale_mask(df)
    if after_sale_rows.any():
        df.loc[after_sale_rows, "ai_eval_type"] = "负向"
        if "sentiment_label" in df.columns:
            df.loc[after_sale_rows, "sentiment_label"] = "负向"
        if "sentiment" in df.columns:
            df.loc[after_sale_rows, "sentiment"] = "negative"
        if "sentiment_score" in df.columns:
            df.loc[after_sale_rows, "sentiment_score"] = pd.to_numeric(df.loc[after_sale_rows, "sentiment_score"], errors="coerce").fillna(0.2).clip(upper=0.35)
    if "content_text" in df.columns:
        content = df["content_text"].fillna("").astype(str).str.strip()
        missing_content = content.eq("") | content.isin({"\\N", "nan", "None", "null"})

        def _fallback_content(row: pd.Series) -> str | None:
            parts: list[str] = []
            for label, value in (
                ("商品", row.get("product_name")),
                ("分类", " / ".join(str(row.get(col) or "").strip() for col in ["ai_cat_level1", "ai_cat_level2", "ai_cat_level3"] if str(row.get(col) or "").strip())),
                ("售后原因", row.get("after_sale_reason")),
                ("门店", row.get("store_name")),
            ):
                text_value = str(value or "").strip()
                if text_value and text_value not in {"\\N", "未知", "nan", "None", "null"}:
                    parts.append(f"{label}：{text_value}")
            return "；".join(parts) if parts else None

        if missing_content.any():
            df.loc[missing_content, "content_text"] = df.loc[missing_content].apply(_fallback_content, axis=1)
    df["data_date"] = pd.to_datetime(df["data_date"], errors="coerce")
    df["process_date"] = pd.to_datetime(df["process_date"], errors="coerce")
    df["last_operate_time"] = pd.to_datetime(df["last_operate_time"], errors="coerce")
    df["score"] = pd.to_numeric(df["score"], errors="coerce")
    df["sentiment_score"] = pd.to_numeric(df["sentiment_score"], errors="coerce")
    df["response_hours"] = pd.to_numeric(df["response_hours"], errors="coerce").fillna(0.0)
    response_target = df["last_operate_time"].where(df["last_operate_time"].notna(), df["process_date"])
    estimated_hours = ((response_target - df["data_date"]) / pd.Timedelta(hours=1)).clip(lower=0)
    missing_response = (df["response_hours"] <= 0) & estimated_hours.notna()
    if missing_response.any():
        df.loc[missing_response, "response_hours"] = estimated_hours.loc[missing_response]
    df["month"] = df["data_date"].dt.to_period("M").astype(str)
    df["week"] = df["data_date"].dt.to_period("W").astype(str)
    df["quarter"] = df["data_date"].dt.to_period("Q").astype(str)
    return df


def _filter_frame(
    df: pd.DataFrame,
    start_date: date,
    end_date: date,
    channels: Iterable[str] | None = None,
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: Iterable[str] | None = None,
    ai_eval_type: str | None = None,
) -> pd.DataFrame:
    if df.empty:
        return df
    mask = df["data_date"].notna() & (df["data_date"].dt.date >= start_date) & (df["data_date"].dt.date <= end_date)
    channel_values = _normalize_values(channels)
    if channel_values:
        mask &= df["channel"].fillna("").astype(str).isin(channel_values)
    member_values = _normalize_values(member_levels)
    if member_values:
        mask &= df["member_level"].fillna("").astype(str).isin(member_values)
    if region and region not in {"全部", "全部区域"}:
        mask &= df["region"].fillna("").astype(str).eq(str(region))
    if store_name and store_name not in {"全部", "全部门店"}:
        mask &= df["store_name"].fillna("").astype(str).eq(str(store_name))
    if business_type and business_type not in {"全部", "全部业态"}:
        mask &= df["business_type"].fillna("").astype(str).eq(str(business_type))
    if ai_eval_type and ai_eval_type not in {"全部", "all"}:
        mask &= df["ai_eval_type"].fillna("").astype(str).eq(str(ai_eval_type))
    return df[mask].copy()


def _resolve_period(db: Session, start_date: date | str | None, end_date: date | str | None) -> tuple[date, date]:
    start = _normalize_date(start_date)
    end = _normalize_date(end_date)
    if start and end:
        return start, end
    row = db.execute(
        text("SELECT MIN(data_date) AS min_date, MAX(data_date) AS max_date FROM voc_cleaned_data WHERE data_date IS NOT NULL")
    ).mappings().first()
    db_min = _normalize_date(row["min_date"]) if row and row.get("min_date") else None
    db_max = _normalize_date(row["max_date"]) if row and row.get("max_date") else None
    if not db_min or not db_max:
        json_dates = []
        for row in _json_cleaned_rows():
            parsed = pd.to_datetime(row.get("data_date") or row.get("order_date"), errors="coerce")
            if not pd.isna(parsed):
                json_dates.append(parsed.date())
        if json_dates:
            db_min = min(json_dates)
            db_max = max(json_dates)
    end = end or db_max or date.today()
    start = start or max(db_min or end - timedelta(days=29), end - timedelta(days=29))
    return start, end


def _build_where_clause(
    start_date: date,
    end_date: date,
    channels: Iterable[str] | None = None,
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: Iterable[str] | None = None,
    ai_eval_type: str | None = None,
) -> tuple[str, dict[str, Any]]:
    clauses = [
        "data_date IS NOT NULL",
        "date(data_date) BETWEEN :start_date AND :end_date",
        "(is_valid IS NULL OR is_valid = 1)",
        "(is_duplicate IS NULL OR is_duplicate = 0)",
    ]
    params: dict[str, Any] = {"start_date": start_date.isoformat(), "end_date": end_date.isoformat()}
    for key, values in (("channel", _normalize_values(channels)), ("member_level", _normalize_values(member_levels))):
        if values:
            placeholders: list[str] = []
            for idx, value in enumerate(values):
                name = f"{key}_{idx}"
                params[name] = value
                placeholders.append(f":{name}")
            clauses.append(f"{key} IN ({', '.join(placeholders)})")
    if region and region not in {"全部", "全部区域"}:
        clauses.append("region = :region")
        params["region"] = region
    if store_name and store_name not in {"全部", "全部门店"}:
        clauses.append("store_name = :store_name")
        params["store_name"] = store_name
    if business_type and business_type not in {"全部", "全部业态"}:
        clauses.append("business_type = :business_type")
        params["business_type"] = business_type
    if ai_eval_type and ai_eval_type not in {"全部", "all"}:
        clauses.append("ai_eval_type = :ai_eval_type")
        params["ai_eval_type"] = ai_eval_type
    return " AND ".join(clauses), params


def load_filtered_frame(
    db: Session,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
    channels: Iterable[str] | None = None,
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: Iterable[str] | None = None,
    ai_eval_type: str | None = None,
) -> pd.DataFrame:
    expected_columns = [
        "id",
        "data_source",
        "data_date",
        "channel",
        "region",
        "store_name",
        "business_type",
        "member_level",
        "source_id",
        "sale_order_no",
        "content_text",
        "score",
        "eval_type",
        "ai_eval_type",
        "ai_cat_level1",
        "ai_cat_level2",
        "ai_cat_level3",
        "product_name",
        "product_barcode",
        "prod_cat_mid_name",
        "prod_cat_sml_name",
        "supplier_name",
        "order_type",
        "after_sale_reason",
        "after_sale_creator_id",
        "after_sale_creator_name",
        "process_status",
        "process_result",
        "process_date",
        "last_operate_time",
        "last_operator",
        "response_hours",
        "sentiment_score",
        "keywords",
        "freshness_score",
    ]
    start, end = _resolve_period(db, start_date, end_date)
    where_clause, params = _build_where_clause(start, end, channels, region, store_name, business_type, member_levels, ai_eval_type)
    rows = db.execute(
        text(
            f"""
            SELECT
                id, data_source, data_date, channel, region, store_name, business_type, member_level, source_id, sale_order_no,
                content_text, score, eval_type, ai_eval_type, ai_cat_level1, ai_cat_level2, ai_cat_level3,
                product_name, product_barcode, prod_cat_mid_name, prod_cat_sml_name, supplier_name,
                order_type, after_sale_reason, after_sale_creator_id, after_sale_creator_name,
                process_status, process_result, process_date, last_operate_time, last_operator,
                response_hours, sentiment_score, keywords, freshness_score
            FROM voc_cleaned_data
            WHERE {where_clause}
            """
        ),
        params,
    ).mappings().all()
    df = pd.DataFrame([dict(row) for row in rows])
    if df.empty:
        json_df = _prepare_frame(pd.DataFrame(_json_cleaned_rows()), expected_columns)
        return _filter_frame(json_df, start, end, channels, region, store_name, business_type, member_levels, ai_eval_type)
    return _prepare_frame(df, expected_columns)


def _safe_pct(numerator: float, denominator: float) -> float:
    return float(round((numerator / denominator) * 100, 2)) if denominator else 0.0


def _nps(df: pd.DataFrame) -> float:
    if df.empty:
        return 0.0
    def segment(value: Any) -> str:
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


def _avg_response_days(df: pd.DataFrame) -> float:
    if df.empty:
        return 0.0
    responded = df[df["response_hours"] > 0]
    return round(float((responded["response_hours"] / 24.0).mean()), 2) if not responded.empty else 0.0


def _distribution(df: pd.DataFrame, dim: str) -> list[dict[str, Any]]:
    if df.empty or dim not in df.columns:
        return []
    grouped = df.groupby([dim, "ai_eval_type"]).size().reset_index(name="count")
    result: list[dict[str, Any]] = []
    for name, group in grouped.groupby(dim):
        item = {dim: name}
        total = int(group["count"].sum())
        for _, row in group.iterrows():
            item[str(row["ai_eval_type"] or "未标注")] = int(row["count"])
        item["total"] = total
        result.append(item)
    return sorted(result, key=lambda item: item.get("total", 0), reverse=True)


def get_filter_options(db: Session) -> dict[str, Any]:
    df = load_filtered_frame(db, date.today() - timedelta(days=3650), date.today())
    if df.empty:
        return {
            "channels": [],
            "regions": [],
            "stores": [],
            "business_types": [],
            "member_levels": [],
            "date_range": {"min_date": None, "max_date": None},
        }
    return {
        "channels": sorted(df["channel"].dropna().astype(str).unique().tolist()),
        "regions": sorted(df["region"].dropna().astype(str).unique().tolist()),
        "stores": sorted(df["store_name"].dropna().astype(str).unique().tolist()),
        "business_types": sorted(df["business_type"].dropna().astype(str).unique().tolist()),
        "member_levels": sorted(df["member_level"].dropna().astype(str).unique().tolist()),
        "date_range": {
            "min_date": df["data_date"].min().date().isoformat() if not df.empty else None,
            "max_date": df["data_date"].max().date().isoformat() if not df.empty else None,
        },
    }


def get_overview(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    total = int(len(df))
    positive = int((df["ai_eval_type"] == "正向").sum()) if not df.empty else 0
    neutral = int((df["ai_eval_type"] == "中性").sum()) if not df.empty else 0
    negative = int((df["ai_eval_type"] == "负向").sum()) if not df.empty else 0
    metrics = [
        {"label": "声音总量", "value": total, "display": f"{total:,}", "accent": "blue"},
        {"label": "正向声音数", "value": positive, "display": f"{positive:,}", "accent": "green"},
        {"label": "中性声音数", "value": neutral, "display": f"{neutral:,}", "accent": "gray"},
        {"label": "负向声音数", "value": negative, "display": f"{negative:,}", "accent": "red"},
        {"label": "NPS得分", "value": _nps(df), "display": f"{_nps(df):.1f}", "accent": "purple"},
        {"label": "平均响应时效", "value": _avg_response_days(df), "display": f"{_avg_response_days(df):.2f} 天", "accent": "orange"},
    ]
    return {"metrics": metrics, "channel_distribution": _distribution(df, "channel"), "region_distribution": _distribution(df, "region")}


def _trend(df: pd.DataFrame, group_field: str) -> list[dict[str, Any]]:
    if df.empty:
        return []
    grouped = df.groupby(["month", group_field]).size().reset_index(name="count")
    return grouped.to_dict(orient="records")


def get_positive(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    pos = df[df["ai_eval_type"] == "正向"].copy()
    total = len(pos)
    good_count = int(((pos["score"] >= 4) | (pos["score"] >= 8)).sum()) if not pos.empty else 0
    praise_count = int(pos["content_text"].fillna("").astype(str).str.contains("表扬|赞|感谢|热情", regex=True).sum()) if not pos.empty else 0
    member_positive = int(pos["member_level"].fillna("").astype(str).ne("").sum()) if not pos.empty else 0
    csat = _safe_pct(good_count, len(df))
    store_rank = (
        pos.groupby(["store_name", "region"])
        .agg(positive_count=("id", "count"), good_count=("score", lambda x: int(((x >= 4) | (x >= 8)).sum())), praise_count=("content_text", lambda x: int(x.astype(str).str.contains("表扬|赞|感谢", regex=True).sum())))
        .reset_index()
        .sort_values("positive_count", ascending=False)
        .head(20)
        .to_dict(orient="records")
        if not pos.empty
        else []
    )
    category_rank = (
        pos.groupby("ai_cat_level1").size().reset_index(name="count").sort_values("count", ascending=False).head(20).assign(ratio=lambda x: x["count"].apply(lambda v: _safe_pct(v, total))).to_dict(orient="records")
        if not pos.empty
        else []
    )
    employee_counter: list[dict[str, Any]] = []
    if not pos.empty:
        names = pos.apply(lambda row: praise_employee(row["content_text"], row["last_operator"]), axis=1).dropna()
        counted = Counter(names.tolist()).most_common(20)
        for name, count in counted:
            subset = pos[pos.apply(lambda row: praise_employee(row["content_text"], row["last_operator"]) == name, axis=1)]
            employee_counter.append({"employee_name": name, "store_name": subset["store_name"].mode().iloc[0] if not subset.empty else "", "praise_count": int(count), "sample_comments": subset["content_text"].head(3).tolist()})
    metrics = [
        {"label": "正向声音数", "value": total, "display": f"{total:,}"},
        {"label": "好评数", "value": good_count, "display": f"{good_count:,}"},
        {"label": "表扬数", "value": praise_count, "display": f"{praise_count:,}"},
        {"label": "会员好评占比", "value": _safe_pct(member_positive, total), "display": f"{_safe_pct(member_positive, total):.1f}%"},
        {"label": "CSAT满意度", "value": csat, "display": f"{csat:.1f}%"},
    ]
    return {"metrics": metrics, "channel_trend": _trend(pos, "channel"), "region_trend": _trend(pos, "region"), "store_ranking": store_rank, "category_ranking": category_rank, "employee_ranking": employee_counter}


def get_negative(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    neg = df[df["ai_eval_type"] == "负向"].copy()
    total = len(neg)
    repeated = neg["source_id"].duplicated(keep=False).sum() if not neg.empty else 0
    overtime = int((neg["response_hours"] > 48).sum()) if not neg.empty else 0
    ces = round(float((1 + neg["response_hours"].clip(upper=120) / 24 / 2).mean()), 2) if not neg.empty else 0.0
    store_rank = []
    if not neg.empty:
        current = neg.groupby(["store_name", "region"]).size().reset_index(name="negative_count")
        store_rank = current.sort_values("negative_count", ascending=False).head(20).to_dict(orient="records")
    category_rank = (
        neg.groupby("ai_cat_level1").size().reset_index(name="count").sort_values("count", ascending=False).assign(ratio=lambda x: x["count"].apply(lambda v: _safe_pct(v, total))).head(20).to_dict(orient="records")
        if not neg.empty
        else []
    )
    alerts = []
    if not neg.empty:
        overdue = neg[neg["response_hours"] > 48].copy()
        for _, row in overdue.head(200).iterrows():
            hours = float(row["response_hours"] or 0)
            urgency = "红色" if hours > 72 else "黄色" if hours > 48 else "橙色"
            alerts.append({"voice_id": int(row["id"]), "content_text": row["content_text"], "store_name": row["store_name"], "channel": row["channel"], "timeout_hours": round(hours, 2), "urgency": urgency, "process_status": row["process_status"]})
    metrics = [
        {"label": "负向总数", "value": total, "display": f"{total:,}"},
        {"label": "重复投诉率", "value": _safe_pct(repeated, total), "display": f"{_safe_pct(repeated, total):.1f}%"},
        {"label": "处理超时数", "value": overtime, "display": f"{overtime:,}"},
        {"label": "CES平均分", "value": ces, "display": f"{ces:.2f}"},
    ]
    return {"metrics": metrics, "channel_trend": _trend(neg, "channel"), "region_trend": _trend(neg, "region"), "store_ranking": store_rank, "category_ranking": category_rank, "alerts": alerts}


def get_product_ranking(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    prod = df[df["product_name"].fillna("").astype(str).ne("")]
    positive = prod[prod["ai_eval_type"] == "正向"]
    negative = prod[prod["ai_eval_type"] == "负向"]
    returns = prod[prod["order_type"] == "售后订单"]
    positive_rank = (
        positive.groupby(["product_name", "product_barcode", "prod_cat_mid_name", "prod_cat_sml_name", "supplier_name"])
        .agg(positive_count=("id", "count"), freshness_score=("freshness_score", "mean"))
        .reset_index()
        .sort_values("positive_count", ascending=False)
        .head(30)
        .to_dict(orient="records")
        if not positive.empty
        else []
    )
    negative_rank = []
    if not negative.empty:
        base = negative.groupby(["product_name", "product_barcode", "prod_cat_mid_name"]).size().reset_index(name="negative_count").sort_values("negative_count", ascending=False).head(30)
        for _, row in base.iterrows():
            subset = negative[negative["product_name"] == row["product_name"]]
            price_ratio = _safe_pct(subset["content_text"].fillna("").astype(str).str.contains("价格|贵|涨价|性价比|促销", regex=True).sum(), len(subset))
            problems = subset["ai_cat_level1"].fillna("未分类").value_counts().head(3).index.tolist()
            negative_rank.append({"product_name": row["product_name"], "product_barcode": row["product_barcode"], "prod_cat_mid_name": row["prod_cat_mid_name"], "negative_count": int(row["negative_count"]), "price_complaint_ratio": price_ratio, "main_issues": problems})
    return_rank = []
    if not returns.empty:
        base = returns.groupby(["product_name", "product_barcode", "prod_cat_mid_name"]).size().reset_index(name="return_count").sort_values("return_count", ascending=False).head(30)
        for _, row in base.iterrows():
            subset = returns[returns["product_name"] == row["product_name"]]
            return_rank.append({"product_name": row["product_name"], "product_barcode": row["product_barcode"], "prod_cat_mid_name": row["prod_cat_mid_name"], "return_count": int(row["return_count"]), "top_reasons": subset["after_sale_reason"].fillna("未标注").value_counts().head(3).index.tolist()})
    return {"positive_rank": positive_rank, "negative_rank": negative_rank, "return_rank": return_rank}


def get_experience(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    if df.empty:
        return {"nps_trend": [], "nps_segments": [], "touchpoint_matrix": [], "effort_issues": [], "member_activity": [], "metric_trend": []}
    nps_trend = df.groupby("month").apply(_nps).reset_index(name="nps").to_dict(orient="records")
    segments = []
    segment_counter = Counter(df["score"].apply(lambda v: "推荐者" if pd.notna(v) and ((v > 5 and v >= 9) or (v <= 5 and v >= 4.5)) else "中立者" if pd.notna(v) and ((v > 5 and v >= 7) or (v <= 5 and v >= 3.5)) else "贬损者"))
    for label, count in segment_counter.items():
        segments.append({"segment": label, "count": int(count)})
    touchpoint_map = {
        "入口引导": "引导|入口|指示牌",
        "货架导购": "导购|货架|补货",
        "收银效率": "收银|结账|排队|支付",
        "员工态度": "态度|热情|服务员|店员",
        "售后响应": "售后|退货|退款|投诉",
    }
    matrix = []
    for store, store_df in df.groupby("store_name"):
        for touchpoint, pattern in touchpoint_map.items():
            subset = store_df[store_df["content_text"].fillna("").astype(str).str.contains(pattern, regex=True)]
            normalized = subset["score"].fillna(0).apply(lambda x: x if x <= 5 else x / 2)
            matrix.append({"store_name": store, "touchpoint": touchpoint, "score": round(float(normalized.mean()), 2) if not subset.empty else 0.0})
    effort = (
        df[df["ai_eval_type"] == "负向"]
        .groupby("ai_cat_level2")
        .agg(effort_score=("response_hours", lambda x: round(float((1 + x.clip(upper=120) / 24 / 2).mean()), 2)), count=("id", "count"), sample_comment=("content_text", "first"))
        .reset_index()
        .sort_values("effort_score", ascending=False)
        .head(10)
        .to_dict(orient="records")
    )
    member_activity = []
    for level, level_df in df.groupby("member_level"):
        response_rate = _safe_pct((level_df["process_status"].fillna("").astype(str).isin(["已完成", "完成"])).sum(), len(level_df))
        normalized = level_df["score"].fillna(0).apply(lambda x: x if x <= 5 else x / 2)
        member_activity.append({"member_level": level, "voice_count": int(len(level_df)), "response_rate": response_rate, "avg_satisfaction": round(float(normalized.mean()), 2) if not normalized.empty else 0.0})
    metric_trend = []
    for month, month_df in df.groupby("month"):
        good = month_df["score"].fillna(0).apply(lambda x: (x >= 4) if x <= 5 else (x >= 8))
        metric_trend.append({"month": month, "nps": _nps(month_df), "csat": _safe_pct(good.sum(), len(month_df)), "ces": round(float((1 + month_df["response_hours"].clip(upper=120) / 24 / 2).mean()), 2)})
    return {"nps_trend": nps_trend, "nps_segments": segments, "touchpoint_matrix": matrix, "effort_issues": effort, "member_activity": member_activity, "metric_trend": metric_trend}


def get_store_detail(db: Session, store: str, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    subset = df[df["store_name"] == store]
    return {"store_name": store, "channel_distribution": _distribution(subset, "channel"), "monthly_trend": _trend(subset, "ai_eval_type"), "sample_comments": subset["content_text"].head(5).tolist()}


def get_category_detail(db: Session, cat: str, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    subset = df[df["ai_cat_level1"] == cat]
    level2 = subset["ai_cat_level2"].fillna("未分类").value_counts().head(20).reset_index()
    level2.columns = ["category", "count"]
    level3 = subset["ai_cat_level3"].fillna("未分类").value_counts().head(20).reset_index()
    level3.columns = ["category", "count"]
    return {"category": cat, "level2_ranking": level2.to_dict(orient="records"), "level3_ranking": level3.to_dict(orient="records"), "sample_comments": subset["content_text"].head(5).tolist()}


def get_product_detail(db: Session, product: str, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    subset = df[df["product_name"] == product]
    region_dist = subset.groupby("region").size().reset_index(name="count").to_dict(orient="records")
    return {"product_name": product, "monthly_trend": _trend(subset, "ai_eval_type"), "region_distribution": region_dist, "sample_comments": subset["content_text"].head(5).tolist()}


def get_nps_segment_drilldown(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    if df.empty:
        return {
            "segments": {
                "推荐者": {"count": 0, "high_frequency_keywords": []},
                "中立者": {"count": 0, "high_frequency_keywords": []},
                "贬损者": {"count": 0, "high_frequency_keywords": []},
            },
            "channel_compare": [],
        }
    segments: dict[str, dict[str, Any]] = {}
    for label in ["推荐者", "中立者", "贬损者"]:
        if label == "推荐者":
            subset = df[df["score"].fillna(0).apply(lambda x: (x >= 9) if x > 5 else (x >= 4.5))]
        elif label == "中立者":
            subset = df[df["score"].fillna(0).apply(lambda x: (7 <= x < 9) if x > 5 else (3.5 <= x < 4.5))]
        else:
            subset = df[df["score"].fillna(0).apply(lambda x: (x < 7) if x > 5 else (x < 3.5))]
        keywords = Counter(sum([parse_keywords_json(item) for item in subset["keywords"].tolist()], [])).most_common(10)
        segments[label] = {"count": int(len(subset)), "high_frequency_keywords": [{"keyword": k, "count": int(v)} for k, v in keywords]}
    channel_compare = []
    for channel, subset in df.groupby("channel"):
        detractor = subset[subset["score"].fillna(0).apply(lambda x: (x < 7) if x > 5 else (x < 3.5))]
        channel_compare.append({"channel": channel, "nps": _nps(subset), "detractor_categories": detractor["ai_cat_level1"].fillna("未分类").value_counts().head(3).index.tolist()})
    return {"segments": segments, "channel_compare": channel_compare}


def get_store_touchpoint_drilldown(db: Session, store: str, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    subset = df[df["store_name"] == store]
    touchpoint_keywords = {
        "入口引导": "引导|入口|指示牌",
        "货架导购": "导购|货架|补货",
        "收银效率": "收银|结账|排队|支付",
        "员工态度": "态度|热情|服务员|店员",
        "售后响应": "售后|退货|退款|投诉",
    }
    touchpoints = []
    for touchpoint, pattern in touchpoint_keywords.items():
        part = subset[subset["content_text"].fillna("").astype(str).str.contains(pattern, regex=True)]
        norm_score = part["score"].fillna(0).apply(lambda x: x if x <= 5 else x / 2)
        touchpoints.append({"touchpoint": touchpoint, "score": round(float(norm_score.mean()), 2) if not part.empty else 0.0, "comments": part["content_text"].head(5).tolist()})
    business_compare = []
    for business, part in df.groupby("business_type"):
        norm_score = part["score"].fillna(0).apply(lambda x: x if x <= 5 else x / 2)
        business_compare.append({"business_type": business, "score": round(float(norm_score.mean()), 2) if not part.empty else 0.0})
    return {"store_name": store, "touchpoints": touchpoints, "business_type_compare": business_compare}


def get_supplier_drilldown(db: Session, supplier: str, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    subset = df[df["supplier_name"] == supplier]
    products = []
    for product, part in subset.groupby("product_name"):
        products.append({"product_name": product, "total_count": int(len(part)), "positive_count": int((part["ai_eval_type"] == "正向").sum()), "negative_count": int((part["ai_eval_type"] == "负向").sum())})
    return {"supplier_name": supplier, "products": sorted(products, key=lambda x: x["total_count"], reverse=True)}


def analysis_trend(db: Session, granularity: str = "month", metrics: Iterable[str] | None = None, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    metrics = _normalize_values(metrics) or ["total_count"]
    period_col = {"day": "data_date", "week": "week", "month": "month", "quarter": "quarter"}.get(granularity, "month")
    if df.empty:
        return {"items": []}
    working = df.copy()
    if period_col == "data_date":
        working[period_col] = working["data_date"].dt.strftime("%Y-%m-%d")
    result = []
    for period, part in working.groupby(period_col):
        item = {"period": period}
        if "total_count" in metrics:
            item["total_count"] = int(len(part))
        if "positive_rate" in metrics:
            item["positive_rate"] = _safe_pct((part["ai_eval_type"] == "正向").sum(), len(part))
        if "negative_rate" in metrics:
            item["negative_rate"] = _safe_pct((part["ai_eval_type"] == "负向").sum(), len(part))
        if "nps" in metrics:
            item["nps"] = _nps(part)
        result.append(item)
    return {"items": sorted(result, key=lambda item: item["period"])}


def analysis_comparison(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    if df.empty:
        return {"summary": "暂无数据", "store_compare": [], "period_compare": []}
    month_values = sorted(df["month"].dropna().unique().tolist())
    current_month = month_values[-1] if month_values else None
    previous_month = month_values[-2] if len(month_values) > 1 else None
    current = df[df["month"] == current_month] if current_month else df
    previous = df[df["month"] == previous_month] if previous_month else df.iloc[0:0]
    summary = f"本期总量 {len(current)}，上期 {len(previous)}，差异 {len(current) - len(previous):+d}。"
    store_compare = (
        df.groupby("store_name")
        .agg(total=("id", "count"), positive_rate=("ai_eval_type", lambda x: _safe_pct((x == "正向").sum(), len(x))))
        .reset_index()
        .sort_values("total", ascending=False)
        .head(10)
        .to_dict(orient="records")
    )
    return {"summary": summary, "store_compare": store_compare, "period_compare": [{"period": current_month, "count": int(len(current))}, {"period": previous_month, "count": int(len(previous))}]}


def analysis_structure(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    if df.empty:
        return {"level1": [], "level2": [], "channel_to_category_to_store": []}
    level1 = df["ai_cat_level1"].fillna("未分类").value_counts().reset_index()
    level1.columns = ["name", "count"]
    level2 = df["ai_cat_level2"].fillna("未分类").value_counts().reset_index()
    level2.columns = ["name", "count"]
    sankey = df.groupby(["channel", "ai_cat_level1", "store_name"]).size().reset_index(name="count").head(100).to_dict(orient="records")
    return {"level1": level1.to_dict(orient="records"), "level2": level2.to_dict(orient="records"), "channel_to_category_to_store": sankey}


def analysis_correlation(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    if df.empty:
        return {"pairs": [], "matrix": []}
    grouped = df.groupby("store_name").agg(total=("id", "count"), negative_count=("ai_eval_type", lambda x: int((x == "负向").sum())), positive_rate=("ai_eval_type", lambda x: _safe_pct((x == "正向").sum(), len(x))), response_hours=("response_hours", "mean"))
    corr = grouped.corr(numeric_only=True).fillna(0)
    matrix = [{"x": i, "y": j, "value": round(float(corr.loc[i, j]), 4)} for i in corr.index for j in corr.columns]
    pairs = []
    for i in corr.index:
        for j in corr.columns:
            if i >= j:
                continue
            value = float(corr.loc[i, j])
            if abs(value) >= 0.3:
                pairs.append({"metric_a": i, "metric_b": j, "correlation": round(value, 4)})
    return {"pairs": pairs, "matrix": matrix}


def analysis_cohort(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    if df.empty:
        return {"retention": [], "satisfaction_decay": []}
    df = df[df["source_id"].fillna("").astype(str).ne("")]
    if df.empty:
        return {"retention": [], "satisfaction_decay": []}
    first_month = df.groupby("source_id")["month"].min().rename("cohort_month")
    working = df.join(first_month, on="source_id")
    retention = working.groupby(["cohort_month", "month"]).agg(customers=("source_id", "nunique"), satisfaction=("score", "mean")).reset_index()
    return {"retention": retention.to_dict(orient="records"), "satisfaction_decay": retention.to_dict(orient="records")}


def analysis_text_deep(db: Session, **filters: Any) -> dict[str, Any]:
    df = load_filtered_frame(db, **filters)
    pos_words = Counter(sum([parse_keywords_json(item) for item in df[df["ai_eval_type"] == "正向"]["keywords"].tolist()], []))
    neg_words = Counter(sum([parse_keywords_json(item) for item in df[df["ai_eval_type"] == "负向"]["keywords"].tolist()], []))
    sentiment_hist = [{"bucket": str(bucket), "count": int(count)} for bucket, count in pd.cut(df["sentiment_score"].fillna(0.5), bins=10).value_counts().sort_index().items()] if not df.empty else []
    themes = [{"theme": word, "count": int(count)} for word, count in (pos_words + neg_words).most_common(8)]
    viewpoints = []
    for _, row in df.head(200).iterrows():
        attr = row["ai_cat_level2"] or row["ai_cat_level1"] or "综合"
        sentiment = row["ai_eval_type"] or "中性"
        viewpoints.append({"attribute": attr, "sentiment": sentiment})
    return {"positive_wordcloud": [{"word": word, "count": int(count)} for word, count in pos_words.most_common(50)], "negative_wordcloud": [{"word": word, "count": int(count)} for word, count in neg_words.most_common(50)], "themes": themes, "sentiment_distribution": sentiment_hist, "viewpoints": viewpoints[:50]}
