from __future__ import annotations

import streamlit as st


VERDANA_CARD_CSS = (
    "border:1px solid var(--voc-border);"
    "border-radius:8px;"
    "padding:24px;"
    "background:var(--voc-surface);"
    "box-shadow:none;"
    "transition:box-shadow 180ms ease, border-color 180ms ease, background-color 180ms ease;"
)


def apply_page_style() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Fira+Code:wght@400;500&family=Plus+Jakarta+Sans:wght@500;600;700&display=swap');

        :root {
          --voc-primary: #0F172A;
          --voc-primary-hover: #020617;
          --voc-secondary: #64748B;
          --voc-muted: #475569;
          --voc-sage: #059669;
          --voc-bg: #F8FAFC;
          --voc-surface: #FFFFFF;
          --voc-success: #22C55E;
          --voc-warning: #EAB308;
          --voc-error: #EF4444;
          --voc-info: #0EA5E9;
          --voc-text: #0F172A;
          --voc-text-secondary: #64748B;
          --voc-border: #E2E8F0;
          --voc-border-soft: #F1F5F9;
          --voc-focus-ring: 0 0 0 3px rgba(15,23,42,0.09);
          --voc-shadow-sm: 0 1px 3px rgba(15,23,42,0.03);
          --voc-shadow: 0 2px 6px rgba(15,23,42,0.05);
          --voc-shadow-md: 0 4px 16px rgba(15,23,42,0.07);
          --voc-shadow-lg: 0 8px 32px rgba(15,23,42,0.10);
          --voc-radius-sm: 4px;
          --voc-radius: 8px;
          --voc-radius-md: 12px;
          --voc-radius-lg: 16px;
          --voc-radius-full: 9999px;
          --voc-font-display: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
          --voc-font-body: "DM Sans", -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
          --voc-font-code: "Fira Code", "Cascadia Mono", Consolas, monospace;
          --primary: var(--voc-primary);
          --danger: var(--voc-error);
          --success: var(--voc-success);
          --warning: var(--voc-warning);
          --info: var(--voc-info);
          --surface: var(--voc-surface);
          --border: var(--voc-border);
        }

        html, body, [class*="css"] {
          font-family: var(--voc-font-body);
          color: var(--voc-text);
        }

        .stApp {
          background: var(--voc-bg);
          color: var(--voc-text);
        }

        [data-testid="stHeader"] {
          height: 56px;
          background: rgba(248,250,252,0.92);
          backdrop-filter: blur(12px);
          border-bottom: 1px solid var(--voc-border);
          box-shadow: none;
        }

        section[data-testid="stSidebar"] {
          background: var(--voc-surface);
          border-right: 1px solid var(--voc-border);
          box-shadow: none;
        }

        section[data-testid="stSidebar"] [data-testid="stSidebarNav"] a {
          min-height: 40px;
          border-radius: var(--voc-radius);
          color: var(--voc-muted);
          font-size: 14px;
          font-weight: 500;
          transition: background-color 150ms ease, color 150ms ease;
        }

        section[data-testid="stSidebar"] [data-testid="stSidebarNav"] a:hover,
        section[data-testid="stSidebar"] [data-testid="stSidebarNav"] a[aria-current="page"] {
          background: #F1F5F9;
          color: var(--voc-primary);
        }

        .block-container {
          max-width: 1280px;
          padding: 64px 24px 96px;
        }

        h1, h2, h3, h4,
        [data-testid="stMarkdownContainer"] h1,
        [data-testid="stMarkdownContainer"] h2,
        [data-testid="stMarkdownContainer"] h3,
        [data-testid="stMarkdownContainer"] h4 {
          font-family: var(--voc-font-display);
          color: var(--voc-primary);
          letter-spacing: 0;
        }

        h1, [data-testid="stMarkdownContainer"] h1 {
          font-size: 32px;
          font-weight: 700;
          line-height: 1.2;
          margin-bottom: 16px;
        }

        h2, [data-testid="stMarkdownContainer"] h2 {
          font-size: 24px;
          font-weight: 600;
          line-height: 1.25;
          margin-top: 32px;
          margin-bottom: 16px;
        }

        h3, [data-testid="stMarkdownContainer"] h3 {
          font-size: 20px;
          font-weight: 600;
          line-height: 1.3;
          margin-top: 24px;
          margin-bottom: 12px;
        }

        h4, [data-testid="stMarkdownContainer"] h4 {
          font-size: 16px;
          font-weight: 500;
          line-height: 1.35;
        }

        p, li, label, .stCaptionContainer, [data-testid="stMarkdownContainer"] {
          font-family: var(--voc-font-body);
          font-size: 16px;
          font-weight: 400;
          line-height: 1.6;
          color: var(--voc-text);
        }

        small, caption, .stCaptionContainer, [data-testid="stCaptionContainer"] {
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
        }

        code, pre, kbd {
          font-family: var(--voc-font-code);
          font-size: 14px;
          line-height: 1.6;
          border-radius: var(--voc-radius-sm);
          background: #F1F5F9;
          color: var(--voc-primary);
        }

        a {
          color: var(--voc-sage);
          text-decoration: none;
          font-weight: 500;
        }

        a:hover {
          color: #047857;
          text-decoration: underline;
        }

        div[data-testid="stMetric"],
        .voc-metric-card,
        .voc-detail-card,
        .voc-ai-card,
        div[data-testid="stDataFrame"],
        div[data-testid="stExpander"],
        div[data-testid="stVerticalBlockBorderWrapper"] {
          background: var(--voc-surface);
          border: 1px solid var(--voc-border);
          border-radius: var(--voc-radius);
          box-shadow: none;
          transition: box-shadow 180ms ease, border-color 180ms ease, background-color 180ms ease;
        }

        div[data-testid="stMetric"]:hover,
        .voc-metric-card:hover,
        .voc-detail-card:hover,
        .voc-ai-card:hover,
        div[data-testid="stVerticalBlockBorderWrapper"]:hover {
          border-color: #CBD5E1;
          box-shadow: var(--voc-shadow-md);
        }

        div[data-testid="stMetric"] {
          padding: 24px;
        }

        div[data-testid="stMetric"] label,
        .voc-metric-label {
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
          text-transform: uppercase;
          letter-spacing: 0.5px;
        }

        div[data-testid="stMetricValue"],
        .voc-metric-value {
          color: var(--voc-primary);
          font-family: var(--voc-font-display);
          font-size: 32px;
          font-weight: 700;
          line-height: 1.2;
          overflow-wrap: anywhere;
        }

        div[data-testid="stMetricDelta"],
        .voc-metric-delta {
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
        }

        .stButton > button,
        .stDownloadButton > button,
        a[data-testid="stLinkButton"],
        button[kind="primary"] {
          min-height: 42px;
          border-radius: var(--voc-radius);
          border: 1px solid transparent;
          background: var(--voc-primary);
          color: #FFFFFF;
          font-family: var(--voc-font-body);
          font-size: 14px;
          font-weight: 500;
          box-shadow: var(--voc-shadow-sm);
          transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease, box-shadow 150ms ease;
        }

        .stButton > button:hover,
        .stDownloadButton > button:hover,
        a[data-testid="stLinkButton"]:hover {
          background: var(--voc-primary-hover);
          color: #FFFFFF;
          border-color: var(--voc-primary-hover);
          box-shadow: var(--voc-shadow);
          text-decoration: none;
        }

        .stButton > button:disabled,
        .stDownloadButton > button:disabled {
          opacity: 0.4;
          cursor: not-allowed;
          box-shadow: none;
        }

        .stButton > button[kind="secondary"],
        .stDownloadButton > button[kind="secondary"] {
          background: transparent;
          border-color: var(--voc-primary);
          color: var(--voc-primary);
        }

        .stButton > button[kind="secondary"]:hover,
        .stDownloadButton > button[kind="secondary"]:hover {
          background: rgba(15,23,42,0.04);
          color: var(--voc-primary);
          border-color: var(--voc-primary);
        }

        .stTextInput input,
        .stNumberInput input,
        .stDateInput input,
        textarea,
        div[data-baseweb="select"] > div,
        div[data-baseweb="tag"] {
          min-height: 42px;
          border-radius: var(--voc-radius);
          border: 1px solid var(--voc-border);
          background: var(--voc-surface);
          color: var(--voc-primary);
          font-family: var(--voc-font-body);
          font-size: 14px;
          font-weight: 500;
          box-shadow: none;
        }

        .stTextInput input:hover,
        .stNumberInput input:hover,
        .stDateInput input:hover,
        textarea:hover,
        div[data-baseweb="select"] > div:hover {
          border-color: var(--voc-primary);
        }

        .stTextInput input:focus,
        .stNumberInput input:focus,
        .stDateInput input:focus,
        textarea:focus {
          border: 2px solid var(--voc-primary);
          box-shadow: var(--voc-focus-ring);
        }

        .stTabs [data-baseweb="tab-list"] {
          gap: 8px;
          border-bottom: 1px solid var(--voc-border);
        }

        .stTabs [data-baseweb="tab"] {
          min-height: 40px;
          border-radius: var(--voc-radius);
          padding: 8px 16px;
          color: var(--voc-muted);
          font-size: 14px;
          font-weight: 500;
          transition: background-color 150ms ease, color 150ms ease;
        }

        .stTabs [data-baseweb="tab"]:hover {
          background: #F1F5F9;
          color: var(--voc-primary);
        }

        .stTabs [aria-selected="true"] {
          background: var(--voc-primary);
          color: #FFFFFF;
        }

        div[data-testid="stDataFrame"] {
          overflow: hidden;
        }

        div[data-testid="stAlert"] {
          border-radius: var(--voc-radius);
          border: 1px solid var(--voc-border);
          background: var(--voc-surface);
          box-shadow: var(--voc-shadow);
        }

        .stProgress > div > div > div > div {
          background: var(--voc-sage);
        }

        .voc-page-hero {
          border: 1px solid var(--voc-border);
          border-radius: var(--voc-radius-lg);
          background: var(--voc-surface);
          padding: 48px;
          margin-bottom: 32px;
          box-shadow: var(--voc-shadow-md);
        }

        .voc-overline {
          display: inline-flex;
          align-items: center;
          border-radius: var(--voc-radius-sm);
          background: rgba(5,150,105,0.08);
          color: var(--voc-sage);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
          letter-spacing: 0.5px;
          text-transform: uppercase;
          margin-bottom: 16px;
          padding: 4px 12px;
        }

        .voc-brand-highlight {
          color: var(--voc-sage);
          font-weight: 600;
        }

        .voc-section-card {
          border: 1px solid var(--voc-border);
          border-radius: var(--voc-radius);
          background: var(--voc-surface);
          padding: 24px;
          margin: 16px 0 24px;
          box-shadow: none;
          transition: box-shadow 180ms ease, border-color 180ms ease;
        }

        .voc-section-card:hover {
          border-color: #CBD5E1;
          box-shadow: var(--voc-shadow-md);
        }

        .voc-chip,
        .voc-fallback-badge {
          display: inline-flex;
          align-items: center;
          border: 1px solid var(--voc-border);
          border-radius: var(--voc-radius-sm);
          padding: 4px 12px;
          background: var(--voc-bg);
          color: var(--voc-primary);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
          letter-spacing: 0.5px;
          text-transform: uppercase;
        }

        .voc-success,
        .voc-fallback-badge.voc-success {
          background: rgba(34,197,94,0.08);
          border-color: transparent;
          color: #16A34A;
        }

        .voc-error,
        .voc-fallback-badge.voc-error {
          background: rgba(239,68,68,0.08);
          border-color: transparent;
          color: #DC2626;
        }

        .voc-warning,
        .voc-fallback-badge.voc-warning {
          background: rgba(234,179,8,0.08);
          border-color: transparent;
          color: #CA8A04;
        }

        .voc-step-grid {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(148px, 1fr));
          gap: 16px;
          margin: 16px 0 24px;
        }

        .voc-step-card {
          border: 1px solid var(--voc-border);
          border-radius: var(--voc-radius);
          padding: 16px;
          background: var(--voc-surface);
          box-shadow: none;
          transition: box-shadow 180ms ease, border-color 180ms ease;
        }

        .voc-step-card:hover {
          border-color: #CBD5E1;
          box-shadow: var(--voc-shadow-md);
        }

        .voc-step-index {
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
          text-transform: uppercase;
          letter-spacing: 0.5px;
        }

        .voc-step-name {
          color: var(--voc-primary);
          font-size: 14px;
          font-weight: 600;
          margin-top: 4px;
        }

        .voc-step-status {
          color: var(--voc-sage);
          font-size: 12px;
          font-weight: 500;
          margin-top: 8px;
        }

        .voc-ai-card {
          padding: 24px;
        }

        .voc-ai-title {
          font-family: var(--voc-font-display);
          font-size: 20px;
          font-weight: 600;
          line-height: 1.3;
          color: var(--voc-primary);
          margin-bottom: 8px;
        }

        .voc-ai-text {
          color: var(--voc-text);
          font-size: 16px;
          font-weight: 400;
          line-height: 1.6;
          white-space: pre-wrap;
        }

        .voc-detail-card {
          padding: 16px;
          margin: 12px 0;
        }

        .voc-detail-meta {
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.5;
          margin-bottom: 8px;
        }

        .voc-detail-text {
          color: var(--voc-text);
          font-size: 16px;
          font-weight: 400;
          line-height: 1.6;
          white-space: pre-wrap;
          word-break: break-word;
          overflow-wrap: anywhere;
        }

        .voc-metric-grid {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
          gap: 16px;
          margin: 8px 0 24px;
        }

        .voc-metric-card {
          min-width: 0;
          padding: 24px;
        }

        .voc-report-table-shell {
          width: 100%;
          overflow-x: auto;
          border: 1px solid var(--voc-border);
          border-radius: var(--voc-radius);
          background: var(--voc-surface);
          margin: 12px 0 24px;
          box-shadow: none;
        }

        .voc-heatmap-table {
          width: 100%;
          min-width: 560px;
          border-collapse: collapse;
          font-family: var(--voc-font-body);
          font-size: 14px;
        }

        .voc-heatmap-table th,
        .voc-heatmap-table td {
          height: 48px;
          padding: 8px 16px;
          border-bottom: 1px solid var(--voc-border-soft);
          text-align: right;
          white-space: nowrap;
        }

        .voc-heatmap-table th:first-child {
          text-align: left;
          position: sticky;
          left: 0;
          z-index: 2;
          background: #F8FAFC;
          color: var(--voc-primary);
        }

        .voc-heatmap-table td:first-child {
          text-align: left;
          position: sticky;
          left: 0;
          z-index: 1;
          background: var(--voc-surface);
        }

        .voc-heatmap-table thead th {
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
          letter-spacing: 0.5px;
          text-transform: uppercase;
          background: #F8FAFC;
        }

        .voc-heatmap-table tbody tr:hover td,
        .voc-heatmap-table tbody tr:hover th {
          background-color: #F8FAFC;
        }

        .voc-report-footer {
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
          text-align: center;
          padding: 32px 0 8px;
        }

        .voc-report-summary {
          color: var(--voc-text);
          font-size: 16px;
          font-weight: 400;
          line-height: 1.6;
          padding: 4px 0 16px;
        }

        .voc-report-highlights {
          display: flex;
          flex-wrap: wrap;
          gap: 8px;
          margin: 0 0 16px;
        }

        .voc-report-highlights span {
          display: inline-flex;
          align-items: center;
          border: 1px solid var(--voc-border);
          border-radius: var(--voc-radius-sm);
          background: var(--voc-bg);
          color: var(--voc-primary);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
          letter-spacing: 0.5px;
          text-transform: uppercase;
          padding: 4px 12px;
        }

        .ops-section {
          border: 1px solid var(--border);
          border-radius: var(--voc-radius-lg);
          background: var(--surface);
          padding: 24px;
          margin: 0 0 24px;
          box-shadow: var(--voc-shadow);
        }

        .ops-section-head {
          display: flex;
          justify-content: space-between;
          gap: 16px;
          align-items: flex-start;
          padding-bottom: 16px;
          border-bottom: 1px solid var(--voc-border-soft);
          margin-bottom: 20px;
        }

        .ops-section-note {
          max-width: 520px;
          color: var(--voc-text-secondary);
          font-size: 13px;
          line-height: 1.5;
          text-align: right;
        }

        .ops-grid {
          display: grid;
          gap: 16px;
        }

        .ops-grid-2 {
          grid-template-columns: repeat(2, minmax(0, 1fr));
        }

        .ops-grid-3 {
          grid-template-columns: repeat(3, minmax(0, 1fr));
        }

        .ops-grid-4 {
          grid-template-columns: repeat(4, minmax(0, 1fr));
        }

        .ops-card,
        .ops-metric {
          border: 1px solid var(--border);
          border-radius: var(--voc-radius);
          background: var(--surface);
          padding: 16px;
        }

        .ops-metric-label {
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
          letter-spacing: 0.5px;
          text-transform: uppercase;
        }

        .ops-metric-value {
          display: block;
          color: var(--primary);
          font-family: var(--voc-font-code);
          font-size: 28px;
          font-weight: 600;
          line-height: 1.2;
          margin-top: 8px;
        }

        .ops-metric-target {
          display: block;
          color: var(--voc-text-secondary);
          font-size: 12px;
          line-height: 1.4;
          margin-top: 6px;
        }

        .ops-chip {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          border: 1px solid var(--border);
          border-radius: var(--voc-radius-sm);
          background: var(--voc-bg);
          color: var(--primary);
          padding: 4px 12px;
          font-size: 12px;
          font-weight: 500;
          line-height: 1.4;
          letter-spacing: 0.5px;
          text-transform: uppercase;
          white-space: nowrap;
        }

        .ops-chip-success {
          background: rgba(34,197,94,0.08);
          border-color: transparent;
          color: #16A34A;
        }

        .ops-chip-warning {
          background: rgba(234,179,8,0.10);
          border-color: transparent;
          color: #CA8A04;
        }

        .ops-chip-danger {
          background: rgba(239,68,68,0.08);
          border-color: transparent;
          color: #DC2626;
        }

        .ops-chip-info {
          background: rgba(14,165,233,0.08);
          border-color: transparent;
          color: #0284C7;
        }

        .ops-progress {
          width: 100%;
          height: 10px;
          overflow: hidden;
          border-radius: var(--voc-radius-full);
          background: var(--voc-border-soft);
        }

        .ops-progress-fill {
          display: block;
          height: 100%;
          border-radius: inherit;
          background: var(--success);
        }

        .ops-stack {
          display: flex;
          width: 100%;
          height: 18px;
          overflow: hidden;
          border-radius: var(--voc-radius-full);
          background: var(--voc-border-soft);
        }

        .ops-stack span {
          display: block;
          height: 100%;
        }

        .ops-legend {
          display: flex;
          flex-wrap: wrap;
          gap: 8px 16px;
          color: var(--voc-text-secondary);
          font-size: 12px;
          margin-top: 12px;
        }

        .ops-dot {
          display: inline-block;
          width: 8px;
          height: 8px;
          border-radius: var(--voc-radius-full);
          margin-right: 6px;
          vertical-align: 1px;
        }

        .ops-table {
          width: 100%;
          border-collapse: collapse;
          font-family: var(--voc-font-body);
          font-size: 14px;
        }

        .ops-table th,
        .ops-table td {
          height: 48px;
          padding: 8px 12px;
          border-bottom: 1px solid var(--voc-border-soft);
          text-align: left;
          vertical-align: middle;
        }

        .ops-table th {
          background: var(--voc-bg);
          color: var(--voc-text-secondary);
          font-size: 12px;
          font-weight: 500;
          letter-spacing: 0.5px;
          text-transform: uppercase;
        }

        .ops-table .num {
          text-align: right;
          font-family: var(--voc-font-code);
        }

        .ops-table-wrap {
          overflow-x: auto;
          border: 1px solid var(--border);
          border-radius: var(--voc-radius);
          background: var(--surface);
        }

        .ops-danger-num {
          color: var(--danger);
          font-family: var(--voc-font-code);
          font-weight: 700;
        }

        .ops-small-note {
          display: block;
          color: var(--voc-text-secondary);
          font-size: 12px;
          line-height: 1.4;
          margin-top: 2px;
        }

        .ops-alert-panel {
          border: 1px solid rgba(239,68,68,0.16);
          border-radius: var(--voc-radius);
          background: rgba(239,68,68,0.06);
          padding: 16px;
        }

        .ops-review-resolved {
          border-color: rgba(34,197,94,0.35) !important;
        }

        .ops-subtable-row td {
          background: #FBFDFF;
          padding: 0 12px 16px;
        }

        .ops-subtable {
          border: 1px solid var(--border);
          border-radius: var(--voc-radius);
          overflow: hidden;
          background: var(--surface);
          margin: 8px 0 0 32px;
          max-width: 640px;
        }

        @media (max-width: 768px) {
          .block-container {
            padding: 48px 16px 64px;
          }
          .voc-page-hero {
            padding: 32px 24px;
          }
          h1, [data-testid="stMarkdownContainer"] h1 {
            font-size: 32px;
          }
          .ops-section-head {
            flex-direction: column;
          }
          .ops-section-note {
            text-align: left;
          }
          .ops-grid-2,
          .ops-grid-3,
          .ops-grid-4 {
            grid-template-columns: 1fr;
          }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
