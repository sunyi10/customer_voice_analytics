from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.db.models import ImportTask, VocCleanedData
from backend.app.services.import_service import read_dataframe


def query_raw_data(db: Session, task_id: str | None, page: int = 1, page_size: int = 50, keyword: str | None = None) -> dict[str, Any]:
    task = None
    if task_id:
        task = db.get(ImportTask, task_id)
    if not task:
        task = db.execute(select(ImportTask).order_by(desc(ImportTask.created_at))).scalars().first()
    if not task:
        return {"items": [], "total": 0, "page": page, "page_size": page_size}
    df = read_dataframe(Path(task.file_path)).fillna("")
    if keyword:
        mask = df.astype(str).apply(lambda col: col.str.contains(keyword, case=False, na=False)).any(axis=1)
        df = df[mask]
    total = int(len(df))
    start = max((page - 1) * page_size, 0)
    end = start + page_size
    return {"items": df.iloc[start:end].to_dict(orient="records"), "total": total, "page": page, "page_size": page_size}


def query_cleaned_data(db: Session, task_id: str | None, page: int = 1, page_size: int = 50, keyword: str | None = None) -> dict[str, Any]:
    stmt = select(VocCleanedData)
    if task_id:
        stmt = stmt.where(VocCleanedData.import_task_id == task_id)
    if keyword:
        stmt = stmt.where(VocCleanedData.content_text.contains(keyword))
    rows = db.execute(stmt.order_by(desc(VocCleanedData.data_date)).offset((page - 1) * page_size).limit(page_size)).scalars().all()
    all_stmt = select(VocCleanedData)
    if task_id:
        all_stmt = all_stmt.where(VocCleanedData.import_task_id == task_id)
    if keyword:
        all_stmt = all_stmt.where(VocCleanedData.content_text.contains(keyword))
    total = len(db.execute(all_stmt).scalars().all())
    items = []
    for row in rows:
        items.append(
            {
                "id": row.id,
                "data_date": row.data_date.isoformat() if row.data_date else None,
                "channel": row.channel,
                "region": row.region,
                "store_name": row.store_name,
                "content_text": row.content_text,
                "eval_type": row.eval_type,
                "ai_eval_type": row.ai_eval_type,
                "ai_cat_level1": row.ai_cat_level1,
                "ai_cat_level2": row.ai_cat_level2,
                "ai_cat_level3": row.ai_cat_level3,
                "sentiment_score": row.sentiment_score,
                "keywords": json.loads(row.keywords) if row.keywords else [],
                "is_valid": row.is_valid,
                "is_duplicate": row.is_duplicate,
            }
        )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def sentiment_compare(db: Session, task_id: str | None = None) -> dict[str, Any]:
    stmt = select(VocCleanedData)
    if task_id:
        stmt = stmt.where(VocCleanedData.import_task_id == task_id)
    rows = db.execute(stmt).scalars().all()
    raw_counts: dict[str, int] = {}
    ai_counts: dict[str, int] = {}
    matched = 0
    total = 0
    for row in rows:
        total += 1
        raw_label = row.eval_type or "未标注"
        ai_label = row.ai_eval_type or "未标注"
        raw_counts[raw_label] = raw_counts.get(raw_label, 0) + 1
        ai_counts[ai_label] = ai_counts.get(ai_label, 0) + 1
        if raw_label == ai_label:
            matched += 1
    consistency_rate = round((matched / total) * 100, 2) if total else 0.0
    return {
        "raw_counts": raw_counts,
        "ai_counts": ai_counts,
        "matched": matched,
        "total": total,
        "consistency_rate": consistency_rate,
        "summary": f"一致率 {consistency_rate:.2f}%",
    }
