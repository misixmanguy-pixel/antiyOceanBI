"""In-process background TokenKeeper scheduler for BI_ROLE=standalone deployments."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import func, select

from app.config import get_settings
from app.database import SessionLocal
from app.models.platform import TokenKeepaliveConfig

logger = logging.getLogger("antiyOceanBI.token_keeper")

_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
_SCHEDULER_LOCK = threading.Lock()
_scheduler: BackgroundScheduler | None = None


def _run_standalone_keepalive_job(trigger_source: str = "scheduler") -> None:
    try:
        from app.features.apps.service import run_keepalive_once

        settings = get_settings()
        if not settings.can_run_token_refresh:
            return
        with SessionLocal() as db:
            res = run_keepalive_once(db, trigger_source=trigger_source)
            logger.info("Standalone TokenKeeper (%s) result: %s", trigger_source, res)
    except Exception as exc:
        logger.debug("Standalone TokenKeeper skipped/error: %s", exc)


def _resolve_interval_minutes() -> int:
    try:
        with SessionLocal() as db:
            val = db.execute(
                select(func.min(TokenKeepaliveConfig.check_interval_minutes)).where(
                    TokenKeepaliveConfig.auto_refresh_enabled.is_(True)
                )
            ).scalar()
            if val is not None:
                return max(5, min(int(val), 120))
    except Exception:
        pass
    return 15


def start_standalone_token_keeper() -> bool:
    """Start in-process background TokenKeeper ONLY when BI_ROLE == 'standalone'."""
    global _scheduler
    settings = get_settings()
    if settings.bi_role != "standalone":
        return False

    with _SCHEDULER_LOCK:
        if _scheduler is not None and _scheduler.running:
            return True

        interval_min = _resolve_interval_minutes()
        sched = BackgroundScheduler(timezone=_SHANGHAI_TZ)
        sched.add_job(
            _run_standalone_keepalive_job,
            "interval",
            minutes=interval_min,
            args=["scheduler"],
            id="standalone_token_keepalive",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        sched.add_job(
            _run_standalone_keepalive_job,
            "date",
            run_date=datetime.now(_SHANGHAI_TZ) + timedelta(seconds=5),
            args=["startup"],
            id="standalone_token_startup_catchup",
            replace_existing=True,
        )
        sched.start()
        _scheduler = sched
        logger.info("Standalone TokenKeeper started (interval=%dm)", interval_min)
        return True


def stop_standalone_token_keeper() -> None:
    global _scheduler
    with _SCHEDULER_LOCK:
        if _scheduler is not None:
            try:
                if _scheduler.running:
                    _scheduler.shutdown(wait=False)
            except Exception as exc:
                logger.debug("TokenKeeper shutdown warning: %s", exc)
            finally:
                _scheduler = None


def reschedule_token_keeper(interval_minutes: int) -> None:
    with _SCHEDULER_LOCK:
        if _scheduler is not None and _scheduler.running:
            safe_min = max(5, min(int(interval_minutes), 120))
            _scheduler.reschedule_job("standalone_token_keepalive", trigger="interval", minutes=safe_min)


def get_scheduler_runtime_state() -> dict:
    settings = get_settings()
    running = False
    next_run_iso = None
    with _SCHEDULER_LOCK:
        if _scheduler is not None and _scheduler.running:
            running = True
            job = _scheduler.get_job("standalone_token_keepalive")
            if job and job.next_run_time:
                next_run_iso = job.next_run_time.isoformat()

    if settings.bi_role == "api":
        mode_label = "API 只读节点（禁止本地轮转，由 Worker 节点负责）"
    elif settings.bi_role == "worker":
        mode_label = "专用 Worker 后台保活"
        running = True
    elif running:
        mode_label = "独立进程后台自动保活"
    else:
        mode_label = "后台保活调度未启动"

    return {
        "bi_role": settings.bi_role,
        "can_run_token_refresh": settings.can_run_token_refresh,
        "scheduler_running": running,
        "next_run_at": next_run_iso,
        "mode_label": mode_label,
    }
