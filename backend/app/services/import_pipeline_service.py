from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import jieba
from sklearn.feature_extraction.text import TfidfVectorizer

from backend.app.core.import_task_store import merge_task_state
from backend.app.core.progress_store import progress_store
from backend.app.db.field_catalog import SYSTEM_FIELDS
from backend.app.db.models import ImportTask, VocCleanedData
from backend.app.db.session import SessionLocal
from backend.app.services.classification_rules import (
    SPECIAL_PHRASES as CLASSIFICATION_SPECIAL_PHRASES,
    classify_customer_voice,
)
from backend.app.services.import_service import read_dataframe
from backend.app.services.notification_service import push_notification
try:  # pragma: no cover
    from snownlp import SnowNLP
except Exception:  # pragma: no cover
    SnowNLP = None

from backend.app.services.text_ai_service import normalize_score, sentiment_score

TOTAL_STEPS = 8
RESULT_DIR = Path("output") / "import_results"
MERGE_SEPARATOR = "；"
ID_MERGE_MULTI_VALUE_FIELDS = {
    "source_id",
    "content_text",
    "eval_type",
    "cat_level1",
    "cat_level2",
    "cat_level3",
    "eval_tags",
    "eval_title",
    "content_status",
    "sale_order_no",
    "after_sale_reason",
    "after_sale_creator_id",
    "after_sale_creator_name",
    "after_sale_creator_dept",
    "product_barcode",
    "product_name",
    "biz_cat_mid_code",
    "biz_cat_mid_name",
    "biz_cat_sml_code",
    "biz_cat_sml_name",
    "prod_cat_mid_code",
    "prod_cat_mid_name",
    "prod_cat_sml_code",
    "prod_cat_sml_name",
    "supplier_code",
    "supplier_name",
    "process_status",
    "process_result",
    "last_operator",
    "shop_name",
    "merchant_type",
    "add_column",
    "validation_message",
}

STOP_WORDS = set(["的", "了", "是", "在", "我", "有", "和", "就", "不", "人", "都", "一", "一个", "上", "也", "很", "到", "说", "要", "去", "你们", "可以", "这个", "那个", "还", "会", "没", "被", "她", "他", "它", "我们", "他们", "什么", "怎么", "自己", "这", "那", "吗", "吧", "呢", "啊", "哦", "嗯", "呀"])
PRODUCT_KEYWORD_COLUMNS = [
    "product_name",
    "product_barcode",
    "biz_cat_mid_name",
    "biz_cat_sml_name",
    "prod_cat_mid_name",
    "prod_cat_sml_name",
    "supplier_name",
]
GENERIC_PRODUCT_KEYWORDS = {"商品", "产品", "货品", "品类", "品牌", "条码", "规格", "供应商", "sku", "SKU"}


def normalize_text(text):
    if pd.isna(text):
        return ""
    import re

    text = str(text).strip()
    text = re.sub(r"\s+", "", text)
    text = text.replace("，", ",").replace("。", ".").replace("！", "!").replace("？", "?")
    return text.lower()


