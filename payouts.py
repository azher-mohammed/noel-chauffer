"""Driver payout weeks for Noel Chauffer — pure date math.

Settled by the owner (2026-11-16, clarified the same day; due-date
rule CHANGED by the owner 2026-11-20, voice call, to 7 days; CHANGED
BACK by the owner 2026-12-11 to 14 days — "Admin dashboard math
dalna"): a week's earnings are paid TWO weeks after the week starts.
Each week's accounting is separate, and the money comes 14 days
after the week starts.

Trips are tallied in 7-day weeks anchored at 2026-11-16, and each
week's payout comes due 14 days after that week starts:

  week 1 = Nov 16-22, 2026, due Nov 30, 2026
  week 2 = Nov 23-29, 2026, due Dec 7, 2026
  week 3 = Nov 30-Dec 6, 2026, due Dec 14, 2026
  ...

So the due date for a week is its start + 14 days: due dates fall
7 days apart (weekly), and every trip is paid 8-14 days after it
happens.

A completed, non-refunded trip belongs to the week containing its
completion date (the America/New_York calendar date on which the trip
was completed). The owner marks a week paid in the owner dashboard;
that is tracking only — no money moves in this app (test mode).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

ANCHOR = date(2026, 11, 16)
WEEK_DAYS = 7
# Owner decision 2026-12-11 (CHANGED BACK from 7, which the owner set
# 2026-11-20): a week's payout is due 14 days after the week starts.
PAYOUT_INTERVAL_DAYS = 14


def _business_timezone():
    if ZoneInfo is not None:
        try:
            return ZoneInfo("America/New_York")
        except Exception:
            pass
    return timezone.utc


def previous_business_day(d: date) -> date:
    """The business day before `d` (Mon-Fri). A Monday due date
    prepares on the Friday before (owner 2026-12-13: the Mercury
    payment request is prepared 1 business day before due, the
    owner then approves it in the Mercury app)."""
    prev = d - timedelta(days=1)
    while prev.weekday() >= 5:  # Sat/Sun
        prev -= timedelta(days=1)
    return prev


def payout_amounts(gross, bank_fee) -> dict:
    """Gross pay - bank charge = net pay (owner rule 2026-12-13:
    whatever bank charge applies is deducted from the DRIVER's pay,
    never from the owner; drivers have different banks). Mercury
    ACH currently charges $0, so the fee is normally 0.00. The fee
    never exceeds the gross, so net is never negative."""
    gross = Decimal(str(gross)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    fee = Decimal(str(bank_fee or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if fee < 0:
        fee = Decimal("0.00")
    if fee > gross:
        fee = gross
    return {"gross_pay": gross, "bank_charge": fee, "net_pay": gross - fee}


def week_for(d: date) -> dict:
    """Return the payout week containing date `d`.

    Result: {"index": int, "start": date, "end": date, "due_date": date}
    where the week runs 7 days from `start`, and `due_date` is the
    week start + 14 days, so due dates fall 7 days apart and every
    trip is paid 8-14 days after it happens. Dates before the anchor
    fall in negative-index weeks on the same 7-day grid.
    """
    delta = (d - ANCHOR).days
    index = delta // WEEK_DAYS
    start = ANCHOR + timedelta(days=WEEK_DAYS * index)
    end = start + timedelta(days=WEEK_DAYS - 1)
    due_date = start + timedelta(days=PAYOUT_INTERVAL_DAYS)
    return {"index": index, "start": start, "end": end, "due_date": due_date,
            "prepare_date": previous_business_day(due_date)}


def week_bounds(index: int) -> dict:
    """Return the start/end/due dates for payout week `index`."""
    start = ANCHOR + timedelta(days=WEEK_DAYS * index)
    end = start + timedelta(days=WEEK_DAYS - 1)
    due_date = start + timedelta(days=PAYOUT_INTERVAL_DAYS)
    return {"index": index, "start": start, "end": end, "due_date": due_date,
            "prepare_date": previous_business_day(due_date)}


def completion_date(completed_at, created_at=None) -> date:
    """Business date (America/New_York) on which a trip was completed.

    `completed_at` is the timestamp recorded when the driver completed
    the trip. `created_at` is the fallback for completed trips recorded
    before completion timestamps existed. Naive timestamps are read as
    UTC, matching how the app stores them.
    """
    dt = completed_at if completed_at is not None else created_at
    if dt is None:
        raise ValueError("no completion or creation timestamp to date the trip by")
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(_business_timezone()).date()
    return dt  # already a date
