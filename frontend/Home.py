from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from frontend.utils.notification_center import render_notification_center
from frontend.utils.page_style import apply_page_style


st.set_page_config(page_title="VOC Analytics Platform", layout="wide")
apply_page_style()
st.markdown(
    """
    <section class="voc-page-hero">
      <div class="voc-overline">Customer Voice Analytics</div>
      <h1>顾客声音数据分析平台</h1>
      <p style="max-width:760px;color:var(--voc-text-secondary);font-size:15px;line-height:1.8;margin:0;">
        以 <span class="voc-brand-highlight">Verdana Health DESIGN.md</span> 的 Navy + Sage 健康科技视觉承载导入清洗、可视化看板和分析报告，
        在高信息密度下保持清晰、可靠、可读和可操作。
      </p>
    </section>
    """,
    unsafe_allow_html=True,
)

left, right = st.columns([2, 1])
with left:
    st.markdown(
        """
        ### 功能概览

        - 页面 1：上传 Excel/CSV、字段映射、8 步清洗流水线、情感/关键词标注
        - 页面 2：总览、正向、负向、商品排行榜、体验指标、6 类分析方法
        - 页面 3：关键指标摘要、典型评论、8 类规则洞察、PDF/CSV/图片导出

        左侧导航可直接进入三个页面。
        """
    )
with right:
    st.markdown(
        """
        <div class="voc-section-card">
          <div class="voc-overline">Runtime</div>
          <p style="margin:0;color:var(--voc-text-secondary);line-height:1.8;">
            后端默认地址：<code>http://127.0.0.1:8000</code><br>
            前端默认地址：<code>http://127.0.0.1:8501</code>
          </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

st.divider()
render_notification_center()
