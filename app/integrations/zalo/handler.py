"""Accept signed, owner-only questions and process them outside the HTTP request."""

import logging
import sqlite3
from contextlib import suppress
from dataclasses import dataclass, field
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import urlsplit

from app.config.settings import Settings
from app.services.notification.channels import submit_zalo
from app.services.notification.models import ChannelResult, Claim
from app.services.qa import ChatService
from app.storage.knowledge.notification_store import NotificationStatusStore
from app.storage.knowledge.zalo_store import ZaloEventStore

from .credentials import ZaloCredentials
from .formatter import ZaloAnswerFormatter, clean
from .webhook import EventError, authenticate
from .zalo_client import ZaloOAClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WebhookResult:
    http_status: int
    ok: bool = False
    duplicate: bool = False
    ignored: bool = False
    error_code: str | None = None


@dataclass(frozen=True)
class Question:
    event_id: str
    sender_ref: str
    text: str = field(repr=False)
    timestamp: int


def local_qa(settings: Settings) -> bool:
    """Account for every configured fallback and the embedding endpoint."""
    try:
        return (
            settings.provider_order == ("ollama",)
            and settings.embedding_provider == "ollama"
            and urlsplit(settings.ollama_base_url).hostname in {"localhost", "127.0.0.1", "::1"}
        )
    except ValueError:
        return False


