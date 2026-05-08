from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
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

from frontend.utils.api_client import api_get, api_post, sse_stream
from frontend.utils.field_catalog import FIELD_GROUPS, REQUIRED_FIELDS
from frontend.utils.notification_center import render_notification_center
from frontend.utils.page_style import VERDANA_CARD_CSS, apply_page_style


st.set_page_config(page_title="数据导入与清洗", layout="wide")
apply_page_style()

EMPTY_OPTION = "未映射"
PAGE_SIZE = 50
STATUS_LABELS = {
    "uploaded": "已上传",
    "pending": "待处理",
    "processing": "清洗中",
    "completed": "已完成",
    "failed": "失败",
}
CLEANING_STEPS = [
    "数据校验",
    "按ID合并",
    "空值处理",
    "AI 重新分类",
    "情感标注",
    "关键词提取",
    "写入数据库",
    "清洗报告",
]
SENTIMENT_LABEL_MAP = {
    "positive": "正向",
    "pos": "正向",
    "积极": "正向",
    "好评": "正向",
    "正向": "正向",
    "neutral": "中性",
    "中性": "中性",
    "negative": "负向",
    "neg": "负向",
    "消极": "负向",
    "差评": "负向",
    "负向": "负向",
}


def api_fetch(path: str, params: dict[str, Any] | None = None, fallback: Any | None = None) -> Any:
    try:
        return api_get(path, params=params)
    except Exception as exc:
        st.warning(f"{path} 加载失败：{exc}")
        return {} if fallback is None else fallback


def normalize_status(value: Any) -> str:
    return str(value or "").strip().lower()


def display_status(value: Any) -> str:
    status = normalize_status(value)
    return STATUS_LABELS.get(status, str(value or "-"))


def upload_columns(payload: dict[str, Any]) -> list[str]:
    columns = []
    for item in payload.get("columns_preview", []) or []:
        if isinstance(item, dict):
            column = item.get("column") or item.get("name")
            if column:
                columns.append(str(column))
    return columns


def system_fields() -> list[tuple[str, str, str]]:
    rows = []
    for group_name, fields in FIELD_GROUPS.items():
        for label, field in fields:
            rows.append((group_name, label, field))
    return rows


def _norm(text: Any) -> str:
    return str(text or "").strip().lower().replace(" ", "").replace("_", "")


def guess_mapping(columns: list[str]) -> dict[str, str]:
    normalized_columns = {_norm(column): column for column in columns}
    mapping: dict[str, str] = {}
    for _, label, field in system_fields():
        candidates = [_norm(label), _norm(field)]
        picked = ""
        for candidate in candidates:
            if candidate in normalized_columns:
                picked = normalized_columns[candidate]
                break
        if not picked:
            for column in columns:
                column_key = _norm(column)
                if any(candidate and candidate in column_key for candidate in candidates):
                    picked = column
                    break
        mapping[field] = picked
    return mapping


def init_mapping_widgets(task_id: str, columns: list[str]) -> None:
    state_key = f"mapping_initialized_{task_id}"
    if st.session_state.get(state_key):
        return
    guessed = guess_mapping(columns)
    for _, _, field in system_fields():
        widget_key = f"map_{task_id}_{field}"
        st.session_state[widget_key] = guessed.get(field) or EMPTY_OPTION
    st.session_state[state_key] = True


def collect_mapping(task_id: str) -> dict[str, str]:
    mapping = {}
    for _, _, field in system_fields():
        value = st.session_state.get(f"map_{task_id}_{field}", EMPTY_OPTION)
        mapping[field] = "" if value == EMPTY_OPTION else str(value)
    return mapping


def task_file_name(task: dict[str, Any]) -> str:
    return str(task.get("file_name") or task.get("filename") or "")


def task_step_name(task: dict[str, Any]) -> str:
    return str(task.get("step_name") or task.get("current_step_name") or "")


