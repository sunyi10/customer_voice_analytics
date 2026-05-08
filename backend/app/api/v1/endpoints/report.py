from __future__ import annotations

import json
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from backend.app.db.session import SessionLocal, get_db
from backend.app.services.notification_service import list_recent_notifications, notification_stream, push_notification
from backend.app.services.report_export_service import create_export_task, get_export_task, run_export_task
from backend.app.services.report_insight_service import create_task as create_insight_task
from backend.app.services.report_insight_service import get_task as get_insight_task
from backend.app.services.report_insight_service import run_task as run_insight_task
from backend.app.services.report_service import get_key_metrics as build_key_metrics
from backend.app.services.report_service import get_typical_reviews as build_typical_reviews


router = APIRouter(prefix="/report", tags=["report"])


def _parse_date(value: str | date | None) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _dump_model(model: Any) -> dict[str, Any]:
    if hasattr(model, "model_dump"):
        return model.model_dump(mode="json")
    return json.loads(model.json())


def _run_with_session(target, task_id: str) -> None:
    def _worker() -> None:
        db = SessionLocal()
        try:
            target(db, task_id)
        finally:
            db.close()

    threading.Thread(target=_worker, daemon=True).start()


@router.get("/key-metrics")
def get_key_metrics(
    start_date: str | None = None,
    end_date: str | None = None,
    channels: list[str] | None = Query(None),
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: list[str] | None = Query(None),
    ai_eval_type: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    payload = build_key_metrics(
        db,
        _parse_date(start_date),
        _parse_date(end_date),
        channels,
        region,
        store_name,
        business_type,
        member_levels,
        ai_eval_type,
    )
    return _dump_model(payload)


@router.get("/typical-reviews")
def get_typical_reviews(
    start_date: str | None = None,
    end_date: str | None = None,
    channels: list[str] | None = Query(None),
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: list[str] | None = Query(None),
    ai_eval_type: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    payload = build_typical_reviews(
        db,
        _parse_date(start_date),
        _parse_date(end_date),
        channels,
        region,
        store_name,
        business_type,
        member_levels,
        ai_eval_type,
    )
    return _dump_model(payload)


@router.post("/generate-insights")
def generate_insights(
    payload: dict[str, Any] = Body(default_factory=dict),
    start_date: str | None = None,
    end_date: str | None = None,
    channels: list[str] | None = Query(None),
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: list[str] | None = Query(None),
    ai_eval_type: str | None = None,
) -> dict[str, Any]:
    filters = dict(payload or {})
    filters.update(
        {
            "start_date": start_date or filters.get("start_date"),
            "end_date": end_date or filters.get("end_date"),
            "channels": channels or filters.get("channels"),
            "region": region or filters.get("region"),
            "store_name": store_name or filters.get("store_name"),
            "business_type": business_type or filters.get("business_type"),
            "member_levels": member_levels or filters.get("member_levels"),
            "ai_eval_type": ai_eval_type or filters.get("ai_eval_type"),
        }
    )
    task_id = create_insight_task(**filters)
    _run_with_session(run_insight_task, task_id)
    return {"task_id": task_id, "status": "processing", "message": "洞察任务已启动，报告章节将由本地规则生成。"}


@router.get("/insights-progress")
def get_insights_progress(task_id: str = Query(...)) -> StreamingResponse:
    def event_stream():
        while True:
            task = get_insight_task(task_id)
            if task is None:
                payload = {"task_id": task_id, "status": "failed", "progress": 100, "step": 0, "step_name": "任务不存在"}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                return

            payload = {
                "task_id": task_id,
                "status": task.get("status"),
                "progress": task.get("progress", 0),
                "step": task.get("step", 0),
                "step_name": task.get("step_name", ""),
                "message": task.get("message", ""),
                "stats": task.get("stats", {}),
            }
            yield f"data: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
            if payload["status"] in {"completed", "failed"}:
                return
            time.sleep(0.5)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/insights-detail")
def get_insights_detail(task_id: str = Query(...)) -> dict[str, Any]:
    task = get_insight_task(task_id)
    if task is None:
        return {"task_id": task_id, "status": "failed", "meta": {}, "sections": []}
    return {
        "task_id": task_id,
        "status": task.get("status"),
        "generated_at": task.get("updated_at"),
        "meta": task.get("meta") or {},
        "sections": task.get("sections") or [],
    }


@router.post("/export")
def export_report(
    payload: dict[str, Any] = Body(default_factory=dict),
    format: str | None = None,
    export_type: str | None = None,
    insight_task_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    channels: list[str] | None = Query(None),
    region: str | None = None,
    store_name: str | None = None,
    business_type: str | None = None,
    member_levels: list[str] | None = Query(None),
    ai_eval_type: str | None = None,
) -> dict[str, Any]:
    filters = dict(payload or {})
    export_format = str(format or export_type or filters.get("format") or filters.get("export_type") or "pdf").lower()
    task_id = create_export_task(
        export_format=export_format,
        insight_task_id=insight_task_id or filters.get("insight_task_id"),
        start_date=start_date or filters.get("start_date"),
        end_date=end_date or filters.get("end_date"),
        channels=channels or filters.get("channels"),
        region=region or filters.get("region"),
        store_name=store_name or filters.get("store_name"),
        business_type=business_type or filters.get("business_type"),
        member_levels=member_levels or filters.get("member_levels"),
        ai_eval_type=ai_eval_type or filters.get("ai_eval_type"),
    )
    _run_with_session(run_export_task, task_id)
    return {"task_id": task_id, "status": "processing", "download_url": f"/api/v1/report/download/{task_id}"}


@router.get("/download/{task_id}")
def download_report(task_id: str, meta_only: bool = Query(False)) -> Any:
    task = get_export_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="导出任务不存在")
    if meta_only:
        return task
    if task.get("status") != "completed" or not task.get("file_path"):
        raise HTTPException(status_code=409, detail="导出任务尚未完成")
    file_path = Path(str(task["file_path"]))
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="导出文件不存在")
    return FileResponse(str(file_path), filename=task.get("filename") or file_path.name)


@router.get("/notifications/recent")
def get_recent_notifications(limit: int = Query(10, ge=1, le=50)) -> dict[str, Any]:
    items = list_recent_notifications(limit)
    return {"items": items, "total": len(items)}


@router.get("/notifications/stream")
def notifications_stream(last_id: int = Query(0, ge=0)) -> StreamingResponse:
    return StreamingResponse(notification_stream(last_id), media_type="text/event-stream")


@router.post("/notifications/publish")
def publish_notification(payload: dict[str, Any] = Body(default_factory=dict)) -> JSONResponse:
    item = push_notification(
        level=str(payload.get("level") or "info"),
        title=str(payload.get("title") or "系统通知"),
        message=str(payload.get("message") or ""),
        source=str(payload.get("source") or "report"),
    )
    return JSONResponse(item)