class ZaloWebhookHandler:
    def __init__(
        self,
        settings: Settings,
        chat: ChatService,
        events: ZaloEventStore,
        deliveries: NotificationStatusStore,
        client: ZaloOAClient,
    ):
        self.credentials = ZaloCredentials.from_settings(settings)
        self.enabled = settings.zalo_webhook_enabled and self.credentials.webhook_ready
        self.permitted = settings.zalo_allow_remote_qa or local_qa(settings)
        self.chat = chat
        self.events = events
        self.deliveries = deliveries
        self.client = client
        self.window = settings.zalo_replay_seconds
        self.max_chars = settings.qa.max_question_chars
        self.user_limit = settings.zalo_user_per_minute
        self.global_limit = settings.zalo_global_per_minute
        self.workers = min(settings.zalo_worker_count, settings.qa.max_concurrent_answers)
        self.queue: Queue[Question] = Queue(settings.zalo_queue_size)
        self._threads: list[Thread] = []
        self._guard = Lock()
        self._stop = Event()
        self._active = 0
        self._ready = False
        self._next_purge = 0.0

    def start(self) -> None:
        if not self.enabled or self.events.path != self.deliveries.path or self._threads:
            return
        try:
            self.events.owner.acquire()
            self.events.recover()
            self.events.purge()
            self._next_purge = self.events.clock() + 86400
            with self._guard:
                for _ in range(self.workers):
                    worker = Thread(target=self._work, name="oa-qa", daemon=True)
                    worker.start()
                    self._threads.append(worker)
                    self._active += 1
                self._ready = True
        except (OSError, sqlite3.Error, RuntimeError):
            logger.warning("OA worker unavailable")
            self.close()

    def close(self) -> None:
        with self._guard:
            self._ready = False
            self._stop.set()
            if not self._active:
                self.events.owner.release()
        deadline = monotonic() + 2
        for thread in self._threads:
            thread.join(timeout=max(0, deadline - monotonic()))

    def handle(self, body: bytes, signatures: list[str]) -> WebhookResult:
        if not self._ready:
            return WebhookResult(503)
        try:
            data = authenticate(
                body,
                signatures,
                self.credentials,
                now_ms=int(self.events.clock() * 1000),
                window=self.window,
            )
            name = data.get("event_name")
            if not isinstance(name, str) or not name.strip():
                return WebhookResult(400)
            if name != "user_send_text":
                return WebhookResult(200, ok=True, ignored=True)
            sender = data.get("sender")
            if not isinstance(sender, dict) or not isinstance(sender.get("id"), str):
                return WebhookResult(400)
            if sender["id"] != self.credentials.owner_id:
                return WebhookResult(403)
            message = data.get("message")
            if not isinstance(message, dict):
                return WebhookResult(400)
            key, text = message.get("msg_id"), message.get("text")
            if (
                not isinstance(key, str)
                or not 1 <= len(key) <= 256
                or not key.isprintable()
                or not key.strip()
                or not isinstance(text, str)
                or not text.strip()
                or len(text) > self.max_chars
                or clean(text) != text
            ):
                return WebhookResult(400)
            job = Question(
                self.credentials.reference("event", key),
                self.credentials.reference("uid", sender["id"]),
                text,
                int(data["timestamp"]),
            )
            return self._admit(job)
        except EventError as exc:
            return WebhookResult(exc.status)
        except Exception:
            logger.warning("OA event admission unavailable")
            return WebhookResult(503)

    def _admit(self, job: Question) -> WebhookResult:
        with self._guard:
            if not self._ready:
                return WebhookResult(503)
            if self.events.clock() >= self._next_purge:
                self.events.purge()
                self._next_purge = self.events.clock() + 86400
            if self.events.seen(job.event_id):
                return WebhookResult(200, ok=True, duplicate=True)
            if not self.permitted:
                return WebhookResult(403, error_code="egress_denied")
            if not self.client.available or self.queue.full():
                return WebhookResult(503)
            state = self.events.accept(
                job.event_id, job.sender_ref, self.user_limit, self.global_limit
            )
            if state == "limited":
                return WebhookResult(429)
            if state == "duplicate":
                return WebhookResult(200, ok=True, duplicate=True)
            try:
                self.queue.put_nowait(job)
            except Full:
                self.events.cancel(job.event_id)
                return WebhookResult(503)
            return WebhookResult(200, ok=True)

    def _work(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    job = self.queue.get(timeout=0.1)
                except Empty:
                    continue
                try:
                    self._process(job)
                except Exception:
                    logger.warning("Interrupted OA job requires reconciliation")
                finally:
                    self.queue.task_done()
                    del job
        finally:
            with self._guard:
                self._active -= 1
                if not self._active:
                    self._ready = False
                    self.events.owner.release()

    def _can_reply(self, job: Question) -> bool:
        return (
            not self._stop.is_set()
            and self.client.available
            and self.permitted
            and abs(self.events.clock() * 1000 - job.timestamp) <= self.window * 1000
            and self.credentials.reference("uid", self.credentials.owner_id) == job.sender_ref
        )

    def _process(self, job: Question) -> None:
        if not self.events.begin(job.event_id):
            return
        qa = None
        delivery_id = None
        error: str | None = "worker_interrupted"
        try:
            if not self._can_reply(job):
                return
            try:
                response = self.chat.ask(job.text)
                formatter = ZaloAnswerFormatter()
                answer = formatter.format(response)
                qa = (
                    "answered"
                    if response.grounded and answer != formatter.fallback
                    else "insufficient_context"
                )
            except Exception:
                qa = "failed"
                answer = "Mình chưa thể xử lý câu hỏi lúc này. Bạn thử lại sau nhé."
            if not self._can_reply(job):
                return
            claim = self.deliveries.claim("zalo:" + job.event_id, "zalo", job.sender_ref, "system")
            delivery_id = claim.delivery_id
            if not isinstance(claim, Claim):
                return
            # A busy database can delay the claim until after expiry or shutdown.
            if self._can_reply(job):
                result = submit_zalo(
                    self.client, self.credentials.owner_id, answer, claim.attempt_key
                )
            else:
                result = ChannelResult(status="skipped", error_code="reply_unavailable")
            try:
                saved = self.deliveries.finish(claim.delivery_id, claim.attempt_key, result)
            except sqlite3.Error:
                with suppress(sqlite3.Error):
                    self.deliveries.finish(
                        claim.delivery_id,
                        claim.attempt_key,
                        ChannelResult(status="unknown", error_code="storage_uncertain"),
                    )
                saved = False
            if saved:
                error = (
                    None if result.status == "accepted" else (result.error_code or "unconfirmed")
                )
        finally:
            self.events.finish(job.event_id, qa, delivery_id, error)