def format_import_time(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return datetime.now().strftime("%Y%m%d%H%M%S")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%Y%m%d%H%M%S")
    except Exception:
        return text.replace("-", "").replace(":", "").replace("T", "").replace(" ", "")[:14] or datetime.now().strftime("%Y%m%d%H%M%S")


def task_display_name(task: dict[str, Any], index: int, total: int) -> str:
    sequence = max(total - index, 1)
    created_at = task.get("created_at") or task.get("updated_at")
    return str(task.get("task_name") or f"{format_import_time(created_at)}-{sequence:03d}")


def task_progress(task: dict[str, Any]) -> int:
    try:
        return max(0, min(100, int(float(task.get("progress") or 0))))
    except Exception:
        return 0


def normalize_task_rows(tasks: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    total = len(tasks)
    for index, task in enumerate(tasks):
        rows.append(
            {
                "任务名称": task_display_name(task, index, total),
                "文件名": task_file_name(task),
                "状态": display_status(task.get("status")),
                "进度": task_progress(task),
                "当前步骤": task_step_name(task),
                "更新时间": task.get("updated_at") or task.get("created_at"),
                "错误": task.get("error_message") or task.get("message") or "",
            }
        )
    return pd.DataFrame(rows)


def render_step_progress(status: dict[str, Any]) -> None:
    current_step = int(status.get("step") or status.get("current_step") or 0)
    state = normalize_status(status.get("status"))
    total_steps = max(int(status.get("total_steps") or 0), len(CLEANING_STEPS))
    step_names = CLEANING_STEPS + [f"步骤 {index}" for index in range(len(CLEANING_STEPS) + 1, total_steps + 1)]
    completed_steps = total_steps if state == "completed" else max(0, min(current_step - 1, total_steps))
    if state == "processing":
        completed_steps = max(completed_steps, min(current_step, total_steps))
    step_ratio = completed_steps / total_steps if total_steps else 0
    st.progress(step_ratio, text=f"清洗步骤进度：{completed_steps}/{total_steps}")
    cards = []
    for index, name in enumerate(step_names, start=1):
        if state == "completed" or current_step > index:
            step_status = "已完成"
            accent = "var(--voc-success)"
        elif current_step == index:
            step_status = "进行中"
            accent = "var(--voc-primary)"
        elif state == "failed" and current_step == index:
            step_status = "失败"
            accent = "var(--voc-error)"
        else:
            step_status = "等待中"
            accent = "var(--voc-neutral)"
        cards.append(
            "<div class='voc-step-card'>"
            f"<div class='voc-step-index'>步骤 {index}</div>"
            f"<div class='voc-step-name'>{name}</div>"
            f"<div class='voc-step-status' style='color:{accent};'>{step_status}</div>"
            "</div>"
        )
    st.markdown(
        f"<div class='voc-step-grid'>{''.join(cards)}</div>",
        unsafe_allow_html=True,
    )


def render_progress_payload(payload: dict[str, Any], progress_slot, status_slot, stats_slot) -> None:
    progress = task_progress(payload)
    step = payload.get("step") or payload.get("current_step") or 0
    step_name = payload.get("step_name") or payload.get("current_step_name") or ""
    total_steps = max(int(payload.get("total_steps") or 0), len(CLEANING_STEPS))
    progress_slot.progress(progress)
    status_slot.info(f"状态：{display_status(payload.get('status'))} | 步骤：{step}/{total_steps} {step_name}")
    stats = payload.get("stats") or {}
    if stats:
        visible_stats = {key: value for key, value in stats.items() if key not in {"total", "total_rows", "row_count"}}
        if visible_stats:
            stats_text = "；".join(f"{key}: {value}" for key, value in visible_stats.items())
            stats_slot.caption(stats_text)
    message = payload.get("error_message") or payload.get("message") or payload.get("detail")
    if message and normalize_status(payload.get("status")) == "failed":
        st.error(str(message))


def render_preview_table(title: str, payload: dict[str, Any], key_prefix: str) -> None:
    st.markdown(f"#### {title}")
    items = payload.get("items", []) if isinstance(payload, dict) else []
    if not items:
        st.info("暂无数据")
        return

    df = pd.DataFrame(items)
    if df.empty:
        st.info("暂无数据")
        return

    default_columns = [
        column
        for column in [
            "data_date",
            "channel",
            "region",
            "store_name",
            "content_text",
            "eval_type",
            "sentiment",
            "sentiment_label",
            "keywords",
            "category_level_1",
            "category_level_2",
            "product_name",
            "process_status",
        ]
        if column in df.columns
    ]
    if not default_columns:
        default_columns = list(df.columns[: min(12, len(df.columns))])

    selected_columns = st.multiselect(
        "展示列",
        options=list(df.columns),
        default=default_columns,
        key=f"{key_prefix}_columns",
    )
    display_df = df[selected_columns] if selected_columns else df
    st.dataframe(display_df, use_container_width=True, hide_index=True)

    content_column = "content_text" if "content_text" in df.columns else None
    if content_column:
        choices = []
        for index, row in df.head(50).iterrows():
            content = str(row.get(content_column) or "").replace("\n", " ")
            choices.append((index, f"{index + 1}. {content[:80] or '空文本'}"))
        selected = st.selectbox(
            "查看完整文本",
            options=[choice[1] for choice in choices],
            key=f"{key_prefix}_row_select",
        )
        row_index = next(index for index, label in choices if label == selected)
        with st.expander("完整记录", expanded=False):
            st.write(str(df.loc[row_index].get(content_column) or ""))
            st.json(df.loc[row_index].to_dict())


def render_sentiment_compare(task_id: str) -> None:
    payload = api_fetch("/api/v1/data/sentiment-compare", params={"task_id": task_id}, fallback={})
    items = payload.get("items", []) if isinstance(payload, dict) else []
    def cn_label(value: Any) -> str:
        return SENTIMENT_LABEL_MAP.get(str(value or "").strip().lower(), str(value or "未标注"))

    badge_cols = st.columns([1, 1, 5])
    with badge_cols[0]:
        try:
            badge("正向", type="success")
        except Exception:
            st.success("正向")
    with badge_cols[1]:
        try:
            badge("负向", type="error")
        except Exception:
            st.error("负向")

    if payload.get("raw_counts") or payload.get("ai_counts"):
        raw_df = pd.DataFrame(
            [{"标签": cn_label(key), "数量": value, "类型": "原始标签"} for key, value in payload.get("raw_counts", {}).items()]
            + [{"标签": cn_label(key), "数量": value, "类型": "AI标注"} for key, value in payload.get("ai_counts", {}).items()]
        )
        if not raw_df.empty:
            st.plotly_chart(px.bar(raw_df, x="标签", y="数量", color="类型", barmode="group", labels={"标签": "情感标签", "数量": "数量", "类型": "标签来源"}), use_container_width=True)
        st.metric("一致率", f"{payload.get('consistency_rate', 0):.2f}%")
        style_metric_cards()
        st.caption(payload.get("summary", ""))
        return

    if items:
        df = pd.DataFrame(items).rename(columns={"label": "标签", "value": "数量"})
        df["标签"] = df["标签"].map(cn_label)
        st.plotly_chart(px.bar(df, x="标签", y="数量", color="标签", labels={"标签": "情感标签", "数量": "数量"}), use_container_width=True)
        st.caption("AI 情感标注分布。")
    else:
        st.info("暂无情感对比数据")


def render_task_status(task_id: str) -> dict[str, Any]:
    status = api_fetch(f"/api/v1/import/status/{task_id}", fallback={"task_id": task_id})
    progress_slot = st.empty()
    status_slot = st.empty()
    stats_slot = st.empty()
    step_slot = st.empty()
    render_progress_payload(status, progress_slot, status_slot, stats_slot)
    with step_slot.container():
        render_step_progress(status)

    action_cols = st.columns([1, 1, 4])
    with action_cols[0]:
        if st.button("刷新状态", key=f"refresh_{task_id}", use_container_width=True):
            st.rerun()
    with action_cols[1]:
        listen = st.button("监听进度", key=f"listen_{task_id}", use_container_width=True)

    if listen:
        received_updates = 0
        with st.spinner("正在监听清洗进度..."):
            try:
                for payload in sse_stream(f"/api/v1/import/progress/{task_id}", timeout=30):
                    received_updates += 1
                    status = payload
                    render_progress_payload(payload, progress_slot, status_slot, stats_slot)
                    with step_slot.container():
                        render_step_progress(payload)
                    if normalize_status(payload.get("status")) in {"completed", "failed"}:
                        break
            except Exception as exc:
                st.warning(f"进度监听已停止：{exc}")
        if received_updates == 0:
            st.caption("暂未收到新的清洗进度，已保留当前任务状态。可点击刷新状态重新获取。")
    return status


def render_upload_panel() -> None:
    colored_header(label="文件上传", description="上传 Excel/CSV 后自动解析字段", color_name="blue-70")
    uploaded_file = st.file_uploader("上传 .xlsx / .xls / .csv 文件", type=["xlsx", "xls", "csv"])
    if uploaded_file is None:
        st.caption("支持拖拽上传，上传后会自动解析列名、数据类型和前 5 行预览。")
        return

    size_kb = uploaded_file.size / 1024
    file_cols = st.columns(3)
    file_cols[0].metric("文件名", uploaded_file.name)
    file_cols[1].metric("大小", f"{size_kb:.1f} KB")
    file_cols[2].metric("类型", uploaded_file.type or Path(uploaded_file.name).suffix)
    style_metric_cards()

    if st.button("上传并解析", type="primary", use_container_width=True):
        with st.spinner("正在上传并解析字段..."):
            files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type or "application/octet-stream")}
            payload = api_post("/api/v1/import/upload", files=files, timeout=300)
        st.session_state["import_upload_payload"] = payload
        st.session_state["import_active_task_id"] = payload.get("task_id")
        st.success(f"上传完成：{payload.get('filename') or uploaded_file.name}。")
        st.rerun()


