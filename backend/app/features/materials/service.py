"""Hot videos / materials board (4 boards + 6 trend tiers + MD5 cross-account + potential confidence)."""

from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import as_date_obj
from app.models.ads import CreativeMaterial
from app.models.crm_leads import UnifiedLead
from app.models.platform import AdAccount
from app.models.reports import ReportMaterialDaily
from app.utils.guards import escape_csv_cell

# 单一定义点：爆款四板块 + 消费趋势六档（Handbook 08 §3 & §5）
HOT_RULES_META: dict[str, Any] = {
    "boards": [
        {"key": "now", "name": "现爆素材", "desc": "在投且近 7 天日均消耗进入候选池前 25%"},
        {"key": "engaging", "name": "高互动/高完播", "desc": "3 秒完播率或互动率达到候选池前列"},
        {"key": "potential", "name": "潜力起量", "desc": "独立板块：在投 + 满足下限 + 趋势未走坏 + 未进现爆榜（避免互斥 0 命中）"},
        {"key": "past", "name": "曾经爆过", "desc": "近 7 天已停投 + 历史有效留资达标 + 留资成本不高于停投中位"},
    ],
    "trend_tiers": [
        {"key": "burst", "name": "爆发", "rule": "近7日日均 ÷ 前7日日均 ≥ 1.8", "action": "立刻加预算 + 备变体"},
        {"key": "rising", "name": "上行", "rule": "1.3 ~ 1.8", "action": "按节奏跟预算"},
        {"key": "steady", "name": "平稳", "rule": "0.8 ~ 1.3", "action": "维持观察"},
        {"key": "decay", "name": "衰减", "rule": "0.5 ~ 0.8", "action": "准备替换素材"},
        {"key": "drop", "name": "掉量", "rule": "< 0.5", "action": "别再追加"},
        {"key": "new_rise", "name": "新起量", "rule": "前7日=0 且 近7日>0", "action": "重点盯防"},
        {"key": "stopped", "name": "已停投", "rule": "近7日=0", "action": "评估是否重启"},
    ],
}


def _classify_trend(avg_7d: float, prev_7d: float) -> tuple[str, str]:
    if avg_7d <= 0:
        return "stopped", "已停投"
    if prev_7d <= 0:
        return "new_rise", "新起量"
    ratio = avg_7d / prev_7d
    if ratio >= 1.8:
        return "burst", "爆发"
    if ratio >= 1.3:
        return "rising", "上行"
    if ratio >= 0.8:
        return "steady", "平稳"
    if ratio >= 0.5:
        return "decay", "衰减"
    return "drop", "掉量"


