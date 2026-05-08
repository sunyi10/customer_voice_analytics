from __future__ import annotations

import csv
import textwrap
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from uuid import uuid4

import pandas as pd
from jinja2 import Template
from sqlalchemy.orm import Session

from backend.app.core.config import EXPORT_DIR
from backend.app.services.dashboard_service import load_filtered_frame
from backend.app.services.notification_service import push_notification
from backend.app.services.report_insight_service import get_task as get_insight_task
from backend.app.services.report_service import get_key_metrics, get_typical_reviews

try:  # pragma: no cover
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # pragma: no cover
    Image = None
    ImageDraw = None
    ImageFont = None

try:  # pragma: no cover
    from weasyprint import HTML
except Exception:  # pragma: no cover
    HTML = None


_LOCK = threading.Lock()
_TASKS: Dict[str, Dict[str, Any]] = {}
REPORT_EXPORT_DIR = EXPORT_DIR / "report_exports"
REPORT_EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def create_export_task(
    *,
    export_format: str,
    insight_task_id: Optional[str],
    start_date: Optional[date | str],
    end_date: Optional[date | str],
    channels: Optional[Iterable[str]],
    region: Optional[str],
    store_name: Optional[str],
    business_type: Optional[str],
    member_levels: Optional[Iterable[str]],
    ai_eval_type: Optional[str],
) -> str:
    task_id = uuid4().hex
    with _LOCK:
        _TASKS[task_id] = {
            "task_id": task_id,
            "status": "queued",
            "format": export_format,
            "progress": 0,
            "step_name": "排队中",
            "message": "等待导出任务开始",
            "download_url": None,
            "filename": None,
            "file_path": None,
            "created_at": datetime.utcnow().isoformat(),
            "updated_at": datetime.utcnow().isoformat(),
            "filters": {
                "start_date": str(start_date) if start_date else None,
                "end_date": str(end_date) if end_date else None,
                "channels": [str(v) for v in channels or []],
                "region": region,
                "store_name": store_name,
                "business_type": business_type,
                "member_levels": [str(v) for v in member_levels or []],
                "ai_eval_type": ai_eval_type,
                "insight_task_id": insight_task_id,
            },
        }
    push_notification("warning", "导出任务已启动", f"{export_format.upper()} 导出任务 {task_id[:8]} 已进入队列。", source="report")
    return task_id