def run_import_pipeline(task_id: str) -> None:
    db = SessionLocal()
    try:
        task = db.get(ImportTask, task_id)
        if task is None:
            raise ValueError(f"任务不存在: {task_id}")
        if not task.mapping_json:
            raise ValueError("任务缺少字段映射配置")

        mapping = json.loads(task.mapping_json)
        source_df = read_dataframe(Path(task.file_path))
        raw_df = _map_dataframe(source_df, mapping)
        raw_df["task_id"] = task_id
        raw_df["row_index"] = range(1, len(raw_df) + 1)

        invalid_count = _mark_validity(raw_df)
        _publish(db, task, 1, "数据校验", 12, stats={"raw_count": int(len(raw_df)), "invalid": invalid_count})

        deduped_df, merge_stats = _deduplicate_dataframe(raw_df)
        merged_rows = int(merge_stats.get("merged_rows", 0))
        _publish(
            db,
            task,
            2,
            "按ID合并",
            25,
            stats={
                "rule": "按ID合并多商品/多售后明细",
                "merged_rows": merged_rows,
                "merged_groups": int(merge_stats.get("merged_groups", 0)),
                "without_id_rows": int(merge_stats.get("without_id_rows", 0)),
                "deleted": 0,
                "remaining": int(len(deduped_df)),
            },
        )

        cleaned_df = deduped_df.drop(columns=["_dedup_key"], errors="ignore").copy()
        cleaned_df = cleaned_df.where(pd.notna(cleaned_df), "")
        cleaned_df["is_duplicate"] = False
        _publish(db, task, 3, "空值处理", 38, stats={"remaining": int(len(cleaned_df))})

        cleaned_df = _apply_ai_reclassification(cleaned_df)
        _publish(
            db,
            task,
            4,
            "AI 重新分类",
            55,
            stats={
                "classified": int(len(cleaned_df)),
                "ai_eval_type": cleaned_df["ai_eval_type"].value_counts(dropna=False).to_dict(),
                "ai_cat_level1": cleaned_df["ai_cat_level1"].value_counts(dropna=False).to_dict(),
                "ai_cat_level2": cleaned_df["ai_cat_level2"].value_counts(dropna=False).to_dict(),
                "ai_cat_level3": cleaned_df["ai_cat_level3"].value_counts(dropna=False).to_dict(),
            },
        )

        cleaned_records = _json_safe_records(cleaned_df)

        for row in cleaned_records:
            _apply_sentiment(row)
        _publish(db, task, 5, "情感标注", 70, stats={"labeled": len(cleaned_records)})

        cleaned_df = pd.DataFrame(cleaned_records)
        cleaned_df = _apply_keywords(cleaned_df)
        cleaned_records = _json_safe_records(cleaned_df)
        _publish(
            db,
            task,
            6,
            "关键词提取",
            84,
            stats={
                "keyword_rows": len(cleaned_records),
                "positive_keywords": cleaned_records[0].get("_keywords_positive", []) if cleaned_records else [],
                "negative_keywords": cleaned_records[0].get("_keywords_negative", []) if cleaned_records else [],
            },
        )

        cleaning_report = generate_cleaning_report(raw_df, cleaned_df, merge_stats)
        _publish(db, task, 8, "清洗报告", 96, stats=cleaning_report)

        raw_records = _json_safe_records(raw_df.drop(columns=["_dedup_key"], errors="ignore"))
        _save_results(task_id, raw_records, cleaned_records)
        _replace_db_rows(db, task_id, cleaned_records)
        _publish(db, task, 8, "清洗完成", 100, status="completed", stats=cleaning_report)
        push_notification("success", "清洗完成", f"任务 {task_id[:8]} 已完成，按ID合并明细 {merged_rows} 条，保留 {len(cleaned_records)} 条。", source="import")
    except Exception as exc:
        task = db.get(ImportTask, task_id)
        if task is not None:
            _publish(db, task, 99, "清洗失败", 100, status="failed", stats={}, error_message=str(exc))
        push_notification("error", "清洗失败", f"任务 {task_id[:8]} 失败：{exc}", source="import")
        raise
    finally:
        db.close()


