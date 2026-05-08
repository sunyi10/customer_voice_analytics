from __future__ import annotations

import threading
import time
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional
from uuid import uuid4

import pandas as pd
from sqlalchemy.orm import Session

from backend.app.services.dashboard_service import load_filtered_frame
from backend.app.services.notification_service import push_notification
from backend.app.services.text_ai_service import parse_keywords_json


TOTAL_STEPS = 8
_LOCK = threading.Lock()
_TASKS: Dict[str, Dict[str, Any]] = {}


def _normalize_values(values: Optional[Iterable[str]]) -> List[str]:
    if not values:
        return []
    return [str(item).strip() for item in values if str(item).strip()]


def _safe_pct(numerator: float, denominator: float) -> float:
    return round((numerator / denominator) * 100, 2) if denominator else 0.0


def _nps(df: pd.DataFrame) -> float:
    if df.empty:
        return 0.0
    def segment(value: Any) -> str:
        if pd.isna(value):
            return "未知"
        value = float(value)
        if value > 5:
            return "推荐者" if value >= 9 else "中立者" if value >= 7 else "贬损者"
        return "推荐者" if value >= 4.5 else "中立者" if value >= 3.5 else "贬损者"
    segments = df["score"].apply(segment)
    promoters = (segments == "推荐者").mean() * 100
    detractors = (segments == "贬损者").mean() * 100
    return round(float(promoters - detractors), 2)


def _timely_rate(df: pd.DataFrame) -> float:
    if df.empty:
        return 0.0
    responded = df[df["response_hours"] > 0]
    return _safe_pct((responded["response_hours"] <= 48).sum(), len(responded)) if not responded.empty else 0.0


def _positive_rate(df: pd.DataFrame) -> float:
    return _safe_pct((df["ai_eval_type"] == "正向").sum(), len(df)) if not df.empty else 0.0


def _repeat_rate(df: pd.DataFrame) -> float:
    neg = df[(df["ai_eval_type"] == "负向") & (df["source_id"].fillna("").astype(str) != "")]
    return _safe_pct(neg["source_id"].duplicated(keep=False).sum(), len(neg)) if not neg.empty else 0.0


def _ces(df: pd.DataFrame) -> float:
    neg = df[df["ai_eval_type"] == "负向"]
    return round(float((1 + neg["response_hours"].clip(upper=120) / 24 / 2).mean()), 2) if not neg.empty else 0.0


def _clean_text(value: Any) -> str:
    return "" if value is None or pd.isna(value) else str(value).strip()


def _agent_name(row: pd.Series) -> str:
    for key in ("last_operator", "after_sale_creator_id", "after_sale_creator_name"):
        value = _clean_text(row.get(key))
        if value and value not in {"\\N", "None", "nan", "null"}:
            return value
    return "未标注客服"


def _department_for_issue(issue: str) -> str:
    if "售后" in issue or "服务" in issue or "退换" in issue:
        return "客服部"
    if "商品" in issue or "质量" in issue or "新鲜" in issue:
        return "商品部"
    return "运营部"


def _category_path(row: pd.Series) -> str:
    parts = [_clean_text(row.get(key)) for key in ("ai_cat_level1", "ai_cat_level2", "ai_cat_level3")]
    return " > ".join([item for item in parts if item and item not in {"未分类", "None", "nan"}]) or "未分类"


def _response_bucket(hours: Any) -> str:
    try:
        value = float(hours or 0)
    except Exception:
        value = 0.0
    if value <= 30 / 3600:
        return "30秒内"
    if value <= 1 / 60:
        return "1分钟内"
    return "超时"


def _dialogue_rounds(row: pd.Series) -> int:
    text = "；".join([_clean_text(row.get("content_text")), _clean_text(row.get("process_result"))])
    separators = sum(text.count(token) for token in ("；", ";", "\\n", "|"))
    return max(1, separators + 1)


