"""Deterministic fake Square backend for tests. install() patches
square_payments; no network, no keys, no real charge.
source_id "cnon:decline" -> hold raises declined."""
from __future__ import annotations
import square_payments as sq

PAYMENTS = {}
_counter = {"n": 0}
_originals = {}
_installed = False


def _id(p):
    _counter["n"] += 1
    return "%s_fake_%d" % (p, _counter["n"])


def reset():
    PAYMENTS.clear(); _counter["n"] = 0


def install():
    global _installed
    if _installed:
        return
    names = ["square_configured", "public_config", "create_customer",
             "create_card", "disable_card", "create_hold",
             "charge_saved_card", "retrieve_payment", "capture_payment",
             "cancel_payment", "refund_payment"]
    for n in names:
        _originals[n] = getattr(sq, n)
    sq.square_configured = lambda: True
    sq.public_config = lambda: {"configured": True,
        "application_id": "sandbox-sq0idb-fake", "location_id": "LFAKE",
        "environment": "sandbox",
        "sdk_url": "https://sandbox.web.squarecdn.com/v1/square.js"}
    sq.create_customer = lambda email, name, phone: {"id": "sq_cus_fake_1"}

    def create_card(source_id, customer_id, cardholder_name=None):
        return {"id": "ccof_fake_1", "brand": "visa", "last4": "4242",
                "exp_month": 12, "exp_year": 2030}
    sq.create_card = create_card
    sq.disable_card = lambda card_id: {"id": card_id}

    def create_hold(amount_cents, source_id, booking_id, customer_id=None,
                    verification_token=None):
        if source_id == "cnon:decline":
            raise sq.SquarePaymentsError("Your card was declined.")
        pid = _id("sq_pay")
        PAYMENTS[pid] = {"id": pid, "status": "APPROVED",
                         "amount_cents": amount_cents,
                         "amount_captured_cents": None,
                         "customer_id": customer_id,
                         "card": {"id": source_id, "brand": "visa",
                                  "last4": "4242", "exp_month": 12,
                                  "exp_year": 2030}}
        return dict(PAYMENTS[pid])
    sq.create_hold = create_hold

    def charge(amount_cents, card_id, customer_id, booking_id):
        pid = _id("sq_pay")
        PAYMENTS[pid] = {"id": pid, "status": "COMPLETED",
                         "amount_cents": amount_cents,
                         "amount_captured_cents": amount_cents,
                         "customer_id": customer_id, "card": {}}
        return dict(PAYMENTS[pid])
    sq.charge_saved_card = charge
    sq.retrieve_payment = lambda pid: dict(PAYMENTS[pid])

    def capture(pid, amount_cents=None):
        p = PAYMENTS[pid]
        p["status"] = "COMPLETED"
        p["amount_captured_cents"] = amount_cents or p["amount_cents"]
        return dict(p)
    sq.capture_payment = capture

    def cancel(pid):
        PAYMENTS[pid]["status"] = "CANCELED"
        return dict(PAYMENTS[pid])
    sq.cancel_payment = cancel

    def refund(pid, amount_cents=None):
        p = PAYMENTS[pid]
        return {"id": _id("sq_refund"), "status": "COMPLETED",
                "amount_cents": amount_cents or p["amount_captured_cents"]
                or p["amount_cents"]}
    sq.refund_payment = refund
    _installed = True


def uninstall():
    global _installed
    if not _installed:
        return
    for n, fn in _originals.items():
        setattr(sq, n, fn)
    _installed = False
