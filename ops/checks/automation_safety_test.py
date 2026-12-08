"""Automation 5-redline safety test & CAPI idempotency regression test."""

from __future__ import annotations

import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def run_automation_checks(base_url: str, headers: dict[str, str], db_url: str | None = None) -> tuple[bool, str]:
    count = 0
    with httpx.Client(base_url=base_url, headers=headers, timeout=15.0) as c:
        # 1. Default rule creation defaults to DRY_RUN
        created = c.post(
            "/api/v1/automation/rules",
            json={
                "name": "测试自动止损规则",
                "engine_type": "ALL",
                "metric_name": "valid_lead_cost",
                "operator": "GT",
                "threshold_value": 1.0,
                "min_cost_guard": 10.0,
                "action_type": "PAUSE",
            },
        )
        assert created.status_code == 200, created.text
        rule_obj = created.json()
        assert rule_obj["execution_mode"] == "DRY_RUN", "Rule did NOT default to DRY_RUN"
        count += 1

        # 2. Evaluate under DRY_RUN generates dry_run logs with dual snapshots
        ev1 = c.post("/api/v1/automation/evaluate").json()
        assert ev1["generated_actions"] > 0
        logs = c.get("/api/v1/automation/logs").json()["items"]
        assert any(l["status"] == "dry_run" and "status" in l["before_snapshot"] and "status" in l["after_snapshot"] for l in logs)
        count += 2

        # 3. Switch rule to AUTO + enable Kill Switch -> MUST block live execution!
        c.patch(f"/api/v1/automation/rules/{rule_obj['id']}", json={"execution_mode": "AUTO"})
        c.put("/api/v1/automation/config", json={"kill_switch_enabled": True})
        ev2 = c.post("/api/v1/automation/evaluate").json()
        assert ev2["kill_switch_enabled"] is True
        auto_hits = [a for a in ev2["actions"] if a["rule_id"] == rule_obj["id"]]
        assert auto_hits and all(a["status"] == "blocked_kill_switch" for a in auto_hits), f"Kill switch failed on AUTO rule: {auto_hits}"
        assert not any(a["status"] == "executed" for a in ev2["actions"]), f"Kill switch allowed live execution: {ev2}"
        count += 1

        # Reset Kill Switch back to False and clean up test rule
        c.put("/api/v1/automation/config", json={"kill_switch_enabled": False})
        c.delete(f"/api/v1/automation/rules/{rule_obj['id']}")

        # 4. CAPI dispatch idempotency & Webhook Msg_Id deduplication
        wh1 = c.post(
            "/api/v1/webhooks/douyin-im",
            json={
                "Msg_Id": "MSG_IDEMP_001",
                "advertiser_id": "17001001",
                "phone": "13900139000",
                "first_response_sec": 8,
            },
        ).json()
        wh2 = c.post(
            "/api/v1/webhooks/douyin-im",
            json={
                "Msg_Id": "MSG_IDEMP_001",
                "advertiser_id": "17001001",
                "phone": "13900139000",
                "first_response_sec": 8,
            },
        ).json()
        assert wh1["accepted"] is True and wh1["deduplicated"] is False
        assert wh2["accepted"] is True and wh2["deduplicated"] is True and wh2["lead_id"] == wh1["lead_id"]
        count += 1

        capi1 = c.post(
            "/api/v1/capi/dispatch",
            json={"lead_id": wh1["lead_id"], "event_type": "consult_clue", "mode": "DRY_RUN"},
        ).json()
        capi2 = c.post(
            "/api/v1/capi/dispatch",
            json={"lead_id": wh1["lead_id"], "event_type": "consult_clue", "mode": "DRY_RUN"},
        ).json()
        assert capi1["deduplicated"] is False and capi2["deduplicated"] is True
        count += 1

    # 5. Direct service-level check for selfcheck unhealthy freeze on PAUSE / DECREASE_BUDGET
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.features.automation.service import evaluate_automation_rules
    from app.models.automation import AutomationRule

    if db_url:
        eng = create_engine(db_url, connect_args={"check_same_thread": False} if db_url.startswith("sqlite") else {})
        LocalSess = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    else:
        from app.database import SessionLocal as LocalSess

    with LocalSess() as db:
        r = AutomationRule(
            owner_user_id=1,
            name="临时熔断测试规则",
            engine_type="ALL",
            metric_name="valid_lead_cost",
            operator="GT",
            threshold_value=1.0,
            min_cost_guard=10.0,
            action_type="PAUSE",
            execution_mode="AUTO",
            cooldown_minutes=5,
        )
        db.add(r)
        db.commit()
        db.refresh(r)
        ev_unhealthy = evaluate_automation_rules(
            db,
            1,
            force_selfcheck_override={"level": "error", "freeze_stop_loss": True},
        )
        assert ev_unhealthy["unhealthy_freeze"] is True
        hits = [a for a in ev_unhealthy["actions"] if a["rule_id"] == r.id]
        assert hits and all(a["status"] == "blocked_unhealthy" for a in hits), f"Unhealthy freeze failed: {hits}"
        from sqlalchemy import select
        from app.models.automation import AutomationActionLog

        for log in db.execute(select(AutomationActionLog).where(AutomationActionLog.rule_id == r.id)).scalars().all():
            log.rule_id = None
        db.flush()
        db.delete(r)
        db.commit()
        count += 1

    return True, f"automation_safety_test passed ({count} assertions)"
