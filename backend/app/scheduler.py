from typing import Any, Dict, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from .warehouse import run_elt_pipeline

_scheduler: Optional[BackgroundScheduler] = None
_JOB_ID = "sqlflow_elt_cron"

_schedule_state: Dict[str, Any] = {
    "enabled": False,
    "interval_minutes": 15,
    "webhook_url": "",
}


def _scheduled_job() -> None:
    run_elt_pipeline(
        trigger_type="scheduled",
        webhook_url=_schedule_state.get("webhook_url") or None,
    )


def init_scheduler() -> None:
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler()
        _scheduler.start()


def configure_schedule(
    enabled: bool,
    interval_minutes: int = 15,
    webhook_url: Optional[str] = None,
) -> Dict[str, Any]:
    init_scheduler()
    interval = max(1, min(int(interval_minutes or 15), 1440))
    _schedule_state["enabled"] = bool(enabled)
    _schedule_state["interval_minutes"] = interval
    if webhook_url is not None:
        _schedule_state["webhook_url"] = webhook_url.strip()

    assert _scheduler is not None
    if _scheduler.get_job(_JOB_ID):
        _scheduler.remove_job(_JOB_ID)

    if _schedule_state["enabled"]:
        _scheduler.add_job(
            _scheduled_job,
            "interval",
            minutes=interval,
            id=_JOB_ID,
            replace_existing=True,
        )

    return get_schedule_status()


def get_schedule_status() -> Dict[str, Any]:
    next_run: Optional[str] = None
    if _scheduler is not None:
        job = _scheduler.get_job(_JOB_ID)
        if job and job.next_run_time:
            next_run = job.next_run_time.isoformat()

    wh = _schedule_state.get("webhook_url") or ""
    return {
        "enabled": _schedule_state["enabled"],
        "interval_minutes": _schedule_state["interval_minutes"],
        "webhook_configured": bool(wh),
        "webhook_preview": f"{wh[:28]}..." if len(wh) > 28 else wh,
        "next_run_time": next_run,
    }
