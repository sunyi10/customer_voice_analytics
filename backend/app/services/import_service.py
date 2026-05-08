from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict
from uuid import uuid4

import pandas as pd
from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

try:
    import chardet
except ImportError:  # pragma: no cover
    chardet = None

try:
    from charset_normalizer import from_bytes
except ImportError:  # pragma: no cover
    from_bytes = None

from backend.app.core.config import TMP_DIR, UPLOAD_DIR
from backend.app.core.progress_store import progress_store
from backend.app.db.field_catalog import REQUIRED_FIELDS, SYSTEM_FIELDS
from backend.app.db.models import ImportTask
from backend.app.services.notification_service import push_notification

DATE_COLUMNS = ["顾客声音日期", "下单日期", "售后单日期", "处理日期", "最后操作时间"]
SYSTEM_DATE_COLUMNS = ["data_date", "order_date", "after_sale_date", "process_date", "last_operate_time"]


def _json_safe_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, pd.Timestamp):
        return "" if pd.isna(value) else value.isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    return value


def _json_safe_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in df.to_dict(orient="records"):
        records.append({str(key): _json_safe_value(value) for key, value in row.items()})
    return records


def _save_upload(file: UploadFile) -> Path:
    task_id = uuid4().hex
    extension = Path(file.filename or "upload.csv").suffix or ".csv"
    path = UPLOAD_DIR / f"{task_id}{extension}"
    content = file.file.read()
    path.write_bytes(content)
    file.file.seek(0)
    return path


def read_dataframe(file_path: Path) -> pd.DataFrame:
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        encoding = _detect_csv_encoding(file_path)
        df = pd.read_csv(file_path, encoding=encoding)
    elif suffix in {".xlsx", ".xls"}:
        df = pd.read_excel(file_path)
    else:
        raise ValueError("不支持的文件格式")
    df = _prepare_loaded_dataframe(df)
    _print_validation_report(df)
    return df


def _detect_csv_encoding(file_path: Path) -> str:
    with open(file_path, "rb") as f:
        sample = f.read(10000)
    if chardet is not None:
        result = chardet.detect(sample)
        return result.get("encoding") or "utf-8-sig"
    if from_bytes is not None:
        best = from_bytes(sample).best()
        if best and best.encoding:
            return best.encoding
    return "utf-8-sig"


def _prepare_loaded_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = df.columns.str.strip().str.replace("\n", "").str.replace("\r", "").str.replace(" ", "")
    for column in DATE_COLUMNS + SYSTEM_DATE_COLUMNS:
        if column in df.columns:
            df[column] = df[column].apply(convert_excel_date)
    return df


def convert_excel_date(val):
    if isinstance(val, (int, float)) and val > 40000:
        from datetime import datetime, timedelta

        return datetime(1899, 12, 30) + timedelta(days=int(val))
    return val


def _print_validation_report(df: pd.DataFrame) -> None:
    print("数据校验报告：")
    total_rows = len(df)
    for column in df.columns:
        null_count = int(df[column].isna().sum())
        null_rate = (null_count / total_rows * 100) if total_rows else 0
        print(f"{column}: 空值数={null_count}, 空值率={null_rate:.2f}%, 数据类型={df[column].dtype}")


def create_upload_task(db: Session, file: UploadFile) -> Dict[str, Any]:
    file_path = _save_upload(file)
    df = read_dataframe(file_path)
    task_id = uuid4().hex
    preview = _json_safe_records(df.head(5))
    columns_preview = [{"column": col, "dtype": str(dtype)} for col, dtype in zip(df.columns, df.dtypes)]
    task = ImportTask(
        id=task_id,
        filename=file.filename or file_path.name,
        file_path=str(file_path),
        total_rows=int(len(df)),
        status="uploaded",
        columns_preview_json=json.dumps(columns_preview, ensure_ascii=False),
        preview_rows_json=json.dumps(preview, ensure_ascii=False),
        progress=0,
        step_name="已上传",
        stats_json=json.dumps({"total_rows": int(len(df))}, ensure_ascii=False),
    )
    db.add(task)
    db.commit()
    progress_store.init_task(task_id)
    push_notification("success", "文件上传成功", f"{task.filename} 已上传，共 {len(df)} 行。", source="import")
    return {
        "task_id": task_id,
        "filename": task.filename,
        "total_rows": int(len(df)),
        "columns_preview": columns_preview,
        "preview_rows": preview,
    }


def confirm_mapping(db: Session, task_id: str, mapping: Dict[str, str]) -> Dict[str, Any]:
    task = db.get(ImportTask, task_id)
    if not task:
        raise ValueError("任务不存在")
    df = read_dataframe(Path(task.file_path))
    source_columns = set(df.columns.tolist())
    normalized_mapping: Dict[str, str] = {}
    for system_field, source_field in mapping.items():
        source_field = "" if source_field is None else str(source_field).strip()
        normalized_mapping[system_field] = source_field
        if system_field not in SYSTEM_FIELDS:
            raise ValueError(f"非法系统字段: {system_field}")
        if source_field and source_field not in source_columns:
            raise ValueError(f"源字段不存在: {source_field}")
    missing_required = [field for field in REQUIRED_FIELDS if not normalized_mapping.get(field)]
    if missing_required:
        raise ValueError(f"必填字段未映射: {missing_required}")
    task.mapping_json = json.dumps(normalized_mapping, ensure_ascii=False)
    task.status = "processing"
    task.progress = 1
    task.step_name = "等待清洗"
    task.updated_at = datetime.utcnow()
    db.commit()
    progress_store.update(task_id, status="processing", step=0, step_name="等待清洗", progress=1, stats={"mapped_fields": len(normalized_mapping)})
    push_notification("warning", "字段映射已确认", f"任务 {task_id[:8]} 已开始清洗。", source="import")
    return {"task_id": task_id, "status": "processing"}


def list_tasks(db: Session) -> list[dict[str, Any]]:
    rows = db.execute(select(ImportTask).order_by(ImportTask.created_at.desc())).scalars().all()
    results: list[dict[str, Any]] = []
    for task in rows:
        results.append(
            {
                "task_id": task.id,
                "filename": task.filename,
                "total_rows": task.total_rows,
                "status": task.status,
                "progress": task.progress,
                "step_name": task.step_name,
                "created_at": task.created_at.isoformat() if task.created_at else None,
                "updated_at": task.updated_at.isoformat() if task.updated_at else None,
                "stats": json.loads(task.stats_json) if task.stats_json else {},
            }
        )
    return results