def render_mapping_panel(payload: dict[str, Any]) -> None:
    task_id = str(payload.get("task_id") or "")
    columns = upload_columns(payload)
    if not task_id or not columns:
        return

    init_mapping_widgets(task_id, columns)
    colored_header(label="字段映射配置", description="必填字段必须完成映射；系统会按中文字段名和系统字段名做初始匹配。", color_name="violet-70")

    preview_cols = st.columns([1, 2])
    with preview_cols[0]:
        st.metric("解析行数", payload.get("total_rows", 0))
        st.metric("源字段数", len(columns))
        style_metric_cards()
    with preview_cols[1]:
        columns_df = pd.DataFrame(payload.get("columns_preview", []))
        if not columns_df.empty:
            st.dataframe(columns_df, use_container_width=True, hide_index=True)

    source_options = [EMPTY_OPTION] + columns
    for group_name, fields in FIELD_GROUPS.items():
        with st.expander(group_name, expanded=group_name in {"基础信息", "声音内容与分类"}):
            for label, field in fields:
                cols = st.columns([1.1, 2.6, 0.6])
                required = field in REQUIRED_FIELDS
                cols[0].markdown(f"**{label}**  `{field}`")
                current = st.session_state.get(f"map_{task_id}_{field}", EMPTY_OPTION)
                index = source_options.index(current) if current in source_options else 0
                cols[1].selectbox(
                    "源字段",
                    options=source_options,
                    index=index,
                    key=f"map_{task_id}_{field}",
                    label_visibility="collapsed",
                )
                cols[2].caption("必填" if required else "")

    mapping = collect_mapping(task_id)
    mapped_count = len([value for value in mapping.values() if value])
    missing_required = [field for field in REQUIRED_FIELDS if not mapping.get(field)]
    summary_cols = st.columns(4)
    summary_cols[0].metric("已映射字段", f"{mapped_count}/{len(mapping)}")
    summary_cols[1].metric("必填缺失", len(missing_required))
    summary_cols[2].metric("任务ID", task_id[:8])
    summary_cols[3].metric("当前状态", "待确认")
    style_metric_cards()

    if missing_required:
        st.error("必填字段未映射：" + "、".join(missing_required))

    action_cols = st.columns([1, 1, 4])
    with action_cols[0]:
        confirm = st.button("确认映射并清洗", type="primary", disabled=bool(missing_required), use_container_width=True)
    with action_cols[1]:
        if st.button("重置自动映射", use_container_width=True):
            for key in list(st.session_state.keys()):
                if key.startswith(f"map_{task_id}_") or key == f"mapping_initialized_{task_id}":
                    del st.session_state[key]
            st.rerun()

    if confirm:
        with st.spinner("正在确认映射并启动清洗流水线..."):
            response = api_post(
                "/api/v1/import/confirm",
                data={"task_id": task_id, "mapping_json": json.dumps(mapping, ensure_ascii=False)},
                timeout=180,
            )
        st.session_state["import_active_task_id"] = response.get("task_id") or task_id
        st.success("字段映射已确认，清洗任务已启动。")
        st.rerun()


