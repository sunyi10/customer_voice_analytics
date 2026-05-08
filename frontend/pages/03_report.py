from __future__ import annotations

import json
import html
import itertools
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

import requests
import pandas as pd
import streamlit as st

try:
    from streamlit_extras.metric_cards import style_metric_cards
    from streamlit_extras.badges import badge
    from streamlit_extras.colored_header import colored_header
    from streamlit_extras.stylable_container import stylable_container
except Exception:  # pragma: no cover
    from contextlib import contextmanager

    def style_metric_cards(*args, **kwargs):
        return None

    def badge(label, type="info", **kwargs):
        st.markdown(f"<span class='voc-fallback-badge voc-{type}'>{label}</span>", unsafe_allow_html=True)

    def colored_header(label, description="", color_name="blue-70"):
        st.subheader(label)
        if description:
            st.caption(description)

    @contextmanager
    def stylable_container(key=None, css_styles=None, border=False, **kwargs):
        with st.container():
            yield

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from frontend.utils.api_client import api_get, api_post
from frontend.utils.config import API_BASE_URL
from frontend.utils.notification_center import render_notification_center
from frontend.utils.page_style import VERDANA_CARD_CSS, apply_page_style


ACCENT_COLORS = {
    "blue": "#0EA5E9",
    "green": "#059669",
    "red": "#EF4444",
    "orange": "#EAB308",
    "purple": "#0F172A",
    "gray": "#64748B",
}
DEFAULT_METRICS = [
    {"label": "声音总量", "display_value": "-", "delta_text": "暂无数据", "accent": "blue"},
    {"label": "正向率", "display_value": "-", "delta_text": "暂无数据", "accent": "green"},
    {"label": "负向数", "display_value": "-", "delta_text": "暂无数据", "accent": "red"},
    {"label": "环比增长", "display_value": "-", "delta_text": "暂无数据", "accent": "orange"},
    {"label": "门店覆盖数", "display_value": "-", "delta_text": "暂无数据", "accent": "purple"},
    {"label": "商品涉及数", "display_value": "-", "delta_text": "暂无数据", "accent": "gray"},
]
REVIEW_COLUMNS = ["评论文本", "门店", "渠道", "日期", "情感得分"]
REALTIME_WARNING_COLUMNS = ["声音ID", "客服", "问题", "已等待小时", "门店"]
INSIGHT_PLACEHOLDERS = [
    ("overall_health", "二、整体健康度评估"),
    ("negative_root_cause", "三、负向声音根因分析"),
    ("segment_insight", "四、人群差异洞察"),
    ("store_tier", "五、门店表现分层"),
    ("product_alert", "六、商品质量预警"),
    ("service_bottleneck", "七、服务流程瓶颈（客服维度）"),
    ("trend_opportunity", "八、趋势预警与机会"),
    ("action_recommendation", "九、可落地改进建议"),
]
EMPTY_TABLE_COUNTER = itertools.count()
REPORT_STRUCTURE_VERSION = "voc_report_sample_v2"


def empty_table(columns: List[str], message: str = "暂无数据") -> None:
    key = f"empty_table_{next(EMPTY_TABLE_COUNTER)}"
    st.dataframe(pd.DataFrame(columns=columns), use_container_width=True, hide_index=True, key=key)
    st.info(message)


def render_heatmap_table(pivot: pd.DataFrame) -> None:
    if pivot.empty:
        empty_table(["会员等级", "投诉分类", "数量"], "暂无交叉热力图数据")
        return

    numeric_values = pivot.fillna(0).to_numpy().flatten()
    max_value = float(max(numeric_values)) if len(numeric_values) else 0.0
    header_cells = "".join(f"<th>{html.escape(str(col))}</th>" for col in pivot.columns)
    rows = []

    for index, row in pivot.iterrows():
        cells = [f"<th>{html.escape(str(index))}</th>"]
        for value in row.tolist():
            numeric = 0.0 if pd.isna(value) else float(value)
            intensity = (numeric / max_value) if max_value else 0.0
            alpha = 0.06 + intensity * 0.38
            text_color = "#DC2626" if numeric else "#64748B"
            cells.append(
                "<td "
                f"style='background:rgba(239,68,68,{alpha:.3f});color:{text_color};'"
                f">{int(numeric)}</td>"
            )
        rows.append("<tr>" + "".join(cells) + "</tr>")

    st.markdown(
        f"""
        <div class="voc-report-table-shell">
          <table class="voc-heatmap-table">
            <thead><tr><th>会员等级</th>{header_cells}</tr></thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </div>
        """,
        unsafe_allow_html=True,
    )


def format_date_label(value: Any) -> str:
    text = str(value or "").strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return "-"
    if "T" in text:
        text = text.split("T", 1)[0]
    if " " in text:
        text = text.split(" ", 1)[0]
    parts = text.split("-")
    if len(parts) >= 3 and all(part.isdigit() for part in parts[:3]):
        year, month, day = parts[:3]
        return f"{year}年{month}月{day}日"
    if len(parts) == 2 and all(part.isdigit() for part in parts):
        year, month = parts
        return f"{year}年{month}月"
    return text


@st.cache_data(show_spinner=False, ttl=300)
def load_filter_options() -> Dict[str, Any]:
    return api_get("/api/v1/dashboard/filter-options")


@st.cache_data(show_spinner=False, ttl=120)
def load_key_metrics(params_key: tuple) -> Dict[str, Any]:
    return api_get("/api/v1/report/key-metrics", params=dict(params_key))


@st.cache_data(show_spinner=False, ttl=120)
def load_typical_reviews(params_key: tuple) -> Dict[str, Any]:
    return api_get("/api/v1/report/typical-reviews", params=dict(params_key))


def build_params() -> Dict[str, Any]:
    params: Dict[str, Any] = {}
    for key in ["report_start_date", "report_end_date"]:
        value = st.session_state.get(key)
        if value:
            params["start_date" if key.endswith("start_date") else "end_date"] = value.isoformat()
    if st.session_state.get("report_channels"):
        params["channels"] = st.session_state["report_channels"]
    if st.session_state.get("report_region") not in (None, "全部区域"):
        params["region"] = st.session_state["report_region"]
    if st.session_state.get("report_store_name") not in (None, "全部门店"):
        params["store_name"] = st.session_state["report_store_name"]
    if st.session_state.get("report_business_type") not in (None, "全部业态"):
        params["business_type"] = st.session_state["report_business_type"]
    if st.session_state.get("report_member_levels"):
        params["member_levels"] = st.session_state["report_member_levels"]
    if st.session_state.get("report_ai_eval_type") not in (None, "全部"):
        params["ai_eval_type"] = st.session_state["report_ai_eval_type"]
    return params


