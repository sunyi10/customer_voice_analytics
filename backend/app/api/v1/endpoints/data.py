import importlib
import json
import os
import pkgutil
import re

from fastapi import APIRouter, Depends
from sqlalchemy import or_
from sqlalchemy.orm import Session

router = APIRouter(prefix="/data", tags=["data"])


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
SENTIMENT_LABELS = {
    "positive": "正向",
    "pos": "正向",
    "积极": "正向",
    "好评": "正向",
    "正向": "正向",
    "正面": "正向",
    "neutral": "中性",
    "中性": "中性",
    "negative": "负向",
    "neg": "负向",
    "消极": "负向",
    "差评": "负向",
    "负向": "负向",
    "负面": "负向",
}


def _jsonable(value):
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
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


def _is_after_sale_row(row: dict) -> bool:
    text = " ".join(
        str(row.get(key) or "")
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


def _normalize_sentiment_value(value) -> str:
    return SENTIMENT_LABELS.get(str(value or "").strip().lower(), str(value or "").strip() or "中性")


def _safe_float(value, default: float = 0.2) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _normalize_cleaned_row(row: dict) -> dict:
    normalized = dict(row)
    label = "负向" if _is_after_sale_row(normalized) else _normalize_sentiment_value(
        normalized.get("sentiment_label") or normalized.get("sentiment") or normalized.get("ai_sentiment") or normalized.get("ai_eval_type")
    )
    normalized["sentiment_label"] = label
    normalized["sentiment"] = {"正向": "positive", "中性": "neutral", "负向": "negative"}.get(label, label)
    normalized["ai_eval_type"] = label
    if label == "负向":
        normalized["sentiment_score"] = min(_safe_float(normalized.get("sentiment_score")), 0.35)
    return normalized


def _apply_filters(query, model, task_id: str | None, keyword: str, keyword_fields: list[str]):
    if task_id and hasattr(model, "task_id"):
        query = query.filter(getattr(model, "task_id") == task_id)

    if keyword:
        clauses = []
        for field_name in keyword_fields:
            if hasattr(model, field_name):
                clauses.append(getattr(model, field_name).contains(keyword))
        if clauses:
            query = query.filter(or_(*clauses))

    return query


def _empty_page(page: int, page_size: int) -> dict:
    return {"items": [], "total": 0, "page": page, "page_size": page_size}


def _result_path(task_id: str, kind: str) -> str:
    return os.path.join(os.getcwd(), "output", "import_results", f"{task_id}_{kind}.json")


def _load_result_rows(task_id: str | None, kind: str) -> list[dict]:
    if not task_id:
        return []
    path = _result_path(task_id, kind)
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        if isinstance(payload, list):
            rows = [dict(item) for item in payload if isinstance(item, dict)]
            return [_normalize_cleaned_row(row) for row in rows] if kind == "cleaned" else rows
    except Exception:
        return []
    return []


def _filter_rows(rows: list[dict], keyword: str) -> list[dict]:
    if not keyword:
        return rows
    keyword = str(keyword)
    filtered = []
    for row in rows:
        text = json.dumps(row, ensure_ascii=False)
        if keyword in text:
            filtered.append(row)
    return filtered


def _paginate_rows(rows: list[dict], page: int, page_size: int) -> dict:
    start = max(page - 1, 0) * page_size
    end = start + page_size
    return {
        "items": rows[start:end],
        "total": len(rows),
        "page": page,
        "page_size": page_size,
    }


@router.get("/raw")
def get_raw_data(
    task_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
    keyword: str = "",
    db: Session = Depends(get_db),
):
    cached_rows = _filter_rows(_load_result_rows(task_id, "raw"), keyword)
    if cached_rows:
        return _paginate_rows(cached_rows, page, page_size)

    model = _load_model("VocRawData")
    if model is None:
        return _empty_page(page, page_size)

    query = _apply_filters(db.query(model), model, task_id, keyword, ["content_text", "content", "source_id"])
    total = query.count()
    rows = query.offset(max(page - 1, 0) * page_size).limit(page_size).all()
    return {"items": [_serialize_row(row) for row in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/cleaned")
def get_cleaned_data(
    task_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
    keyword: str = "",
    db: Session = Depends(get_db),
):
    cached_rows = _filter_rows(_load_result_rows(task_id, "cleaned"), keyword)
    if cached_rows:
        return _paginate_rows(cached_rows, page, page_size)

    model = _load_model("VocCleanedData")
    if model is None:
        return _empty_page(page, page_size)

    query = _apply_filters(
        db.query(model),
        model,
        task_id,
        keyword,
        ["content_text", "content", "source_id", "keywords", "category_level_1", "category_level_2"],
    )
    total = query.count()
    rows = query.offset(max(page - 1, 0) * page_size).limit(page_size).all()
    return {"items": [_serialize_row(row) for row in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/sentiment-compare")
def get_sentiment_compare(task_id: str | None = None, db: Session = Depends(get_db)):
    cached_rows = _load_result_rows(task_id, "cleaned")
    if cached_rows:
        positive = 0
        neutral = 0
        negative = 0
        for row in cached_rows:
            value = _normalize_sentiment_value(row.get("sentiment_label") or row.get("sentiment") or row.get("ai_sentiment"))
            if value == "正向":
                positive += 1
            elif value == "负向":
                negative += 1
            else:
                neutral += 1

        return {
            "task_id": task_id,
            "positive": positive,
            "neutral": neutral,
            "negative": negative,
            "items": [
                {"label": "正向", "value": positive},
                {"label": "中性", "value": neutral},
                {"label": "负向", "value": negative},
            ],
        }

    model = _load_model("VocCleanedData")
    if model is None:
        return {
            "task_id": task_id,
            "positive": 0,
            "neutral": 0,
            "negative": 0,
            "items": [
                {"label": "正向", "value": 0},
                {"label": "中性", "value": 0},
                {"label": "负向", "value": 0},
            ],
        }

    query = db.query(model)
    if task_id and hasattr(model, "task_id"):
        query = query.filter(getattr(model, "task_id") == task_id)

    sentiment_field = None
    for name in ("sentiment", "sentiment_label", "ai_sentiment"):
        if hasattr(model, name):
            sentiment_field = name
            break

    positive = 0
    neutral = 0
    negative = 0

    for row in query.all():
        row_dict = _normalize_cleaned_row(_serialize_row(row))
        value = row_dict.get("sentiment_label") or _normalize_sentiment_value(getattr(row, sentiment_field, "") if sentiment_field else "")
        if value == "正向":
            positive += 1
        elif value == "负向":
            negative += 1
        else:
            neutral += 1

    return {
        "task_id": task_id,
        "positive": positive,
        "neutral": neutral,
        "negative": negative,
        "items": [
            {"label": "正向", "value": positive},
            {"label": "中性", "value": neutral},
            {"label": "负向", "value": negative},
        ],
    }
