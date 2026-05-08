from __future__ import annotations

import hashlib
import html
import itertools
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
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
        st.markdown(f"<span class='voc-fallback-badge voc-{type}'>{html.escape(str(label))}</span>", unsafe_allow_html=True)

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

from frontend.utils.api_client import api_get
from frontend.utils.page_style import VERDANA_CARD_CSS, apply_page_style


st.set_page_config(page_title="可视化看板", layout="wide")
apply_page_style()

SENTIMENTS = {
    "positive": {"label": "正向", "color": "#22C55E"},
    "neutral": {"label": "中性", "color": "#64748B"},
    "negative": {"label": "负向", "color": "#EF4444"},
}
VOICE_TYPE_TO_SENTIMENT = {"正向": "positive", "中性": "neutral", "负向": "negative"}
SENTIMENT_LABELS = {key: spec["label"] for key, spec in SENTIMENTS.items()}
COLOR_MAP = {spec["label"]: spec["color"] for spec in SENTIMENTS.values()}
METRIC_LABELS = {
    "total_count": "声音总量",
    "positive_count": "正向声音数",
    "neutral_count": "中性声音数",
    "negative_count": "负向声音数",
    "positive_rate": "正向率",
    "neutral_rate": "中性率",
    "negative_rate": "负向率",
    "nps": "NPS得分",
    "return_count": "退货/售后数",
}
COMMENT_COLUMNS = ["日期", "情感", "渠道", "区域", "门店", "商品", "分类", "重复次数", "内容"]
RANKING_BASE_COLUMNS = ["排名", "名称", "数量"]
ISSUE_COLUMNS = ["排名", "问题类型", "费力评分", "声音数量"]
WARNING_COLUMNS = ["声音ID", "顾客内容", "门店", "渠道", "紧急程度"]
PRAISE_COLUMNS = ["员工姓名", "所属门店", "代表性评论"]
EMPTY_TABLE_COUNTER = itertools.count()


def stable_chart_key(prefix: str, *parts: Any) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}_{digest}"


def fetch(path: str, params: dict[str, Any] | None = None, fallback: Any | None = None) -> Any:
    try:
        with st.spinner("正在加载中..."):
            return api_get(path, params=params)
    except Exception as exc:
        st.warning(f"{path} 加载失败：{exc}")
        return {} if fallback is None else fallback


@st.cache_data(ttl=20, show_spinner=False)
def load_filter_options() -> dict[str, Any]:
    payload = api_get("/api/v1/dashboard/filter-options")
    return payload if isinstance(payload, dict) else {}


def items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return payload["items"]
    return []


def empty_table(columns: list[str], message: str = "暂无数据") -> None:
    key = stable_chart_key("empty_table", next(EMPTY_TABLE_COUNTER), columns, message)
    st.dataframe(pd.DataFrame(columns=columns), use_container_width=True, hide_index=True, key=key)
    st.info(message)


def clean_options(values: list[Any]) -> list[str]:
    return [str(value) for value in values if str(value or "").strip() and str(value) != "\\N"]


def as_percent(value: Any) -> float:
    try:
        number = float(value or 0)
    except Exception:
        return 0.0
    return number * 100 if number <= 1 else number


def format_period_label(value: Any, granularity: str | None = None) -> str:
    text = str(value or "").strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return "-"
    if "T" in text:
        text = text.split("T", 1)[0]
    if " " in text:
        text = text.split(" ", 1)[0]
    if "-Q" in text:
        year, quarter = text.split("-Q", 1)
        return f"{year}年Q{quarter}"
    if "-W" in text:
        year, week = text.split("-W", 1)
        return f"{year}年第{week}周"
    parts = text.split("-")
    if len(parts) >= 3 and all(part.isdigit() for part in parts[:3]):
        year, month, day = parts[:3]
        return f"{year}年{month}月{day}日" if granularity == "year" else f"{month}月{day}日"
    if len(parts) == 2 and all(part.isdigit() for part in parts):
        year, month = parts
        return f"{year}年{month}月"
    if len(parts) == 1 and parts[0].isdigit() and len(parts[0]) == 4:
        return f"{parts[0]}年"
    return text


def apply_chart_layout(fig, height: int = 400):
    fig.update_layout(
        height=height,
        legend_title_text="",
        margin=dict(l=18, r=18, t=42, b=52),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#FFFFFF",
        font=dict(family="DM Sans, sans-serif", size=13, color="#0F172A"),
    )
    fig.update_layout(colorway=["#0F172A", "#059669", "#0EA5E9", "#22C55E", "#EAB308", "#EF4444", "#64748B"])
    fig.update_xaxes(automargin=True, tickangle=-20, title_text="")
    fig.update_yaxes(automargin=True, title_text="")
    return fig


def top_names(payload_items: list[dict[str, Any]], limit: int = 3) -> list[str]:
    return [str(item.get("name") or "-") for item in payload_items[:limit] if str(item.get("name") or "").strip()]


def top_dimensions(df: pd.DataFrame, limit: int = 3) -> list[str]:
    if df.empty or "维度" not in df.columns or "数量" not in df.columns:
        return []
    totals = df.groupby("维度")["数量"].sum().sort_values(ascending=False).head(limit)
    return [str(item) for item in totals.index.tolist()]