def render_data_preview(task_id: str) -> None:
    st.subheader("数据预览与情感标注对比")
    controls = st.columns([1.4, 1, 1, 1])
    keyword = controls[0].text_input("关键词搜索", key="import_preview_keyword")
    page = controls[1].number_input("页码", min_value=1, value=1, step=1, key="import_preview_page")
    controls[2].metric("每页", PAGE_SIZE)
    style_metric_cards()
    if controls[3].button("刷新预览", use_container_width=True):
        st.rerun()

    raw_tab, cleaned_tab, compare_tab = st.tabs(["原始数据", "清洗后数据", "情感标注对比"])
    params = {"task_id": task_id, "page": int(page), "page_size": PAGE_SIZE, "keyword": keyword}
    with raw_tab:
        payload = api_fetch("/api/v1/data/raw", params=params, fallback={})
        st.caption(f"当前第 {payload.get('page', page)} 页。")
        render_preview_table("原始数据分页预览", payload, "raw_preview")
    with cleaned_tab:
        payload = api_fetch("/api/v1/data/cleaned", params=params, fallback={})
        st.caption(f"当前第 {payload.get('page', page)} 页。")
        render_preview_table("清洗后数据", payload, "cleaned_preview")
    with compare_tab:
        render_sentiment_compare(task_id)