def _map_dataframe(source_df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    data: dict[str, Any] = {}
    for field in SYSTEM_FIELDS:
        source_column = str(mapping.get(field) or "").strip()
        if source_column and source_column in source_df.columns:
            data[field] = source_df[source_column]
        else:
            data[field] = ""
    return pd.DataFrame(data)


def generate_cleaning_report(df_original, df_cleaned, merge_stats: dict[str, Any] | None = None):
    merge_stats = merge_stats or {}
    report = {
        "original_rows": len(df_original),
        "cleaned_rows": len(df_cleaned),
        "merge_rule": "按ID合并多商品/多售后明细",
        "merged_rows": int(merge_stats.get("merged_rows", max(0, len(df_original) - len(df_cleaned)))),
        "merged_groups": int(merge_stats.get("merged_groups", 0)),
        "without_id_rows": int(merge_stats.get("without_id_rows", 0)),
        "removed_duplicates": 0,
        "eval_type_distribution": df_cleaned["ai_eval_type"].value_counts().to_dict() if "ai_eval_type" in df_cleaned.columns else {},
        "cat_level1_distribution": df_cleaned["ai_cat_level1"].value_counts().to_dict() if "ai_cat_level1" in df_cleaned.columns else {},
        "cat_level2_distribution": df_cleaned["ai_cat_level2"].value_counts().to_dict() if "ai_cat_level2" in df_cleaned.columns else {},
        "cat_level3_distribution": df_cleaned["ai_cat_level3"].value_counts().to_dict() if "ai_cat_level3" in df_cleaned.columns else {},
        "sentiment_distribution": df_cleaned["sentiment_label"].value_counts().to_dict() if "sentiment_label" in df_cleaned.columns else {},
        "null_content_count": int(df_cleaned["content_text"].isna().sum()) if "content_text" in df_cleaned.columns else 0,
        "avg_confidence": round(float(pd.to_numeric(df_cleaned["_sentiment_score"], errors="coerce").mean()), 3) if "_sentiment_score" in df_cleaned.columns and not df_cleaned.empty else 0.0,
    }
    return report


def _mark_validity(df: pd.DataFrame) -> int:
    required = ["data_date", "channel", "region", "store_name", "content_text"]
    missing_mask = pd.Series(False, index=df.index)
    messages = []
    for _, row in df.iterrows():
        missing = [field for field in required if _clean_text(row.get(field)) == ""]
        messages.append("" if not missing else "缺少必填字段：" + "、".join(missing))
        if missing:
            missing_mask.loc[row.name] = True
    df["is_valid"] = ~missing_mask
    df["validation_message"] = messages
    return int(missing_mask.sum())


def _deduplicate_dataframe(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    working = df.copy()
    if "id" not in working.columns:
        working["id"] = ""
    if "row_index" not in working.columns:
        working["row_index"] = range(1, len(working) + 1)

    normalized_ids = working["id"].apply(_clean_text)
    without_id_rows = int((normalized_ids == "").sum())
    working["_dedup_key"] = [
        f"id:{value}" if value else f"row:{row_index}"
        for value, row_index in zip(normalized_ids, working["row_index"], strict=False)
    ]

    group_sizes = working.groupby("_dedup_key", sort=False).size()
    merged_rows = int((group_sizes - 1).clip(lower=0).sum())
    merged_groups = int((group_sizes > 1).sum())

    merged_records = [_merge_id_group(group) for _, group in working.groupby("_dedup_key", sort=False)]
    merged = pd.DataFrame(merged_records, columns=working.columns)
    if not merged.empty:
        _mark_validity(merged)

    return merged, {
        "merged_rows": merged_rows,
        "merged_groups": merged_groups,
        "without_id_rows": without_id_rows,
    }


def _merge_id_group(group: pd.DataFrame) -> dict[str, Any]:
    if len(group) == 1:
        return group.iloc[0].to_dict()

    merged: dict[str, Any] = {}
    for column in group.columns:
        values = group[column].tolist()
        if column in {"_dedup_key", "row_index"}:
            merged[column] = _first_non_empty(values)
        elif column == "is_valid":
            merged[column] = any(_truthy(value) for value in values)
        elif column in ID_MERGE_MULTI_VALUE_FIELDS:
            merged[column] = _join_unique(values)
        else:
            merged[column] = _first_non_empty(values)
    return merged


def _join_unique(values: list[Any]) -> str:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _clean_text(value)
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return MERGE_SEPARATOR.join(result)


def _first_non_empty(values: list[Any]) -> Any:
    for value in values:
        if _clean_text(value):
            return value
    return ""


def _truthy(value: Any) -> bool:
    text = _clean_text(value).lower()
    return text not in {"", "0", "false", "none", "nan", "null", "否"}


def preprocess_negation(text):
    text = str(text)
    for phrase, sentiment in CLASSIFICATION_SPECIAL_PHRASES.items():
        if phrase in text:
            return sentiment
    return None


def enhanced_sentiment(text):
    special = preprocess_negation(text)
    if special == "NEG":
        return 0.2
    if special == "POS":
        return 0.8

    if SnowNLP is None:
        return 0.5
    try:
        score = SnowNLP(str(text)).sentiments
    except Exception:
        score = 0.5
    return score


def final_sentiment_label(row):
    score = row["_sentiment_score"]
    text_len = len(str(row.get("content_text", "")))

    if text_len < 10 and pd.notna(row.get("score")):
        try:
            numeric_score = float(row["score"])
        except (TypeError, ValueError):
            numeric_score = None
        if numeric_score is not None:
            if numeric_score >= 4:
                score = min(1.0, score + 0.2)
            elif numeric_score <= 2:
                score = max(0.0, score - 0.2)

    if score > 0.55:
        return "正面"
    if score < 0.45:
        return "负面"
    return "中性"


def extract_keywords(texts, top_n=10, exclude_words: set[str] | None = None):
    exclude_words = {_clean_keyword_token(word) for word in (exclude_words or set()) if _clean_keyword_token(word)}

    def tokenize(text):
        words = jieba.cut(str(text))
        tokens = []
        for word in words:
            token = _clean_keyword_token(word)
            if len(token) < 2 or token in STOP_WORDS or token in exclude_words:
                continue
            if any(excluded and (token == excluded or token in excluded or excluded in token) for excluded in exclude_words):
                continue
            tokens.append(token)
        return " ".join(tokens)

    filtered_texts = [tokenize(t) for t in texts if pd.notna(t) and len(str(t)) > 2]

    if not filtered_texts:
        return []

    vectorizer = TfidfVectorizer(max_features=top_n)
    try:
        vectorizer.fit(filtered_texts)
        return vectorizer.get_feature_names_out().tolist()
    except Exception:
        return []


def _apply_ai_reclassification(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["_sentiment_score"] = df["content_text"].apply(enhanced_sentiment)
    classified = df.apply(classify_customer_voice, axis=1, result_type="expand")
    classified.columns = ["ai_eval_type", "ai_cat_level1", "ai_cat_level2", "ai_cat_level3"]
    df[["ai_eval_type", "ai_cat_level1", "ai_cat_level2", "ai_cat_level3"]] = classified
    df["category_level_1"] = df["ai_cat_level1"]
    df["category_level_2"] = df["ai_cat_level2"]
    df["category_level_3"] = df["ai_cat_level3"]
    df["cat_level1"] = df["ai_cat_level1"]
    df["cat_level2"] = df["ai_cat_level2"]
    df["cat_level3"] = df["ai_cat_level3"]

    print("=== ai_eval_type 分布 ===")
    print(df["ai_eval_type"].value_counts())
    print("=== ai_cat_level1 分布 ===")
    print(df["ai_cat_level1"].value_counts())
    print("=== ai_cat_level2 分布（非空）===")
    print(df["ai_cat_level2"].value_counts())
    print("=== ai_cat_level3 分布（非空）===")
    print(df["ai_cat_level3"].value_counts())

    return df


def _apply_sentiment(row: dict[str, Any]) -> None:
    score = _safe_float(row.get("_sentiment_score"))
    if score is None:
        score = enhanced_sentiment(row.get("content_text"))
    label = final_sentiment_label(row)
    row["sentiment_score"] = score
    row["sentiment_label"] = label
    row["sentiment"] = {"正面": "positive", "中性": "neutral", "负面": "negative"}.get(label, "neutral")


def _apply_keywords(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    exclude_words = _product_keyword_exclusions(df)
    pos_texts = df[df["sentiment_label"] == "正面"]["content_text"].tolist()
    neg_texts = df[df["sentiment_label"] == "负面"]["content_text"].tolist()
    all_texts = df["content_text"].tolist()

    positive_keywords = extract_keywords(pos_texts, exclude_words=exclude_words)
    negative_keywords = extract_keywords(neg_texts, exclude_words=exclude_words)
    all_keywords = extract_keywords(all_texts, exclude_words=exclude_words)

    df["_keywords_positive"] = [positive_keywords] * len(df)
    df["_keywords_negative"] = [negative_keywords] * len(df)
    df["_keywords_all"] = [all_keywords] * len(df)
    df["keywords"] = df["content_text"].apply(lambda t: extract_keywords([t], exclude_words=exclude_words) if pd.notna(t) else [])
    return df


def _clean_keyword_token(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def _product_keyword_exclusions(df: pd.DataFrame) -> set[str]:
    exclusions = {_clean_keyword_token(item) for item in GENERIC_PRODUCT_KEYWORDS}
    for column in PRODUCT_KEYWORD_COLUMNS:
        if column not in df.columns:
            continue
        for value in df[column].dropna().astype(str):
            for part in re.split(r"[；;、,，/\\|\\s]+", value):
                token = _clean_keyword_token(part)
                if len(token) >= 2:
                    exclusions.add(token)
    return exclusions


def _is_after_sale(row: dict[str, Any]) -> bool:
    text = " ".join(_clean_text(row.get(key)) for key in ("data_source", "order_type", "after_sale_reason", "content_status", "content_text", "eval_type"))
    return bool(re.search(r"订单售后|售后订单|售后|退货|退款|退换货|退[0-9一二三四五六七八九十百千万.%￥元]|虹包|赔付|补偿|质量问题|坏损|坏了|坏掉|变质|异物|催处理|要求处理|上门取回", text))


def _replace_db_rows(db, task_id: str, rows: list[dict[str, Any]]) -> None:
    db.query(VocCleanedData).filter(VocCleanedData.import_task_id == task_id).delete(synchronize_session=False)
    db.flush()
    objects = [_to_model(row, task_id) for row in rows]
    if objects:
        db.bulk_save_objects(objects)
    db.commit()


def _to_model(row: dict[str, Any], task_id: str) -> VocCleanedData:
    return VocCleanedData(
        id=_generated_id(task_id, row.get("row_index")),
        data_date=_parse_date(row.get("data_date")),
        data_source=_clean_text(row.get("data_source")),
        channel=_clean_text(row.get("channel")),
        region=_clean_text(row.get("region")),
        store_code=_clean_text(row.get("store_code")),
        store_name=_clean_text(row.get("store_name")),
        business_type=_clean_text(row.get("business_type")),
        member_level=_clean_text(row.get("member_level")),
        source_id=_clean_text(row.get("source_id") or row.get("id")),
        content_text=_clean_text(row.get("content_text")),
        eval_type=_clean_text(row.get("eval_type")),
        cat_level1=_clean_text(row.get("ai_cat_level1") or row.get("cat_level1") or row.get("category_level_1")),
        cat_level2=_clean_text(row.get("ai_cat_level2") or row.get("cat_level2") or row.get("category_level_2")),
        cat_level3=_clean_text(row.get("ai_cat_level3") or row.get("cat_level3") or row.get("category_level_3")),
        eval_tags=_clean_text(row.get("eval_tags")),
        eval_title=_clean_text(row.get("eval_title")),
        score=_safe_float(row.get("score")),
        content_status=_clean_text(row.get("content_status")),
        sale_order_no=_clean_text(row.get("sale_order_no")),
        order_type=_clean_text(row.get("order_type")),
        order_channel=_clean_text(row.get("order_channel")),
        order_date=_parse_date(row.get("order_date")),
        after_sale_date=_parse_date(row.get("after_sale_date")),
        after_sale_reason=_clean_text(row.get("after_sale_reason")),
        after_sale_creator_id=_clean_text(row.get("after_sale_creator_id")),
        after_sale_creator_name=_clean_text(row.get("after_sale_creator_name")),
        after_sale_creator_dept=_clean_text(row.get("after_sale_creator_dept")),
        product_barcode=_clean_text(row.get("product_barcode")),
        product_name=_clean_text(row.get("product_name")),
        biz_cat_mid_code=_clean_text(row.get("biz_cat_mid_code")),
        biz_cat_mid_name=_clean_text(row.get("biz_cat_mid_name")),
        biz_cat_sml_code=_clean_text(row.get("biz_cat_sml_code")),
        biz_cat_sml_name=_clean_text(row.get("biz_cat_sml_name")),
        prod_cat_mid_code=_clean_text(row.get("prod_cat_mid_code")),
        prod_cat_mid_name=_clean_text(row.get("prod_cat_mid_name")),
        prod_cat_sml_code=_clean_text(row.get("prod_cat_sml_code")),
        prod_cat_sml_name=_clean_text(row.get("prod_cat_sml_name")),
        supplier_code=_clean_text(row.get("supplier_code")),
        supplier_name=_clean_text(row.get("supplier_name")),
        process_status=_clean_text(row.get("process_status")),
        process_result=_clean_text(row.get("process_result")),
        process_date=_parse_date(row.get("process_date")),
        last_operator=_clean_text(row.get("last_operator")),
        last_operate_time=_parse_datetime(row.get("last_operate_time")),
        shop_name=_clean_text(row.get("shop_name")),
        merchant_type=_clean_text(row.get("merchant_type")),
        add_column=_clean_text(row.get("add_column")),
        ai_eval_type=_clean_text(row.get("ai_eval_type")),
        ai_cat_level1=_clean_text(row.get("ai_cat_level1")),
        ai_cat_level2=_clean_text(row.get("ai_cat_level2")),
        ai_cat_level3=_clean_text(row.get("ai_cat_level3")),
        sentiment_score=_safe_float(row.get("sentiment_score")),
        sentiment_label=_clean_text(row.get("sentiment_label")),
        keywords=_clean_text(row.get("keywords")),
        freshness_score=None,
        response_hours=None,
        is_valid=bool(row.get("is_valid", True)),
        is_duplicate=False,
        validation_message=_clean_text(row.get("validation_message")),
        import_task_id=task_id,
    )


def _save_results(task_id: str, raw_records: list[dict[str, Any]], cleaned_records: list[dict[str, Any]]) -> None:
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    (RESULT_DIR / f"{task_id}_raw.json").write_text(json.dumps(raw_records, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (RESULT_DIR / f"{task_id}_cleaned.json").write_text(json.dumps(cleaned_records, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _publish(db, task: ImportTask, step: int, step_name: str, progress: int, status: str = "processing", stats: dict[str, Any] | None = None, error_message: str = "") -> None:
    payload = {
        "task_id": task.id,
        "status": status,
        "progress": progress,
        "step": step,
        "total_steps": TOTAL_STEPS,
        "step_name": step_name,
        "stats": stats or {},
        "error_message": error_message,
        "message": error_message,
        "updated_at": datetime.utcnow().isoformat(),
    }
    task.status = status
    task.progress = progress
    task.step_name = step_name
    task.stats_json = json.dumps(stats or {}, ensure_ascii=False)
    task.error_message = error_message
    task.updated_at = datetime.utcnow()
    db.commit()
    merge_task_state(task.id, payload)
    progress_store.update(task.id, payload)


def _json_safe_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return [{str(key): _json_safe_value(value) for key, value in row.items()} for row in df.to_dict(orient="records")]


def _json_safe_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, pd.Timestamp):
        return "" if pd.isna(value) else value.isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


def _clean_text(value: Any) -> str:
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    text = "" if value is None else str(_json_safe_value(value)).strip()
    return "" if text in {"\\N", "nan", "NaN", "None", "null"} else text


def _safe_float(value: Any) -> float | None:
    text = _clean_text(value)
    if not text:
        return None
    try:
        return float(text)
    except Exception:
        return None


def _parse_date(value: Any):
    text = _clean_text(value)
    if not text:
        return None
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.date()


def _parse_datetime(value: Any):
    text = _clean_text(value)
    if not text:
        return None
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.to_pydatetime()


def _generated_id(task_id: str, row_index: Any) -> int:
    prefix = int(re.sub(r"[^0-9a-fA-F]", "", task_id)[:8] or "1", 16) % 1_000_000_000
    try:
        index = int(row_index)
    except Exception:
        index = 0
    return prefix * 100_000 + index