def render_local_insight(
    title: str,
    summary: dict[str, Any],
    highlights: list[str] | None = None,
    recommendations: list[str] | None = None,
) -> None:
    total = int(summary.get("total") or summary.get("total_records") or 0)
    positive_rate = as_percent(summary.get("positive_rate"))
    negative_rate = as_percent(summary.get("negative_rate"))
    nps = nps_from_summary(summary)
    summary_text = summary.get("_summary_text") or (
        f"当前筛选范围共 {total:,} 条顾客声音，正向率 {positive_rate:.1f}%，负向率 {negative_rate:.1f}%，NPS {nps:.1f}。"
        if total
        else "当前筛选范围暂无可分析数据。"
    )
    highlights = highlights or []
    recommendations = recommendations or []
    if total and not recommendations:
        if negative_rate >= 10:
            recommendations = ["优先下钻负向占比高的渠道、区域和门店，定位高频问题。"]
        elif positive_rate >= 50:
            recommendations = ["沉淀正向高频场景，复用到门店培训和商品运营。"]
        else:
            recommendations = ["继续补充样本并关注重复投诉、退货/售后和处理超时。"]
    st.markdown(
        f"""
        <div class="voc-ai-card">
          <div class="voc-ai-title">{html.escape(title)}</div>
          <div class="voc-ai-text">{html.escape(str(summary_text))}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if highlights:
        st.markdown("**关键发现**")
        for item in highlights[:5]:
            st.markdown(f"- {item}")
    if recommendations:
        st.markdown("**行动建议**")
        for item in recommendations[:5]:
            st.markdown(f"- {item}")


def nps_from_summary(summary: dict[str, Any]) -> float:
    total = int(summary.get("total") or summary.get("total_records") or 0)
    if not total:
        return 0.0
    positive = int(summary.get("positive_count") or summary.get("positive") or 0)
    negative = int(summary.get("negative_count") or summary.get("negative") or 0)
    return round(((positive - negative) / total) * 100, 1)


def build_filters(options: dict[str, Any]) -> dict[str, Any]:
    st.subheader("筛选条件")
    date_range = options.get("date_range") or {}
    max_date = date.fromisoformat(date_range["max"]) if date_range.get("max") else date.today()
    min_date = date.fromisoformat(date_range["min"]) if date_range.get("min") else max_date - timedelta(days=29)
    default_start = max(min_date, max_date - timedelta(days=29))

    channels = clean_options(options.get("channels", []))
    regions = clean_options(options.get("regions", []))
    stores = clean_options(options.get("store_names") or options.get("stores", []))
    business_types = clean_options(options.get("business_types", []))
    member_levels = clean_options(options.get("member_levels", []))

    row1 = st.columns([1.4, 1.5, 1.2, 1.4])
    with row1[0]:
        picked_dates = st.date_input("日期范围", value=(default_start, max_date), min_value=min_date, max_value=max_date)
    with row1[1]:
        selected_channels = st.multiselect("声音渠道", channels, default=[], help="不选择代表全部渠道")
    with row1[2]:
        selected_region = st.selectbox("区域", ["全部区域"] + regions)
    with row1[3]:
        selected_store = st.selectbox("门店", ["全部门店"] + stores)

    row2 = st.columns([1.2, 1.5, 1.4, 1.4])
    with row2[0]:
        selected_business_type = st.selectbox("业态", ["全部业态"] + business_types)
    with row2[1]:
        selected_member_levels = st.multiselect("会员等级", member_levels, default=[], help="不选择代表全部会员等级")
    with row2[2]:
        selected_voice_type = st.pills("声音类型", ["全部", "正向", "中性", "负向"], default="全部")
    with row2[3]:
        keyword = st.text_input("关键词")

    params: dict[str, Any] = {}
    if isinstance(picked_dates, tuple) and len(picked_dates) == 2:
        params["start_date"] = picked_dates[0].isoformat()
        params["end_date"] = picked_dates[1].isoformat()
    if selected_channels:
        params["channels"] = selected_channels
    if selected_region != "全部区域":
        params["region"] = selected_region
    if selected_store != "全部门店":
        params["store_name"] = selected_store
    if selected_business_type != "全部业态":
        params["business_type"] = selected_business_type
    if selected_member_levels:
        params["member_levels"] = selected_member_levels
    if selected_voice_type != "全部":
        params["sentiment"] = VOICE_TYPE_TO_SENTIMENT[selected_voice_type]
    if keyword:
        params["keyword"] = keyword
    return params


def render_metric_grid(metrics: list[dict[str, Any]], columns_per_row: int = 6) -> None:
    if not metrics:
        return
    columns_per_row = max(1, columns_per_row)
    for offset in range(0, len(metrics), columns_per_row):
        row = metrics[offset : offset + columns_per_row]
        cols = st.columns(len(row))
        for col, metric in zip(cols, row):
            col.metric(str(metric.get("label", "")), str(metric.get("value", "-")), str(metric.get("delta", "")))
    style_metric_cards()


def render_sentiment_badges() -> None:
    cols = st.columns([1, 1, 6])
    with cols[0]:
        try:
            badge("正向", type="success")
        except Exception:
            st.success("正向")
    with cols[1]:
        try:
            badge("负向", type="error")
        except Exception:
            st.error("负向")


def overview_metrics(summary: dict[str, Any]) -> list[dict[str, Any]]:
    total = int(summary.get("total") or summary.get("total_records") or 0)
    positive = int(summary.get("positive_count") or summary.get("positive") or 0)
    neutral = int(summary.get("neutral_count") or summary.get("neutral") or 0)
    negative = int(summary.get("negative_count") or summary.get("negative") or 0)
    nps = nps_from_summary(summary)
    return [
        {"label": "声音总量", "value": f"{total:,}", "delta": "当前筛选"},
        {"label": "正向声音数", "value": f"{positive:,}", "delta": f"{as_percent(summary.get('positive_rate')):.1f}%"},
        {"label": "中性声音数", "value": f"{neutral:,}", "delta": f"{as_percent(summary.get('neutral_rate')):.1f}%"},
        {"label": "负向声音数", "value": f"{negative:,}", "delta": f"{as_percent(summary.get('negative_rate')):.1f}%"},
        {"label": "NPS得分", "value": f"{nps:.1f}", "delta": "推荐者-贬损者"},
        {"label": "平均响应时效", "value": "-", "delta": "待接入处理时长"},
    ]


def fetch_sentiment_payloads(filters: dict[str, Any]) -> dict[str, dict[str, Any]]:
    payloads = {}
    selected_sentiment = filters.get("sentiment")
    sentiment_keys = [selected_sentiment] if selected_sentiment in SENTIMENTS else list(SENTIMENTS.keys())
    for key in sentiment_keys:
        params = dict(filters)
        params.pop("sentiment", None)
        payloads[key] = fetch(f"/api/v1/dashboard/{key}", params=params, fallback={})
    return payloads


def stacked_distribution(payloads: dict[str, dict[str, Any]], distribution_key: str) -> pd.DataFrame:
    rows = []
    for sentiment, payload in payloads.items():
        for item in payload.get(distribution_key, []) or []:
            rows.append(
                {
                    "维度": item.get("name") or "-",
                    "声音类型": SENTIMENT_LABELS[sentiment],
                    "数量": int(item.get("value") or 0),
                }
            )
    return pd.DataFrame(rows)


def render_stacked_bar(title: str, df: pd.DataFrame) -> list[str]:
    st.markdown(f"#### {title}")
    if df.empty:
        empty_table(["维度", "声音类型", "数量"], "暂无分布数据")
        return []
    totals = df.groupby("维度")["数量"].sum().sort_values(ascending=False)
    ordered_values = list(totals.index)
    fig = px.bar(
        df,
        y="维度",
        x="数量",
        color="声音类型",
        text="数量",
        orientation="h",
        color_discrete_map=COLOR_MAP,
        barmode="stack",
        category_orders={"维度": list(reversed(ordered_values))},
    )
    chart_height = max(380, min(760, 120 + 46 * len(ordered_values)))
    apply_chart_layout(fig, chart_height)
    fig.update_layout(margin=dict(l=132, r=38, t=48, b=46), bargap=0.24, uniformtext_minsize=10, uniformtext_mode="hide")
    fig.update_traces(texttemplate="%{x}", textposition="inside", cliponaxis=False)
    fig.update_xaxes(title_text="数量", automargin=True)
    fig.update_yaxes(title_text="", automargin=True)
    st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("stacked_bar", title, df.to_dict("records")))
    return ordered_values


def render_trend_chart(title: str, filters: dict[str, Any], metrics: list[str] | None = None, height: int = 420) -> None:
    granularity = st.session_state.get("trend_granularity", "month")
    params = {**filters, "granularity": granularity}
    if metrics:
        params["metrics"] = metrics
    payload = fetch("/api/v1/dashboard/analysis/trend", params=params, fallback={})
    trend_items = items(payload)
    st.markdown(f"#### {title}")
    if not trend_items:
        metric_columns = metrics or ["total_count", "positive_rate", "negative_rate", "nps"]
        empty_table(["周期", *[METRIC_LABELS.get(col, col) for col in metric_columns]], "暂无趋势数据")
        return
    df = pd.DataFrame(trend_items)
    x_col = "period" if "period" in df.columns else df.columns[0]
    df["显示周期"] = df[x_col].map(lambda value: format_period_label(value, granularity))
    numeric_cols = [col for col in df.columns if col != x_col and pd.api.types.is_numeric_dtype(df[col])]
    if not numeric_cols:
        st.dataframe(df, use_container_width=True, hide_index=True)
        return
    chart_cols = {col: METRIC_LABELS.get(col, col) for col in numeric_cols}
    chart_df = df[["显示周期", *numeric_cols]].rename(columns=chart_cols)
    fig = px.line(chart_df, x="显示周期", y=list(chart_cols.values()), markers=True, labels={"value": "指标值", "variable": "指标"})
    fig.update_xaxes(type="category", title_text="")
    apply_chart_layout(fig, height)
    st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("trend", title, filters, metrics))


def render_dimension_trend(title: str, dimension_param: str, values: list[str], base_filters: dict[str, Any], sentiment: str | None = None) -> None:
    st.markdown(f"#### {title}")
    if not values:
        empty_table(["周期", "维度", "数量"], "暂无维度数据")
        return
    selected_values = values[:5]
    granularity = st.session_state.get("trend_granularity", "month")
    rows = []
    for value in selected_values:
        params = {**base_filters, dimension_param: value, "granularity": granularity, "metrics": ["total_count"]}
        if sentiment:
            params["sentiment"] = sentiment
        payload = fetch("/api/v1/dashboard/analysis/trend", params=params, fallback={})
        for item in items(payload):
            rows.append({"周期": format_period_label(item.get("period"), granularity), "维度": value, "数量": item.get("total_count", 0)})
    df = pd.DataFrame(rows)
    if df.empty:
        empty_table(["周期", "维度", "数量"], "暂无趋势数据")
        return
    fig = px.line(df, x="周期", y="数量", color="维度", markers=True)
    fig.update_xaxes(type="category", title_text="")
    apply_chart_layout(fig, 400)
    st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("dimension_trend", title, dimension_param, values, base_filters, sentiment))


def ranking_dataframe(payload: dict[str, Any], name_label: str, value_label: str = "数量") -> pd.DataFrame:
    rows = []
    for index, item in enumerate(items(payload), start=1):
        rows.append({"排名": index, name_label: item.get("name") or item.get("label") or "-", value_label: item.get("value", 0)})
    return pd.DataFrame(rows)


def render_ranking(title: str, payload: dict[str, Any], name_label: str, key: str) -> str | None:
    st.markdown(f"#### {title}")
    df = ranking_dataframe(payload, name_label)
    if df.empty:
        empty_table(["排名", name_label, "数量"], "暂无排行数据")
        return None
    st.dataframe(df, use_container_width=True, hide_index=True)
    selected = st.selectbox("下钻对象", options=df[name_label].tolist(), key=key)
    return selected


def sample_comments(payload: dict[str, Any], limit: int = 80) -> pd.DataFrame:
    records = payload.get("records") or payload.get("items") or []
    rows = []
    for row in records[:limit]:
        category = row.get("ai_cat_level1") or row.get("category_level_1") or row.get("cat_level1")
        category2 = row.get("ai_cat_level2") or row.get("category_level_2") or row.get("cat_level2")
        category3 = row.get("ai_cat_level3") or row.get("category_level_3") or row.get("cat_level3")
        category_text = " / ".join([str(item) for item in [category, category2, category3] if str(item or "").strip()]) or "-"
        repeat_count = int(row.get("repeat_count") or 1)
        rows.append(
            {
                "日期": row.get("data_date") or row.get("order_date"),
                "情感": row.get("ai_eval_type") or row.get("sentiment_label") or row.get("sentiment") or "-",
                "渠道": row.get("channel") or row.get("order_channel"),
                "区域": row.get("region"),
                "门店": row.get("store_name") or row.get("shop_name"),
                "商品": row.get("product_name") or "-",
                "内容": row.get("content_text"),
                "分类": category_text,
                "重复次数": repeat_count,
            }
        )
    df = pd.DataFrame(rows, columns=COMMENT_COLUMNS)
    if "日期" in df.columns:
        df["日期"] = df["日期"].map(format_period_label)
    return df


def render_comment_details(df: pd.DataFrame, title: str = "明细数据", max_cards: int = 30) -> None:
    st.markdown(f"#### {title}")
    if df.empty:
        empty_table(COMMENT_COLUMNS, "暂无明细数据")
        return
    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
        height=min(720, 110 + len(df) * 36),
        column_config={
            "内容": st.column_config.TextColumn("内容", width="large"),
            "分类": st.column_config.TextColumn("分类", width="medium"),
            "商品": st.column_config.TextColumn("商品", width="medium"),
        },
    )


def render_payload_trend(title: str, trend_items: list[dict[str, Any]], key_context: Any | None = None) -> None:
    st.markdown(f"#### {title}")
    if not trend_items:
        empty_table(["周期", "总量", "正向", "中性", "负向", "退货/售后"], "暂无趋势数据")
        return
    df = pd.DataFrame(trend_items)
    df["周期"] = df.get("period", pd.Series(dtype=str)).map(lambda value: format_period_label(value, "month"))
    rename_map = {
        "total_count": "总量",
        "positive_count": "正向",
        "neutral_count": "中性",
        "negative_count": "负向",
        "return_count": "退货/售后",
    }
    value_cols = [col for col in rename_map if col in df.columns]
    chart_df = df[["周期", *value_cols]].rename(columns=rename_map)
    fig = px.line(chart_df, x="周期", y=[rename_map[col] for col in value_cols], markers=True)
    apply_chart_layout(fig, 420)
    st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("payload_trend", title, trend_items, key_context))


def render_distribution_chart(
    title: str,
    payload_items: list[dict[str, Any]],
    value_name: str = "数量",
    key_context: Any | None = None,
    max_items: int | None = None,
    chart_height: int | None = None,
    show_full_table: bool = False,
) -> None:
    st.markdown(f"#### {title}")
    rows = [{"名称": item.get("name") or "-", value_name: int(item.get("value") or item.get("count") or 0)} for item in payload_items]
    df = pd.DataFrame(rows)
    if df.empty or value_name not in df.columns or not int(df[value_name].sum() or 0):
        empty_table(["名称", value_name], "暂无分布数据")
        return
    df = df.sort_values(value_name, ascending=False)
    chart_df = df.copy()
    if max_items and len(chart_df) > max_items:
        head = chart_df.head(max_items).copy()
        tail_total = int(chart_df.iloc[max_items:][value_name].sum())
        if tail_total:
            head = pd.concat(
                [head, pd.DataFrame([{"名称": f"其他{len(chart_df) - max_items}项", value_name: tail_total}])],
                ignore_index=True,
            )
        chart_df = head
    chart_df = chart_df.sort_values(value_name, ascending=True)
    fig = px.bar(chart_df, x=value_name, y="名称", orientation="h", text=value_name)
    fig.update_traces(textposition="outside", cliponaxis=False)
    height = chart_height or min(560, max(360, 32 * len(chart_df) + 120))
    apply_chart_layout(fig, height)
    fig.update_layout(margin=dict(l=128, r=44, t=48, b=42), bargap=0.28)
    st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("distribution", title, chart_df.to_dict("records"), key_context))
    if show_full_table and max_items and len(df) > max_items:
        with st.expander(f"{title}完整明细", expanded=False):
            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True,
                height=min(460, 90 + len(df) * 34),
            )


def render_share_donut(title: str, payload_items: list[dict[str, Any]], key_context: Any | None = None) -> None:
    st.markdown(f"#### {title}")
    rows = [
        {
            "名称": item.get("name") or "-",
            "数量": int(item.get("value") or item.get("count") or 0),
            "占比": float(item.get("percentage") or 0),
        }
        for item in payload_items
    ]
    df = pd.DataFrame(rows)
    if df.empty or not int(df["数量"].sum() or 0):
        empty_table(["名称", "数量", "占比"], "暂无占比数据")
        return
    fig = px.pie(df, names="名称", values="数量", hole=0.45, hover_data=["占比"])
    fig.update_traces(textposition="inside", textinfo="percent+label")
    apply_chart_layout(fig, 420)
    st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("share_donut", title, rows, key_context))
    st.dataframe(
        df.sort_values("数量", ascending=False),
        use_container_width=True,
        hide_index=True,
        height=min(360, 90 + len(df) * 36),
        column_config={"占比": st.column_config.NumberColumn("占比", format="%.2f%%")},
    )


def render_channel_category_chart(title: str, payload_items: list[dict[str, Any]], key_context: Any | None = None) -> None:
    st.markdown(f"#### {title}")
    rows = [
        {
            "渠道": item.get("channel") or "未标注渠道",
            "AI一级分类": item.get("category") or "未分类",
            "数量": int(item.get("value") or item.get("count") or 0),
            "渠道内占比": float(item.get("percentage") or 0),
        }
        for item in payload_items
    ]
    df = pd.DataFrame(rows)
    if df.empty or not int(df["数量"].sum() or 0):
        empty_table(["渠道", "AI一级分类", "数量", "渠道内占比"], "暂无渠道AI分类数据")
        return
    totals = df.groupby("渠道")["数量"].sum().sort_values(ascending=False)
    fig = px.bar(
        df,
        y="渠道",
        x="数量",
        color="AI一级分类",
        text="数量",
        orientation="h",
        barmode="stack",
        category_orders={"渠道": list(reversed(totals.index.tolist()))},
        hover_data=["渠道内占比"],
    )
    fig.update_traces(textposition="inside", cliponaxis=False)
    apply_chart_layout(fig, max(420, 120 + 48 * len(totals)))
    fig.update_layout(margin=dict(l=132, r=38, t=48, b=46), bargap=0.24)
    st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("channel_category", title, rows, key_context))


def render_store_drilldown(store_name: str, filters: dict[str, Any], sentiment: str) -> None:
    with st.expander(f"{store_name} 下钻", expanded=True):
        params = {**filters, "store_name": store_name, "sentiment": sentiment}
        render_trend_chart("月度趋势", params, ["total_count"])
        payload = fetch(f"/api/v1/dashboard/{sentiment}", params={**filters, "store_name": store_name, "limit": 80}, fallback={})
        comments = sample_comments(payload)
        if not comments.empty:
            render_comment_details(comments, "门店代表性评论")
        else:
            empty_table(COMMENT_COLUMNS, "暂无代表性评论")


def render_product_drilldown(product_name: str, filters: dict[str, Any], sentiment: str | None = None, order_type: str | None = None) -> None:
    with st.expander(f"{product_name} 下钻", expanded=True):
        params = {**filters, "product_name": product_name, "limit": 120}
        if sentiment:
            params["sentiment"] = sentiment
        if order_type:
            params["order_type"] = order_type
        detail = fetch("/api/v1/dashboard/product-detail", params=params, fallback={})
        metrics = detail.get("metrics") or {}
        render_metric_grid(
            [
                {"label": "商品声音总量", "value": f"{int(metrics.get('total_count') or 0):,}", "delta": "精确商品下钻"},
                {"label": "正向 / 中性 / 负向", "value": f"{int(metrics.get('positive_count') or 0)} / {int(metrics.get('neutral_count') or 0)} / {int(metrics.get('negative_count') or 0)}", "delta": "情感结构"},
                {"label": "退货/售后", "value": f"{int(metrics.get('return_count') or 0):,}", "delta": "售后标记"},
                {"label": "重复投诉组", "value": f"{int(metrics.get('repeat_group_count') or 0):,}", "delta": f"合并 {int(metrics.get('repeat_item_count') or 0):,} 条"},
                {"label": "涉及门店", "value": f"{int(metrics.get('affected_store_count') or 0):,}", "delta": "影响范围"},
            ]
        )
        render_local_insight(
            "商品下钻本地洞察",
            {
                "total": metrics.get("total_count", 0),
                "positive_count": metrics.get("positive_count", 0),
                "neutral_count": metrics.get("neutral_count", 0),
                "negative_count": metrics.get("negative_count", 0),
                "negative_rate": metrics.get("negative_rate", 0),
                "_summary_text": (
                    f"{product_name} 当前共 {int(metrics.get('total_count') or 0):,} 条声音，"
                    f"退货/售后 {int(metrics.get('return_count') or 0):,} 条，"
                    f"重复投诉 {int(metrics.get('repeat_group_count') or 0):,} 组，"
                    f"涉及门店 {int(metrics.get('affected_store_count') or 0):,} 家。"
                ),
            },
            highlights=[
                f"高频问题：{', '.join(top_names(detail.get('issue_distribution') or [])) or '暂无'}",
                f"主要渠道：{', '.join(top_names(detail.get('channel_distribution') or [])) or '暂无'}",
                f"主要门店：{', '.join(top_names(detail.get('store_distribution') or [])) or '暂无'}",
            ],
            recommendations=["优先合并重复投诉后看影响范围，再按问题分类和门店分布安排处理。"],
        )
        chart_context = {"product": product_name, "sentiment": sentiment, "order_type": order_type}
        render_payload_trend("商品月度多指标趋势", detail.get("monthly_trend") or [], chart_context)

        c1, c2 = st.columns(2)
        with c1:
            render_distribution_chart("商品问题分类分布", detail.get("issue_distribution") or [], key_context=chart_context)
        with c2:
            render_distribution_chart("商品区域分布", detail.get("region_distribution") or [], key_context=chart_context)
        c3, c4 = st.columns(2)
        with c3:
            render_distribution_chart("商品渠道分布", detail.get("channel_distribution") or [], key_context=chart_context)
        with c4:
            render_distribution_chart("商品门店分布", detail.get("store_distribution") or [], key_context=chart_context)

        repeated = sample_comments({"records": detail.get("repeated_complaints") or []}, limit=120)
        if not repeated.empty:
            render_comment_details(repeated, "重复投诉合并明细")
        else:
            empty_table(COMMENT_COLUMNS, "暂无重复投诉")

        merged = sample_comments({"records": detail.get("merged_records") or detail.get("records") or []}, limit=120)
        render_comment_details(merged, "商品明细数据（重复投诉已合并）")


def category_top_from_records(payload: dict[str, Any]) -> pd.DataFrame:
    counter: dict[str, int] = {}
    for row in payload.get("records") or payload.get("items") or []:
        key = row.get("ai_cat_level1") or row.get("category_level_1") or row.get("cat_level1") or "未分类"
        counter[str(key or "未分类")] = counter.get(str(key or "未分类"), 0) + 1
    rows = [{"排名": idx, "分类": key, "数量": value} for idx, (key, value) in enumerate(sorted(counter.items(), key=lambda item: item[1], reverse=True), start=1)]
    return pd.DataFrame(rows, columns=["排名", "分类", "数量"])


def render_overview_tab(filters: dict[str, Any], overview: dict[str, Any], payloads: dict[str, dict[str, Any]]) -> None:
    colored_header(label="顾客声音总览", description="实时数据概览", color_name="blue-70")
    render_sentiment_badges()
    with stylable_container(
        key="dashboard_overview_metric_card",
        css_styles=VERDANA_CARD_CSS,
    ):
        render_metric_grid(overview_metrics(overview))
    st.session_state.setdefault("trend_granularity", "month")
    st.radio("时间粒度", ["day", "week", "month", "quarter"], horizontal=True, key="trend_granularity")

    chart_col1, chart_col2 = st.columns(2)
    with chart_col1:
        channel_values = render_stacked_bar("各渠道正/中/负向占比及数量", stacked_distribution(payloads, "channel_distribution"))
    with chart_col2:
        region_values = render_stacked_bar("各区域正/中/负向占比及数量", stacked_distribution(payloads, "region_distribution"))

    structure = fetch("/api/v1/dashboard/structure", params=filters, fallback={})
    colored_header(label="结构分析", description="补充渠道占比、AI分类和渠道内AI分类结构。", color_name="violet-70")
    share_col, eval_col = st.columns(2)
    with share_col:
        render_share_donut("渠道占比分析", structure.get("channel_share") or [], key_context=filters)
    with eval_col:
        render_distribution_chart("AI情感分类分析", structure.get("ai_eval_type_distribution") or [], key_context={**filters, "type": "eval"}, chart_height=420)
    cat_col1, cat_col2 = st.columns([1, 1.15])
    with cat_col1:
        render_distribution_chart("AI一级分类分析", structure.get("ai_cat_level1_distribution") or [], key_context={**filters, "type": "cat1"}, chart_height=430)
    with cat_col2:
        render_channel_category_chart("各渠道AI一级分类分布", structure.get("channel_ai_cat_level1") or [], key_context=filters)
    render_distribution_chart(
        "AI分类标签分析（二级）",
        structure.get("ai_cat_level2_distribution") or [],
        key_context={**filters, "type": "cat2"},
        max_items=14,
        chart_height=500,
        show_full_table=True,
    )
    render_distribution_chart(
        "AI三级问题点分析",
        structure.get("ai_cat_level3_distribution") or [],
        key_context={**filters, "type": "cat3"},
        max_items=14,
        chart_height=500,
        show_full_table=True,
    )

    detail_card_css = (
        VERDANA_CARD_CSS
        + "margin:16px 0 24px;"
        "overflow:visible;"
    )

    colored_header(label="单渠道明细", description="每个渠道独立展示核心指标与趋势，不再压在左侧栏内。", color_name="orange-70")
    if channel_values:
        for selected in channel_values:
            detail_filters = {**filters, "channel": selected}
            detail_overview = fetch("/api/v1/dashboard/overview", params=detail_filters, fallback={})
            detail_structure = fetch("/api/v1/dashboard/structure", params=detail_filters, fallback={})
            with stylable_container(
                key=stable_chart_key("overview_channel_detail_card", filters, selected),
                css_styles=detail_card_css,
            ):
                header_cols = st.columns([2, 5])
                header_cols[0].markdown(f"#### {selected} 明细")
                header_cols[1].caption("按当前筛选条件统计该渠道的声音量、情感占比、AI分类结构和趋势。")
                render_metric_grid(overview_metrics(detail_overview), columns_per_row=4)
                channel_detail_cols = st.columns([1.35, 1])
                with channel_detail_cols[0]:
                    render_trend_chart(f"{selected} 月度趋势", detail_filters, ["total_count", "positive_rate", "negative_rate"], height=460)
                with channel_detail_cols[1]:
                    render_distribution_chart(
                        f"{selected} AI一级分类",
                        detail_structure.get("ai_cat_level1_distribution") or [],
                        key_context={**detail_filters, "channel_cat1": selected},
                        chart_height=460,
                    )
                render_distribution_chart(
                    f"{selected} AI分类标签（二级）",
                    detail_structure.get("ai_cat_level2_distribution") or [],
                    key_context={**detail_filters, "channel_cat2": selected},
                    max_items=10,
                    chart_height=440,
                    show_full_table=True,
                )
                render_distribution_chart(
                    f"{selected} AI三级问题点",
                    detail_structure.get("ai_cat_level3_distribution") or [],
                    key_context={**detail_filters, "channel_cat3": selected},
                    max_items=10,
                    chart_height=440,
                    show_full_table=True,
                )
    else:
        empty_table(["渠道", "声音总量", "正向率", "负向率"], "暂无单渠道明细数据")

    colored_header(label="单区域明细", description="区域下钻单独展示，避免与渠道明细抢占版面。", color_name="green-70")
    if region_values:
        selected = st.selectbox("区域", region_values, key="overview_region_drill")
        detail_filters = {**filters, "region": selected}
        detail_overview = fetch("/api/v1/dashboard/overview", params=detail_filters, fallback={})
        with stylable_container(
            key=stable_chart_key("overview_region_detail_card", filters, selected),
            css_styles=detail_card_css,
        ):
            render_metric_grid(overview_metrics(detail_overview), columns_per_row=4)
            render_trend_chart(f"{selected} 月度趋势", detail_filters, ["total_count", "positive_rate", "negative_rate"], height=460)
    else:
        empty_table(["区域", "声音总量", "正向率", "负向率"], "暂无单区域明细数据")

    with st.expander("NPS 人群细分与渠道对比", expanded=True):
        nps_rows = pd.DataFrame(
            [
                {"人群": "推荐者", "数量": overview.get("positive_count", 0)},
                {"人群": "中立者", "数量": overview.get("neutral_count", 0)},
                {"人群": "贬损者", "数量": overview.get("negative_count", 0)},
            ]
        )
        c1, c2 = st.columns(2)
        with c1:
            st.plotly_chart(
                px.pie(nps_rows, names="人群", values="数量", hole=0.45),
                use_container_width=True,
                key=stable_chart_key("overview_nps_pie", filters, overview),
            )
        with c2:
            channel_df = stacked_distribution(payloads, "channel_distribution")
            if not channel_df.empty:
                pivot = channel_df.pivot_table(index="维度", columns="声音类型", values="数量", aggfunc="sum", fill_value=0)
                pivot["NPS得分"] = ((pivot.get("正向", 0) - pivot.get("负向", 0)) / pivot.sum(axis=1).replace(0, 1) * 100).round(1)
                st.bar_chart(pivot[["NPS得分"]], use_container_width=True)


def render_sentiment_tab(filters: dict[str, Any], sentiment: str) -> None:
    label = SENTIMENT_LABELS[sentiment]
    colored_header(label=f"{label}声音", description=f"{label}顾客反馈结构与明细", color_name="green-70" if sentiment == "positive" else "red-70")
    try:
        badge(label, type="success" if sentiment == "positive" else "error")
    except Exception:
        st.caption(label)
    payload = fetch(f"/api/v1/dashboard/{sentiment}", params=filters, fallback={})
    all_overview = fetch("/api/v1/dashboard/overview", params=filters, fallback={})
    total = int(all_overview.get("total") or 0)
    count = int(payload.get("count") or payload.get("total") or 0)
    sample = payload.get("records") or payload.get("items") or []

    if sentiment == "positive":
        praise = sum(1 for row in sample if any(word in str(row.get("content_text") or "") for word in ["表扬", "赞", "感谢"]))
        member_count = sum(1 for row in sample if row.get("member_level"))
        metrics = [
            {"label": "正向声音数", "value": f"{count:,}", "delta": f"{(count / total * 100) if total else 0:.1f}%"},
            {"label": "好评样本数", "value": f"{count:,}", "delta": "AI 正向"},
            {"label": "表扬数", "value": praise, "delta": "样本关键词"},
            {"label": "会员好评占比", "value": f"{(member_count / len(sample) * 100) if sample else 0:.1f}%", "delta": "当前页样本"},
            {"label": "CSAT满意度", "value": f"{(count / total * 100) if total else 0:.1f}%", "delta": "正向/总量"},
        ]
    else:
        source_ids = [row.get("source_id") for row in sample if row.get("source_id")]
        duplicate_count = len(source_ids) - len(set(source_ids))
        timeout_rows = [row for row in sample if str(row.get("process_status") or "") not in {"已处理", "completed"}]
        metrics = [
            {"label": "负向总数", "value": f"{count:,}", "delta": f"{(count / total * 100) if total else 0:.1f}%"},
            {"label": "重复投诉率", "value": f"{(duplicate_count / len(source_ids) * 100) if source_ids else 0:.1f}%", "delta": "按 source_id 样本"},
            {"label": "处理超时数", "value": len(timeout_rows), "delta": "当前页样本"},
            {"label": "CES平均分", "value": f"{min(5, 1 + len(timeout_rows) / max(len(sample), 1) * 4):.1f}", "delta": "费力估算"},
        ]
    render_metric_grid(metrics)
    render_local_insight(
        f"{label}情感本地分析",
        {
            "total": count,
            "positive_count": count if sentiment == "positive" else 0,
            "negative_count": count if sentiment == "negative" else 0,
            "positive_rate": (count / total) if sentiment == "positive" and total else 0,
            "negative_rate": (count / total) if sentiment == "negative" and total else 0,
            "_summary_text": f"当前{label}声音 {count:,} 条，占总量 {(count / total * 100) if total else 0:.1f}%。",
        },
        highlights=[
            f"高频渠道：{', '.join(top_names(payload.get('channel_distribution') or [])) or '暂无'}",
            f"高频区域：{', '.join(top_names(payload.get('region_distribution') or [])) or '暂无'}",
            f"高频门店：{', '.join(top_names(payload.get('store_distribution') or [])) or '暂无'}",
        ],
    )

    mode = st.radio("趋势对比", ["环比", "同比"], horizontal=True, key=f"{sentiment}_trend_mode")
    st.caption(f"当前趋势视图：{mode}")
    c1, c2 = st.columns(2)
    with c1:
        channel_values = [item.get("name") for item in payload.get("channel_distribution", []) if item.get("name")]
        render_dimension_trend(f"各渠道{label}声音趋势", "channel", channel_values, filters, sentiment)
    with c2:
        region_values = [item.get("name") for item in payload.get("region_distribution", []) if item.get("name")]
        render_dimension_trend(f"各区域{label}声音趋势", "region", region_values, filters, sentiment)

    c3, c4 = st.columns(2)
    with c3:
        store_payload = fetch("/api/v1/dashboard/store-ranking", params={**filters, "sentiment": sentiment, "limit": 20}, fallback={})
        selected_store = render_ranking(f"门店{label}声音 TOP 榜", store_payload, "门店", f"{sentiment}_store_ranking")
        if selected_store:
            render_store_drilldown(selected_store, filters, sentiment)
    with c4:
        cat_df = category_top_from_records(payload)
        st.markdown(f"#### 各类{label}声音 TOP 榜")
        if cat_df.empty:
            empty_table(["排名", "分类", "数量"], "暂无分类数据")
        else:
            st.dataframe(cat_df, use_container_width=True, hide_index=True)
            selected_cat = st.selectbox("分类下钻", cat_df["分类"].tolist(), key=f"{sentiment}_cat_drill")
            with st.expander(f"{selected_cat} 二级明细", expanded=True):
                detail_rows = [
                    row
                    for row in sample
                    if (row.get("ai_cat_level1") or row.get("category_level_1") or row.get("cat_level1") or "未分类") == selected_cat
                ]
                detail_df = pd.DataFrame(
                    {
                        "二级分类": [row.get("ai_cat_level2") or row.get("category_level_2") or row.get("cat_level2") or "未分类" for row in detail_rows],
                        "三级分类": [row.get("ai_cat_level3") or row.get("category_level_3") or row.get("cat_level3") or "未分类" for row in detail_rows],
                        "内容": [row.get("content_text") for row in detail_rows],
                    }
                )
                if detail_df.empty:
                    empty_table(["二级分类", "三级分类", "内容"], "暂无分类明细")
                else:
                    st.dataframe(
                        detail_df,
                        use_container_width=True,
                        hide_index=True,
                        height=min(560, 100 + len(detail_df) * 38),
                        column_config={"内容": st.column_config.TextColumn("内容", width="large")},
                    )

    if sentiment == "positive":
        praise_rows = [
            row
            for row in sample
            if any(word in str(row.get("content_text") or "") for word in ["表扬", "赞", "感谢"])
        ]
        st.markdown("#### 表扬员工 TOP 榜")
        if praise_rows:
            df = pd.DataFrame(
                [
                    {
                        "员工姓名": row.get("last_operator") or row.get("after_sale_creator_name") or "未识别",
                        "所属门店": row.get("store_name") or row.get("shop_name"),
                        "代表性评论": row.get("content_text"),
                    }
                    for row in praise_rows
                ]
            )
            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True,
                height=min(560, 100 + len(df) * 38),
                column_config={"代表性评论": st.column_config.TextColumn("代表性评论", width="large")},
            )
        else:
            empty_table(PRAISE_COLUMNS, "当前样本中暂无表扬员工记录")
    else:
        st.markdown("#### 处理超时预警")
        warning_rows = [
            {
                "声音ID": row.get("id") or row.get("source_id"),
                "顾客内容": row.get("content_text"),
                "门店": row.get("store_name") or row.get("shop_name"),
                "渠道": row.get("channel") or row.get("order_channel"),
                "紧急程度": "红色" if str(row.get("process_status") or "") not in {"已处理", "completed"} else "已处理",
            }
            for row in sample
            if str(row.get("process_status") or "") not in {"已处理", "completed"}
        ]
        if warning_rows:
            st.dataframe(
                pd.DataFrame(warning_rows),
                use_container_width=True,
                hide_index=True,
                height=min(620, 110 + len(warning_rows) * 38),
                column_config={"顾客内容": st.column_config.TextColumn("顾客内容", width="large")},
            )
            st.download_button(
                "导出待处理列表",
                pd.DataFrame(warning_rows).to_csv(index=False).encode("utf-8-sig"),
                file_name="negative_timeout_warning.csv",
                mime="text/csv",
            )
        else:
            empty_table(WARNING_COLUMNS, "当前样本中暂无未处理预警")


def render_product_tab(filters: dict[str, Any]) -> None:
    good_tab, bad_tab, return_tab = st.tabs(["商品好评 TOP 榜", "商品差评 TOP 榜", "商品退货 TOP 榜"])
    with good_tab:
        payload = fetch("/api/v1/dashboard/product-ranking", params={**filters, "sentiment": "positive", "limit": 30}, fallback={})
        selected = render_ranking("商品好评 TOP 榜", payload, "商品", "product_good")
        if selected:
            render_product_drilldown(selected, filters, "positive")
    with bad_tab:
        payload = fetch("/api/v1/dashboard/product-ranking", params={**filters, "sentiment": "negative", "limit": 30}, fallback={})
        selected = render_ranking("商品差评 TOP 榜", payload, "商品", "product_bad")
        if selected:
            render_product_drilldown(selected, filters, "negative")
    with return_tab:
        payload = fetch("/api/v1/dashboard/product-ranking", params={**filters, "order_type": "售后", "limit": 30}, fallback={})
        selected = render_ranking("商品退货 TOP 榜", payload, "商品", "product_return")
        if selected:
            render_product_drilldown(selected, filters, order_type="售后")


def render_touchpoint_matrix(filters: dict[str, Any], stores: list[str]) -> None:
    touchpoints = ["入口引导", "货架导购", "收银效率", "员工态度", "售后响应"]
    if not stores:
        empty_table(["门店", "服务触点", "满意度"], "暂无服务触点数据")
        return
    rows = []
    for store in stores[:8]:
        for touchpoint in touchpoints:
            payload = fetch("/api/v1/dashboard/overview", params={**filters, "store_name": store, "keyword": touchpoint}, fallback={})
            positive_rate = as_percent(payload.get("positive_rate"))
            score = round(max(1.0, min(5.0, positive_rate / 20 if positive_rate else 3.0)), 1)
            rows.append({"门店": store, "服务触点": touchpoint, "满意度": score})
    df = pd.DataFrame(rows)
    if df.empty:
        empty_table(["门店", "服务触点", "满意度"], "暂无服务触点数据")
        return
    matrix = df.pivot_table(index="服务触点", columns="门店", values="满意度", aggfunc="mean", fill_value=0).round(1)
    if matrix.empty:
        empty_table(["门店", "服务触点", "满意度"], "暂无服务触点数据")
        return
    heatmap = go.Heatmap(
        z=matrix.values,
        x=matrix.columns.tolist(),
        y=matrix.index.tolist(),
        colorscale="RdYlGn",
        zmin=1,
        zmax=5,
        text=matrix.astype(str).values,
        hovertemplate="门店：%{x}<br>触点：%{y}<br>满意度：%{z}<extra></extra>",
    )
    fig = go.Figure(data=heatmap)
    try:
        fig.update_traces(texttemplate="%{text}", textfont={"size": 12})
    except Exception:
        pass
    apply_chart_layout(fig, 420)
    try:
        st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("touchpoint_matrix", filters, stores[:8], matrix.to_dict()))
    except Exception as exc:
        st.warning(f"服务触点图表暂无法渲染，已切换为明细表：{exc}")
        st.dataframe(df, use_container_width=True, hide_index=True)
    selected_store = st.selectbox("触点下钻门店", stores[:8], key="touchpoint_store")
    selected_touchpoint = st.selectbox("服务触点", touchpoints, key="touchpoint_name")
    with st.expander("门店触点评论列表", expanded=True):
        payload = fetch("/api/v1/dashboard/negative", params={**filters, "store_name": selected_store, "keyword": selected_touchpoint, "limit": 80}, fallback={})
        comments = sample_comments(payload)
        if comments.empty:
            empty_table(COMMENT_COLUMNS, "暂无该触点评论")
        else:
            render_comment_details(comments, "门店触点评论明细")


def render_experience_tab(filters: dict[str, Any], overview: dict[str, Any], options: dict[str, Any]) -> None:
    c1, c2 = st.columns([1.4, 1])
    with c1:
        render_trend_chart("NPS 趋势分析", filters, ["nps"])
    with c2:
        nps_rows = pd.DataFrame(
            [
                {"人群": "推荐者", "数量": overview.get("positive_count", 0)},
                {"人群": "中立者", "数量": overview.get("neutral_count", 0)},
                {"人群": "贬损者", "数量": overview.get("negative_count", 0)},
            ]
        )
        st.markdown("#### NPS 人群占比")
        if int(nps_rows["数量"].sum() or 0) <= 0:
            empty_table(["人群", "数量"], "暂无 NPS 人群数据")
        else:
            fig = px.pie(nps_rows, names="人群", values="数量", hole=0.45)
            apply_chart_layout(fig, 360)
            st.plotly_chart(fig, use_container_width=True, key=stable_chart_key("experience_nps_pie", filters, overview))

    st.markdown("#### 服务触点满意度矩阵")
    stores = clean_options(options.get("store_names") or options.get("stores") or [])
    render_touchpoint_matrix(filters, stores)

    c3, c4 = st.columns(2)
    with c3:
        issue_payload = fetch("/api/v1/dashboard/issue-topn", params={**filters, "limit": 10}, fallback={})
        issue_df = ranking_dataframe(issue_payload, "问题类型", "声音数量")
        st.markdown("#### 客户费力指数 TOP 问题")
        if issue_df.empty:
            empty_table(ISSUE_COLUMNS, "暂无问题数据")
        else:
            issue_df["费力评分"] = (1 + issue_df["声音数量"].rank(pct=True) * 4).round(1)
            st.dataframe(issue_df[["排名", "问题类型", "费力评分", "声音数量"]], use_container_width=True, hide_index=True)
    with c4:
        st.markdown("#### 会员活跃度分析")
        member_levels = clean_options(options.get("member_levels", []))[:4]
        if not member_levels:
            empty_table(["会员等级", "声音数量", "响应率", "平均满意度"], "暂无会员等级数据")
        else:
            member_metrics = []
            for level in member_levels:
                payload = fetch("/api/v1/dashboard/overview", params={**filters, "member_level": level}, fallback={})
                total = int(payload.get("total") or 0)
                satisfaction = as_percent(payload.get("positive_rate"))
                member_metrics.append({"label": level, "value": f"{total:,}", "delta": f"满意度 {satisfaction:.1f}%"})
            render_metric_grid(member_metrics)

    render_trend_chart("体验指标趋势对比", filters, ["nps", "positive_rate", "negative_rate"])


def main() -> None:
    colored_header(label="可视化看板", description="顶部筛选器驱动 5 个看板 Tab；排行榜和图表下钻统一使用展开面板。", color_name="blue-70")

    options = load_filter_options()
    filters = build_filters(options)
    overview = fetch("/api/v1/dashboard/overview", params=filters, fallback={})
    sentiment_payloads = fetch_sentiment_payloads(filters)

    tab1, tab2, tab3, tab4, tab5 = st.tabs(["顾客声音总览", "正向声音", "负向声音", "商品排行榜", "体验指标分析"])
    with tab1:
        render_overview_tab(filters, overview, sentiment_payloads)
    with tab2:
        render_sentiment_tab(filters, "positive")
    with tab3:
        render_sentiment_tab(filters, "negative")
    with tab4:
        render_product_tab(filters)
    with tab5:
        render_experience_tab(filters, overview, options)

    st.divider()
    if st.button("生成报告", type="primary"):
        st.switch_page("pages/03_report.py")


main()
