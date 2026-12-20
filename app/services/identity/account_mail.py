"""Loss-bounded, in-memory jobs. Only the worker issues a capability."""

import logging
import sqlite3
import time
from collections.abc import Callable
from queue import Empty, Full, Queue
from threading import Event, Thread

from app.integrations.email.brevo_client import BrevoEmailClient
from app.services.email.config import EmailConfig


def allowed(db: sqlite3.Connection, email: str) -> bool:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='subscribers'").fetchone():
        return True
    if (
        db.execute("SELECT 1 FROM sqlite_master WHERE name='account_suppression'").fetchone()
        and db.execute("SELECT 1 FROM account_suppression WHERE email=?", (email,)).fetchone()
    ):
        return False
    return not db.execute(
        "SELECT 1 FROM subscribers WHERE email=? AND active=0 "
        "AND coalesce(inactive_reason,'') NOT IN ('unsubscribed','personal_pause')",
        (email,),
    ).fetchone()


class MailWorker:
    def __init__(self, origin: str, config: EmailConfig, capacity: int = 32):
        self.client = BrevoEmailClient(
            config.brevo_api_key.get_secret_value(),
            sender_email=config.sender_email,
            sender_name=config.sender_name,
        )
        self.origin = origin
        self.jobs: Queue[tuple[float, Callable[[str], None], str]] = Queue(capacity)
        self.stop = Event()
        self.thread = Thread(target=self._run, daemon=True, name="account-mail")

    def start(self) -> None:
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.thread.join(timeout=12)

    def enqueue(self, dispatch: Callable[[str], None], address: str) -> None:
        try:
            self.jobs.put_nowait((time.monotonic() + 60, dispatch, address))
        except Full:
            logging.getLogger(__name__).warning("Account mail queue full")

    def _run(self) -> None:
        while not self.stop.is_set():
            try:
                deadline, dispatch, address = self.jobs.get(timeout=0.25)
            except Empty:
                continue
            try:
                if time.monotonic() < deadline and not self.stop.is_set():
                    dispatch(address)
            except Exception:
                logging.getLogger(__name__).warning("Account mail failed")
            finally:
                self.jobs.task_done()

    def sender(self, purpose: str) -> Callable[[str, str], None]:
        return lambda email, token: self.client.send_account(email, purpose, self.origin, token)
