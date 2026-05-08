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
            面向客服主管、门店运营与商品团队的月度 VOC 经营复盘，聚焦关键指标、根因链路、人群差异、客服瓶颈与可落地整改动作。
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
        with stylable_container(
            key=f"report_review_{key_prefix}_{idx}",
            css_styles=f"{VERDANA_CARD_CSS}border-left:4px solid {accent};margin-bottom:16px;",
        ):
            st.markdown(f"**典型评论 {idx}**")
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
            st.caption(f"门店：{review.get('store_name') or '-'} | 渠道：{review.get('channel') or '-'} | 日期：{date_text} | 情感得分：{score_text}")
            if st.button("一键生成工单", key=f"create_ticket_{key_prefix}_{review.get('review_id')}_{idx}", use_container_width=True):
                ticket_no = f"VOC-{key_prefix.upper()}-{review.get('review_id') or idx}"
                st.success(f"已生成工单：{ticket_no}，建议流转至 {review.get('suggested_department') or '客服部'}。")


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
            st.dataframe(pd.DataFrame(section["member_nps"]), use_container_width=True, hide_index=True)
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
            st.markdown("##### 标杆店（Top 20%）")
            if section.get("benchmark_stores"):
                st.dataframe(pd.DataFrame(section["benchmark_stores"]), use_container_width=True, hide_index=True)
            else:
                empty_table(["门店", "得分", "正向率", "及时率"], "暂无标杆店数据")
        with cols[1]:
            st.markdown("##### 预警店（Bottom 20%）")
            if section.get("warning_stores"):
                st.dataframe(pd.DataFrame(section["warning_stores"]), use_container_width=True, hide_index=True)
            else:
                empty_table(["门店", "得分", "主要短板", "优先级"], "暂无预警店数据")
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
                st.markdown(markdown_value)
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
render_realtime_ops(key_metrics)

colored_header(label="一、关键指标摘要", description="当前筛选范围核心经营指标", color_name="blue-70")
with stylable_container(
    key="report_metrics_card",
    css_styles=VERDANA_CARD_CSS,
):
    render_metrics(key_metrics.get("metrics", []))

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