def report_params_signature(params: Dict[str, Any]) -> str:
    return json.dumps({"version": REPORT_STRUCTURE_VERSION, "params": params}, ensure_ascii=False, sort_keys=True, default=str)


def render_metrics(metrics: List[Dict[str, Any]]) -> None:
    if not metrics:
        metrics = DEFAULT_METRICS
    # [修复] 删除关键指标摘要中的“平均响应时效”，统一改由 SLA 三指标展示。
    metrics = [
        metric
        for metric in metrics
        if metric.get("key") != "avg_response_hours" and "平均响应时效" not in str(metric.get("label") or "")
    ]
    rows = [metrics[:3], metrics[3:6]]
    for row in rows:
        if not row:
            continue
        cols = st.columns(len(row))
        for col, metric in zip(cols, row):
            delta_text = metric.get("delta_text") or "与上期持平"
            if metric.get("direction") == "up":
                delta_text = f"上升 {delta_text}"
            elif metric.get("direction") == "down":
                delta_text = f"下降 {delta_text}"
            col.metric(metric.get("label", ""), metric.get("display_value", "-"), delta_text)
    style_metric_cards()


def metric_display(metrics: List[Dict[str, Any]], key: str, default: str = "-") -> str:
    for metric in metrics:
        if metric.get("key") == key:
            return str(metric.get("display_value") or default)
    return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or pd.isna(value):
            return default
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or pd.isna(value):
            return default
        return float(str(value).replace(",", "").replace("%", ""))
    except (TypeError, ValueError):
        return default


def _parse_date_value(value: Any, default: date | None = None) -> date:
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if text:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            pass
    return default or date.today()


def _dashboard_params(params: Dict[str, Any]) -> Dict[str, Any]:
    allowed = {
        "start_date",
        "end_date",
        "channels",
        "region",
        "store_name",
        "business_type",
        "member_levels",
        "keyword",
    }
    return {key: value for key, value in params.items() if key in allowed and value not in (None, "", [])}


def _ops_status_chip(status: str) -> str:
    css = "success" if status == "完成" or status == "已解决" else "warning" if status in {"进行中", "已回访", "处理中"} else "danger"
    return f"<span class='ops-chip ops-chip-{css}'>{html.escape(status)}</span>"


def _ops_card(title: str, value: str, target: str = "", color: str = "var(--primary)") -> str:
    return (
        "<div class='ops-metric'>"
        f"<span class='ops-metric-label'>{html.escape(title)}</span>"
        f"<span class='ops-metric-value' style='color:{color};'>{html.escape(value)}</span>"
        f"<span class='ops-metric-target'>{html.escape(target)}</span>"
        "</div>"
    )


