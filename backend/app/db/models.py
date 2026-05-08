from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Date, DateTime, Float, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.session import Base


class VocCleanedData(Base):
    __tablename__ = "voc_cleaned_data"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    data_date: Mapped[Date | None] = mapped_column(Date, index=True)
    data_source: Mapped[str | None] = mapped_column(Text)
    channel: Mapped[str | None] = mapped_column(Text, index=True)
    region: Mapped[str | None] = mapped_column(Text, index=True)
    store_code: Mapped[str | None] = mapped_column(Text)
    store_name: Mapped[str | None] = mapped_column(Text, index=True)
    business_type: Mapped[str | None] = mapped_column(Text)
    member_level: Mapped[str | None] = mapped_column(Text)
    source_id: Mapped[str | None] = mapped_column(Text)
    content_text: Mapped[str | None] = mapped_column(Text)
    eval_type: Mapped[str | None] = mapped_column(Text)
    cat_level1: Mapped[str | None] = mapped_column(Text)
    cat_level2: Mapped[str | None] = mapped_column(Text)
    cat_level3: Mapped[str | None] = mapped_column(Text)
    eval_tags: Mapped[str | None] = mapped_column(Text)
    eval_title: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)
    content_status: Mapped[str | None] = mapped_column(Text)
    sale_order_no: Mapped[str | None] = mapped_column(Text)
    order_type: Mapped[str | None] = mapped_column(Text)
    order_channel: Mapped[str | None] = mapped_column(Text)
    order_date: Mapped[Date | None] = mapped_column(Date)
    after_sale_date: Mapped[Date | None] = mapped_column(Date)
    after_sale_reason: Mapped[str | None] = mapped_column(Text)
    after_sale_creator_id: Mapped[str | None] = mapped_column(Text)
    after_sale_creator_name: Mapped[str | None] = mapped_column(Text)
    after_sale_creator_dept: Mapped[str | None] = mapped_column(Text)
    product_barcode: Mapped[str | None] = mapped_column(Text)
    product_name: Mapped[str | None] = mapped_column(Text, index=True)
    biz_cat_mid_code: Mapped[str | None] = mapped_column(Text)
    biz_cat_mid_name: Mapped[str | None] = mapped_column(Text)
    biz_cat_sml_code: Mapped[str | None] = mapped_column(Text)
    biz_cat_sml_name: Mapped[str | None] = mapped_column(Text)
    prod_cat_mid_code: Mapped[str | None] = mapped_column(Text)
    prod_cat_mid_name: Mapped[str | None] = mapped_column(Text)
    prod_cat_sml_code: Mapped[str | None] = mapped_column(Text)
    prod_cat_sml_name: Mapped[str | None] = mapped_column(Text)
    supplier_code: Mapped[str | None] = mapped_column(Text)
    supplier_name: Mapped[str | None] = mapped_column(Text)
    process_status: Mapped[str | None] = mapped_column(Text)
    process_result: Mapped[str | None] = mapped_column(Text)
    process_date: Mapped[Date | None] = mapped_column(Date)
    last_operator: Mapped[str | None] = mapped_column(Text)
    last_operate_time: Mapped[datetime | None] = mapped_column(DateTime)
    shop_name: Mapped[str | None] = mapped_column(Text)
    merchant_type: Mapped[str | None] = mapped_column(Text)
    add_column: Mapped[str | None] = mapped_column(Text)

    ai_eval_type: Mapped[str | None] = mapped_column(Text, index=True)
    ai_cat_level1: Mapped[str | None] = mapped_column(Text, index=True)
    ai_cat_level2: Mapped[str | None] = mapped_column(Text)
    ai_cat_level3: Mapped[str | None] = mapped_column(Text)
    sentiment_score: Mapped[float | None] = mapped_column(Float)
    sentiment_label: Mapped[str | None] = mapped_column(Text)
    keywords: Mapped[str | None] = mapped_column(Text)
    freshness_score: Mapped[float | None] = mapped_column(Float)
    response_hours: Mapped[float | None] = mapped_column(Float)
    is_valid: Mapped[bool | None] = mapped_column(Boolean, default=True)
    is_duplicate: Mapped[bool | None] = mapped_column(Boolean, default=False)
    validation_message: Mapped[str | None] = mapped_column(Text)
    import_task_id: Mapped[str | None] = mapped_column(Text, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ImportTask(Base):
    __tablename__ = "import_tasks"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    filename: Mapped[str] = mapped_column(Text)
    file_path: Mapped[str] = mapped_column(Text)
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(Text, default="uploaded")
    mapping_json: Mapped[str | None] = mapped_column(Text)
    columns_preview_json: Mapped[str | None] = mapped_column(Text)
    preview_rows_json: Mapped[str | None] = mapped_column(Text)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    step_name: Mapped[str | None] = mapped_column(Text)
    stats_json: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
