import glob
import importlib
import json
import os
import pkgutil
import re
from collections import Counter, defaultdict
from datetime import date, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _load_get_db():
    for module_name in (
        "backend.app.db",
        "backend.app.db.session",
        "backend.app.db.database",
        "backend.app.db.deps",
    ):
        try:
            module = importlib.import_module(module_name)
            func = getattr(module, "get_db", None)
            if callable(func):
                return func
        except Exception:
            continue
    raise ImportError("cannot import get_db from backend.app.db*")


def _load_model(model_name: str):
    checked = set()
    for module_name in (
        "backend.app.models",
        "backend.app.db.models",
        "backend.app.db.model",
        "backend.models",
    ):
        checked.add(module_name)
        try:
            module = importlib.import_module(module_name)
            model = getattr(module, model_name, None)
            if model is not None:
                return model
        except Exception:
            continue

    for package_name in ("backend.app", "backend"):
        try:
            package = importlib.import_module(package_name)
            package_path = getattr(package, "__path__", None)
            if not package_path:
                continue
            for _, module_name, _ in pkgutil.walk_packages(package_path, prefix=package.__name__ + "."):
                if module_name in checked:
                    continue
                checked.add(module_name)
                try:
                    module = importlib.import_module(module_name)
                    model = getattr(module, model_name, None)
                    if model is not None:
                        return model
                except Exception:
                    continue
        except Exception:
            continue
    return None


get_db = _load_get_db()


def _jsonable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _serialize_row(row) -> dict:
    table = getattr(row, "__table__", None)
    if table is not None:
        return {column.name: _jsonable(getattr(row, column.name, None)) for column in table.columns}

    data = {}
    for name in dir(row):
        if name.startswith("_"):
            continue
        try:
            value = getattr(row, name)
        except Exception:
            continue
        if callable(value):
            continue
        if isinstance(value, (str, int, float, bool, list, dict, type(None))) or hasattr(value, "isoformat"):
            data[name] = _jsonable(value)
    return data


def _result_files(task_id: str | None = None) -> list[str]:
    base_dir = os.path.join(os.getcwd(), "output", "import_results")
    if not os.path.isdir(base_dir):
        return []
    if task_id:
        path = os.path.join(base_dir, f"{task_id}_cleaned.json")
        return [path] if os.path.exists(path) else []
    return sorted(glob.glob(os.path.join(base_dir, "*_cleaned.json")))


def _load_rows_from_json(task_id: str | None = None) -> list[dict]:
    rows = []
    for path in _result_files(task_id):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            if not isinstance(payload, list):
                continue
            inferred_task_id = os.path.basename(path).replace("_cleaned.json", "")
            for item in payload:
                if isinstance(item, dict):
                    row = dict(item)
                    row.setdefault("task_id", inferred_task_id)
                    rows.append(_normalize_cleaned_row(row))
        except Exception:
            continue
    return rows


def _load_rows_from_db(db: Session, task_id: str | None = None) -> list[dict]:
    model = _load_model("VocCleanedData")
    if model is None:
        return []

    try:
        query = db.query(model)
        if task_id and hasattr(model, "task_id"):
            query = query.filter(getattr(model, "task_id") == task_id)
        return [_normalize_cleaned_row(_serialize_row(row)) for row in query.all()]
    except Exception:
        return []


def _load_cleaned_rows(db: Session, task_id: str | None = None) -> list[dict]:
    rows = _load_rows_from_json(task_id)
    if rows:
        return rows
    return _load_rows_from_db(db, task_id)


def _first_value(row: dict, keys: list[str]):
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def _parse_date(value):
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("/", "-")
    for fmt in (
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f",
    ):
        try:
            return datetime.strptime(text[: len(fmt.replace("%", ""))], fmt).date()
        except Exception:
            continue
    try:
        return datetime.fromisoformat(text).date()
    except Exception:
        return None


def _normalize_text(value) -> str:
    return str(value).strip() if value not in (None, "") else ""


def _is_after_sale_row(row: dict) -> bool:
    text = " ".join(
        _normalize_text(_first_value(row, [key]))
        for key in (
            "data_source",
            "order_type",
            "after_sale_reason",
            "content_status",
            "content_text",
            "category",
            "sub_category",
            "eval_type",
            "raw_eval_type",
        )
    )
    return bool(re.search(r"订单售后|售后订单|售后|退货|退款|退换货|退[0-9一二三四五六七八九十百千万.%￥元]|虹包|赔付|补偿|质量问题|坏损|坏了|坏掉|变质|异物|催处理|要求处理|上门取回", text))