def get_export_task(task_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        task = _TASKS.get(task_id)
        return dict(task) if task else None


def _update_task(task_id: str, **kwargs: Any) -> None:
    with _LOCK:
        task = _TASKS.get(task_id)
        if not task:
            return
        task.update(kwargs)
        task["updated_at"] = datetime.utcnow().isoformat()


def _build_context(db: Session, filters: Dict[str, Any], frame: pd.DataFrame) -> Dict[str, Any]:
    start = date.fromisoformat(filters["start_date"]) if filters.get("start_date") else None
    end = date.fromisoformat(filters["end_date"]) if filters.get("end_date") else None
    metrics = get_key_metrics(db, start, end, filters.get("channels"), filters.get("region"), filters.get("store_name"), filters.get("business_type"), filters.get("member_levels"), filters.get("ai_eval_type")).model_dump()["metrics"]
    reviews = get_typical_reviews(db, start, end, filters.get("channels"), filters.get("region"), filters.get("store_name"), filters.get("business_type"), filters.get("member_levels"), filters.get("ai_eval_type")).model_dump()
    insight_sections: List[Dict[str, Any]] = []
    insight_meta: Dict[str, Any] = {}
    if filters.get("insight_task_id"):
        insight = get_insight_task(filters["insight_task_id"])
        if insight and insight.get("status") == "completed":
            insight_sections = insight.get("sections", [])
            insight_meta = insight.get("meta", {})
    return {"title": "顾客声音分析报告", "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "metrics": metrics, "positive_reviews": reviews["positive_reviews"], "negative_reviews": reviews["negative_reviews"], "insight_sections": insight_sections, "insight_meta": insight_meta, "row_count": int(len(frame))}


def _build_html(context: Dict[str, Any]) -> str:
    template = Template(
        """
        <html><head><meta charset="utf-8"><style>
        body{font-family:"Microsoft YaHei",sans-serif;color:#111827;margin:24px}
        .card{display:inline-block;border:1px solid #e5e7eb;border-radius:12px;padding:12px;width:28%;margin:8px;vertical-align:top}
        .section{border:1px solid #e5e7eb;border-radius:12px;padding:12px;margin:10px 0}
        pre{white-space:pre-wrap;font-family:"Microsoft YaHei",sans-serif;line-height:1.7}
        </style></head><body>
        <h1>{{ title }}</h1>
        <div>生成时间：{{ generated_at }} | 样本量：{{ row_count }}</div>
        <h2>关键指标摘要</h2>
        {% for metric in metrics %}<div class="card"><div>{{ metric.label }}</div><div style="font-size:28px;font-weight:700">{{ metric.display_value }}</div><div>{{ metric.delta_text or '与上期持平' }}</div></div>{% endfor %}
        <h2>典型评论</h2>
        {% for review in positive_reviews %}<div class="section"><strong>正向评论</strong><pre>{{ review.content_text }}</pre></div>{% endfor %}
        {% for review in negative_reviews %}<div class="section"><strong>负向评论</strong><pre>{{ review.content_text }}</pre></div>{% endfor %}
        {% for section in insight_sections %}<div class="section"><h3>{{ section.title }}</h3><div>{{ section.summary }}</div><pre>{{ section.markdown }}</pre></div>{% endfor %}
        </body></html>
        """
    )
    return template.render(**context)


def _write_csv(file_path: Path, frame: pd.DataFrame) -> None:
    frame.to_csv(file_path, index=False, encoding="utf-8-sig", quoting=csv.QUOTE_MINIMAL)


def _write_pdf(file_path: Path, context: Dict[str, Any]) -> None:
    if HTML is None:
        raise RuntimeError("WeasyPrint 未安装，无法导出 PDF")
    HTML(string=_build_html(context)).write_pdf(str(file_path))


def _font(size: int):
    if ImageFont is None:  # pragma: no cover
        return None
    for path in ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]:
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def _draw_wrapped(draw, text: str, *, x: int, y: int, width: int, font, fill: str) -> int:
    max_chars = max(12, width // max((getattr(font, "size", 18) or 18), 12))
    line_height = int((getattr(font, "size", 18) or 18) * 1.6)
    current = y
    for paragraph in text.splitlines() or [""]:
        for line in textwrap.wrap(paragraph, width=max_chars) or [""]:
            draw.text((x, current), line, font=font, fill=fill)
            current += line_height
        current += 4
    return current


def _write_image(file_path: Path, context: Dict[str, Any]) -> None:
    if Image is None or ImageDraw is None:
        raise RuntimeError("Pillow 未安装，无法导出图片")
    image = Image.new("RGB", (1600, 6200), "#f8fafc")
    draw = ImageDraw.Draw(image)
    title_font, section_font, body_font, small_font = _font(38), _font(26), _font(18), _font(14)
    y = 40
    draw.text((50, y), context["title"], font=title_font, fill="#111827")
    y += 55
    draw.text((50, y), f"生成时间：{context['generated_at']} | 样本量：{context['row_count']}", font=small_font, fill="#6b7280")
    y += 35
    draw.text((50, y), "关键指标摘要", font=section_font, fill="#111827")
    y += 45
    positions = [50, 420, 790]
    for idx, metric in enumerate(context["metrics"][:6]):
        box_x = positions[idx % 3]
        box_y = y + (idx // 3) * 150
        draw.rounded_rectangle((box_x, box_y, box_x + 320, box_y + 120), radius=16, fill="#ffffff", outline="#e5e7eb")
        draw.text((box_x + 16, box_y + 12), metric["label"], font=small_font, fill="#6b7280")
        draw.text((box_x + 16, box_y + 44), metric["display_value"], font=section_font, fill="#111827")
        draw.text((box_x + 16, box_y + 84), metric.get("delta_text") or "与上期持平", font=small_font, fill="#374151")
    y += 320
    for title, reviews, color in [("正向 Top 3", context["positive_reviews"], "#16a34a"), ("负向 Top 3", context["negative_reviews"], "#dc2626")]:
        draw.text((50, y), title, font=section_font, fill=color)
        y += 40
        for review in reviews:
            draw.rounded_rectangle((50, y, 1550, y + 160), radius=16, fill="#ffffff", outline="#e5e7eb")
            draw.rectangle((50, y, 58, y + 160), fill=color)
            _draw_wrapped(draw, review.get("content_text", ""), x=75, y=y + 18, width=1400, font=body_font, fill="#111827")
            y += 180
    for section in context["insight_sections"]:
        draw.rounded_rectangle((50, y, 1550, y + 240), radius=16, fill="#ffffff", outline="#e5e7eb")
        draw.text((75, y + 12), section["title"], font=section_font, fill="#111827")
        y_cursor = _draw_wrapped(draw, section["summary"], x=75, y=y + 48, width=1420, font=body_font, fill="#374151")
        _draw_wrapped(draw, section["markdown"], x=75, y=y_cursor + 6, width=1420, font=small_font, fill="#111827")
        y += 260
    image.crop((0, 0, 1600, min(y + 30, 6200))).save(file_path, format="PNG")


def run_export_task(db: Session, task_id: str) -> None:
    task = get_export_task(task_id)
    if not task:
        return
    try:
        filters = task["filters"]
        export_format = task["format"].lower()
        _update_task(task_id, status="running", progress=20, step_name="加载数据", message="正在整理当前筛选范围数据")
        start = date.fromisoformat(filters["start_date"]) if filters.get("start_date") else None
        end = date.fromisoformat(filters["end_date"]) if filters.get("end_date") else None
        frame = load_filtered_frame(db, start, end, filters.get("channels"), filters.get("region"), filters.get("store_name"), filters.get("business_type"), filters.get("member_levels"), filters.get("ai_eval_type"))
        context = _build_context(db, filters, frame)
        suffix = {"pdf": ".pdf", "csv": ".csv", "image": ".png"}.get(export_format)
        if suffix is None:
            raise RuntimeError("不支持的导出格式")
        filename = f"voc_report_{task_id}{suffix}"
        file_path = REPORT_EXPORT_DIR / filename
        _update_task(task_id, progress=70, step_name="生成文件", message=f"正在生成 {export_format.upper()} 文件")
        if export_format == "pdf":
            _write_pdf(file_path, context)
        elif export_format == "csv":
            _write_csv(file_path, frame)
        else:
            _write_image(file_path, context)
        _update_task(task_id, status="completed", progress=100, step_name="完成", message="导出完成", filename=filename, file_path=str(file_path), download_url=f"/api/v1/report/download/{task_id}")
        push_notification("success", "报告导出完成", f"{export_format.upper()} 文件已生成，可立即下载。", source="report")
    except Exception as exc:  # pragma: no cover
        _update_task(task_id, status="failed", step_name="失败", message=str(exc))
        push_notification("error", "报告导出失败", str(exc), source="report")
