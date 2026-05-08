from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ReportMetricCard(BaseModel):
    key: str
    label: str
    value: float
    display_value: str
    delta_value: Optional[float] = None
    delta_text: Optional[str] = None
    direction: str = "flat"
    accent: str = "blue"


class KeyMetricsResponse(BaseModel):
    metrics: List[ReportMetricCard]
    realtime: Dict[str, Any] = Field(default_factory=dict)


class TypicalReviewItem(BaseModel):
    review_id: int
    content_text: str
    store_name: Optional[str] = None
    channel: Optional[str] = None
    data_date: Optional[date] = None
    sentiment_score: Optional[float] = None
    score: Optional[float] = None
    ai_eval_type: Optional[str] = None
    category_path: Optional[str] = None
    ai_confidence: Optional[float] = None
    suggested_department: Optional[str] = None
    similar_review_count: int = 0


class TypicalReviewsResponse(BaseModel):
    positive_reviews: List[TypicalReviewItem]
    negative_reviews: List[TypicalReviewItem]


class InsightSection(BaseModel):
    key: str
    title: str
    summary: str
    markdown: str
    highlights: List[str] = Field(default_factory=list)
    score: Optional[float] = None
    level: Optional[str] = None
    recommendations: Optional[List[Dict[str, Any]]] = None


class InsightTaskResponse(BaseModel):
    task_id: str
    status: str
    message: Optional[str] = None


class InsightDetailResponse(BaseModel):
    task_id: str
    status: str
    generated_at: Optional[str] = None
    meta: Dict[str, Any] = Field(default_factory=dict)
    sections: List[InsightSection] = Field(default_factory=list)


class ExportTaskResponse(BaseModel):
    task_id: str
    status: str
    format: str
    message: Optional[str] = None


class ExportStatusResponse(BaseModel):
    task_id: str
    status: str
    format: str
    progress: int
    step_name: str
    message: Optional[str] = None
    download_url: Optional[str] = None
    filename: Optional[str] = None