def _normalize_sentiment_label(value) -> str:
    text = _normalize_text(value).lower()
    if text in {"positive", "pos", "积极", "正向", "正面", "好评"}:
        return "正向"
    if text in {"negative", "neg", "消极", "负向", "负面", "差评"}:
        return "负向"
    return "中性"


def _normalize_cleaned_row(row: dict) -> dict:
    normalized = dict(row)
    label = "负向" if _is_after_sale_row(normalized) else _normalize_sentiment_label(
        _first_value(normalized, ["ai_eval_type", "ai_sentiment", "sentiment_label", "sentiment", "eval_type"])
    )
    normalized["sentiment_label"] = label
    normalized["ai_eval_type"] = label
    normalized["sentiment"] = {"正向": "positive", "中性": "neutral", "负向": "negative"}.get(label, label)
    normalized["category_level_1"] = _first_value(normalized, ["ai_cat_level1", "category_level_1", "cat_level1"])
    normalized["category_level_2"] = _first_value(normalized, ["ai_cat_level2", "category_level_2", "cat_level2"])
    normalized["category_level_3"] = _first_value(normalized, ["ai_cat_level3", "category_level_3", "cat_level3"])
    normalized["cat_level1"] = normalized["category_level_1"]
    normalized["cat_level2"] = normalized["category_level_2"]
    normalized["cat_level3"] = normalized["category_level_3"]
    return normalized


def _is_blank_value(value) -> bool:
    return _normalize_text(value).lower() in {"", "\\n", "nan", "none", "null"}


def _matches_filter(actual, expected: str | None) -> bool:
    if not expected:
        return True
    return _normalize_text(actual) == _normalize_text(expected)


def _matches_any_filter(actual, expected_values: list[str] | None) -> bool:
    if not expected_values:
        return True
    actual_text = _normalize_text(actual)
    normalized = {_normalize_text(item) for item in expected_values if _normalize_text(item)}
    if not normalized:
        return True
    return actual_text in normalized


def _filter_rows(
    rows: list[dict],
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = None,
    business_type: str | None = None,
    business_types: list[str] | None = None,
    store_name: str | None = None,
    store_names: list[str] | None = None,
    member_level: str | None = None,
    member_levels: list[str] | None = None,
    sentiment: str | None = None,
    keyword: str | None = None,
    order_type: str | None = None,
) -> list[dict]:
    start_dt = _parse_date(start_date)
    end_dt = _parse_date(end_date)
    keyword = _normalize_text(keyword)

    filtered = []
    for row in rows:
        row_date = _parse_date(_first_value(row, ["data_date", "order_date", "created_at"]))
        if start_dt and row_date and row_date < start_dt:
            continue
        if end_dt and row_date and row_date > end_dt:
            continue
        if region and not _matches_filter(_first_value(row, ["region"]), region):
            continue
        if channel and not _matches_filter(_first_value(row, ["channel", "order_channel"]), channel):
            continue
        if channels and not _matches_any_filter(_first_value(row, ["channel", "order_channel"]), channels):
            continue
        if business_type and not _matches_filter(_first_value(row, ["business_type", "merchant_type"]), business_type):
            continue
        if business_types and not _matches_any_filter(_first_value(row, ["business_type", "merchant_type"]), business_types):
            continue
        if store_name and not _matches_filter(_first_value(row, ["store_name", "shop_name"]), store_name):
            continue
        if store_names and not _matches_any_filter(_first_value(row, ["store_name", "shop_name"]), store_names):
            continue
        if member_level and not _matches_filter(_first_value(row, ["member_level"]), member_level):
            continue
        if member_levels and not _matches_any_filter(_first_value(row, ["member_level"]), member_levels):
            continue
        if sentiment:
            expected_sentiment = _normalize_text(sentiment).lower()
            if expected_sentiment in {"positive", "neutral", "negative"}:
                if _sentiment_bucket(row) != expected_sentiment:
                    continue
            elif not _matches_filter(_first_value(row, ["sentiment", "sentiment_label", "ai_sentiment", "ai_eval_type"]), sentiment):
                continue
        if order_type:
            expected_order_type = _normalize_text(order_type)
            actual_order_type = _normalize_text(_first_value(row, ["order_type"]))
            has_after_sale_marker = not _is_blank_value(_first_value(row, ["after_sale_reason", "after_sale_date"]))
            if expected_order_type not in actual_order_type and not (
                expected_order_type in {"售后", "退货", "售后订单"} and has_after_sale_marker
            ):
                continue
        if keyword:
            haystack = json.dumps(row, ensure_ascii=False)
            if keyword not in haystack:
                continue
        filtered.append(row)
    return filtered