def _percentile_val(vals: list[float], pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = (len(s) - 1) * pct
    lo, hi = math.floor(idx), math.ceil(idx)
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (idx - lo)


def query_materials_board(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    board: str = "all",
    days: int = 7,
    q: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    acct_stmt = select(AdAccount.id).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if perm_scope is not None:
        acct_stmt = acct_stmt.where(AdAccount.id.in_(perm_scope))
    acct_ids = [r[0] for r in db.execute(acct_stmt).all()] or [-1]

    latest_raw = db.execute(
        select(func.max(ReportMaterialDaily.stat_date)).where(ReportMaterialDaily.account_id.in_(acct_ids))
    ).scalar()
    cost_latest = as_date_obj(latest_raw) or date.today()

    win_end = cost_latest
    win_start = win_end - timedelta(days=max(1, days) - 1)

    # 固定基线窗口（恒为最近7天 vs 前7天，不随界面筛选窗口漂移，Handbook 08 §4）
    r7_start = cost_latest - timedelta(days=6)
    p7_start = cost_latest - timedelta(days=13)
    p7_end = cost_latest - timedelta(days=7)

    mat_meta_rows = db.execute(
        select(CreativeMaterial).where(CreativeMaterial.owner_user_id == owner_uid)
    ).scalars().all()
    meta_by_id = {m.material_id: m for m in mat_meta_rows}

    rep_rows = db.execute(
        select(ReportMaterialDaily).where(ReportMaterialDaily.account_id.in_(acct_ids))
    ).scalars().all()

    lead_rows = db.execute(
        select(UnifiedLead).where(
            UnifiedLead.owner_user_id == owner_uid,
            UnifiedLead.account_id.in_(acct_ids),
            UnifiedLead.is_valid_lead.is_(True),
        )
    ).scalars().all()

    # 按 material_md5（缺失则退回 material_id）跨账户聚合
    agg_map: dict[str, dict[str, Any]] = {}

    def _agg_key(mid: str) -> str:
        m = meta_by_id.get(mid)
        if m and m.material_md5:
            return m.material_md5
        return mid

    for r in rep_rows:
        gk = _agg_key(r.material_id)
        m = meta_by_id.get(r.material_id)
        item = agg_map.setdefault(
            gk,
            {
                "group_key": gk,
                "material_id": r.material_id,
                "material_md5": m.material_md5 if m else "",
                "title": (m.title if m and m.title else r.material_id),
                "cover_url": m.cover_url if m else "",
                "director": m.director if m else "",
                "editor": m.editor if m else "",
                "actor": m.actor if m else "",
                "manual_tag": m.manual_tag if m else "",
                "account_ids": set(),
                "total_cost": 0.0,
                "win_cost": 0.0,
                "win_impressions": 0,
                "win_clicks": 0,
                "win_play_3s": 0,
                "win_play_over": 0,
                "win_likes": 0,
                "win_comments": 0,
                "r7_cost": 0.0,
                "p7_cost": 0.0,
                "r7_impressions": 0,
                "r7_clicks": 0,
                "r7_play_3s": 0,
                "total_valid_leads": 0,
                "win_valid_leads": 0,
            },
        )
        item["account_ids"].add(r.account_id)
        item["total_cost"] += r.cost
        if win_start <= r.stat_date <= win_end:
            item["win_cost"] += r.cost
            item["win_impressions"] += r.impressions
            item["win_clicks"] += r.clicks
            item["win_play_3s"] += r.play_3s
            item["win_play_over"] += r.play_over
            item["win_likes"] += r.likes
            item["win_comments"] += r.comments
        if r7_start <= r.stat_date <= cost_latest:
            item["r7_cost"] += r.cost
            item["r7_impressions"] += r.impressions
            item["r7_clicks"] += r.clicks
            item["r7_play_3s"] += r.play_3s
        if p7_start <= r.stat_date <= p7_end:
            item["p7_cost"] += r.cost

    for ld in lead_rows:
        if not ld.material_id:
            continue
        gk = _agg_key(ld.material_id)
        if gk in agg_map:
            agg_map[gk]["total_valid_leads"] += 1
            if win_start <= ld.lead_date <= win_end:
                agg_map[gk]["win_valid_leads"] += 1

    # 候选池门槛（过滤近乎零投放噪音，同口径计算日均 P75）
    candidates = [v for v in agg_map.values() if v["total_cost"] >= 10.0]
    active_avg_7d = [v["r7_cost"] / 7.0 for v in candidates if v["r7_cost"] > 0]
    p75_avg_7d = _percentile_val(active_avg_7d, 0.75)
    p95_avg_7d = max(_percentile_val(active_avg_7d, 0.95), 1.0)
    play3s_rates = [v["win_play_3s"] / v["win_impressions"] for v in candidates if v["win_impressions"] >= 500]
    p75_play3s = _percentile_val(play3s_rates, 0.75) if play3s_rates else 0.25

    stopped_lead_costs = [
        v["total_cost"] / v["total_valid_leads"]
        for v in candidates
        if v["r7_cost"] <= 0 and v["total_valid_leads"] >= 2
    ]
    median_stopped_lead_cost = _percentile_val(stopped_lead_costs, 0.50) if stopped_lead_costs else 9999.0

    board_counts = {"all": 0, "now": 0, "engaging": 0, "potential": 0, "past": 0}
    enriched: list[dict[str, Any]] = []

    for v in candidates:
        avg_7d = round(v["r7_cost"] / 7.0, 2)
        prev_7d = round(v["p7_cost"] / 7.0, 2)
        win_daily_avg = round(v["win_cost"] / max(1, days), 2)
        trend_key, trend_label = _classify_trend(avg_7d, prev_7d)
        play_3s_rate = round(v["win_play_3s"] / v["win_impressions"], 4) if v["win_impressions"] > 0 else None
        completion_rate = round(v["win_play_over"] / v["win_impressions"], 4) if v["win_impressions"] > 0 else None
        ctr = round(v["win_clicks"] / v["win_impressions"], 4) if v["win_impressions"] > 0 else None
        lead_cost = round(v["win_cost"] / v["win_valid_leads"], 2) if v["win_valid_leads"] > 0 else None

        boards_hit: list[str] = []
        if avg_7d > 0 and avg_7d >= p75_avg_7d and p75_avg_7d > 0:
            boards_hit.append("now")
        if v["win_impressions"] >= 500 and ((play_3s_rate or 0.0) >= p75_play3s or v["win_comments"] >= 20):
            boards_hit.append("engaging")
        # 潜力板块（排他：未进现爆榜，趋势非衰减/掉量/停投，达到下限）
        if (
            "now" not in boards_hit
            and avg_7d >= 20.0
            and trend_key in ("burst", "rising", "steady", "new_rise")
        ):
            boards_hit.append("potential")
        if (
            v["r7_cost"] <= 0
            and v["total_valid_leads"] >= 2
            and (v["total_cost"] / v["total_valid_leads"]) <= median_stopped_lead_cost
        ):
            boards_hit.append("past")

        # 潜力评分 = 基础分 × 置信度 + 结构化证据（Handbook 08 §6.3-6.4）
        volume_score = min(40.0, (math.log1p(avg_7d) / math.log1p(p95_avg_7d)) * 40.0)
        trend_bonus = 25.0 if trend_key in ("burst", "new_rise") else (15.0 if trend_key == "rising" else 5.0)
        content_bonus = 20.0 * min(1.0, ((play_3s_rate or 0.0) / max(p75_play3s, 0.1)))
        confidence = min(1.0, (v["win_valid_leads"] + 1) / 4.0)
        potential_score = round((volume_score + trend_bonus + content_bonus) * confidence, 1)

        evidence = [
            f"近7日日均 ¥{avg_7d}（前7日 ¥{prev_7d}）",
            f"3秒完播 {round((play_3s_rate or 0) * 100, 1)}%",
            f"窗口有效留资 {v['win_valid_leads']} 条（置信度 {round(confidence, 2)}）",
        ]

        board_counts["all"] += 1
        for bk in boards_hit:
            board_counts[bk] += 1

        enriched.append(
            {
                "group_key": v["group_key"],
                "material_id": v["material_id"],
                "material_md5": v["material_md5"],
                "title": v["title"],
                "cover_url": v["cover_url"],
                "director": v["director"],
                "editor": v["editor"],
                "actor": v["actor"],
                "manual_tag": v["manual_tag"],
                "account_count": len(v["account_ids"]),
                "boards": boards_hit,
                "trend_key": trend_key,
                "trend_label": trend_label,
                "avg_7d_cost": avg_7d,
                "win_cost": round(v["win_cost"], 2),
                "win_daily_avg": win_daily_avg,
                "impressions": v["win_impressions"],
                "ctr": ctr,
                "play_3s_rate": play_3s_rate,
                "completion_rate": completion_rate,
                "valid_leads": v["win_valid_leads"],
                "valid_lead_cost": lead_cost,
                "potential_score": potential_score,
                "confidence": round(confidence, 2),
                "evidence": evidence,
            }
        )

    q_clean = (q or "").strip().lower()
    if q_clean:
        enriched = [
            r
            for r in enriched
            if q_clean in r["title"].lower()
            or q_clean in r["director"].lower()
            or q_clean in r["editor"].lower()
            or q_clean in r["material_id"].lower()
        ]

    if board != "all":
        enriched = [r for r in enriched if board in r["boards"]]

    if board == "potential":
        enriched.sort(key=lambda r: r["potential_score"], reverse=True)
    else:
        enriched.sort(key=lambda r: r["avg_7d_cost"], reverse=True)

    total = len(enriched)
    start_idx = max(0, (page - 1) * page_size)
    return {
        "window": {"start": win_start.isoformat(), "end": win_end.isoformat(), "days": days, "cost_latest": cost_latest.isoformat()},
        "board_counts": board_counts,
        "pagination": {"page": page, "page_size": page_size, "total": total},
        "items": enriched[start_idx : start_idx + page_size],
    }


def tag_material(db: Session, owner_uid: int, material_id: str, manual_tag: str) -> dict:
    mat = db.execute(
        select(CreativeMaterial).where(
            CreativeMaterial.owner_user_id == owner_uid,
            CreativeMaterial.material_id == material_id,
        )
    ).scalars().first()
    if mat is None:
        raise HTTPException(status_code=404, detail="素材不存在")
    mat.manual_tag = manual_tag.strip()
    db.commit()
    return {"material_id": mat.material_id, "manual_tag": mat.manual_tag}


TITLE_PATTERNS: list[dict[str, str]] = [
    {"key": "question_pain", "name": "痛点提问/为什么", "regex": r"(为什么|怎么|难道|到底|差在哪)"},
    {"key": "number_stat", "name": "数字实测/量化钩子", "regex": r"(\d+[%％]|\d+步|\d+天|\d+秒|\d+\s*(万|倍))"},
    {"key": "pitfall_warn", "name": "避坑警示/反常识", "regex": r"(避坑|别再|千万别|白烧钱|坑)"},
    {"key": "hands_on_demo", "name": "实战拆解/流程演示", "regex": r"(实战|拆解|实测|全流程|演示|实操|脚本)"},
    {"key": "comparison", "name": "方案对比 (vs/前后)", "regex": r"(vs|对比|前后|区别|替代)"},
    {"key": "tutorial_template", "name": "模板指南/直接抄", "regex": r"(模板|指南|必看|搭建|零门槛|复刻)"},
    {"key": "legacy_reboot", "name": "老素材重启/回顾", "regex": r"(重启|回顾|老素材|依然|停投)"},
    {"key": "conversion_benefit", "name": "结果承诺/降本提效", "regex": r"(翻倍|稳住|起量|护城河|降|高完播|高客单|破万)"},
]


def analyze_title_patterns(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    days: int = 30,
) -> dict[str, Any]:
    """Regex-mine 8 short-video title hooks and classify 被低估 / 有效主力 / 慎用."""
    board_res = query_materials_board(db, owner_uid, perm_scope=perm_scope, board="all", days=days, page=1, page_size=500)
    items = board_res.get("items", [])
    total_cost = sum(float(r.get("win_cost") or 0.0) for r in items)
    total_leads = sum(int(r.get("valid_leads") or 0) for r in items)
    baseline_lead_cost = (total_cost / total_leads) if total_leads > 0 else None
    play3s_vals = [float(r["play_3s_rate"]) for r in items if r.get("play_3s_rate") is not None]
    baseline_play3s = (sum(play3s_vals) / len(play3s_vals)) if play3s_vals else 0.0

    patterns_out: list[dict[str, Any]] = []
    for pdef in TITLE_PATTERNS:
        rx = re.compile(pdef["regex"], re.IGNORECASE)
        matched = [r for r in items if rx.search(str(r.get("title") or ""))]
        m_cost = sum(float(r.get("win_cost") or 0.0) for r in matched)
        m_leads = sum(int(r.get("valid_leads") or 0) for r in matched)
        m_lead_cost = round(m_cost / m_leads, 2) if m_leads > 0 else None
        m_p3 = [float(r["play_3s_rate"]) for r in matched if r.get("play_3s_rate") is not None]
        avg_play3s = round(sum(m_p3) / len(m_p3), 4) if m_p3 else None
        spend_share = round((m_cost / total_cost), 4) if total_cost > 0 else 0.0

        if not matched:
            status = "慎用"
            advice = "当前周期未命中样本，暂不建议盲目套用"
        elif m_lead_cost is not None and baseline_lead_cost and m_lead_cost <= baseline_lead_cost * 0.95 and spend_share < 0.25:
            status = "被低估"
            advice = "留资成本低于全盘均值且预算占比偏低，建议放大测试"
        elif (m_lead_cost is not None and baseline_lead_cost and m_lead_cost > baseline_lead_cost * 1.12) or (
            avg_play3s is not None and baseline_play3s > 0 and avg_play3s < baseline_play3s * 0.88
        ):
            status = "慎用"
            advice = "留资成本偏高或前3秒完播低于大盘，建议先换开头钩子"
        else:
            status = "有效主力"
            advice = "主力稳定放量结构，可保持日产变体节奏"

        patterns_out.append(
            {
                "key": pdef["key"],
                "name": pdef["name"],
                "regex": pdef["regex"],
                "material_count": len(matched),
                "total_cost": round(m_cost, 2),
                "spend_share": spend_share,
                "valid_leads": m_leads,
                "valid_lead_cost": m_lead_cost,
                "avg_play_3s_rate": avg_play3s,
                "status": status,
                "advice": advice,
                "sample_titles": [r["title"] for r in matched[:3]],
            }
        )

    return {
        "window": board_res.get("window"),
        "baseline": {
            "total_materials": len(items),
            "total_cost": round(total_cost, 2),
            "total_valid_leads": total_leads,
            "avg_valid_lead_cost": round(baseline_lead_cost, 2) if baseline_lead_cost else None,
            "avg_play_3s_rate": round(baseline_play3s, 4),
        },
        "patterns": patterns_out,
    }


def build_export_zip(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    board: str = "all",
    days: int = 7,
) -> bytes:
    """Package BOM CSV + markdown hook pattern brief into a downloadable ZIP bundle."""
    board_res = query_materials_board(db, owner_uid, perm_scope=perm_scope, board=board, days=days, page=1, page_size=500)
    pattern_res = analyze_title_patterns(db, owner_uid, perm_scope=perm_scope, days=max(days, 14))

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow(
        [
            "素材ID",
            "素材标题",
            "编导",
            "剪辑",
            "所属榜单",
            "趋势档位",
            "近7日日均消耗(元)",
            "窗口消耗(元)",
            "CTR",
            "3秒完播率",
            "有效留资",
            "留资成本(元)",
            "潜力分",
            "人工标签",
        ]
    )
    for row in board_res.get("items", []):
        writer.writerow(
            [
                escape_csv_cell(row.get("material_id")),
                escape_csv_cell(row.get("title")),
                escape_csv_cell(row.get("director")),
                escape_csv_cell(row.get("editor")),
                escape_csv_cell(",".join(row.get("boards", []))),
                escape_csv_cell(row.get("trend_label")),
                row.get("avg_7d_cost", 0.0),
                row.get("win_cost", 0.0),
                row.get("ctr") if row.get("ctr") is not None else "",
                row.get("play_3s_rate") if row.get("play_3s_rate") is not None else "",
                row.get("valid_leads", 0),
                row.get("valid_lead_cost") if row.get("valid_lead_cost") is not None else "",
                row.get("potential_score", 0.0),
                escape_csv_cell(row.get("manual_tag")),
            ]
        )

    md_lines = [
        f"# 爆款素材与标题套路打包报告 ({board} / {days}d)",
        "",
        f"- 统计窗口: {board_res['window']['start']} ~ {board_res['window']['end']}",
        f"- 素材总数: {board_res['pagination']['total']}",
        "",
        "## 8大标题钩子套路诊断",
        "",
        "| 套路 | 命中素材数 | 消耗占比 | 留资成本 | 评级 | 建议 |",
        "|---|---:|---:|---:|---|---|",
    ]
    for p in pattern_res.get("patterns", []):
        lc = f"¥{p['valid_lead_cost']}" if p.get("valid_lead_cost") is not None else "-"
        md_lines.append(
            f"| {p['name']} | {p['material_count']} | {round(p['spend_share'] * 100, 1)}% | {lc} | {p['status']} | {p['advice']} |"
        )

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("hot_materials.csv", ("\ufeff" + csv_buf.getvalue()).encode("utf-8"))
        zf.writestr("title_patterns_summary.md", "\n".join(md_lines).encode("utf-8"))
    return zip_buf.getvalue()
