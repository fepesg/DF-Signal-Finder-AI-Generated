"""
Task scheduler for automated DF scans.
Uses APScheduler (BackgroundScheduler) with cron triggers.
"""

import logging
from typing import Callable, Optional, List
import datetime

logger = logging.getLogger(__name__)

try:
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    APSCHEDULER_AVAILABLE = True
except ImportError:
    APSCHEDULER_AVAILABLE = False
    logger.warning("APScheduler no instalado. Programación deshabilitada.")


class TaskScheduler:
    def __init__(self, scan_callback: Callable):
        """
        scan_callback: called with (min_az, max_az, frequency_hz)
                       when a scheduled scan fires.
        """
        self._callback = scan_callback
        self._scheduler = None
        self._running = False

        if APSCHEDULER_AVAILABLE:
            self._scheduler = BackgroundScheduler(
                job_defaults={"misfire_grace_time": 60}
            )

    def start(self):
        if self._scheduler and not self._running:
            self._scheduler.start()
            self._running = True
            logger.info("Scheduler iniciado")

    def stop(self):
        if self._scheduler and self._running:
            self._scheduler.shutdown(wait=False)
            self._running = False

    @property
    def available(self) -> bool:
        return APSCHEDULER_AVAILABLE

    # ------------------------------------------------------------------ #
    # Job management                                                       #
    # ------------------------------------------------------------------ #

    def add_cron_job(self, task_id: str, name: str, cron_expr: str,
                     min_az: float, max_az: float, frequency_hz: float) -> bool:
        """
        cron_expr: standard 5-field cron  "min hour dom mon dow"
        e.g. "0 8 * * *" = daily at 08:00
             "*/30 * * * *" = every 30 minutes
        """
        if not self._scheduler:
            return False
        try:
            fields = cron_expr.strip().split()
            if len(fields) != 5:
                raise ValueError("cron_expr debe tener 5 campos")
            minute, hour, dom, month, dow = fields
            trigger = CronTrigger(
                minute=minute, hour=hour,
                day=dom, month=month, day_of_week=dow
            )
            self._scheduler.add_job(
                self._fire,
                trigger=trigger,
                id=task_id,
                name=name,
                args=[min_az, max_az, frequency_hz],
                replace_existing=True,
            )
            logger.info("Tarea '%s' programada: %s", name, cron_expr)
            return True
        except Exception as e:
            logger.error("Error al programar tarea: %s", e)
            return False

    def add_onetime_job(self, task_id: str, name: str,
                        run_at: datetime.datetime,
                        min_az: float, max_az: float, frequency_hz: float) -> bool:
        if not self._scheduler:
            return False
        try:
            trigger = DateTrigger(run_date=run_at)
            self._scheduler.add_job(
                self._fire,
                trigger=trigger,
                id=task_id,
                name=name,
                args=[min_az, max_az, frequency_hz],
                replace_existing=True,
            )
            logger.info("Tarea única '%s' a las %s", name, run_at)
            return True
        except Exception as e:
            logger.error("Error al programar tarea única: %s", e)
            return False

    def remove_job(self, task_id: str):
        if self._scheduler:
            try:
                self._scheduler.remove_job(task_id)
                logger.info("Tarea %s eliminada", task_id)
            except Exception:
                pass

    def pause_job(self, task_id: str):
        if self._scheduler:
            try:
                self._scheduler.pause_job(task_id)
            except Exception:
                pass

    def resume_job(self, task_id: str):
        if self._scheduler:
            try:
                self._scheduler.resume_job(task_id)
            except Exception:
                pass

    def get_jobs(self) -> List[dict]:
        if not self._scheduler:
            return []
        jobs = []
        for job in self._scheduler.get_jobs():
            next_run = job.next_run_time
            jobs.append({
                "id":       job.id,
                "name":     job.name,
                "next_run": next_run.isoformat() if next_run else "N/A",
                "trigger":  str(job.trigger),
            })
        return jobs

    def run_now(self, min_az: float, max_az: float, frequency_hz: float):
        """Immediately trigger a scan (runs in scheduler thread pool)."""
        if self._scheduler and self._running:
            self._scheduler.add_job(
                self._fire,
                trigger="date",
                run_date=datetime.datetime.now(),
                args=[min_az, max_az, frequency_hz],
                id="immediate",
                replace_existing=True,
            )
        else:
            # Fallback: direct call (blocking in caller's thread)
            self._fire(min_az, max_az, frequency_hz)

    def load_tasks_from_config(self, tasks: list):
        for t in tasks:
            if not t.get("enabled", True):
                continue
            task_id = t.get("id", "")
            name    = t.get("name", task_id)
            cron    = t.get("cron_expr", "")
            freq_hz = float(t.get("frequency_hz", 0))
            min_az  = float(t.get("scan_min_az", 0))
            max_az  = float(t.get("scan_max_az", 360))
            if cron:
                self.add_cron_job(task_id, name, cron, min_az, max_az, freq_hz)

    # ------------------------------------------------------------------ #
    # Internal                                                             #
    # ------------------------------------------------------------------ #

    def _fire(self, min_az: float, max_az: float, frequency_hz: float):
        logger.info("Disparando escaneo programado (az %.0f–%.0f, %.3f MHz)",
                    min_az, max_az, frequency_hz / 1e6)
        try:
            self._callback(min_az, max_az, frequency_hz)
        except Exception as e:
            logger.error("Error en escaneo programado: %s", e)