def _counter_items(counter: Counter, limit: int | None = None) -> list[dict]:
    items = [{"name": key, "value": value} for key, value in counter.most_common(limit) if not _is_blank_value(key)]
    return items


def _counter_items_with_share(counter: Counter, total: int, limit: int | None = None) -> list[dict]:
    items = []
    for key, value in counter.most_common(limit):
        if _is_blank_value(key):
            continue
        count = int(value)
        items.append({"name": key, "value": count, "percentage": round(count / total * 100, 2) if total else 0.0})
    return items


def _ai_category_value(row: dict, level: int) -> str:
    if level == 1:
        value = _first_value(row, ["ai_cat_level1", "category_level_1", "cat_level1"])
    elif level == 2:
        value = _first_value(row, ["ai_cat_level2", "category_level_2", "cat_level2"])
    else:
        value = _first_value(row, ["ai_cat_level3", "category_level_3", "cat_level3"])
    text = _normalize_text(value)
    return text if text else "未分类"


def _ai_eval_type_label(row: dict) -> str:
    bucket = _sentiment_bucket(row)
    return {"positive": "正向", "neutral": "中性", "negative": "负向"}.get(bucket, "中性")


def _structure_payload(rows: list[dict]) -> dict:
    total = len(rows)
    channel_counter = Counter(_normalize_text(_first_value(row, ["channel", "order_channel"])) for row in rows)
    eval_counter = Counter(_ai_eval_type_label(row) for row in rows)
    cat1_counter = Counter(_ai_category_value(row, 1) for row in rows)
    cat2_counter = Counter(_ai_category_value(row, 2) for row in rows if _ai_category_value(row, 2) != "未分类")
    cat3_counter = Counter(_ai_category_value(row, 3) for row in rows if _ai_category_value(row, 3) != "未分类")

    channel_totals: Counter = Counter()
    channel_category: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        channel_name = _normalize_text(_first_value(row, ["channel", "order_channel"])) or "未标注渠道"
        category_name = _ai_category_value(row, 1)
        channel_totals[channel_name] += 1
        channel_category[channel_name][category_name] += 1

    channel_category_rows = []
    for channel_name, category_counter in channel_category.items():
        channel_total = channel_totals[channel_name]
        for category_name, count in category_counter.most_common():
            channel_category_rows.append(
                {
                    "channel": channel_name,
                    "category": category_name,
                    "value": int(count),
                    "percentage": round(int(count) / channel_total * 100, 2) if channel_total else 0.0,
                }
            )

    return {
        "total": total,
        "channel_share": _counter_items_with_share(channel_counter, total),
        "ai_eval_type_distribution": _counter_items_with_share(eval_counter, total),
        "ai_cat_level1_distribution": _counter_items_with_share(cat1_counter, total),
        "ai_cat_level2_distribution": _counter_items_with_share(cat2_counter, total),
        "ai_cat_level3_distribution": _counter_items_with_share(cat3_counter, total),
        "channel_ai_cat_level1": sorted(
            channel_category_rows,
            key=lambda item: (channel_totals.get(item["channel"], 0), item["value"]),
            reverse=True,
        ),
    }


def _summary_payload(rows: list[dict]) -> dict:
    total = len(rows)
    positive = 0
    neutral = 0
    negative = 0
    for row in rows:
        bucket = _sentiment_bucket(row)
        if bucket == "positive":
            positive += 1
        elif bucket == "negative":
            negative += 1
        else:
            neutral += 1

    payload = {
        "total": total,
        "total_records": total,
        "positive": positive,
        "positive_count": positive,
        "neutral": neutral,
        "neutral_count": neutral,
        "negative": negative,
        "negative_count": negative,
        "positive_rate": round(positive / total, 4) if total else 0,
        "negative_rate": round(negative / total, 4) if total else 0,
        "neutral_rate": round(neutral / total, 4) if total else 0,
    }
    payload["metrics"] = [
        {"label": "总样本数", "value": payload["total"]},
        {"label": "正向", "value": payload["positive_count"]},
        {"label": "中性", "value": payload["neutral_count"]},
        {"label": "负向", "value": payload["negative_count"]},
    ]
    return payload


