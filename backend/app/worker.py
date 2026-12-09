"""Dedicated background Worker process (single TokenKeeper + Sync + Automation + CAPI retry)."""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager

from apscheduler.schedulers.blocking import BlockingScheduler

from app.bootstrap import ensure_bootstrap
from app.config import get_settings
from app.database import SessionLocal
from app.features.apps.service import run_keepalive_once
from app.features.automation.service import evaluate_automation_rules
from app.features.sync.service import run_sync_cycle
from app.models.auth import Workspace

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("antiyOceanBI.worker")


@contextmanager
def distributed_lock(lock_name: str, ttl_seconds: int = 120):
    settings = get_settings()
    if not settings.redis_url:
        yield True
        return
    try:
        import redis

        r = redis.from_url(settings.redis_url)
        acquired = r.set(f"antiy:lock:{lock_name}", "1", nx=True, ex=ttl_seconds)
        try:
            yield bool(acquired)
        finally:
            if acquired:
                r.delete(f"antiy:lock:{lock_name}")
    except Exception as exc:
        logger.warning("Redis lock unavailable (%s); falling back to local run", exc)
        yield True


def job_keepalive(trigger_source: str = "scheduler") -> None:
    with distributed_lock("token_keepalive", ttl_seconds=90) as ok:
        if not ok:
            return
        with SessionLocal() as db:
            res = run_keepalive_once(db, trigger_source=trigger_source)
            logger.info("TokenKeeper (%s) run result: %s", trigger_source, res)


def job_sync_patrol() -> None:
    with distributed_lock("sync_patrol", ttl_seconds=300) as ok:
        if not ok:
            return
        with SessionLocal() as db:
            ws = db.query(Workspace).first()
            if ws and ws.owner_user_id:
                res = run_sync_cycle(db, ws.owner_user_id, trigger_source="patrol")
                logger.info("Sync patrol result: %s", res)


def job_automation_patrol() -> None:
    with distributed_lock("automation_eval", ttl_seconds=180) as ok:
        if not ok:
            return
        with SessionLocal() as db:
            ws = db.query(Workspace).first()
            if ws and ws.owner_user_id:
                res = evaluate_automation_rules(db, ws.owner_user_id)
                logger.info("Automation eval result: %s", res)


def main() -> None:
    settings = get_settings()
    if not settings.can_run_token_refresh:
        raise RuntimeError(f"Refusing to start Worker under BI_ROLE={settings.bi_role}")

    with SessionLocal() as db:
        ensure_bootstrap(db)

    # 启动补跑（Handbook 04 §3.3：本机/重启补跑，避免错过定点保活）
    time.sleep(2)
    job_keepalive(trigger_source="startup")

    scheduler = BlockingScheduler(timezone="Asia/Shanghai")
    hh, mm = (settings.token_keepalive_at.split(":") + ["00"])[:2]
    scheduler.add_job(job_keepalive, "cron", hour=int(hh), minute=int(mm), args=["scheduler"], id="daily_keepalive")
    scheduler.add_job(
        job_keepalive,
        "interval",
        minutes=15,
        args=["scheduler"],
        id="interval_keepalive",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        job_sync_patrol,
        "interval",
        minutes=settings.sync_check_interval_minutes,
        id="hourly_sync_patrol",
    )
    scheduler.add_job(job_automation_patrol, "interval", minutes=15, id="automation_patrol")
    logger.info("antiyOceanBI Worker started (role=%s)", settings.bi_role)
    scheduler.start()


if __name__ == "__main__":
    main()
