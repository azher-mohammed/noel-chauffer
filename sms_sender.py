"""Outbound SMS via Twilio for Noel Chauffer (owner order 2026-12-20).

No account is created by this code and nothing is charged until the
owner adds Twilio credentials to the Render environment:
TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER
(or TWILIO_MESSAGING_SERVICE_SID). Without them send_sms returns
"not_configured" and makes ZERO HTTP calls, exactly like
email_sender.py. Credentials come from the environment only and are
never logged. Plain urllib, no new dependency.
"""
from __future__ import annotations

import base64
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

log = logging.getLogger("noel-chauffer.sms")
REQUEST_TIMEOUT = 10
SENT = "sent"
NOT_CONFIGURED = "not_configured"
FAILED = "failed"


def _env(name):
    return (os.environ.get(name) or "").strip()


def is_configured():
    return bool(_env("TWILIO_ACCOUNT_SID") and _env("TWILIO_AUTH_TOKEN")
                and (_env("TWILIO_FROM_NUMBER")
                     or _env("TWILIO_MESSAGING_SERVICE_SID")))


def send_sms(to, body):
    """Send one SMS. Returns SENT / NOT_CONFIGURED / FAILED, never raises."""
    if not is_configured():
        return NOT_CONFIGURED
    sid = _env("TWILIO_ACCOUNT_SID")
    form = {"To": to, "Body": body}
    if _env("TWILIO_MESSAGING_SERVICE_SID"):
        form["MessagingServiceSid"] = _env("TWILIO_MESSAGING_SERVICE_SID")
    else:
        form["From"] = _env("TWILIO_FROM_NUMBER")
    auth = base64.b64encode(
        f"{sid}:{_env('TWILIO_AUTH_TOKEN')}".encode()).decode()
    req = Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        data=urlencode(form).encode(), method="POST",
        headers={"Authorization": f"Basic {auth}",
                 "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            return SENT if 200 <= resp.status < 300 else FAILED
    except (HTTPError, URLError, OSError) as exc:
        log.warning("SMS send failed: %s", type(exc).__name__)
        return FAILED