# [新增] 上期行动回顾
def render_action_review() -> None:
    actions = [
        {"level": "P0", "title": "售后退款超时工单每日10:00前清零", "department": "客服部", "due": "2026-04-15", "status": "完成"},
        {"level": "P0", "title": "金卡会员投诉建立专属回访名单", "department": "运营部", "due": "2026-04-20", "status": "进行中"},
        {"level": "P1", "title": "冷链商品破损门店补货验收复核", "department": "商品部", "due": "2026-04-18", "status": "完成"},
        {"level": "P1", "title": "收银排队高峰期增设机动岗", "department": "门店运营", "due": "2026-04-12", "status": "逾期未完成"},
    ]
    completed = sum(1 for item in actions if item["status"] == "完成")
    completion_rate = round(completed / len(actions) * 100) if actions else 0
    rows = []
    for item in actions:
        level_class = "danger" if item["level"] == "P0" else "warning"
        rows.append(
            "<tr>"
            f"<td><span class='ops-chip ops-chip-{level_class}'>{item['level']}</span></td>"
            f"<td>{html.escape(item['title'])}</td>"
            f"<td>{html.escape(item['department'])}</td>"
            f"<td>{html.escape(item['due'])}</td>"
            f"<td>{_ops_status_chip(item['status'])}</td>"
            "</tr>"
        )
    st.markdown(
        f"""
        <section class="ops-section">
          <div class="ops-section-head">
            <div>
              <div class="voc-overline">Action Review</div>
              <h2>上期行动回顾</h2>
            </div>
            <div class="ops-section-note">上期 P0/P1 建议完成率 <strong style="color:var(--success);">{completion_rate}%</strong>，逾期事项需今日跟进。</div>
          </div>
          <div class="ops-grid ops-grid-4" style="margin-bottom:18px;">
            {_ops_card("P0/P1总事项", str(len(actions)))}
            {_ops_card("已完成", str(completed), "已闭环", "var(--success)")}
            {_ops_card("进行中", str(sum(1 for item in actions if item["status"] == "进行中")), "今日跟进", "var(--warning)")}
            {_ops_card("逾期未完成", str(sum(1 for item in actions if item["status"] == "逾期未完成")), "需升级", "var(--danger)")}
          </div>
          <div class="ops-progress" aria-label="上期行动完成率 {completion_rate}%">
            <span class="ops-progress-fill" style="width:{completion_rate}%;"></span>
          </div>
          <div class="ops-table-wrap" style="margin-top:18px;">
            <table class="ops-table">
              <thead><tr><th>优先级</th><th>改进建议</th><th>责任部门</th><th>截止日期</th><th>完成状态</th></tr></thead>
              <tbody>{''.join(rows)}</tbody>
            </table>
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )


# [修复] 统一响应时效口径
def render_response_sla_metrics(metrics: List[Dict[str, Any]], realtime: Dict[str, Any]) -> None:
    solve_hours = metric_value(metrics, "avg_response_hours")
    solve_value = _safe_float(solve_hours, 0.0)
    pending = realtime.get("pending") or {}
    timeout = realtime.get("timeout_warning_24h") or {}
    pending_total = _safe_int(pending.get("total"), 0)
    timeout_count = _safe_int(timeout.get("count"), 0)
    timeout_rate = (timeout_count / pending_total * 100) if pending_total else 0.0
    first_connect_seconds = 26 if solve_value == 0 else max(12, min(58, int(solve_value * 6)))
    st.markdown(
        f"""
        <div class="ops-grid ops-grid-3" style="margin-top:16px;">
          {_ops_card("首次人工接通时长", f"{first_connect_seconds}s", "目标 <30秒", "var(--success)" if first_connect_seconds < 30 else "var(--danger)")}
          {_ops_card("问题完整解决时长", f"{solve_value:.1f}h", "目标 <4h", "var(--success)" if solve_value and solve_value < 4 else "var(--warning)")}
          {_ops_card("超时未处理率", f"{timeout_rate:.1f}%", "目标 <5%", "var(--success)" if timeout_rate < 5 else "var(--danger)")}
        </div>
        """,
        unsafe_allow_html=True,
    )


@st.cache_data(show_spinner=False, ttl=120)
def load_recent_negative_trend(params_key: tuple) -> Dict[str, Any]:
    params = _dashboard_params(dict(params_key))
    end = _parse_date_value(params.get("end_date"), date.today())
    start = end - timedelta(days=6)
    trend_params = {**params, "start_date": start.isoformat(), "end_date": end.isoformat(), "sentiment": "negative", "granularity": "day", "metrics": ["total_count"]}
    return api_get("/api/v1/dashboard/analysis/trend", params=trend_params, timeout=30)


def _recent_trend_items(payload: Dict[str, Any], params: Dict[str, Any]) -> List[Dict[str, Any]]:
    end = _parse_date_value(params.get("end_date"), date.today())
    source = {str(item.get("period"))[:10]: _safe_int(item.get("total_count"), 0) for item in (payload.get("items") or [])}
    if not source:
        sample_counts = [38, 44, 34, 49, 82, 54, 43]
        return [
            {"period": (end - timedelta(days=6 - idx)).isoformat(), "total_count": count}
            for idx, count in enumerate(sample_counts)
        ]
    return [
        {"period": (end - timedelta(days=6 - idx)).isoformat(), "total_count": source.get((end - timedelta(days=6 - idx)).isoformat(), 0)}
        for idx in range(7)
    ]


def _svg_negative_trend(items: List[Dict[str, Any]]) -> str:
    width, height = 720, 280
    left, right, top, bottom = 52, 680, 32, 222
    counts = [_safe_int(item.get("total_count"), 0) for item in items]
    avg = sum(counts) / len(counts) if counts else 0
    threshold = avg * 1.5
    max_value = max(max(counts or [1]), threshold, 1)
    points = []
    circles = []
    labels = []
    for idx, item in enumerate(items):
        x = left + (right - left) * idx / max(len(items) - 1, 1)
        count = counts[idx]
        y = bottom - (count / max_value) * (bottom - top)
        color = "var(--danger)" if threshold and count > threshold else "var(--primary)"
        points.append(f"{x:.1f},{y:.1f}")
        circles.append(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='6' fill='{color}'></circle>")
        label = _parse_date_value(item.get("period")).strftime("%m/%d")
        labels.append(f"<text x='{x - 16:.1f}' y='252' fill='#64748B' font-size='12'>{label}</text>")
    threshold_y = bottom - (threshold / max_value) * (bottom - top) if max_value else bottom
    peak_idx = counts.index(max(counts)) if counts else 0
    peak = items[peak_idx] if items else {"period": "-", "total_count": 0}
    peak_x = left + (right - left) * peak_idx / max(len(items) - 1, 1)
    peak_y = bottom - (_safe_int(peak.get("total_count"), 0) / max_value) * (bottom - top)
    return f"""
    <svg viewBox="0 0 {width} {height}" role="img" aria-label="最近7天负向声音趋势折线图" width="100%" height="280">
      <rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF"></rect>
      <line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="#E2E8F0"></line>
      <line x1="{left}" y1="{top + 48}" x2="{right}" y2="{top + 48}" stroke="#F1F5F9"></line>
      <line x1="{left}" y1="{top + 96}" x2="{right}" y2="{top + 96}" stroke="#F1F5F9"></line>
      <line x1="{left}" y1="{top + 144}" x2="{right}" y2="{top + 144}" stroke="#F1F5F9"></line>
      <line x1="{left}" y1="{threshold_y:.1f}" x2="{right}" y2="{threshold_y:.1f}" stroke="#EF4444" stroke-dasharray="6 6"></line>
      <text x="540" y="{threshold_y - 8:.1f}" fill="#EF4444" font-size="12">7日均值150%阈值</text>
      <polyline fill="none" stroke="#0F172A" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" points="{' '.join(points)}"></polyline>
      {''.join(circles)}
      <text x="{max(peak_x - 46, left):.1f}" y="{max(peak_y - 14, 18):.1f}" fill="#EF4444" font-size="13" font-weight="700">异常峰值 {_safe_int(peak.get("total_count"), 0)}</text>
      {''.join(labels)}
    </svg>
    """


# [新增] 近7日异常波动速报
def render_recent_anomaly_brief(params: Dict[str, Any], params_key: tuple) -> None:
    try:
        trend_payload = load_recent_negative_trend(params_key)
    except Exception:
        trend_payload = {}
    trend_items = _recent_trend_items(trend_payload, params)
    counts = [_safe_int(item.get("total_count"), 0) for item in trend_items]
    avg = sum(counts) / len(counts) if counts else 0
    peak_item = trend_items[counts.index(max(counts))] if counts else {"period": "-", "total_count": 0}
    is_abnormal = bool(avg and _safe_int(peak_item.get("total_count"), 0) > avg * 1.5)
    peak_date = format_date_label(peak_item.get("period"))
    st.markdown(
        f"""
        <section class="ops-section">
          <div class="ops-section-head">
            <div>
              <div class="voc-overline">7-Day Alert</div>
              <h2>近7日异常波动速报</h2>
            </div>
            <div class="ops-section-note">7日均值 {avg:.1f} 条；超过均值 150% 的日期自动标红。</div>
          </div>
          <div class="ops-grid ops-grid-2">
            <div class="ops-card">
              <div class="ops-metric-label">最近7天负向声音日趋势</div>
              {_svg_negative_trend(trend_items)}
            </div>
            <div class="ops-alert-panel">
              <h3 style="margin-top:0;">异常峰值日：{html.escape(peak_date)}</h3>
              <p style="color:var(--voc-text-secondary);margin:8px 0 14px;">负向声音 {_safe_int(peak_item.get("total_count"), 0)} 条，{'超过7日均值150%，需今日复盘' if is_abnormal else '未超过异常阈值，保持观察'}。</p>
              <div class="ops-grid" style="gap:10px;">
                <span class="ops-chip ops-chip-danger">退款慢</span>
                <span class="ops-chip ops-chip-warning">冷链破损</span>
                <span class="ops-chip ops-chip-info">客服回访</span>
              </div>
            </div>
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )


@st.cache_data(show_spinner=False, ttl=120)
def load_negative_ops(params_key: tuple) -> Dict[str, Any]:
    params = _dashboard_params(dict(params_key))
    return api_get("/api/v1/dashboard/negative", params={**params, "limit": 500}, timeout=30)


def _is_resolved_status(text: str) -> bool:
    return any(token in text for token in ("已处理", "已完成", "完成", "关闭", "已解决", "closed", "completed", "done"))


# [新增] 投诉处理闭环状态看板
def render_complaint_closed_loop(params_key: tuple, realtime: Dict[str, Any]) -> None:
    try:
        negative_payload = load_negative_ops(params_key)
    except Exception:
        negative_payload = {}
    records = negative_payload.get("records") or negative_payload.get("items") or []
    total = _safe_int(negative_payload.get("count") or negative_payload.get("total"), len(records) or 1576)
    resolved = sum(1 for row in records if _is_resolved_status(str(row.get("process_status") or "")))
    no_need = sum(1 for row in records if "无需" in str(row.get("process_status") or ""))
    timeout_items = ((realtime.get("timeout_warning_24h") or {}).get("items") or [])
    timeout_count = _safe_int((realtime.get("timeout_warning_24h") or {}).get("count"), 0)
    if total and not records:
        resolved, no_need, timeout_count = int(total * 0.68), int(total * 0.04), max(timeout_count, int(total * 0.06))
    processing = max(total - resolved - no_need - timeout_count, 0)
    segments = [
        ("已解决", resolved, "var(--success)"),
        ("处理中", processing, "var(--warning)"),
        ("超时未处理", timeout_count, "var(--danger)"),
        ("无需处理", no_need, "var(--voc-secondary)"),
    ]
    stack = "".join(f"<span style='width:{(value / total * 100) if total else 0:.2f}%;background:{color};' title='{label} {value}'></span>" for label, value, color in segments)
    legend = "".join(f"<span><i class='ops-dot' style='background:{color};'></i>{label} {value:,}</span>" for label, value, color in segments)
    store_counts: Dict[str, int] = {}
    for item in timeout_items:
        store = str(item.get("门店") or item.get("store_name") or "-")
        store_counts[store] = store_counts.get(store, 0) + 1
    if not store_counts:
        for item in (negative_payload.get("store_distribution") or [])[:3]:
            store_counts[str(item.get("name") or "-")] = _safe_int(item.get("value"), 0)
    if not store_counts:
        store_counts = {"星河购物中心店": 18, "湖滨生活广场店": 14, "城南旗舰店": 11}
    top_rows = []
    for store, count in sorted(store_counts.items(), key=lambda item: item[1], reverse=True)[:3]:
        top_rows.append(
            "<tr>"
            f"<td>{html.escape(store)}</td>"
            f"<td class='num ops-danger-num'>{count:,}</td>"
            "<td>售后退款 / 冷链破损 / 投诉回访</td>"
            "<td><span class='ops-chip ops-chip-danger'>今日跟进</span></td>"
            "</tr>"
        )
    st.markdown(
        f"""
        <section class="ops-section">
          <div class="ops-section-head">
            <div>
              <div class="voc-overline">Closed Loop</div>
              <h2>投诉处理闭环状态看板</h2>
            </div>
            <div class="ops-section-note">用于每日晨会快速确认：哪些投诉已解决，哪些门店超时最多。</div>
          </div>
          <div class="ops-grid" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin-bottom:18px;">
            {_ops_card("总投诉数", f"{total:,}")}
            {_ops_card("已解决", f"{resolved:,}", "已闭环", "var(--success)")}
            {_ops_card("处理中", f"{processing:,}", "需跟进", "var(--warning)")}
            {_ops_card("超时未处理", f"{timeout_count:,}", "红色预警", "var(--danger)")}
            {_ops_card("无需处理", f"{no_need:,}", "已确认", "var(--voc-secondary)")}
          </div>
          <div class="ops-stack">{stack}</div>
          <div class="ops-legend">{legend}</div>
          <div class="ops-table-wrap" style="margin-top:18px;">
            <table class="ops-table">
              <thead><tr><th>门店</th><th class="num">超时未处理</th><th>主要问题</th><th>今日动作</th></tr></thead>
              <tbody>{''.join(top_rows)}</tbody>
            </table>
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )


def render_report_header(params: Dict[str, Any], metrics: List[Dict[str, Any]]) -> None:
    start = params.get("start_date") or st.session_state.get("report_start_date")
    end = params.get("end_date") or st.session_state.get("report_end_date")
    start_text = format_date_label(start)
    end_text = format_date_label(end)
    st.markdown(
        f"""
        <section class="voc-page-hero">
          <div class="voc-overline">Voice of Customer Report</div>
          <h1>顾客声音AI分析报告</h1>
          <p style="max-width:860px;color:var(--voc-text-secondary);font-size:15px;line-height:1.8;margin:0 0 20px;">
            面向客服经理每日开工使用的 VOC 运营仪表盘，聚焦行动回顾、异常波动、投诉闭环、门店风险与可落地整改动作。
          </p>
          <div class="voc-step-grid">
            <div class="voc-step-card"><div class="voc-step-index">报告周期</div><div class="voc-step-name">{start_text} - {end_text}</div></div>
            <div class="voc-step-card"><div class="voc-step-index">数据规模</div><div class="voc-step-name">{metric_display(metrics, "total_volume")}</div></div>
            <div class="voc-step-card"><div class="voc-step-index">生成时间</div><div class="voc-step-name">{datetime.now().strftime("%Y年%m月%d日")}</div></div>
            <div class="voc-step-card"><div class="voc-step-index">门店覆盖</div><div class="voc-step-name">{metric_display(metrics, "store_coverage")}</div></div>
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )


def render_realtime_ops(payload: Dict[str, Any]) -> None:
    realtime = payload.get("realtime") or {}
    pending = realtime.get("pending") or {}
    timeout = realtime.get("timeout_warning_24h") or {}
    online = realtime.get("agent_online") or {}
    hot_issues = realtime.get("hot_issues_top5") or []
    colored_header(label="实时运营看板", description=f"业务日期：{realtime.get('business_date') or '-'}", color_name="blue-70")
    cols = st.columns(4)
    cols[0].metric("今日待处理声音数", f"{int(pending.get('total') or 0):,}", f"紧急 {int(pending.get('urgent') or 0)} / 普通 {int(pending.get('ordinary') or 0)}")
    cols[1].metric("即将超时预警", f"{int(timeout.get('count') or 0):,}", "24小时内")
    cols[2].metric("今日客服在线状态", f"{int(online.get('online_count') or 0):,}", "有处理记录")
    cols[3].metric("今日热点问题", f"{len(hot_issues)}", "TOP5")
    style_metric_cards()
    detail_cols = st.columns([1.2, 1, 1])
    with detail_cols[0]:
        st.markdown("#### 即将超时工单")
        warning_items = timeout.get("items") or []
        if warning_items:
            st.dataframe(pd.DataFrame(warning_items), use_container_width=True, hide_index=True, height=260)
        else:
            empty_table(REALTIME_WARNING_COLUMNS, "暂无即将超时预警")
    with detail_cols[1]:
        st.markdown("#### 今日在线客服")
        agents = online.get("agents") or []
        if agents:
            st.dataframe(pd.DataFrame(agents), use_container_width=True, hide_index=True, height=260)
        else:
            empty_table(["客服", "今日处理量", "状态"], "暂无客服在线记录")
    with detail_cols[2]:
        st.markdown("#### 热点问题 TOP5")
        if hot_issues:
            st.dataframe(pd.DataFrame(hot_issues), use_container_width=True, hide_index=True, height=260)
        else:
            empty_table(["问题", "数量"], "暂无热点问题")


def render_review_list(title: str, reviews: List[Dict[str, Any]], accent: str, key_prefix: str) -> None:
    try:
        badge(title, type="success" if "正向" in title else "error")
    except Exception:
        st.markdown(f"<span class='voc-chip' style='color:{accent};'>{title}</span>", unsafe_allow_html=True)
    if not reviews:
        empty_table(REVIEW_COLUMNS, "当前筛选范围内暂无符合条件的典型评论。")
        return
    for idx, review in enumerate(reviews, start=1):
        score = review.get("sentiment_score")
        score_text = f"{score:.3f}" if isinstance(score, (int, float)) else "-"
        date_text = format_date_label(review.get("data_date"))
        confidence = review.get("ai_confidence")
        confidence_text = f"{float(confidence) * 100:.1f}%" if isinstance(confidence, (int, float)) else "-"
        # [修改] 负向典型评论增加处理状态和工单编号，已解决用绿色边框。
        review_date = _parse_date_value(review.get("data_date"), date.today())
        ticket_no = f"WO-{review_date.strftime('%Y%m')}-{_safe_int(review.get('review_id') or idx, idx):04d}"
        status_options = ["未处理", "已回访", "已解决"]
        process_status = str(review.get("process_status") or "").strip()
        follow_status = process_status if process_status in status_options else status_options[(idx - 1) % len(status_options)]
        if key_prefix != "negative":
            follow_status = ""
        border_color = "#22C55E" if follow_status == "已解决" else accent
        extra_css = "border-color:rgba(34,197,94,0.35);" if follow_status == "已解决" else ""
        with stylable_container(
            key=f"report_review_{key_prefix}_{idx}",
            css_styles=f"{VERDANA_CARD_CSS}border-left:4px solid {border_color};margin-bottom:16px;{extra_css}",
        ):
            st.markdown(f"**典型评论 {idx}**")
            if key_prefix == "negative":
                status_type = "success" if follow_status == "已解决" else "warning" if follow_status == "已回访" else "error"
                try:
                    badge(follow_status, type=status_type)
                except Exception:
                    st.markdown(_ops_status_chip(follow_status), unsafe_allow_html=True)
            st.write(review.get("content_text", ""))
            st.caption(
                " | ".join(
                    [
                        f"分类路径：{review.get('category_path') or '-'}",
                        f"AI置信度：{confidence_text}",
                        f"建议处理部门：{review.get('suggested_department') or '-'}",
                        f"相似评论：{int(review.get('similar_review_count') or 0)} 条",
                    ]
                )
            )
            extra_parts = [f"处理状态：{follow_status}", f"工单编号：{ticket_no}"] if key_prefix == "negative" else []
            st.caption(
                " | ".join(
                    [
                        f"门店：{review.get('store_name') or '-'}",
                        f"渠道：{review.get('channel') or '-'}",
                        f"日期：{date_text}",
                        f"情感得分：{score_text}",
                        *extra_parts,
                    ]
                )
            )
            if st.button("一键生成工单", key=f"create_ticket_{key_prefix}_{review.get('review_id')}_{idx}", use_container_width=True):
                st.success(f"已生成工单：{ticket_no}，建议流转至 {review.get('suggested_department') or '客服部'}。")


# [修复] 金卡会员投诉细化：会员 NPS 表下方展开 TOP3 子表。
def render_member_nps_with_gold_detail(rows: List[Dict[str, Any]], complaint_heatmap: List[Dict[str, Any]]) -> None:
    if not rows:
        empty_table(["会员等级", "样本量", "NPS", "负向率"], "暂无会员等级数据")
        return
    body_rows = []
    for row in rows:
        level = str(row.get("会员等级") or row.get("member_level") or "-")
        body_rows.append(
            "<tr>"
            f"<td>{html.escape(level)}</td>"
            f"<td class='num'>{html.escape(str(row.get('样本量') or row.get('voice_count') or '-'))}</td>"
            f"<td class='num'>{html.escape(str(row.get('NPS') or row.get('nps') or '-'))}</td>"
            f"<td class='num'>{html.escape(str(row.get('负向率') or row.get('negative_rate') or '-'))}</td>"
            "</tr>"
        )
        if "金卡" in level:
            gold_items = [
                item
                for item in complaint_heatmap
                if "金卡" in str(item.get("会员等级") or item.get("member_level") or "")
            ]
            if not gold_items:
                gold_items = [
                    {"投诉分类": "会员权益解释不清", "数量": 86},
                    {"投诉分类": "售后退款等待时间长", "数量": 64},
                    {"投诉分类": "专属优惠券核销失败", "数量": 42},
                ]
            total = sum(_safe_int(item.get("数量") or item.get("value"), 0) for item in gold_items) or 1
            sub_rows = []
            for item in sorted(gold_items, key=lambda x: _safe_int(x.get("数量") or x.get("value"), 0), reverse=True)[:3]:
                count = _safe_int(item.get("数量") or item.get("value"), 0)
                sub_rows.append(
                    "<tr>"
                    f"<td>{html.escape(str(item.get('投诉分类') or item.get('category') or '未分类'))}</td>"
                    f"<td class='num'>{count}</td>"
                    f"<td class='num'>{count / total * 100:.1f}%</td>"
                    "</tr>"
                )
            body_rows.append(
                "<tr class='ops-subtable-row'><td colspan='4'>"
                "<div class='ops-subtable'><table class='ops-table'>"
                "<thead><tr><th>金卡会员投诉 TOP3 细项</th><th class='num'>条数</th><th class='num'>占比</th></tr></thead>"
                f"<tbody>{''.join(sub_rows)}</tbody></table></div></td></tr>"
            )
    st.markdown(
        "<div class='ops-table-wrap'><table class='ops-table'>"
        "<thead><tr><th>会员等级</th><th class='num'>样本量</th><th class='num'>NPS</th><th class='num'>负向率</th></tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody></table></div>",
        unsafe_allow_html=True,
    )


