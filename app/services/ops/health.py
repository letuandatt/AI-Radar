"""One bounded probe loop per server. HTTP readers only inspect immutable reports."""

import json
import os
import sqlite3
import stat
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict

from app.core.metrics import PROCESS, MetricsRegistry
from app.services.repository.health_monitor import RepositoryHealthMonitor
from app.storage.knowledge.identity_schema import VERSION
from app.storage.qdrant_tls import tls_options
from app.storage.search.bm25_index import BM25Index
from app.version import VERSION as APP_VERSION

Status = Literal["ready", "degraded", "unavailable"]
Component = Literal[
    "sqlite",
    "identity",
    "qdrant",
    "storage",
    "bm25",
    "scheduler",
    "llm",
    "embedding",
    "mail",
    "zalo",
    "integrations",
]


class PublicReadiness(BaseModel):
    status: Status


class Check(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: Component
    healthy: bool
    critical: bool
    latency_ms: float
    reason: Literal["ok", "failed", "timeout", "disabled", "overdue"]


class ReadinessReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: Status
    version: str = APP_VERSION
    generated_at: datetime | None
    age_seconds: float | None
    fresh: bool
    checks: tuple[Check, ...]


@dataclass(frozen=True)
class Probe:
    name: Component
    critical: bool
    run: Callable[[], bool] | None


class HealthService:
    def __init__(
        self,
        probes: list[Probe],
        *,
        interval: float = 4,
        max_age: float = 15,
        clock: Callable[[], float] = time.monotonic,
    ):
        if not 0 < interval < max_age or not any(p.critical for p in probes):
            raise ValueError("Invalid health configuration")
        self.probes = tuple(probes)
        self.interval, self.max_age, self.clock = interval, max_age, clock
        self._latest: tuple[float, datetime, tuple[Check, ...]] | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.initial = threading.Event()
        self._worker: threading.Thread | None = None

    def refresh(self) -> None:
        if not self._lock.acquire(blocking=False):
            return
        try:
            started = self.clock()
            checks = []
            for probe in self.probes:
                before = self.clock()
                try:
                    healthy = bool(probe.run()) if probe.run else not probe.critical
                    if probe.run is None and not probe.critical:
                        reason = "disabled"
                    elif probe.name == "scheduler" and not healthy:
                        reason = "overdue"
                    else:
                        reason = "ok" if healthy else "failed"
                except (TimeoutError, httpx.TimeoutException):
                    healthy, reason = False, "timeout"
                except Exception:
                    healthy, reason = False, "failed"
                checks.append(
                    Check.model_validate(
                        dict(
                            name=probe.name,
                            critical=probe.critical,
                            healthy=healthy,
                            reason=reason,
                            latency_ms=round((self.clock() - before) * 1000, 2),
                        )
                    )
                )
            self._latest = (started, datetime.now(UTC), tuple(checks))
        finally:
            self._lock.release()

    def report(self) -> ReadinessReport:
        sample = self._latest
        if not sample:
            return ReadinessReport(
                status="unavailable", fresh=False, checks=(), generated_at=None, age_seconds=None
            )
        started, stamp, checks = sample
        age = max(0.0, self.clock() - started)
        fresh = age <= self.max_age
        status: Status = "ready"
        if not fresh or any(c.critical and not c.healthy for c in checks):
            status = "unavailable"
        elif any(not c.healthy for c in checks):
            status = "degraded"
        return ReadinessReport(
            status=status, generated_at=stamp, age_seconds=round(age, 3), fresh=fresh, checks=checks
        )

    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop.clear()
        self.initial.clear()
        self._latest = None
        self._worker = threading.Thread(target=self._loop, name="radar-health", daemon=True)
        self._worker.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.refresh()
            self.initial.set()
            self._stop.wait(self.interval)

    def stop(self) -> None:
        self._stop.set()
        if self._worker:
            self._worker.join(timeout=6)


def sqlite_ready(path: Path, registry: MetricsRegistry) -> bool:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        registry.set_gauge(
            "repository_items", db.execute("SELECT count(*) FROM knowledge_objects").fetchone()[0]
        )
        return True


def identity_ready(path: Path, registry: MetricsRegistry) -> bool:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        for table in (
            "web_sessions",
            "account_feedback",
            "account_challenges",
            "security_events",
            "security_changes",
            "accounts",
            "identity_state",
        ):
            db.execute(f"SELECT 1 FROM {table} LIMIT 0")
        registry.set_gauge(
            "audit_retention_backlog",
            db.execute(
                "SELECT count(*) FROM security_events WHERE occurred_at<?",
                (int(time.time()) - 90 * 86400,),
            ).fetchone()[0],
        )
        return bool(
            db.execute(
                "SELECT 1 FROM identity_state i JOIN accounts a ON a.id=i.owner_id "
                "WHERE i.version=? AND i.activated_at IS NOT NULL AND a.role='admin' "
                "AND a.status='active' AND NOT EXISTS (SELECT 1 FROM user_feedback)",
                (VERSION,),
            ).fetchone()
        )


def writable(paths: set[Path]) -> bool:
    for folder in paths:
        with tempfile.TemporaryFile(dir=folder) as stream:
            stream.write(b"1")
            stream.flush()
    return True


def qdrant_ready(config) -> bool:
    url = config.qdrant_url.rstrip("/") + "/collections/" + config.qdrant_collection
    headers = {"api-key": config.qdrant_api_key} if config.qdrant_api_key else {}
    opts = {"trust_env": False, **tls_options(config.qdrant_ca_cert)}
    reply = httpx.get(
        url, headers=headers, timeout=httpx.Timeout(1.5), follow_redirects=False, **opts
    )
    data = reply.raise_for_status().json()["result"]
    size = 1024 if config.embedding_provider_type == "cohere" else 768
    return (
        data["status"] in ("green", "yellow")
        and data["config"]["params"]["vectors"]["size"] == size
    )


def scheduled(path: Path, schedule, now: datetime) -> bool:
    state = json.loads(path.read_text())
    due = datetime.combine(now.date(), schedule)
    if now < due + timedelta(minutes=10):
        due -= timedelta(days=1)
    job = "acquisition_pipeline"
    last = datetime.fromisoformat(state[job]).date()
    success = datetime.fromisoformat(state[job + ":success"])
    return due.date() <= success.date() <= last <= now.date() and success <= now


def keyword_probe(monitor: RepositoryHealthMonitor, path: Path, retrieval):
    fingerprint = None

    def check() -> bool:
        nonlocal fingerprint
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or hasattr(os, "getuid")
            and (info.st_uid != os.getuid() or info.st_mode & 0o022)
        ):
            return False
        current = (info.st_ino, info.st_size, info.st_mtime_ns)
        if current != fingerprint:
            if not BM25Index(path).load():
                return False
            fingerprint = current
        return monitor.keyword_available() and bool(retrieval and retrieval.keyword_ready)

    return check


