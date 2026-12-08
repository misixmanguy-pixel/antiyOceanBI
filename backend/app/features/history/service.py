"""Operation history timeline, encrypted LLM config, and anomaly attribution diagnosis."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import as_date_obj, as_date_str
from app.features.sync.service import compute_selfcheck
from app.models.automation import AutomationActionLog
from app.models.operations import LlmConfig, OperationHistory
from app.models.platform import AdAccount
from app.models.reports import ReportAccountDaily
from app.utils.security import decrypt_secret, encrypt_secret


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _mask_api_key(raw: str) -> str:
    clean = (raw or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "****"
    return f"{clean[:4]}****{clean[-4:]}"


def list_operation_history(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    source_type: str = "",
    account_id: int | None = None,
    days: int = 30,
    limit: int = 100,
) -> dict[str, Any]:
    cutoff = _utcnow() - timedelta(days=days)
    accts = db.execute(select(AdAccount).where(AdAccount.owner_user_id == owner_uid)).scalars().all()
    acct_map = {a.id: a for a in accts}

    stmt = (
        select(OperationHistory)
        .where(OperationHistory.owner_user_id == owner_uid, OperationHistory.operated_at >= cutoff)
        .order_by(OperationHistory.operated_at.desc(), OperationHistory.id.desc())
        .limit(limit)
    )
    if source_type:
        stmt = stmt.where(OperationHistory.source_type == source_type)
    if account_id is not None:
        stmt = stmt.where(OperationHistory.account_id == account_id)

    rows = db.execute(stmt).scalars().all()
    items: list[dict[str, Any]] = []
    for r in rows:
        if perm_scope is not None and r.account_id is not None and r.account_id not in perm_scope:
            continue
        a = acct_map.get(r.account_id) if r.account_id else None
        try:
            detail = json.loads(r.detail_json or "{}")
        except Exception:
            detail = {"raw": r.detail_json}
        items.append(
            {
                "id": r.id,
                "account_id": r.account_id,
                "account_name": (a.internal_name or a.advertiser_name) if a else "全局",
                "source_type": r.source_type,
                "operator_name": r.operator_name,
                "object_type": r.object_type,
                "object_id": r.object_id,
                "action": r.action,
                "detail": detail,
                "operated_at": r.operated_at.isoformat() + "Z",
            }
        )
    return {"total": len(items), "items": items}


def get_llm_config(db: Session, owner_uid: int) -> dict[str, Any]:
    cfg = db.execute(
        select(LlmConfig).where(LlmConfig.owner_user_id == owner_uid).order_by(LlmConfig.id.desc())
    ).scalars().first()
    if cfg is None:
        return {
            "configured": False,
            "provider_name": "openai-compatible",
            "base_url": "",
            "model_name": "gpt-4o-mini",
            "is_active": False,
            "has_api_key": False,
            "api_key_masked": "",
        }
    raw_key = decrypt_secret(cfg.api_key_enc)
    return {
        "configured": bool(raw_key and cfg.is_active),
        "provider_name": cfg.provider_name,
        "base_url": cfg.base_url,
        "model_name": cfg.model_name,
        "is_active": cfg.is_active,
        "has_api_key": bool(raw_key),
        "api_key_masked": _mask_api_key(raw_key),
    }


def upsert_llm_config(
    db: Session,
    owner_uid: int,
    *,
    provider_name: str,
    base_url: str,
    model_name: str,
    api_key: str | None = None,
    is_active: bool = True,
) -> dict[str, Any]:
    cfg = db.execute(
        select(LlmConfig).where(LlmConfig.owner_user_id == owner_uid).order_by(LlmConfig.id.desc())
    ).scalars().first()
    if cfg is None:
        cfg = LlmConfig(
            owner_user_id=owner_uid,
            provider_name=provider_name.strip() or "openai-compatible",
            base_url=base_url.strip(),
            model_name=model_name.strip() or "gpt-4o-mini",
            api_key_enc=encrypt_secret(api_key.strip()) if (api_key and "****" not in api_key) else "",
            is_active=is_active,
        )
        db.add(cfg)
    else:
        cfg.provider_name = provider_name.strip() or cfg.provider_name
        cfg.base_url = base_url.strip()
        cfg.model_name = model_name.strip() or cfg.model_name
        cfg.is_active = is_active
        if api_key is not None and api_key.strip() and "****" not in api_key:
            cfg.api_key_enc = encrypt_secret(api_key.strip())
    db.commit()
    return get_llm_config(db, owner_uid)


def diagnose_anomalies(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    days: int = 14,
    account_id: int | None = None,
    question: str = "",
) -> dict[str, Any]:
    """
    Correlate daily spend/impression/lead swings with OperationHistory & AutomationActionLog.
    Calls configured OpenAI-compatible LLM when active+valid, else returns deterministic attribution.
    """
    acct_stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if perm_scope is not None:
        acct_stmt = acct_stmt.where(AdAccount.id.in_(perm_scope))
    if account_id is not None:
        acct_stmt = acct_stmt.where(AdAccount.id == account_id)
    accts = db.execute(acct_stmt).scalars().all()
    acct_ids = [a.id for a in accts] or [-1]

    end_dt = date.today()
    latest_raw = db.execute(
        select(ReportAccountDaily.stat_date)
        .where(ReportAccountDaily.account_id.in_(acct_ids))
        .order_by(ReportAccountDaily.stat_date.desc())
        .limit(1)
    ).scalar()
    if latest_raw:
        end_dt = as_date_obj(latest_raw) or end_dt
    start_dt = end_dt - timedelta(days=max(2, days) - 1)

    daily_rows = db.execute(
        select(ReportAccountDaily)
        .where(
            ReportAccountDaily.account_id.in_(acct_ids),
            ReportAccountDaily.stat_date >= start_dt,
            ReportAccountDaily.stat_date <= end_dt,
        )
        .order_by(ReportAccountDaily.stat_date.asc())
    ).scalars().all()

    by_day: dict[str, dict[str, float]] = {}
    for r in daily_rows:
        d_str = as_date_str(r.stat_date) or ""
        if not d_str:
            continue
        cur = by_day.setdefault(d_str, {"cost": 0.0, "clicks": 0.0, "conversions": 0.0})
        cur["cost"] += float(r.cost or 0.0)
        cur["clicks"] += float(r.clicks or 0.0)
        cur["conversions"] += float(r.conversions or 0.0)

    sorted_days = sorted(by_day.keys())
    anomalies: list[dict[str, Any]] = []
    for idx in range(1, len(sorted_days)):
        prev_d, cur_d = sorted_days[idx - 1], sorted_days[idx]
        prev_c, cur_c = by_day[prev_d]["cost"], by_day[cur_d]["cost"]
        if prev_c > 0:
            pct = ((cur_c - prev_c) / prev_c) * 100.0
            if abs(pct) >= 18.0:
                anomalies.append(
                    {
                        "date": cur_d,
                        "metric": "cost",
                        "prev_value": round(prev_c, 2),
                        "cur_value": round(cur_c, 2),
                        "change_pct": round(pct, 1),
                        "direction": "激增" if pct > 0 else "骤降",
                    }
                )

    cutoff_dt = datetime.combine(start_dt, datetime.min.time())
    hist_rows = db.execute(
        select(OperationHistory)
        .where(OperationHistory.owner_user_id == owner_uid, OperationHistory.operated_at >= cutoff_dt)
        .order_by(OperationHistory.operated_at.desc())
        .limit(20)
    ).scalars().all()
    auto_logs = db.execute(
        select(AutomationActionLog)
        .where(AutomationActionLog.owner_user_id == owner_uid, AutomationActionLog.created_at >= cutoff_dt)
        .order_by(AutomationActionLog.created_at.desc())
        .limit(20)
    ).scalars().all()

    correlated_ops = [
        {
            "source": h.source_type,
            "action": h.action,
            "operator": h.operator_name,
            "object_id": h.object_id,
            "at": h.operated_at.isoformat() + "Z",
        }
        for h in hist_rows[:8]
    ]
    for al in auto_logs[:5]:
        correlated_ops.append(
            {
                "source": f"AUTO_{al.mode}",
                "action": f"{al.action_type} ({al.status})",
                "operator": "自动化引擎",
                "object_id": al.target_object_id,
                "at": al.created_at.isoformat() + "Z",
            }
        )

    selfcheck = compute_selfcheck(db, owner_uid)
    recommendations: list[str] = []
    if anomalies:
        top_anom = anomalies[-1]
        recommendations.append(
            f"{top_anom['date']} 消耗{top_anom['direction']} {top_anom['change_pct']}%，建议核对当日批量基建与自动调价记录。"
        )
    else:
        recommendations.append("近窗口日消耗波动平稳（<18%），未见剧烈放量或断崖下跌。")
    if not selfcheck.get("healthy", True):
        recommendations.append("五链路自检存在异常告警，止损自动化规则已进入保护冻结状态，请先排查数据同步。")
    else:
        recommendations.append("数据自检健康，可结合潜力素材榜对高完播新素材做跨户温和放量。")

    llm_row = db.execute(
        select(LlmConfig).where(LlmConfig.owner_user_id == owner_uid, LlmConfig.is_active.is_(True))
    ).scalars().first()
    api_key = decrypt_secret(llm_row.api_key_enc) if llm_row else ""
    if llm_row and api_key and llm_row.base_url:
        try:
            endpoint = llm_row.base_url.rstrip("/")
            if not endpoint.endswith("/chat/completions"):
                endpoint += "/chat/completions"
            prompt_payload = {
                "question": question or "请根据消耗异动与操作时间线分析原因并给出3条建议",
                "anomalies": anomalies[:5],
                "operations": correlated_ops[:8],
                "selfcheck_level": selfcheck.get("level"),
            }
            resp = httpx.post(
                endpoint,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": llm_row.model_name,
                    "messages": [
                        {"role": "system", "content": "你是巨量/千川广告投放BI分析专家，请用简洁中文做归因诊断。"},
                        {"role": "user", "content": json.dumps(prompt_payload, ensure_ascii=False)},
                    ],
                    "temperature": 0.2,
                },
                timeout=8.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                if content:
                    return {
                        "mode": "llm",
                        "model": llm_row.model_name,
                        "window": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
                        "summary": content.strip(),
                        "anomalies": anomalies,
                        "correlated_operations": correlated_ops,
                        "recommendations": recommendations,
                    }
        except Exception:
            pass

    fallback_summary = (
        f"规则引擎诊断（{start_dt.isoformat()} ~ {end_dt.isoformat()}）：检测到 {len(anomalies)} 次日消耗明显波动，"
        f"关联 {len(correlated_ops)} 条操作记录；当前自检状态 `{selfcheck.get('level', 'unknown')}`。"
    )
    return {
        "mode": "deterministic_fallback",
        "model": "rule-engine-v1",
        "window": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
        "summary": fallback_summary,
        "anomalies": anomalies,
        "correlated_operations": correlated_ops,
        "recommendations": recommendations,
    }