def _load_dashboard_rows(
    db: Session,
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = None,
    business_type: str | None = None,
    business_types: list[str] | None = None,
    store_name: str | None = None,
    store_names: list[str] | None = None,
    member_level: str | None = None,
    member_levels: list[str] | None = None,
    sentiment: str | None = None,
    keyword: str | None = None,
    order_type: str | None = None,
) -> list[dict]:
    return _filter_rows(
        _load_cleaned_rows(db, task_id),
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
        order_type=order_type,
    )


def _ranking_payload(rows: list[dict], field_keys: list[str], limit: int = 20, name: str | None = None) -> dict:
    counter = Counter(_normalize_text(_first_value(row, field_keys)) for row in rows)
    items = _counter_items(counter, limit=limit)
    return {
        "name": name,
        "items": items,
        "series": items,
        "total": len(rows),
    }


def _counter_for_keys(rows: list[dict], keys: list[str], limit: int | None = None) -> list[dict]:
    return _counter_items(Counter(_normalize_text(_first_value(row, keys)) for row in rows), limit=limit)


def _record_date(row: dict) -> str | None:
    parsed = _parse_date(_first_value(row, ["data_date", "order_date", "created_at"]))
    return parsed.isoformat() if parsed else None


def _compact_record(row: dict) -> dict:
    return {
        "id": _first_value(row, ["id", "voice_id"]),
        "source_id": _first_value(row, ["source_id"]),
        "data_date": _record_date(row),
        "channel": _first_value(row, ["channel", "order_channel"]),
        "region": _first_value(row, ["region"]),
        "store_name": _first_value(row, ["store_name", "shop_name"]),
        "business_type": _first_value(row, ["business_type", "merchant_type"]),
        "member_level": _first_value(row, ["member_level"]),
        "product_name": _first_value(row, ["product_name"]),
        "product_barcode": _first_value(row, ["product_barcode"]),
        "supplier_name": _first_value(row, ["supplier_name"]),
        "order_type": _first_value(row, ["order_type"]),
        "after_sale_reason": _first_value(row, ["after_sale_reason"]),
        "sentiment": _sentiment_bucket(row),
        "ai_eval_type": _first_value(row, ["ai_eval_type", "ai_sentiment", "sentiment_label", "sentiment"]),
        "category_level_1": _first_value(row, ["ai_cat_level1", "category_level_1", "cat_level1"]),
        "category_level_2": _first_value(row, ["ai_cat_level2", "category_level_2", "cat_level2"]),
        "category_level_3": _first_value(row, ["ai_cat_level3", "category_level_3", "cat_level3"]),
        "content_text": _first_value(row, ["content_text", "content", "comment"]),
        "process_status": _first_value(row, ["process_status"]),
        "sentiment_score": _first_value(row, ["sentiment_score"]),
    }


def _duplicate_key(row: dict) -> str:
    source_id = _normalize_text(_first_value(row, ["source_id"]))
    if source_id:
        return f"source:{source_id}"
    content = re.sub(r"\s+", "", _normalize_text(_first_value(row, ["content_text", "content", "comment"])))[:160]
    product = _normalize_text(_first_value(row, ["product_name"]))
    store = _normalize_text(_first_value(row, ["store_name", "shop_name"]))
    channel = _normalize_text(_first_value(row, ["channel", "order_channel"]))
    return f"text:{content}|product:{product}|store:{store}|channel:{channel}"


