#!/usr/bin/env python3
"""Square sandbox end-to-end test — NO real money.
Needs env: SQUARE_ACCESS_TOKEN (sandbox), SQUARE_APPLICATION_ID
(sandbox-...), SQUARE_LOCATION_ID, SQUARE_ENVIRONMENT=sandbox.
Uses Square sandbox test source token cnon:card-nonce-ok.
Flow: customer -> save card -> $1.00 hold APPROVED -> partial
capture $0.50 -> second hold -> cancel -> refund check skipped
(refund on captured $0.50). Prints PASS/FAIL per step, never keys.
Run: python3 scripts/square_sandbox_test.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import square_payments as sq

def main():
    if sq.square_environment() != "sandbox":
        print("FAIL: SQUARE_ENVIRONMENT must be sandbox for this test")
        return 1
    if not sq.square_configured():
        print("FAIL: set SQUARE_ACCESS_TOKEN, SQUARE_APPLICATION_ID, "
              "SQUARE_LOCATION_ID (sandbox values)")
        return 1
    cust = sq.create_customer("sandbox@noelchauffer.com", "Sandbox Test",
                              "+15550000000")
    print("PASS customer", cust["id"])
    card = sq.create_card("cnon:card-nonce-ok", cust["id"], "Sandbox Test")
    print("PASS saved card", card["brand"], card["last4"])
    hold = sq.create_hold(100, card["id"], "sandbox-test",
                          customer_id=cust["id"])
    assert hold["status"] == "APPROVED", hold
    print("PASS hold APPROVED $1.00", hold["id"])
    cap = sq.capture_payment(hold["id"], amount_cents=50)
    print("PASS partial capture $0.50", cap["status"])
    refund = sq.refund_payment(hold["id"], amount_cents=50)
    print("PASS refund $0.50", refund["status"])
    hold2 = sq.create_hold(100, card["id"], "sandbox-test-2",
                           customer_id=cust["id"])
    cancelled = sq.cancel_payment(hold2["id"])
    print("PASS hold cancel", cancelled["status"])
    print("ALL PASS — sandbox only, no real charge")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