def _member_nps_rows(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df.empty or "member_level" not in df.columns:
        return []
    rows: list[dict[str, Any]] = []
    for level, group in df[df["member_level"].fillna("").astype(str) != ""].groupby("member_level"):
        rows.append({"会员等级": str(level), "样本量": int(len(group)), "NPS": _nps(group), "负向率": _safe_pct((group["ai_eval_type"] == "负向").sum(), len(group))})
    return sorted(rows, key=lambda item: item["NPS"], reverse=True)


def _member_complaint_heatmap(df: pd.DataFrame) -> list[dict[str, Any]]:
    neg = df[(df["ai_eval_type"] == "负向") & df["member_level"].fillna("").astype(str).ne("")] if not df.empty else df
    if neg.empty:
        return []
    pivot = neg.pivot_table(index="member_level", columns="ai_cat_level1", values="id", aggfunc="count", fill_value=0)
    rows: list[dict[str, Any]] = []
    for level, values in pivot.iterrows():
        for category, count in values.items():
            if int(count):
                rows.append({"会员等级": str(level), "投诉分类": str(category or "未分类"), "数量": int(count)})
    return sorted(rows, key=lambda item: item["数量"], reverse=True)


def _churn_warning_rows(df: pd.DataFrame, end: date) -> list[dict[str, Any]]:
    if df.empty or "source_id" not in df.columns:
        return []
    since = pd.Timestamp(end - timedelta(days=90))
    recent = df[df["data_date"] >= since].copy()
    recent = recent[recent["source_id"].fillna("").astype(str).ne("") & recent["member_level"].fillna("").astype(str).ne("")]
    if recent.empty:
        return []
    warnings: list[dict[str, Any]] = []
    for source_id, group in recent.groupby("source_id"):
        if (group["ai_eval_type"] == "正向").any():
            continue
        warnings.append(
            {
                "会员标识": str(source_id),
                "会员等级": _clean_text(group["member_level"].dropna().astype(str).iloc[-1]) if not group["member_level"].dropna().empty else "未标注",
                "近3个月声音数": int(len(group)),
                "负向声音数": int((group["ai_eval_type"] == "负向").sum()),
                "最近门店": _clean_text(group["store_name"].dropna().astype(str).iloc[-1]) if not group["store_name"].dropna().empty else "-",
            }
        )
    return sorted(warnings, key=lambda item: item["负向声音数"], reverse=True)[:20]


def _customer_service_rows(df: pd.DataFrame) -> dict[str, Any]:
    if df.empty:
        return {"top10": [], "bottom10": [], "satisfaction": [], "response_distribution": [], "praise_complaint": [], "complex_work_orders": {"count": 0, "avg_hours": 0.0}}
    work = df.copy()
    work["agent"] = work.apply(_agent_name, axis=1)
    agent_df = work[work["agent"] != "未标注客服"].copy()
    counts = agent_df["agent"].value_counts()
    top10 = [{"客服": name, "处理量": int(count)} for name, count in counts.head(10).items()]
    bottom10 = [{"客服": name, "处理量": int(count)} for name, count in counts.sort_values(ascending=True).head(10).items()]
    satisfaction: list[dict[str, Any]] = []
    if not agent_df.empty:
        for agent, group in agent_df.groupby("agent"):
            satisfaction.append(
                {
                    "客服": agent,
                    "样本量": int(len(group)),
                    "平均评分": round(float(group["score"].dropna().mean()), 2) if group["score"].notna().any() else None,
                    "正向率": _safe_pct((group["ai_eval_type"] == "正向").sum(), len(group)),
                    "负向率": _safe_pct((group["ai_eval_type"] == "负向").sum(), len(group)),
                }
            )
    satisfaction = sorted(satisfaction, key=lambda item: (item["平均评分"] is not None, item["平均评分"] or 0, item["正向率"]), reverse=True)[:20]
    response_counts = work["response_hours"].apply(_response_bucket).value_counts()
    response_distribution = [{"响应区间": name, "数量": int(count), "占比": _safe_pct(int(count), len(work))} for name, count in response_counts.items()]
    praise_mask = work["content_text"].fillna("").astype(str).str.contains("表扬|赞|感谢|热情|周到|贴心", regex=True, na=False)
    complaint_mask = work["ai_eval_type"].eq("负向") | work["content_text"].fillna("").astype(str).str.contains("投诉|不满|差评|生气|失望", regex=True, na=False)
    praise_complaint: list[dict[str, Any]] = []
    for agent, group in work.groupby("agent"):
        if agent == "未标注客服":
            continue
        praise_complaint.append({"客服": agent, "被表扬": int(praise_mask.loc[group.index].sum()), "被投诉": int(complaint_mask.loc[group.index].sum())})
    praise_complaint = sorted(praise_complaint, key=lambda item: item["被投诉"], reverse=True)[:20]
    work["dialogue_rounds"] = work.apply(_dialogue_rounds, axis=1)
    complex_df = work[work["dialogue_rounds"] > 3]
    complex_summary = {"count": int(len(complex_df)), "avg_hours": round(float(complex_df["response_hours"].mean()), 2) if not complex_df.empty else 0.0}
    return {"top10": top10, "bottom10": bottom10, "satisfaction": satisfaction, "response_distribution": response_distribution, "praise_complaint": praise_complaint, "complex_work_orders": complex_summary}


def _health(df: pd.DataFrame) -> tuple[float, str]:
    nps_norm = max(0.0, min(100.0, (_nps(df) + 100.0) / 2.0))
    score = round(nps_norm * 0.30 + _positive_rate(df) * 0.25 + _timely_rate(df) * 0.20 + (100 - _repeat_rate(df)) * 0.15 + ((6 - _ces(df)) / 5 * 100) * 0.10, 2)
    level = "优秀" if score >= 85 else "良好" if score >= 70 else "一般" if score >= 55 else "预警"
    return score, level


def _health_breakdown(df: pd.DataFrame) -> list[dict[str, Any]]:
    nps = _nps(df)
    nps_score = max(0.0, min(100.0, (nps + 100.0) / 2.0))
    positive_rate = _positive_rate(df)
    timely_rate = _timely_rate(df)
    repeat_score = max(0.0, 100 - _repeat_rate(df))
    ces_score = max(0.0, min(100.0, (6 - _ces(df)) / 5 * 100))
    rows = [
        ("NPS", nps, nps_score, 0.30),
        ("正向率", positive_rate, positive_rate, 0.25),
        ("处理及时率", timely_rate, timely_rate, 0.20),
        ("重复投诉率", 100 - repeat_score, repeat_score, 0.15),
        ("CES", _ces(df), ces_score, 0.10),
    ]
    return [
        {
            "维度": name,
            "得分": round(float(raw), 2),
            "权重": f"{weight * 100:.0f}%",
            "加权得分": round(float(score * weight), 2),
        }
        for name, raw, score, weight in rows
    ]


def create_task(**filters: Any) -> str:
    task_id = uuid4().hex
    with _LOCK:
        _TASKS[task_id] = {
            "task_id": task_id,
            "status": "queued",
            "step": 0,
            "total_steps": TOTAL_STEPS,
            "step_name": "排队中",
            "progress": 0,
            "message": "等待生成洞察",
            "created_at": datetime.utcnow().isoformat(),
            "updated_at": datetime.utcnow().isoformat(),
            "filters": {
                "start_date": str(filters.get("start_date")) if filters.get("start_date") else None,
                "end_date": str(filters.get("end_date")) if filters.get("end_date") else None,
                "channels": _normalize_values(filters.get("channels")),
                "region": filters.get("region"),
                "store_name": filters.get("store_name"),
                "business_type": filters.get("business_type"),
                "member_levels": _normalize_values(filters.get("member_levels")),
                "ai_eval_type": filters.get("ai_eval_type"),
            },
            "stats": {},
            "meta": {},
            "sections": [],
        }
    push_notification("warning", "洞察任务已启动", f"任务 {task_id[:8]} 正在排队生成 8 类规则洞察。", source="report")
    return task_id


def get_task(task_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        task = _TASKS.get(task_id)
        return dict(task) if task else None


def _push(task_id: str, step: int, name: str, progress: int, message: str, **stats: Any) -> None:
    with _LOCK:
        task = _TASKS.get(task_id)
        if not task:
            return
        task.update({"status": "running", "step": step, "step_name": name, "progress": progress, "message": message, "updated_at": datetime.utcnow().isoformat()})
        task["stats"].update(stats)


def _finish(task_id: str, status: str, **payload: Any) -> None:
    with _LOCK:
        task = _TASKS.get(task_id)
        if not task:
            return
        task.update(payload)
        task["status"] = status
        task["updated_at"] = datetime.utcnow().isoformat()
        if status == "completed":
            task["progress"] = 100
            task["step"] = TOTAL_STEPS
            task["step_name"] = "完成"
    if status == "completed":
        push_notification("success", "洞察生成完成", f"任务 {task_id[:8]} 已生成 8 类规则洞察。", source="report")
    elif status == "failed":
        push_notification("error", "洞察生成失败", str(payload.get("message") or payload.get("error") or "规则洞察任务执行失败"), source="report")


def _section(key: str, title: str, summary: str, lines: List[str], highlights: Optional[List[str]] = None, **extra: Any) -> Dict[str, Any]:
    payload = {"key": key, "title": title, "summary": summary, "markdown": "\n".join(lines), "highlights": highlights or []}
    payload.update(extra)
    return payload


def run_task(db: Session, task_id: str) -> None:
    task = get_task(task_id)
    if not task:
        return
    try:
        filters = task["filters"]
        start = date.fromisoformat(filters["start_date"]) if filters.get("start_date") else None
        end = date.fromisoformat(filters["end_date"]) if filters.get("end_date") else None
        current = load_filtered_frame(db, start, end, filters.get("channels"), filters.get("region"), filters.get("store_name"), filters.get("business_type"), filters.get("member_levels"), filters.get("ai_eval_type"))
        end = end or date.today()
        start = start or (end - timedelta(days=29))
        prev_end = start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=max((end - start).days, 0))
        previous = load_filtered_frame(db, prev_start, prev_end, filters.get("channels"), filters.get("region"), filters.get("store_name"), filters.get("business_type"), filters.get("member_levels"), filters.get("ai_eval_type"))
        neg = current[current["ai_eval_type"] == "负向"] if not current.empty else current
        sections: List[Dict[str, Any]] = []

        score, level = _health(current)
        prev_score, _ = _health(previous)
        _push(task_id, 1, "整体健康度评估", 12, "正在计算整体健康度", rows=int(len(current)))
        diagnosis = "处理及时率仍是短板，建议优先压缩首次响应与超时工单。" if _timely_rate(current) < 85 else "整体响应表现达标，建议继续关注重复投诉和低分场景。"
        sections.append(
            _section(
                "overall_health",
                "二、整体健康度评估",
                f"综合健康度 {score:.1f} 分，等级为{level}，较上期{'上升' if score >= prev_score else '下降'} {abs(score - prev_score):.1f} 分。",
                [
                    f"- 综合评分：`{score:.1f}`，等级：`{level}`",
                    f"- NPS：`{_nps(current):.1f}`",
                    f"- 正向率：`{_positive_rate(current):.1f}%`",
                    f"- 处理及时率：`{_timely_rate(current):.1f}%`",
                    f"- 重复投诉率：`{_repeat_rate(current):.1f}%`",
                    f"- CES：`{_ces(current):.2f}`",
                    f"- 诊断结论：{diagnosis}",
                ],
                [f"NPS {_nps(current):.1f}", f"正向率 {_positive_rate(current):.1f}%", f"及时率 {_timely_rate(current):.1f}%"],
                score=score,
                level=level,
                score_breakdown=_health_breakdown(current),
                diagnosis=diagnosis,
            )
        )
        time.sleep(0.05)

        _push(task_id, 2, "负向声音根因分析", 24, "正在分析负向根因", negative=int(len(neg)))
        keywords = Counter(sum([parse_keywords_json(item) for item in neg["keywords"].tolist()], [])).most_common(5) if not neg.empty else []
        keyword_rows = [{"排名": idx, "关键词": key, "出现次数": int(value)} for idx, (key, value) in enumerate(keywords, start=1)]
        category_counts = neg.groupby(["ai_cat_level1", "ai_cat_level2"]).size().reset_index(name="count").sort_values("count", ascending=False).head(5) if not neg.empty else pd.DataFrame()
        category_rows = [
            {"排名": idx, "分类": f"{row['ai_cat_level1'] or '未分类'} > {row['ai_cat_level2'] or '未分类'}", "数量": int(row["count"]), "占比": f"{_safe_pct(int(row['count']), len(neg)):.1f}%"}
            for idx, (_, row) in enumerate(category_counts.iterrows(), start=1)
        ]
        top_categories = neg["ai_cat_level1"].fillna("未分类").value_counts().head(5).index.tolist() if not neg.empty else []
        chain = []
        if not neg.empty:
            chain_df = neg.groupby(["ai_cat_level1", "after_sale_reason"]).size().reset_index(name="count").sort_values("count", ascending=False).head(3)
            chain = [f"{r['ai_cat_level1'] or '未分类'} -> {r['after_sale_reason'] or '未标注'}({int(r['count'])})" for _, r in chain_df.iterrows()]
        sections.append(
            _section(
                "negative_root_cause",
                "三、负向声音根因分析",
                "负向声音主要集中在高频分类与关键词重合的场景。",
                [
                    f"- TOP5 高频关键词：{', '.join([f'{k}({v})' for k, v in keywords]) or '暂无'}",
                    f"- TOP5 问题分类：{', '.join([row['分类'] for row in category_rows]) or '暂无'}",
                    f"- 问题链识别：{'; '.join(chain) or '暂无明显链条'}",
                    f"- 代表性负评：{'; '.join(neg['content_text'].fillna('').astype(str).head(3).tolist()) if not neg.empty else '暂无'}",
                ],
                top_categories[:3] or ["暂无高频问题"],
                top_keywords=keyword_rows,
                top_categories=category_rows,
                problem_chains=chain,
            )
        )
        time.sleep(0.05)

        _push(task_id, 3, "人群差异洞察", 36, "正在生成人群差异洞察")
        member_nps = _member_nps_rows(current)
        member_heatmap = _member_complaint_heatmap(current)
        churn_warnings = _churn_warning_rows(current, end)
        lines = []
        if member_nps:
            lines.append("- 各会员等级 NPS 对比：" + "；".join([f"`{row['会员等级']}` NPS {row['NPS']:.1f}（样本 {row['样本量']}，负向率 {row['负向率']:.1f}%）" for row in member_nps[:8]]))
        if member_heatmap:
            lines.append("- 会员等级 × 投诉分类 TOP 交叉项：" + "；".join([f"`{row['会员等级']} × {row['投诉分类']}` {row['数量']} 条" for row in member_heatmap[:8]]))
        if churn_warnings:
            lines.append("- 会员流失预警名单（连续3个月无正向声音）：" + "；".join([f"`{row['会员标识']}`/{row['会员等级']}（负向 {row['负向声音数']}，最近门店 {row['最近门店']}）" for row in churn_warnings[:8]]))
        for col, label in [("member_level", "会员等级"), ("channel", "渠道"), ("business_type", "业态")]:
            grp = current[current[col].fillna("").astype(str) != ""].groupby(col)["ai_eval_type"].agg(total="count", positive_rate=lambda x: (x == "正向").mean() * 100, negative_rate=lambda x: (x == "负向").mean() * 100).reset_index() if not current.empty else pd.DataFrame()
            if len(grp) >= 2:
                best = grp.sort_values("positive_rate", ascending=False).iloc[0]
                worst = grp.sort_values("negative_rate", ascending=False).iloc[0]
                lines.append(f"- {label}：`{best[col]}` 正向率最高 {best['positive_rate']:.1f}%，`{worst[col]}` 负向率最高 {worst['negative_rate']:.1f}%。")
        sections.append(_section("segment_insight", "四、人群差异洞察", "会员、渠道、业态与时间切片已表现出差异化体验，客服主管应优先关注高价值会员的负向集中分类。", lines or ["- 当前筛选范围内分组样本不足，未形成稳定差异结论。"], [line.replace("- ", "") for line in lines[:4]], member_nps=member_nps, complaint_heatmap=member_heatmap, churn_warning_list=churn_warnings))
        time.sleep(0.05)

        _push(task_id, 4, "门店表现分层", 48, "正在进行门店分层")
        if not current.empty and current["store_name"].fillna("").astype(str).ne("").any():
            store = current.groupby("store_name").agg(total=("id", "count"), positive_rate=("ai_eval_type", lambda x: (x == "正向").mean() * 100), timely_rate=("response_hours", lambda x: ((x > 0) & (x <= 48)).mean() * 100 if len(x) else 0)).reset_index()
            store["score"] = (store["positive_rate"] * 0.6 + store["timely_rate"] * 0.4).round(2)
            store = store.sort_values("score", ascending=False).reset_index(drop=True)
            n = len(store)
            top_n = max(1, int(round(n * 0.2)))
            warn_n = max(1, int(round(n * 0.2)))
            benchmark_rows = [{"门店": str(r["store_name"]), "得分": round(float(r["score"]), 1), "正向率": f"{r['positive_rate']:.1f}%", "及时率": f"{r['timely_rate']:.1f}%"} for _, r in store.head(top_n).iterrows()]
            warning_rows = [{"门店": str(r["store_name"]), "得分": round(float(r["score"]), 1), "主要短板": "负向率/响应时效偏弱", "优先级": "P0" if idx < 2 else "P1"} for idx, (_, r) in enumerate(store.tail(warn_n).iterrows())]
            benchmark = [f"{row['门店']}({row['得分']:.1f})" for row in benchmark_rows]
            warning = [f"{row['门店']}({row['得分']:.1f})" for row in warning_rows]
            lines = [f"- 标杆店（Top20%）：{', '.join(benchmark)}", f"- 中间店：{max(n - top_n - warn_n, 0)} 家", f"- 预警店（Bottom20%）：{', '.join(warning)}"]
        else:
            lines = ["- 当前筛选范围内暂无足够门店样本。"]
            benchmark, warning, benchmark_rows, warning_rows = [], [], [], []
        sections.append(_section("store_tier", "五、门店表现分层", "门店表现已形成梯队，可作为复制最佳实践和预警整改的基础。", lines, benchmark[:3] + warning[:3] or ["暂无门店样本"], benchmark_stores=benchmark_rows, warning_stores=warning_rows))
        time.sleep(0.05)

        _push(task_id, 5, "商品质量预警", 60, "正在识别商品风险")
        prod = current[current["product_name"].fillna("").astype(str) != ""] if not current.empty else current
        cur_neg = prod[prod["ai_eval_type"] == "负向"]["product_name"].value_counts() if not prod.empty else pd.Series(dtype="int64")
        prev_prod = previous[previous["product_name"].fillna("").astype(str) != ""]
        prev_neg = prev_prod[prev_prod["ai_eval_type"] == "负向"]["product_name"].value_counts() if not prev_prod.empty else pd.Series(dtype="int64")
        surge = []
        surge_rows = []
        for name, count in cur_neg.head(20).items():
            prev = int(prev_neg.get(name, 0))
            if (prev == 0 and count >= 3) or (prev > 0 and ((count - prev) / prev) * 100 > 50):
                surge.append(f"{name}({int(count)})")
                growth = 100.0 if prev == 0 else ((int(count) - prev) / prev) * 100
                product_issue = prod[prod["product_name"] == name]["ai_cat_level2"].fillna("未分类").value_counts().head(1)
                surge_rows.append({"商品": str(name), "本期差评": int(count), "上期差评": prev, "增长率": f"{growth:+.1f}%", "主要问题": str(product_issue.index[0]) if not product_issue.empty else "未分类"})
        returns = prod[prod["order_type"] == "售后订单"] if not prod.empty else prod
        return_labels = returns["product_name"].fillna("未分类").value_counts().head(5).index.tolist() if not returns.empty else []
        fresh = int(prod["content_text"].fillna("").astype(str).str.contains("新鲜|保质|过期|变质", regex=True).sum()) if not prod.empty else 0
        supplier_bottom = []
        if not prod.empty and "supplier_name" in prod.columns:
            supplier = prod[prod["supplier_name"].fillna("").astype(str).ne("")].groupby("supplier_name").agg(total=("id", "count"), positive_rate=("ai_eval_type", lambda x: (x == "正向").mean() * 100), main_issue=("ai_cat_level2", lambda x: x.fillna("未分类").value_counts().index[0] if len(x) else "未分类")).reset_index()
            supplier_bottom = [{"排名": idx, "供应商": str(row["supplier_name"]), "好评率": f"{row['positive_rate']:.1f}%", "主要问题": str(row["main_issue"])} for idx, (_, row) in enumerate(supplier.sort_values("positive_rate").head(3).iterrows(), start=1)]
        sections.append(_section("product_alert", "六、商品质量预警", "商品相关风险主要集中在差评突增、退货异常和新鲜度投诉。", [f"- 差评率突增商品：{', '.join(surge[:5]) or '暂无显著突增商品'}", f"- 退货异常商品：{', '.join(return_labels[:5]) or '暂无异常退货商品'}", f"- 供应商好评榜：{', '.join(prod[prod['ai_eval_type'] == '正向']['supplier_name'].fillna('未分类').value_counts().head(5).index.tolist()) if not prod.empty else '暂无'}", f"- 新鲜度/保质期相关投诉：{fresh} 条"], surge[:3] or return_labels[:3] or ["暂无显著商品预警"], surge_products=surge_rows[:10], supplier_bottom=supplier_bottom, freshness_complaints=fresh))
        time.sleep(0.05)

        _push(task_id, 6, "服务流程瓶颈", 72, "正在定位流程瓶颈")
        service_rows = _customer_service_rows(current)
        bottleneck = current.groupby("ai_cat_level2")["response_hours"].mean().sort_values(ascending=False).head(5) if not current.empty else pd.Series(dtype="float64")
        bottleneck_labels = [f"{(idx or '未分类')}({val:.1f}h)" for idx, val in bottleneck.items()]
        repeat = neg[neg["source_id"].fillna("").astype(str).duplicated(keep=False)] if not neg.empty else neg
        response_line = "；".join([f"{row['响应区间']} {row['占比']:.1f}%({row['数量']})" for row in service_rows["response_distribution"]]) or "暂无"
        top_agents = "；".join([f"{row['客服']}({row['处理量']})" for row in service_rows["top10"][:10]]) or "暂无"
        bottom_agents = "；".join([f"{row['客服']}({row['处理量']})" for row in service_rows["bottom10"][:10]]) or "暂无"
        satisfaction_line = "；".join([f"{row['客服']} 均分 {row['平均评分'] if row['平均评分'] is not None else '-'} / 正向率 {row['正向率']:.1f}% / 负向率 {row['负向率']:.1f}%" for row in service_rows["satisfaction"][:8]]) or "暂无"
        praise_complaint_line = "；".join([f"{row['客服']} 表扬{row['被表扬']} / 投诉{row['被投诉']}" for row in service_rows["praise_complaint"][:8]]) or "暂无"
        complex_summary = service_rows["complex_work_orders"]
        sections.append(
            _section(
                "service_bottleneck",
                "七、服务流程瓶颈（客服维度）",
                "处理时长、重复投诉、客服负荷和复杂工单是当前最明显的流程瓶颈，建议客服主管按人员维度进行日清日结。",
                [
                    f"- 平均处理时长最长环节：{', '.join(bottleneck_labels) or '暂无'}",
                    f"- 客服个人处理量 Top10：{top_agents}",
                    f"- 客服个人处理量 Bottom10：{bottom_agents}",
                    f"- 客服满意度评分分布（按客服工号/姓名）：{satisfaction_line}",
                    f"- 首次响应时长分布：{response_line}",
                    f"- 客服被表扬/被投诉对比：{praise_complaint_line}",
                    f"- 复杂工单（>3轮对话）平均处理时长：{complex_summary['avg_hours']:.1f} 小时，复杂工单 {complex_summary['count']} 单",
                    f"- 重复投诉热点：{', '.join(repeat['ai_cat_level2'].fillna('未分类').value_counts().head(5).index.tolist()) if not repeat.empty else '暂无'}",
                    f"- CES 费力指数：{_ces(current):.2f}",
                ],
                [f"CES {_ces(current):.2f}"] + bottleneck_labels[:2],
                customer_service=service_rows,
            )
        )
        time.sleep(0.05)

        _push(task_id, 7, "趋势预警与机会", 84, "正在识别趋势与机会")
        warnings, wins = [], []
        if not current.empty:
            for target, bucket, text_label in [("负向", warnings, "负向"), ("正向", wins, "正向")]:
                grp = current[current["ai_eval_type"] == target].groupby(["month", "ai_cat_level1"]).size().reset_index(name="count")
                for cat, g in grp.groupby("ai_cat_level1"):
                    vals = g.sort_values("month")["count"].tolist()
                    if len(vals) >= 3 and vals[-1] > vals[-2] > vals[-3]:
                        bucket.append(f"{cat} 连续3个月{text_label}上升")
        last30 = current[current["data_date"] >= pd.Timestamp(end - timedelta(days=29))] if not current.empty else current
        prev30 = current[(current["data_date"] >= pd.Timestamp(end - timedelta(days=59))) & (current["data_date"] < pd.Timestamp(end - timedelta(days=29)))] if not current.empty else current
        last_words = Counter(sum([parse_keywords_json(v) for v in (last30["keywords"].tolist() if not last30.empty else [])], []))
        prev_words = Counter(sum([parse_keywords_json(v) for v in (prev30["keywords"].tolist() if not prev30.empty else [])], []))
        emerging = [f"{k}({v})" for k, v in last_words.most_common(20) if v >= 3 and prev_words.get(k, 0) == 0][:5]
        sections.append(_section("trend_opportunity", "八、趋势预警与机会", "近期既有需要预警的连续上升问题，也出现了可以放大的亮点。", [f"- 连续3个月负向上升：{'; '.join(warnings) or '暂无'}", f"- 连续3个月正向亮点：{'; '.join(wins) or '暂无'}", f"- 季节性规律：{'样本周期不足12个月，暂不判定稳定季节性规律。' if current['month'].nunique() < 12 else '建议重点关注历史高峰月。'}", f"- 新兴问题发现：{', '.join(emerging) or '暂无'}"], warnings[:2] + wins[:2] or ["暂无显著趋势波动"], trend_warnings=[{"分类/门店": item, "趋势": "↑↑↑", "级别": "红色"} for item in warnings], trend_opportunities=[{"分类/门店": item, "趋势": "↑↑"} for item in wins], emerging_issues=[{"问题": item} for item in emerging]))
        time.sleep(0.05)

        _push(task_id, 8, "可落地改进建议", 96, "正在汇总改进建议")
        recommendations = []
        for idx, (issue, count) in enumerate(neg["ai_cat_level1"].fillna("未分类").value_counts().head(3).items(), start=1):
            priority = "P0紧急" if idx == 1 else "P1重要"
            issue_rows = neg[neg["ai_cat_level1"] == issue]
            stores = issue_rows["store_name"].fillna("").astype(str).replace("", None).dropna().value_counts().head(5).index.tolist()
            agents = issue_rows.apply(_agent_name, axis=1).value_counts().head(5).index.tolist()
            department = _department_for_issue(str(issue))
            recommendations.append(
                {
                    "priority": priority,
                    "问题描述": f"{issue} 是当前最主要的不满来源之一，共 {int(count)} 条，占负向声音 {_safe_pct(int(count), len(neg)):.1f}%。",
                    "责任部门": department,
                    "具体行动": ["建立 48 小时闭环机制", "对高频门店/客服进行周复盘", "统一典型场景处置话术"],
                    "时间节点": "2周内" if idx == 1 else "1个月内",
                    "验收标准": f"{issue} 相关负向声音下降 15%-20%，超时工单占比低于 5%。",
                    "涉及门店/人员": f"门店：{', '.join(stores) or '暂无'}；人员：{', '.join(agents) or '暂无'}",
                }
            )
        if not recommendations:
            recommendations.append({"priority": "P2优化", "问题描述": "当前范围内未出现突出的高风险问题。", "责任部门": "运营部", "具体行动": ["保持周度复盘", "持续扩散正向最佳实践"], "时间节点": "1个月内", "验收标准": "正向率维持稳定，负向率不高于当前周期。", "涉及门店/人员": "当前筛选范围全部门店/客服"})
        lines = []
        for item in recommendations:
            lines.extend(
                [
                    f"- `{item['priority']}` 问题描述：{item['问题描述']}",
                    f"  责任部门：{item['责任部门']}",
                    f"  具体行动：{'；'.join(item['具体行动'])}",
                    f"  时间节点：{item['时间节点']}",
                    f"  验收标准：{item['验收标准']}",
                    f"  涉及门店/人员：{item['涉及门店/人员']}",
                ]
            )
        sections.append(_section("action_recommendation", "九、可落地改进建议", "建议按 P0/P1/P2 分层推进，优先处理高频负向与超时问题。", lines, [f"{r['priority']} {r['问题描述']}" for r in recommendations[:3]], recommendations=recommendations))

        meta = {"current_period": f"{start.isoformat()} ~ {end.isoformat()}", "previous_period": f"{prev_start.isoformat()} ~ {prev_end.isoformat()}", "current_rows": int(len(current)), "previous_rows": int(len(previous)), "nps": _nps(current), "positive_rate": _positive_rate(current), "timely_rate": _timely_rate(current), "repeat_complaint_rate": _repeat_rate(current), "ces": _ces(current), "overall_health_score": score, "generated_at": datetime.utcnow().isoformat(), "generation_mode": "local_rules"}
        _push(task_id, 8, "生成本地分析报告", 98, "正在汇总本地规则洞察章节", rows=int(len(current)))
        _finish(task_id, "completed", sections=sections, meta=meta)
    except Exception as exc:  # pragma: no cover
        _finish(task_id, "failed", error=str(exc), message=str(exc))