def _merge_duplicate_records(rows: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        key = _duplicate_key(row)
        if key and key != "text:|product:|store:|channel:":
            grouped[key].append(row)

    merged = []
    for group_rows in grouped.values():
        representative = _compact_record(group_rows[0])
        dates = sorted([_record_date(row) for row in group_rows if _record_date(row)])
        channels = sorted({_normalize_text(_first_value(row, ["channel", "order_channel"])) for row in group_rows if _normalize_text(_first_value(row, ["channel", "order_channel"]))})
        stores = sorted({_normalize_text(_first_value(row, ["store_name", "shop_name"])) for row in group_rows if _normalize_text(_first_value(row, ["store_name", "shop_name"]))})
        representative.update(
            {
                "repeat_count": len(group_rows),
                "first_date": dates[0] if dates else None,
                "last_date": dates[-1] if dates else None,
                "channels": channels,
                "stores": stores,
                "record_ids": [_first_value(row, ["id", "voice_id"]) for row in group_rows if _first_value(row, ["id", "voice_id"]) is not None],
            }
        )
        merged.append(representative)
    return sorted(merged, key=lambda item: (int(item.get("repeat_count") or 0), str(item.get("last_date") or "")), reverse=True)


def _is_return_row(row: dict) -> bool:
    order_type = _normalize_text(_first_value(row, ["order_type"]))
    return "售后" in order_type or "退货" in order_type or not _is_blank_value(_first_value(row, ["after_sale_reason", "after_sale_date"]))


def _product_trend(rows: list[dict]) -> list[dict]:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        buckets[_period_key(row, "month")].append(row)

    trend = []
    for period in sorted(buckets.keys()):
        bucket_rows = buckets[period]
        summary = _summary_payload(bucket_rows)
        trend.append(
            {
                "period": period,
                "total_count": summary["total"],
                "positive_count": summary["positive_count"],
                "neutral_count": summary["neutral_count"],
                "negative_count": summary["negative_count"],
                "return_count": sum(1 for row in bucket_rows if _is_return_row(row)),
            }
        )
    return trend


def _period_key(row: dict, granularity: str) -> str:
    parsed = _parse_date(_first_value(row, ["data_date", "order_date", "created_at"]))
    if parsed is None:
        return "unknown"

    if granularity == "year":
        return f"{parsed.year:04d}"
    if granularity == "month":
        return f"{parsed.year:04d}-{parsed.month:02d}"
    if granularity == "quarter":
        quarter = ((parsed.month - 1) // 3) + 1
        return f"{parsed.year:04d}-Q{quarter}"
    if granularity == "week":
        iso_year, iso_week, _ = parsed.isocalendar()
        return f"{iso_year:04d}-W{iso_week:02d}"
    return parsed.isoformat()


def _sentiment_bucket(row: dict) -> str:
    if _is_after_sale_row(row):
        return "negative"
    value = _normalize_text(_first_value(row, ["ai_eval_type", "ai_sentiment", "sentiment_label", "sentiment"])).lower()
    if value in {"positive", "pos", "积极", "正向", "正面", "好评"}:
        return "positive"
    if value in {"negative", "neg", "消极", "负向", "负面", "差评"}:
        return "negative"
    return "neutral"


@router.get("/filter-options")
def get_filter_options(task_id: str | None = None, db: Session = Depends(get_db)):
    rows = _load_cleaned_rows(db, task_id)

    def values(keys: list[str]) -> list[str]:
        return sorted(
            {
                _normalize_text(_first_value(row, keys))
                for row in rows
                if _normalize_text(_first_value(row, keys))
            }
        )

    dates = [
        parsed.isoformat()
        for parsed in (_parse_date(_first_value(row, ["data_date", "order_date", "created_at"])) for row in rows)
        if parsed is not None
    ]
    date_min = min(dates) if dates else None
    date_max = max(dates) if dates else None

    payload = {
        "regions": values(["region"]),
        "channels": values(["channel", "order_channel"]),
        "business_types": values(["business_type", "merchant_type"]),
        "stores": values(["store_name", "shop_name"]),
        "store_names": values(["store_name", "shop_name"]),
        "member_levels": values(["member_level"]),
        "sentiments": values(["ai_eval_type", "ai_sentiment", "sentiment_label", "sentiment"]),
        "category_level_1": values(["ai_cat_level1", "category_level_1", "cat_level1"]),
        "category_level_2": values(["ai_cat_level2", "category_level_2", "cat_level2"]),
        "category_level_3": values(["ai_cat_level3", "category_level_3", "cat_level3"]),
        "date_range": {"min": date_min, "max": date_max},
    }

    payload["options"] = {
        key: [{"label": item, "value": item} for item in value]
        if isinstance(value, list)
        else value
        for key, value in payload.items()
        if key != "options"
    }
    return payload


@router.get("/summary")
@router.get("/overview")
def get_dashboard_summary(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    keyword: str | None = None,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
    )
    return _summary_payload(rows)


@router.get("/structure")
def get_dashboard_structure(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    keyword: str | None = None,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
    )
    return _structure_payload(rows)


@router.get("/trend")
@router.get("/sentiment-trend")
def get_sentiment_trend(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    keyword: str | None = None,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
    )

    buckets = defaultdict(lambda: {"date": "", "positive": 0, "neutral": 0, "negative": 0, "total": 0})
    for row in rows:
        parsed = _parse_date(_first_value(row, ["data_date", "order_date", "created_at"]))
        key = parsed.isoformat() if parsed else "unknown"
        bucket = buckets[key]
        bucket["date"] = key
        bucket["total"] += 1
        sentiment_bucket = _sentiment_bucket(row)
        if sentiment_bucket == "positive":
            bucket["positive"] += 1
        elif sentiment_bucket == "negative":
            bucket["negative"] += 1
        else:
            bucket["neutral"] += 1

    items = [buckets[key] for key in sorted(buckets.keys())]
    return {"items": items, "series": items}


@router.get("/channel-distribution")
def get_channel_distribution(task_id: str | None = None, db: Session = Depends(get_db)):
    rows = _load_cleaned_rows(db, task_id)
    counter = Counter(_normalize_text(_first_value(row, ["channel", "order_channel"])) for row in rows)
    return {"items": _counter_items(counter), "series": _counter_items(counter)}


@router.get("/region-distribution")
def get_region_distribution(task_id: str | None = None, db: Session = Depends(get_db)):
    rows = _load_cleaned_rows(db, task_id)
    counter = Counter(_normalize_text(_first_value(row, ["region"])) for row in rows)
    return {"items": _counter_items(counter), "series": _counter_items(counter)}


@router.get("/category-distribution")
def get_category_distribution(task_id: str | None = None, db: Session = Depends(get_db)):
    rows = _load_cleaned_rows(db, task_id)
    counter = Counter(_ai_category_value(row, 1) for row in rows)
    return {"items": _counter_items(counter), "series": _counter_items(counter)}


@router.get("/issue-topn")
def get_issue_topn(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    keyword: str | None = None,
    limit: int = 10,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
    )
    counter = Counter(_ai_category_value(row, 2) or _ai_category_value(row, 1) for row in rows)
    items = _counter_items(counter, limit=limit)
    return {"items": items, "series": items}


@router.get("/drilldown/{drilldown_name}")
def get_dashboard_drilldown(drilldown_name: str, task_id: str | None = None, db: Session = Depends(get_db)):
    rows = _load_cleaned_rows(db, task_id)

    if drilldown_name == "nps-segment":
        promoter = 0
        passive = 0
        detractor = 0
        for row in rows:
            sentiment_bucket = _sentiment_bucket(row)
            if sentiment_bucket == "positive":
                promoter += 1
            elif sentiment_bucket == "negative":
                detractor += 1
            else:
                passive += 1

        items = [
            {"name": "promoter", "label": "推荐者", "value": promoter},
            {"name": "passive", "label": "中立者", "value": passive},
            {"name": "detractor", "label": "贬损者", "value": detractor},
        ]
        total = promoter + passive + detractor
        nps = round(((promoter - detractor) / total) * 100, 2) if total else 0
        return {"name": drilldown_name, "items": items, "nps": nps, "total": total}

    if drilldown_name == "sentiment":
        summary = _summary_payload(rows)
        items = [
            {"name": "positive", "label": "正向", "value": summary["positive_count"]},
            {"name": "neutral", "label": "中性", "value": summary["neutral_count"]},
            {"name": "negative", "label": "负向", "value": summary["negative_count"]},
        ]
        return {"name": drilldown_name, "items": items, "total": summary["total"]}

    channel_counter = Counter(_normalize_text(_first_value(row, ["channel", "order_channel"])) for row in rows)
    items = _counter_items(channel_counter, limit=20)
    return {"name": drilldown_name, "items": items, "total": len(rows)}


def _sentiment_detail_payload(rows: list[dict], target: str, limit: int = 80) -> dict:
    target_map = {
        "positive": {"label": "正向"},
        "neutral": {"label": "中性"},
        "negative": {"label": "负向"},
    }
    spec = target_map[target]
    filtered = []
    for row in rows:
        if _sentiment_bucket(row) == target:
            filtered.append(row)

    by_channel = Counter(_normalize_text(_first_value(row, ["channel", "order_channel"])) for row in filtered)
    by_region = Counter(_normalize_text(_first_value(row, ["region"])) for row in filtered)
    by_store = Counter(_normalize_text(_first_value(row, ["store_name", "shop_name"])) for row in filtered)

    sample_rows = filtered[:limit]

    return {
        "name": target,
        "label": spec["label"],
        "count": len(filtered),
        "total": len(filtered),
        "channel_distribution": _counter_items(by_channel),
        "region_distribution": _counter_items(by_region),
        "store_distribution": _counter_items(by_store, limit=10),
        "items": [_compact_record(row) for row in sample_rows],
        "records": [_compact_record(row) for row in sample_rows],
    }


@router.get("/positive")
def get_positive_dashboard(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    keyword: str | None = None,
    limit: int = 80,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        keyword=keyword,
    )
    return _sentiment_detail_payload(rows, "positive", limit=limit)


@router.get("/neutral")
def get_neutral_dashboard(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    keyword: str | None = None,
    limit: int = 80,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        keyword=keyword,
    )
    return _sentiment_detail_payload(rows, "neutral", limit=limit)


@router.get("/negative")
def get_negative_dashboard(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    keyword: str | None = None,
    limit: int = 80,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        keyword=keyword,
    )
    return _sentiment_detail_payload(rows, "negative", limit=limit)


@router.get("/product-ranking")
def get_product_ranking(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    order_type: str | None = None,
    keyword: str | None = None,
    limit: int = 20,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
        order_type=order_type,
    )
    return _ranking_payload(
        rows,
        ["product_name", "product_barcode", "prod_cat_sml_name", "prod_cat_mid_name"],
        limit=limit,
        name="product-ranking",
    )


@router.get("/product-detail")
def get_product_detail(
    product_name: str,
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    order_type: str | None = None,
    limit: int = 120,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        order_type=order_type,
    )
    product_rows = [
        row
        for row in rows
        if _normalize_text(_first_value(row, ["product_name", "product_barcode", "prod_cat_sml_name", "prod_cat_mid_name"])) == _normalize_text(product_name)
        or _normalize_text(product_name) in json.dumps(row, ensure_ascii=False)
    ]
    summary = _summary_payload(product_rows)
    merged_records = _merge_duplicate_records(product_rows)
    repeated_groups = [item for item in merged_records if int(item.get("repeat_count") or 0) > 1]
    return_count = sum(1 for row in product_rows if _is_return_row(row))
    metrics = {
        "total_count": summary["total"],
        "positive_count": summary["positive_count"],
        "neutral_count": summary["neutral_count"],
        "negative_count": summary["negative_count"],
        "negative_rate": summary["negative_rate"],
        "return_count": return_count,
        "repeat_group_count": len(repeated_groups),
        "repeat_item_count": sum(int(item.get("repeat_count") or 0) for item in repeated_groups),
        "affected_store_count": len({_normalize_text(_first_value(row, ["store_name", "shop_name"])) for row in product_rows if _normalize_text(_first_value(row, ["store_name", "shop_name"]))}),
        "affected_region_count": len({_normalize_text(_first_value(row, ["region"])) for row in product_rows if _normalize_text(_first_value(row, ["region"]))}),
        "after_sale_reason_count": len({_normalize_text(_first_value(row, ["after_sale_reason"])) for row in product_rows if _normalize_text(_first_value(row, ["after_sale_reason"]))}),
    }
    return {
        "product_name": product_name,
        "metrics": metrics,
        "summary": summary,
        "monthly_trend": _product_trend(product_rows),
        "sentiment_distribution": [
            {"name": "正向", "value": summary["positive_count"]},
            {"name": "中性", "value": summary["neutral_count"]},
            {"name": "负向", "value": summary["negative_count"]},
            {"name": "退货/售后", "value": return_count},
        ],
        "category_distribution": _counter_for_keys(product_rows, ["ai_cat_level1", "category_level_1", "cat_level1"], limit=10),
        "issue_distribution": _counter_for_keys(product_rows, ["ai_cat_level2", "category_level_2", "cat_level2", "after_sale_reason"], limit=10),
        "region_distribution": _counter_for_keys(product_rows, ["region"], limit=10),
        "channel_distribution": _counter_for_keys(product_rows, ["channel", "order_channel"], limit=10),
        "store_distribution": _counter_for_keys(product_rows, ["store_name", "shop_name"], limit=15),
        "repeated_complaints": repeated_groups[:limit],
        "merged_records": merged_records[:limit],
        "records": [_compact_record(row) for row in product_rows[:limit]],
        "total": len(product_rows),
    }


@router.get("/analysis/trend")
def get_analysis_trend(
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    keyword: str | None = None,
    granularity: str = "month",
    metrics: list[str] | None = Query(None),
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
    )

    if not metrics:
        metrics = ["total_count", "positive_rate", "negative_rate", "nps"]

    buckets = defaultdict(list)
    for row in rows:
        buckets[_period_key(row, granularity)].append(row)

    items = []
    for period in sorted(buckets.keys()):
        bucket_rows = buckets[period]
        summary = _summary_payload(bucket_rows)
        total = summary["total"]
        positive = summary["positive_count"]
        negative = summary["negative_count"]
        nps = round(((positive - negative) / total) * 100, 2) if total else 0

        item = {"period": period, "date": period}
        for metric in metrics:
            if metric == "total_count":
                item[metric] = total
            elif metric == "positive_rate":
                item[metric] = summary["positive_rate"]
            elif metric == "negative_rate":
                item[metric] = summary["negative_rate"]
            elif metric == "neutral_rate":
                item[metric] = summary["neutral_rate"]
            elif metric == "positive_count":
                item[metric] = positive
            elif metric == "negative_count":
                item[metric] = negative
            elif metric == "neutral_count":
                item[metric] = summary["neutral_count"]
            elif metric == "nps":
                item[metric] = nps
            else:
                item[metric] = None
        items.append(item)

    return {"granularity": granularity, "metrics": metrics, "items": items, "series": items}


@router.get("/analysis/{analysis_name}")
def get_analysis_generic(
    analysis_name: str,
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    keyword: str | None = None,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
    )

    if analysis_name in {"summary", "overview"}:
        return _summary_payload(rows)

    return {
        "name": analysis_name,
        "items": [],
        "series": [],
        "total": len(rows),
        "summary": _summary_payload(rows),
    }


@router.get("/{dashboard_name}")
def get_dashboard_generic(
    dashboard_name: str,
    task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    region: str | None = None,
    channel: str | None = None,
    channels: list[str] | None = Query(None),
    business_type: str | None = None,
    business_types: list[str] | None = Query(None),
    store_name: str | None = None,
    store_names: list[str] | None = Query(None),
    member_level: str | None = None,
    member_levels: list[str] | None = Query(None),
    sentiment: str | None = None,
    keyword: str | None = None,
    limit: int = 20,
    db: Session = Depends(get_db),
):
    rows = _load_dashboard_rows(
        db,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        region=region,
        channel=channel,
        channels=channels,
        business_type=business_type,
        business_types=business_types,
        store_name=store_name,
        store_names=store_names,
        member_level=member_level,
        member_levels=member_levels,
        sentiment=sentiment,
        keyword=keyword,
    )

    ranking_fields = {
        "store-ranking": ["store_name", "shop_name", "store_code"],
        "supplier-ranking": ["supplier_name", "supplier_code"],
        "channel-ranking": ["channel", "order_channel"],
        "member-level-ranking": ["member_level"],
        "business-type-ranking": ["business_type", "merchant_type"],
    }
    if dashboard_name in ranking_fields:
        return _ranking_payload(rows, ranking_fields[dashboard_name], limit=limit, name=dashboard_name)

    distribution_fields = {
        "member-level-distribution": ["member_level"],
        "business-type-distribution": ["business_type", "merchant_type"],
        "store-distribution": ["store_name", "shop_name"],
    }
    if dashboard_name in distribution_fields:
        return _ranking_payload(rows, distribution_fields[dashboard_name], limit=limit, name=dashboard_name)

    summary = _summary_payload(rows)
    return {
        "name": dashboard_name,
        "items": [],
        "series": [],
        "metrics": summary.get("metrics", []),
        "total": summary.get("total", 0),
        "summary": summary,
    }