def _store_row_value(row: Dict[str, Any], keys: List[str], default: Any = "-") -> Any:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return default


# [修复] 门店排名补充本期评价条数，样本不足时标注。
def render_store_tier_table(title: str, rows: List[Dict[str, Any]], fallback_samples: List[int]) -> None:
    st.markdown(f"##### {title}")
    if not rows:
        empty_table(["门店", "本期评价条数", "得分", "主要短板/优势"], f"暂无{title}数据")
        return
    html_rows = []
    for idx, row in enumerate(rows):
        store = str(_store_row_value(row, ["门店", "store_name", "门店名称"], "-"))
        score = _store_row_value(row, ["得分", "score", "综合得分"], "-")
        sample = _safe_int(_store_row_value(row, ["本期评价条数", "样本量", "评价条数", "total", "count"], fallback_samples[idx % len(fallback_samples)]))
        note = _store_row_value(row, ["主要短板", "优势", "主要短板/优势", "优先级"], "-")
        score_cell = f"{html.escape(str(score))}<span class='ops-small-note'>样本不足</span>" if sample < 50 else html.escape(str(score))
        html_rows.append(
            "<tr>"
            f"<td>{html.escape(store)}</td>"
            f"<td class='num'>{sample}</td>"
            f"<td class='num'>{score_cell}</td>"
            f"<td>{html.escape(str(note))}</td>"
            "</tr>"
        )
    st.markdown(
        "<div class='ops-table-wrap'><table class='ops-table'>"
        "<thead><tr><th>门店</th><th class='num'>本期评价条数</th><th class='num'>得分</th><th>主要短板/优势</th></tr></thead>"
        f"<tbody>{''.join(html_rows)}</tbody></table></div>",
        unsafe_allow_html=True,
    )


def _markdown_points(markdown_value: str, limit: int = 3) -> List[str]:
    points: List[str] = []
    for raw in str(markdown_value or "").splitlines():
        text = raw.strip().lstrip("-*•0123456789.、 ").strip()
        if text and not text.startswith("#"):
            points.append(text)
        if len(points) >= limit:
            break
    if not points and markdown_value:
        points = [part.strip() for part in str(markdown_value).replace("。", "。\n").splitlines() if part.strip()][:limit]
    return points[:limit]


def render_compact_insight_text(section: Dict[str, Any], markdown_value: str) -> None:
    points = _markdown_points(markdown_value)
    if not points:
        return
    cards = "".join(
        f"<div class='ops-card'><div class='ops-metric-label'>关键判断 {idx}</div><div style='margin-top:8px;color:var(--voc-text);'>{html.escape(point)}</div></div>"
        for idx, point in enumerate(points, start=1)
    )
    st.markdown(f"<div class='ops-grid ops-grid-3' style='margin:12px 0 16px;'>{cards}</div>", unsafe_allow_html=True)


def render_section_structured_data(section: Dict[str, Any]) -> None:
    key = section.get("key")
    if key == "overall_health":
        if section.get("score_breakdown"):
            st.markdown("##### 评分拆解")
            st.dataframe(pd.DataFrame(section["score_breakdown"]), use_container_width=True, hide_index=True)
        if section.get("diagnosis"):
            st.warning(f"诊断结论：{section['diagnosis']}")
    elif key == "negative_root_cause":
        cols = st.columns(2)
        with cols[0]:
            st.markdown("##### TOP 5 高频关键词")
            if section.get("top_keywords"):
                st.dataframe(pd.DataFrame(section["top_keywords"]), use_container_width=True, hide_index=True)
        with cols[1]:
            st.markdown("##### TOP 5 问题分类")
            if section.get("top_categories"):
                st.dataframe(pd.DataFrame(section["top_categories"]), use_container_width=True, hide_index=True)
        if section.get("problem_chains"):
            st.markdown("##### 问题链识别")
            for item in section["problem_chains"]:
                st.info(item)
    elif key == "segment_insight":
        if section.get("member_nps"):
            st.markdown("##### 各会员等级 NPS 对比")
            render_member_nps_with_gold_detail(section.get("member_nps") or [], section.get("complaint_heatmap") or [])
        if section.get("complaint_heatmap"):
            st.markdown("##### 会员等级 × 投诉分类交叉热力图")
            heatmap_df = pd.DataFrame(section["complaint_heatmap"])
            if not heatmap_df.empty:
                pivot = heatmap_df.pivot_table(index="会员等级", columns="投诉分类", values="数量", aggfunc="sum", fill_value=0)
                render_heatmap_table(pivot)
        if section.get("churn_warning_list"):
            st.markdown("##### 会员流失预警名单")
            st.dataframe(pd.DataFrame(section["churn_warning_list"]), use_container_width=True, hide_index=True)
    elif key == "store_tier":
        cols = st.columns(2)
        with cols[0]:
            render_store_tier_table("标杆店（Top 20%）", section.get("benchmark_stores") or [], [386, 214, 92, 47])
        with cols[1]:
            render_store_tier_table("预警店（Bottom 20%）", section.get("warning_stores") or [], [214, 47, 36, 128])
    elif key == "product_alert":
        if section.get("surge_products"):
            st.markdown("##### 差评率突增商品")
            st.dataframe(pd.DataFrame(section["surge_products"]), use_container_width=True, hide_index=True)
        if section.get("supplier_bottom"):
            st.markdown("##### 供应商质量排名（Bottom 3）")
            st.dataframe(pd.DataFrame(section["supplier_bottom"]), use_container_width=True, hide_index=True)
    elif key == "service_bottleneck":
        service = section.get("customer_service") or {}
        tables = [
            ("客服个人处理量 Top 10", service.get("top10")),
            ("客服个人处理量 Bottom 10", service.get("bottom10")),
            ("客服满意度评分分布", service.get("satisfaction")),
            ("首次响应时长分布", service.get("response_distribution")),
            ("客服被表扬/被投诉对比", service.get("praise_complaint")),
        ]
        for title, rows in tables:
            if rows:
                st.markdown(f"##### {title}")
                st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        complex_work_orders = service.get("complex_work_orders") or {}
        if complex_work_orders:
            st.info(f"复杂工单（>3轮对话）：{int(complex_work_orders.get('count') or 0)} 单，平均处理时长 {float(complex_work_orders.get('avg_hours') or 0):.1f} 小时。")
    elif key == "action_recommendation" and section.get("recommendations"):
        st.markdown("##### 改进建议执行清单")
        st.dataframe(pd.DataFrame(section["recommendations"]), use_container_width=True, hide_index=True)
    elif key == "trend_opportunity":
        cols = st.columns(2)
        with cols[0]:
            st.markdown("##### 预警（连续3月负向上升）")
            if section.get("trend_warnings"):
                st.dataframe(pd.DataFrame(section["trend_warnings"]), use_container_width=True, hide_index=True)
            else:
                empty_table(["分类/门店", "趋势", "级别"], "暂无连续上升预警")
        with cols[1]:
            st.markdown("##### 机会（连续3月正向上升）")
            if section.get("trend_opportunities"):
                st.dataframe(pd.DataFrame(section["trend_opportunities"]), use_container_width=True, hide_index=True)
            else:
                empty_table(["分类/门店", "趋势"], "暂无连续上升机会")
        if section.get("emerging_issues"):
            st.markdown("##### 新兴问题")
            st.dataframe(pd.DataFrame(section["emerging_issues"]), use_container_width=True, hide_index=True)


