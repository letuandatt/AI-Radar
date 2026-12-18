from unittest.mock import Mock

import httpx
import pytest

from app.integrations.email.brevo_client import BrevoEmailClient, EmailSendError
from app.services.email.config import EmailConfig
from app.services.identity.account_mail import MailWorker


@pytest.mark.parametrize("result", [201, 302, 429, 503, "timeout", "connect"])
def test_mail_is_single_attempt(result, caplog):
    requests = []

    def handler(request):
        requests.append(request)
        if result == "timeout":
            raise httpx.ReadTimeout("SECRET")
        if result == "connect":
            raise httpx.ConnectError("SECRET")
        return httpx.Response(result, headers={"location": "https://elsewhere.example.org"})

    client = BrevoEmailClient(
        "key", sender_email="me@example.org", transport=httpx.MockTransport(handler)
    )
    token = "z" * 43

    def send():
        client.send_account("a@example.org", "reset", "https://app.example.org", token)

    if result == 201:
        send()
    else:
        with pytest.raises(EmailSendError):
            send()
    assert len(requests) == 1
    req = requests[0]
    assert str(req.url) == "https://api.brevo.com/v3/smtp/email"
    assert req.extensions["timeout"]["read"] == 10
    body = req.content.decode()
    assert "https://app.example.org/reset-password#token=" + token in body
    assert body.count(token) == 1 and "htmlContent" not in body and "unsubscribe" not in body
    assert token not in caplog.text and "SECRET" not in caplog.text


def test_bounded_mail():
    worker = MailWorker(
        "https://site.example.org",
        EmailConfig(_env_file=None, brevo_api_key="test", sender_email="me@example.org"),
        1,
    )
    callback = Mock()
    worker.enqueue(callback, "first")
    worker.enqueue(callback, "second")
    worker.start()
    worker.jobs.join()
    worker.close()
    callback.assert_called_once_with("first")