def channel_probes(settings, web, integrations, zalo, subscribers) -> list[Probe]:
    channels = settings.notification.enabled_channels if settings else []
    sends_email, sends_zalo = "email" in channels, "zalo" in channels
    callbacks = web.email_callbacks_enabled
    webhook = bool(settings and settings.zalo_webhook_enabled)

    def mail_ready() -> bool:
        # Account mail validates its own sender and credentials on worker startup.
        # Its transactional messages do not depend on the digest subscriber store.
        return (not callbacks or subscribers is not None) and (
            not sends_email or bool(integrations and integrations.email_configured)
        )

    def zalo_ready() -> bool:
        return (not webhook or zalo is not None) and (
            not sends_zalo or bool(integrations and integrations.zalo_configured)
        )

    return [
        Probe(
            "mail",
            False,
            mail_ready if web.account_mail_enabled or callbacks or sends_email else None,
        ),
        Probe("zalo", False, zalo_ready if webhook or sends_zalo else None),
    ]


def build_health(
    initializer, settings, web, retrieval, llm, zalo, subscribers, integrations, registry=PROCESS
):
    config = initializer.config
    # A browse-only binding lacks a full storage configuration. Fail closed.
    if not hasattr(config, "bm25_index_path"):
        return None
    db = config.sqlite_path
    index = config.bm25_index_path
    monitor = RepositoryHealthMonitor(
        initializer.sqlite_store, initializer.qdrant_store, initializer.bm25_index, db, index
    )
    folders = {db.parent, index.parent}
    if settings:
        folders.update(
            p.parent
            for p in (
                settings.scheduler_state_path,
                settings.processing_state_path,
                settings.run_metrics_path,
            )
        )
        folders.update(
            Path(os.environ[k]).parent
            for k in ("SOURCE_STATUS_PATH", "HISTORY_PATH")
            if k in os.environ
        )

    def generation() -> bool:
        return bool(
            llm
            and settings
            and all(
                settings.ollama_base_url
                if name == "ollama"
                else settings.groq_api_key.get_secret_value()
                for name in settings.provider_order
            )
        )

    def embedding() -> bool:
        return bool(
            initializer.embedding_provider
            and (
                config.cohere_api_key
                if config.embedding_provider_type == "cohere"
                else config.ollama_base_url
                if config.embedding_provider_type == "ollama"
                else None
            )
        )

    accounts = web.auth_mode == "accounts"
    return HealthService(
        [
            Probe("sqlite", True, lambda: sqlite_ready(db, registry)),
            Probe(
                "identity", accounts, (lambda: identity_ready(db, registry)) if accounts else None
            ),
            Probe("qdrant", True, lambda: qdrant_ready(config)),
            Probe("storage", True, lambda: writable(folders)),
            Probe("bm25", False, keyword_probe(monitor, index, retrieval)),
            Probe(
                "scheduler",
                False,
                (
                    lambda: scheduled(
                        settings.scheduler_state_path,
                        settings.acquisition_schedule_time,
                        datetime.now(),
                    )
                )
                if settings and settings.acquisition_schedule_enabled
                else None,
            ),
            Probe("llm", False, generation),
            Probe("embedding", False, embedding),
            *channel_probes(settings, web, integrations, zalo, subscribers),
            Probe(
                "integrations",
                False,
                (
                    lambda: bool(
                        settings.external_api.host and settings.external_api.allowed_operations
                    )
                )
                if settings and settings.external_api.enabled
                else None,
            ),
        ]
    )