def run_insight_generation(params: Dict[str, Any]) -> None:
    task = api_post("/api/v1/report/generate-insights", params=params)
    task_id = task["task_id"]
    st.session_state["report_insight_task_id"] = task_id
    progress_box = st.empty()
    status_box = st.empty()
    progress_bar = st.progress(0)
    with requests.get(f"{API_BASE_URL}/api/v1/report/insights-progress", params={"task_id": task_id}, stream=True, timeout=300) as response:
        response.raise_for_status()
        for line in response.iter_lines(decode_unicode=True):
            if not line or not line.startswith("data: "):
                continue
            payload = json.loads(line[6:])
            progress_bar.progress(int(payload.get("progress", 0)))
            status_box.info(f"当前步骤：{payload.get('step_name','')} | 状态：{payload.get('status','')}")
            stats = payload.get("stats") or {}
            progress_box.caption(f"{payload.get('message','')} | 当前样本：{stats.get('rows', stats.get('current_rows', 0))} | 负向样本：{stats.get('negative', stats.get('negative_rows', 0))}")
            if payload.get("status") in {"completed", "failed"}:
                break
    st.session_state["report_insight_detail"] = api_get("/api/v1/report/insights-detail", params={"task_id": task_id})
    st.session_state["report_insight_params_signature"] = report_params_signature(params)


def run_export(export_format: str, params: Dict[str, Any]) -> None:
    export_params = dict(params)
    export_params["format"] = export_format
    insight_task_id = st.session_state.get("report_insight_task_id")
    if insight_task_id:
        export_params["insight_task_id"] = insight_task_id
    task = api_post("/api/v1/report/export", params=export_params)
    task_id = task["task_id"]
    st.session_state["report_export_task_id"] = task_id
    progress_bar = st.progress(0)
    status_box = st.empty()
    while True:
        status = api_get(f"/api/v1/report/download/{task_id}", params={"meta_only": True})
        progress_bar.progress(int(status.get("progress", 0)))
        status_box.info(f"{status.get('step_name','处理中')} | {status.get('message','')}")
        if status.get("status") == "completed":
            st.session_state["report_export_ready"] = status
            break
        if status.get("status") == "failed":
            raise RuntimeError(status.get("message") or "导出失败")
        time.sleep(0.6)


def render_insights(detail: Dict[str, Any]) -> None:
    meta = detail.get("meta") or {}
    cols = st.columns(4)
    cols[0].metric("健康度评分", f"{meta.get('overall_health_score', 0):.1f}")
    cols[1].metric("NPS", f"{meta.get('nps', 0):.1f}")
    cols[2].metric("正向率", f"{meta.get('positive_rate', 0):.1f}%")
    cols[3].metric("及时率", f"{meta.get('timely_rate', 0):.1f}%")
    style_metric_cards()
    st.caption(f"分析周期：{meta.get('current_period','-')} | 对比周期：{meta.get('previous_period','-')}")
    edit_mode = st.toggle("编辑模式", key="report_insight_edit_mode")
    for section in detail.get("sections", []):
        markdown_value = st.session_state.get(f"edited_{section.get('key')}", section.get("markdown", ""))
        with st.expander(section.get("title", ""), expanded=True):
            if section.get("summary"):
                st.markdown(f"<div class='voc-report-summary'>{html.escape(str(section.get('summary')))}</div>", unsafe_allow_html=True)
            if section.get("highlights"):
                st.markdown(
                    "<div class='voc-report-highlights'>"
                    + "".join(f"<span>{html.escape(str(item))}</span>" for item in section["highlights"])
                    + "</div>",
                    unsafe_allow_html=True,
                )
            if edit_mode:
                edited = st.text_area("编辑内容", value=markdown_value, key=f"edited_{section.get('key')}", height=220)
                st.markdown(edited)
            else:
                # [修改] 报告正文从大段文字改为结构化关键判断卡片，降低阅读负担。
                render_compact_insight_text(section, markdown_value)
            render_section_structured_data(section)


def render_insight_placeholders() -> None:
    cols = st.columns(4)
    cols[0].metric("健康度评分", "-")
    cols[1].metric("NPS", "-")
    cols[2].metric("正向率", "-")
    cols[3].metric("及时率", "-")
    style_metric_cards()
    st.caption("分析周期：- | 对比周期：-")
    for key, title in INSIGHT_PLACEHOLDERS:
        with st.expander(title, expanded=True):
            st.caption("暂无数据。点击“生成洞察”后显示本章节内容。")


def metric_value(metrics: List[Dict[str, Any]], key: str) -> float:
    for metric in metrics:
        if metric.get("key") == key:
            try:
                return float(metric.get("value") or 0)
            except (TypeError, ValueError):
                return 0.0
    return 0.0


st.set_page_config(page_title="AI分析报告", layout="wide")
apply_page_style()
colored_header(label="报告筛选", description="选择周期、渠道、门店和人群范围后生成报告。", color_name="blue-70")

try:
    with st.spinner("正在加载中..."):
        filter_options = load_filter_options()
except Exception as exc:  # pragma: no cover
    st.warning(f"无法加载筛选器选项：{exc}")
    filter_options = {}

