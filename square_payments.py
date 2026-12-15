"""Square payments for Noel Chauffer (owner order 2026-12-13: "Ok now
do the sqaure" — Stripe rejected/disabled, Square only).

Same money flow as the Stripe build it replaces:
- Booking: card hold (Payments API, autocomplete=false) for the
  estimated fare. Booking reaches drivers ONLY after the hold is
  APPROVED.
- Ride end / late cancel / no-show: Complete Payment captures the
  final fare (partial capture when final < hold; the rest of the
  hold is released by Square). Final > hold: capture hold in full,
  charge the difference to the saved card.
- Free cancel: Cancel Payment releases the hold (no charge);
  a captured payment is refunded via the Refunds API.
- Saved cards: Square Customers + Cards API. Card numbers never
  touch this app — the Web Payments SDK tokenizes in the browser
  and hands us a source token (cnon:...); only brand/last4/expiry
  are stored here.

Credentials come ONLY from the Render environment:
  SQUARE_ACCESS_TOKEN   (secret — sandbox or production)
  SQUARE_APPLICATION_ID (public, for the Web Payments SDK)
  SQUARE_LOCATION_ID    (public)
  SQUARE_ENVIRONMENT    ("sandbox" or "production"; default sandbox
                         when the app id starts with "sandbox-",
                         else production)
Until all three are set, square_configured() is False and every
call refuses — there is NO fake-success fallback in this module.
The access token is never logged and never returned by any API.

No SDK dependency: plain HTTPS to connect.squareup.com /
connect.squareupsandbox.com with urllib, Square-Version pinned.
Every failure raises SquarePaymentsError with a customer-safe
user_message; callers must never invent a success.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from decimal import Decimal, ROUND_HALF_UP

# The card-statement name comes from the Square Dashboard business /
# location name (set it to "Noel Chauffer" there). Do not send a
# statement_description_identifier: Square appends it after the business
# name and truncates the whole descriptor, which would garble the name.
CURRENCY = "USD"
SQUARE_VERSION = "2025-01-23"

ACCESS_TOKEN_ENV = "SQUARE_ACCESS_TOKEN"
APPLICATION_ID_ENV = "SQUARE_APPLICATION_ID"
LOCATION_ID_ENV = "SQUARE_LOCATION_ID"
ENVIRONMENT_ENV = "SQUARE_ENVIRONMENT"

_HOSTS = {
    "sandbox": "https://connect.squareupsandbox.com",
    "production": "https://connect.squareup.com",
}
_SDK_URLS = {
    "sandbox": "https://sandbox.web.squarecdn.com/v1/square.js",
    "production": "https://web.squarecdn.com/v1/square.js",
}


class SquarePaymentsError(Exception):
    def __init__(self, user_message, *args, **kwargs):
        super().__init__(user_message, *args)
        self.user_message = user_message


def square_environment() -> str:
    env = (os.environ.get(ENVIRONMENT_ENV) or "").strip().lower()
    if env in _HOSTS:
        return env
    app_id = os.environ.get(APPLICATION_ID_ENV) or ""
    return "sandbox" if app_id.startswith("sandbox-") else "production"


def square_configured() -> bool:
    return bool(os.environ.get(ACCESS_TOKEN_ENV)
                and os.environ.get(APPLICATION_ID_ENV)
                and os.environ.get(LOCATION_ID_ENV))


def public_config() -> dict:
    """What the browser needs for the Web Payments SDK. The access
    token is never included."""
    env = square_environment()
    return {
        "configured": square_configured(),
        "application_id": os.environ.get(APPLICATION_ID_ENV) or None,
        "location_id": os.environ.get(LOCATION_ID_ENV) or None,
        "environment": env,
        "sdk_url": _SDK_URLS[env],
    }


def to_cents(amount) -> int:
    return int((Decimal(str(amount)) * 100).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP))


def to_dollars(cents) -> Decimal:
    return (Decimal(int(cents)) / Decimal(100)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)


def _request(method, path, body=None):
    if not square_configured():
        raise SquarePaymentsError(
            "Card payments are not set up yet. Please try again later.")
    url = _HOSTS[square_environment()] + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + os.environ[ACCESS_TOKEN_ENV],
        "Square-Version": SQUARE_VERSION,
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode() or "{}")
        except Exception:
            payload = {}
        errors = payload.get("errors") or []
        detail = ""
        if errors:
            detail = errors[0].get("detail") or errors[0].get("code") or ""
        raise SquarePaymentsError(
            detail or "Your card could not be charged. Please try another card."
        ) from exc
    except Exception as exc:
        raise SquarePaymentsError(
            "The payment service is unavailable right now. Please try again."
        ) from exc


def _money(cents):
    return {"amount": int(cents), "currency": CURRENCY}


def _card_view(card) -> dict:
    card = card or {}
    return {
        "id": card.get("id"),
        "brand": (card.get("card_brand") or "").lower() or None,
        "last4": card.get("last_4"),
        "exp_month": card.get("exp_month"),
        "exp_year": card.get("exp_year"),
    }


def _payment_view(payment) -> dict:
    payment = payment or {}
    details = payment.get("card_details") or {}
    card = _card_view(details.get("card"))
    amount = (payment.get("amount_money") or {}).get("amount")
    captured = (payment.get("approved_money") or {}).get("amount")
    return {
        "id": payment.get("id"),
        "status": payment.get("status"),  # APPROVED|COMPLETED|CANCELED|FAILED
        "amount_cents": int(amount) if amount is not None else None,
        "amount_captured_cents": int(captured) if captured is not None else None,
        "customer_id": payment.get("customer_id"),
        "card": card,
        "version_token": payment.get("version_token"),
    }


def create_customer(email, name, phone) -> dict:
    parts = (name or "").strip().split(" ", 1)
    body = {
        "idempotency_key": uuid.uuid4().hex,
        "given_name": parts[0] if parts and parts[0] else "Noel",
        "family_name": parts[1] if len(parts) > 1 else "Customer",
        "email_address": email or None,
        "phone_number": phone or None,
        "reference_id": (phone or "")[:100] or None,
        "note": "Noel Chauffer customer",
    }
    body = {k: v for k, v in body.items() if v is not None}
    result = _request("POST", "/v2/customers", body)
    customer = result.get("customer") or {}
    if not customer.get("id"):
        raise SquarePaymentsError(
            "The payment service is unavailable right now. Please try again.")
    return {"id": customer["id"]}


def create_card(source_id, customer_id, cardholder_name=None) -> dict:
    """Save a card on file from a Web Payments SDK token. Returns
    card view incl. Square card id (ccof:...)."""
    body = {
        "idempotency_key": uuid.uuid4().hex,
        "source_id": source_id,
        "card": {"customer_id": customer_id,
                 "cardholder_name": cardholder_name or None},
    }
    body["card"] = {k: v for k, v in body["card"].items() if v is not None}
    result = _request("POST", "/v2/cards", body)
    card = _card_view(result.get("card"))
    if not card.get("id"):
        raise SquarePaymentsError(
            "Your card could not be saved. Please try another card.")
    return card


def disable_card(card_id) -> dict:
    result = _request("POST", "/v2/cards/%s/disable" % card_id, {})
    return {"id": (result.get("card") or {}).get("id", card_id)}


def create_hold(amount_cents, source_id, booking_id, customer_id=None,
                verification_token=None) -> dict:
    """Authorize (hold) the estimated fare: Create Payment with
    autocomplete=false. source_id is a Web Payments SDK token
    (cnon:...) or a saved card id (ccof:...). Status APPROVED means
    the hold is in place. Square holds expire after 7 days."""
    if not square_configured():
        raise SquarePaymentsError(
            "Card payments are not set up yet. Please try again later.")
    body = {
        "idempotency_key": "noel-hold-%s-%s" % (booking_id, uuid.uuid4().hex[:16]),
        "source_id": source_id,
        "amount_money": _money(amount_cents),
        "autocomplete": False,
        "location_id": os.environ[LOCATION_ID_ENV],
        "reference_id": str(booking_id),
        "note": "Noel Chauffer ride booking #%s" % booking_id,
    }
    if customer_id:
        body["customer_id"] = customer_id
    if verification_token:
        body["verification_token"] = verification_token
    result = _request("POST", "/v2/payments", body)
    view = _payment_view(result.get("payment"))
    if not view.get("id"):
        raise SquarePaymentsError(
            "Your card could not be authorized. Please try another card.")
    return view


def charge_saved_card(amount_cents, card_id, customer_id, booking_id) -> dict:
    """Charge a saved card immediately (autocomplete=true) — used
    only for the difference when the final fare exceeds the hold."""
    if not square_configured():
        raise SquarePaymentsError(
            "Card payments are not set up yet. Please try again later.")
    body = {
        "idempotency_key": "noel-extra-%s-%s" % (booking_id, uuid.uuid4().hex[:16]),
        "source_id": card_id,
        "amount_money": _money(amount_cents),
        "autocomplete": True,
        "location_id": os.environ[LOCATION_ID_ENV],
        "customer_id": customer_id,
        "reference_id": str(booking_id),
        "note": "Noel Chauffer ride booking #%s (final fare difference)" % booking_id,
    }
    result = _request("POST", "/v2/payments", body)
    view = _payment_view(result.get("payment"))
    if view.get("status") != "COMPLETED":
        raise SquarePaymentsError(
            "Your card could not be charged. Please try another card.")
    return view


def retrieve_payment(payment_id) -> dict:
    result = _request("GET", "/v2/payments/%s" % payment_id)
    return _payment_view(result.get("payment"))


def capture_payment(payment_id, amount_cents=None) -> dict:
    """Complete an APPROVED hold. amount_cents < hold = partial
    capture; Square releases the rest."""
    body = {}
    if amount_cents is not None:
        body["amount_money"] = _money(amount_cents)
    result = _request("POST", "/v2/payments/%s/complete" % payment_id, body)
    view = _payment_view(result.get("payment"))
    if view.get("amount_captured_cents") is None:
        view["amount_captured_cents"] = amount_cents
    return view


def cancel_payment(payment_id) -> dict:
    """Cancel an APPROVED (uncaptured) hold — customer never charged."""
    result = _request("POST", "/v2/payments/%s/cancel" % payment_id, {})
    return _payment_view(result.get("payment"))


def refund_payment(payment_id, amount_cents=None) -> dict:
    if amount_cents is None:
        current = retrieve_payment(payment_id)
        amount_cents = current.get("amount_captured_cents") \
            or current.get("amount_cents")
    body = {
        "idempotency_key": "noel-refund-%s-%s" % (payment_id, uuid.uuid4().hex[:16]),
        "payment_id": payment_id,
        "amount_money": _money(amount_cents),
        "reason": "Noel Chauffer booking cancelled",
    }
    result = _request("POST", "/v2/refunds", body)
    refund = result.get("refund") or {}
    return {
        "id": refund.get("id"),
        "status": refund.get("status"),
        "amount_cents": (refund.get("amount_money") or {}).get("amount"),
    }