def render_task_history(tasks: list[dict[str, Any]]) -> None:
    st.subheader("历史导入记录")
    if not tasks:
        st.info("暂无历史导入记录")
        return
    df = normalize_task_rows(tasks)
    st.dataframe(df, use_container_width=True, hide_index=True)

    completed = [task for task in tasks if normalize_status(task.get("status")) == "completed"]
    if completed:
        st.success("发现已完成的清洗任务，可以进入可视化看板。")
        if st.button("前往可视化看板", use_container_width=True, key="history_go_dashboard"):
            st.switch_page("pages/02_dashboard.py")


def main() -> None:
    colored_header(label="数据导入与清洗", description="上传文件、配置 48 字段映射、跟踪清洗进度，并查看原始数据与 AI 标注结果。", color_name="blue-70")

    task_payload = api_fetch("/api/v1/import/tasks", fallback={"items": []})
    tasks = task_payload.get("items", []) if isinstance(task_payload, dict) else []
    if tasks and not st.session_state.get("import_active_task_id"):
        st.session_state["import_active_task_id"] = tasks[0].get("task_id") or tasks[0].get("id")
    task_name_map = {
        str(task.get("task_id") or task.get("id")): task_display_name(task, index, len(tasks))
        for index, task in enumerate(tasks)
        if task.get("task_id") or task.get("id")
    }

    with stylable_container(
        key="import_upload_card",
        css_styles=VERDANA_CARD_CSS,
    ):
        render_upload_panel()
    upload_payload = st.session_state.get("import_upload_payload")
    if isinstance(upload_payload, dict):
        with stylable_container(
            key="import_mapping_card",
            css_styles=VERDANA_CARD_CSS,
        ):
            render_mapping_panel(upload_payload)

    active_task_id = st.session_state.get("import_active_task_id")
    task_ids = [str(task.get("task_id") or task.get("id")) for task in tasks if task.get("task_id") or task.get("id")]
    if active_task_id and active_task_id not in task_ids:
        task_ids.insert(0, str(active_task_id))

    if task_ids:
        colored_header(label="工作流状态", description="清洗任务进度与结果预览", color_name="orange-70")
        selected_task_id = st.selectbox(
            "当前任务",
            options=task_ids,
            index=task_ids.index(str(active_task_id)) if active_task_id in task_ids else 0,
            key="import_selected_task_id",
            format_func=lambda value: task_name_map.get(str(value), str(value)[:8]),
        )
        status = render_task_status(selected_task_id)
        if normalize_status(status.get("status")) == "completed":
            if st.button("前往看板", use_container_width=True, key="active_go_dashboard"):
                st.switch_page("pages/02_dashboard.py")
        render_data_preview(selected_task_id)
    else:
        st.info("还没有导入任务。请先上传文件。")

    render_task_history(tasks)
    render_notification_center()


main()