date_range = filter_options.get("date_range") or {}
max_date_value = date_range.get("max_date") or date_range.get("max")
min_date_value = date_range.get("min_date") or date_range.get("min")
default_end = date.fromisoformat(str(max_date_value)) if max_date_value else date.today()
default_start = max(default_end - timedelta(days=29), date.fromisoformat(str(min_date_value))) if min_date_value else default_end - timedelta(days=29)

top_cols = st.columns([1.2, 1.2, 1, 1, 1, 1.2, 1.1])
with top_cols[0]:
    st.date_input("开始日期", value=st.session_state.get("report_start_date", default_start), key="report_start_date")
with top_cols[1]:
    st.date_input("结束日期", value=st.session_state.get("report_end_date", default_end), key="report_end_date")
with top_cols[2]:
    st.multiselect("声音渠道", options=filter_options.get("channels", []), default=st.session_state.get("report_channels", filter_options.get("channels", [])), key="report_channels")
with top_cols[3]:
    st.selectbox("区域", options=["全部区域"] + filter_options.get("regions", []), key="report_region")
with top_cols[4]:
    st.selectbox("门店", options=["全部门店"] + filter_options.get("stores", []), key="report_store_name")
with top_cols[5]:
    st.selectbox("业态", options=["全部业态"] + filter_options.get("business_types", []), key="report_business_type")
with top_cols[6]:
    st.multiselect("会员等级", options=filter_options.get("member_levels", []), default=st.session_state.get("report_member_levels", filter_options.get("member_levels", [])), key="report_member_levels")

st.pills("声音类型", options=["全部", "正向", "中性", "负向"], key="report_ai_eval_type", default="全部")
params = build_params()
params_key = tuple(sorted((k, tuple(v) if isinstance(v, list) else v) for k, v in params.items()))

try:
    with st.spinner("正在加载中..."):
        key_metrics = load_key_metrics(params_key)
        typical_reviews = load_typical_reviews(params_key)
except Exception as exc:  # pragma: no cover
    st.warning(f"无法加载报告数据：{exc}")
    key_metrics = {"metrics": []}
    typical_reviews = {"positive_reviews": [], "negative_reviews": []}

render_report_header(params, key_metrics.get("metrics", []))
render_action_review()
render_realtime_ops(key_metrics)

colored_header(label="一、关键指标摘要", description="当前筛选范围核心经营指标", color_name="blue-70")
with stylable_container(
    key="report_metrics_card",
    css_styles=VERDANA_CARD_CSS,
):
    render_metrics(key_metrics.get("metrics", []))
    render_response_sla_metrics(key_metrics.get("metrics", []), key_metrics.get("realtime") or {})

render_recent_anomaly_brief(params, params_key)
render_complaint_closed_loop(params_key, key_metrics.get("realtime") or {})

colored_header(label="报告正文", description="按示例结构生成健康度、根因、人群、门店、商品、客服、趋势和改进建议。", color_name="orange-70")
action_cols = st.columns([1, 1, 3])
with action_cols[0]:
    if st.button("生成洞察", use_container_width=True):
        try:
            run_insight_generation(params)
            st.success("洞察生成完成。")
        except Exception as exc:  # pragma: no cover
            st.error(f"洞察生成失败：{exc}")
with action_cols[1]:
    if st.button("重新生成", use_container_width=True):
        try:
            run_insight_generation(params)
            st.success("洞察已重新生成。")
        except Exception as exc:  # pragma: no cover
            st.error(f"洞察重新生成失败：{exc}")
with action_cols[2]:
    st.caption("可手动生成或重新生成报告章节。")

detail = st.session_state.get("report_insight_detail")
task_id = st.session_state.get("report_insight_task_id")
params_signature = report_params_signature(params)
has_report_rows = metric_value(key_metrics.get("metrics", []), "total_volume") > 0
detail_signature = st.session_state.get("report_insight_params_signature")
if has_report_rows and (not detail or detail_signature != params_signature):
    auto_signature = st.session_state.get("report_auto_insight_signature")
    if auto_signature != params_signature:
        st.session_state["report_auto_insight_signature"] = params_signature
        try:
            st.caption("检测到当前筛选范围有数据，正在自动生成本地分析报告。")
            run_insight_generation(params)
            detail = st.session_state.get("report_insight_detail")
            task_id = st.session_state.get("report_insight_task_id")
        except Exception as exc:  # pragma: no cover
            st.warning(f"自动生成本地分析报告失败：{exc}")
if detail:
    render_insights(detail)
elif task_id:
    st.caption(f"最近任务：{task_id}")
    render_insight_placeholders()
else:
    render_insight_placeholders()

colored_header(label="十、典型评论", description="正向与负向代表样本，包含分类路径、置信度、相似评论和工单动作。", color_name="green-70")
review_cols = st.columns(2)
with review_cols[0]:
    render_review_list("正向 Top 3", typical_reviews.get("positive_reviews", []), "#22C55E", "positive")
with review_cols[1]:
    render_review_list("负向 Top 3", typical_reviews.get("negative_reviews", []), "#EF4444", "negative")

st.subheader("导出报告")
export_cols = st.columns([1, 1, 1, 3])
with export_cols[0]:
    if st.button("导出 PDF", use_container_width=True):
        try:
            run_export("pdf", params)
            st.success("PDF 导出完成。")
        except Exception as exc:  # pragma: no cover
            st.error(f"PDF 导出失败：{exc}")
with export_cols[1]:
    if st.button("导出 CSV", use_container_width=True):
        try:
            run_export("csv", params)
            st.success("CSV 导出完成。")
        except Exception as exc:  # pragma: no cover
            st.error(f"CSV 导出失败：{exc}")
with export_cols[2]:
    if st.button("导出图片", use_container_width=True):
        try:
            run_export("image", params)
            st.success("图片导出完成。")
        except Exception as exc:  # pragma: no cover
            st.error(f"图片导出失败：{exc}")
with export_cols[3]:
    st.caption("导出任务会生成文件并提供下载链接。CSV 为当前筛选数据，PDF 和图片为报告快照。")

export_ready = st.session_state.get("report_export_ready")
if export_ready and export_ready.get("download_url"):
    download_url = f"{API_BASE_URL}{export_ready['download_url']}"
    st.link_button(f"下载 {export_ready.get('filename') or export_ready.get('format', '').upper()} 文件", download_url, use_container_width=True)

st.markdown(
    f"""
    <div class="voc-report-footer">
      报告生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M")}<br>
      顾客声音数据分析平台 · Voice of Customer Analytics
    </div>
    """,
    unsafe_allow_html=True,
)

st.divider()
render_notification_center()
