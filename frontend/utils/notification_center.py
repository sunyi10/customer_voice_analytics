from __future__ import annotations

import json
import queue
import threading
import time
from datetime import datetime
from typing import Any, Dict, List

import requests
import streamlit as st

from frontend.utils.config import API_BASE_URL


LEVEL_STYLES = {
    "success": {"icon": "✅", "color": "#16a34a"},
    "warning": {"icon": "⚠️", "color": "#EAB308"},
    "error": {"icon": "❌", "color": "#dc2626"},
}


def _ensure_state() -> None:
    st.session_state.setdefault("_notification_queue", queue.Queue())
    st.session_state.setdefault("_notification_history", [])
    st.session_state.setdefault("_notification_seen_ids", [])
    st.session_state.setdefault("_notification_listener_started", False)


def _listener_worker(event_queue: queue.Queue, last_id: int) -> None:
    current_last_id = last_id
    warning_emitted = False
    while True:
        try:
            with requests.get(f"{API_BASE_URL}/api/v1/report/notifications/stream", params={"last_id": current_last_id}, stream=True, timeout=300) as response:
                response.raise_for_status()
                warning_emitted = False
                for line in response.iter_lines(decode_unicode=True):
                    if not line or not line.startswith("data: "):
                        continue
                    payload = json.loads(line[6:])
                    current_last_id = max(current_last_id, int(payload.get("id", 0)))
                    event_queue.put(payload)
        except Exception:
            if not warning_emitted:
                event_queue.put({"id": -int(time.time()), "level": "warning", "title": "通知连接中断", "message": "正在尝试重新连接通知流。", "source": "system", "created_at": datetime.utcnow().isoformat()})
                warning_emitted = True
            time.sleep(2)


def start_notification_listener() -> None:
    _ensure_state()
    if st.session_state["_notification_listener_started"]:
        return
    try:
        response = requests.get(f"{API_BASE_URL}/api/v1/report/notifications/recent", params={"limit": 10}, timeout=30)
        response.raise_for_status()
        st.session_state["_notification_history"] = response.json().get("items", [])
    except Exception:
        pass
    last_id = 0
    history = st.session_state.get("_notification_history") or []
    if history:
        last_id = max(int(item.get("id", 0)) for item in history if int(item.get("id", 0)) > 0)
    worker = threading.Thread(target=_listener_worker, args=(st.session_state["_notification_queue"], last_id), daemon=True)
    worker.start()
    st.session_state["_notification_listener_started"] = True


def _drain_notifications() -> List[Dict[str, Any]]:
    _ensure_state()
    received: List[Dict[str, Any]] = []
    event_queue = st.session_state["_notification_queue"]
    while True:
        try:
            received.append(event_queue.get_nowait())
        except queue.Empty:
            break
    history = st.session_state.get("_notification_history", [])
    seen = set(st.session_state.get("_notification_seen_ids", []))
    for item in received:
        history.insert(0, item)
        history = history[:10]
        item_id = int(item.get("id", 0))
        if item_id not in seen:
            style = LEVEL_STYLES.get(item.get("level", "warning"), LEVEL_STYLES["warning"])
            st.toast(f"{item.get('title', '系统通知')}：{item.get('message', '')}", icon=style["icon"])
            seen.add(item_id)
    st.session_state["_notification_history"] = history[:10]
    st.session_state["_notification_seen_ids"] = list(seen)[-50:]
    return st.session_state["_notification_history"]


def _render_history(history: List[Dict[str, Any]]) -> None:
    st.markdown("### 系统通知")
    if not history:
        st.caption("最近暂无系统通知。")
        return
    for item in history[:10]:
        style = LEVEL_STYLES.get(item.get("level", "warning"), LEVEL_STYLES["warning"])
        st.markdown(
            f"""
            <div style="border:1px solid #e5e7eb;border-left:6px solid {style['color']};border-radius:12px;padding:12px 14px;margin-bottom:10px;background:#ffffff;">
              <div style="font-size:14px;font-weight:700;color:#111827;">{item.get('title','系统通知')}</div>
              <div style="font-size:13px;color:#374151;margin-top:6px;">{item.get('message','')}</div>
              <div style="font-size:11px;color:#6b7280;margin-top:6px;">来源：{item.get('source','system')} | 时间：{item.get('created_at','-')}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_notification_center() -> None:
    start_notification_listener()
    fragment_api = getattr(st, "fragment", None)
    if callable(fragment_api):
        @st.fragment(run_every="2s")
        def _notification_fragment() -> None:
            history = _drain_notifications()
            _render_history(history)

        _notification_fragment()
    else:
        history = _drain_notifications()
        _render_history(history)
