# Noel Chauffer — Master Redesign PREVIEW Report
**Branch:** `master-redesign-preview` · **Worktree:** `~/workspace/noel-master-redesign-v1`
**Base:** live checkout HEAD `9492c2a` + live uncommitted WIP patch
**Status:** PREVIEW ONLY — nothing deployed, live site untouched (`~/workspace/noel-chauffer-live` not edited)

## What this preview is
A black / white / champagne-gold luxury restyle of the customer website
(homepage, booking, fleet, JFK / LaGuardia / Newark / corporate pages,
SEO, recreated logo) + owner-dashboard restyle + owner-dashboard maths.
Driver app / driver portal: **NOT changed** — byte-identical to live
(the one-line WIP "Return trip" label in `static/js/driver.js` was
reverted out of this preview on the 2026-12-11 ~02:04 "Driver app
rehne doh" order; it still exists only as uncommitted WIP in the live
checkout). No Waze addition — ordered 02:03, cancelled 02:04.
No bookings, rides or earnings deleted. No payment-code change
(Stripe path untouched; Square switch NOT built — do not claim live).

## Logo — REBUILT 2026-12-11 evening to match the user's uploaded reference photo exactly
The first version only had a simple curved arc — wrong. Rebuilt from the reference photo (`~/workspace/user/files/9BAA45D9-...-photo-3FB6C820-....jpg`): a proper sedan side profile in gold — pointed front tip (left), long low hood, cabin/roof arch, sweeping tail (right) — roofline + lower body line enclosing the car, plus the cabin loop/lens just right of the N. Verified visually against the photo in rendered PNGs.

## Logo — EXACT USER PHOTO (owner order 2026-12-11 ~18:37 EST: "Yehi pic ku use karo")
The recreated SVGs are NO LONGER USED anywhere in the preview. The logo is now the user's exact uploaded photo: `static/img/logo-noel-photo.jpg` (420x178 JPEG, md5-verified identical to the upload `~/workspace/user/files/9BAA45D9-...jpg`). All 14 logo usages across homepage (header + hero + footer), JFK/LaGuardia/Newark/corporate pages, customer-app and owner headers point to the photo. Hero shows it at 320x136 (photo aspect); headers at 34px height, with a black tile behind it in `customer.css` so it reads cleanly on the white sticky header (owner/customer-app headers and footer are already black). Verified visually in re-shot screenshots `preview/screenshots/01-homepage-hero.png` (hero + header) and `03-jfk-airport.png` (white-header tile). The SVG files remain on disk unused.

## Logo (recreated as SVG, not copied from the poster) — SUPERSEDED, see above
- `static/img/logo-noel.svg` — stacked: black bg, gold Didone-serif "N"
  with thin sweeping gold sedan-roofline through its middle, "NOEL
  CHAUFFER" gold caps, "LUXURY TRANSPORTATION" small thin wide-spaced caps.
- `static/img/logo-noel-horizontal.svg` — footer version, gold serif caps
  flanked by thin gold rules + "Your Premier Chauffeur Service in New York"
  small white italic serif.
- `static/img/logo-noel-mark.svg` — compact header mark.
- Black + metallic/champagne gold (#D4AF37 range) only, no crown/shield.
- Used in: homepage hero, site header, footer, airport/corporate pages,
  customer-app + owner headers.

## Homepage
- Title: "NYC Chauffeur Service — Luxury Car Service NYC & JFK Airport
  Transportation | Noel Chauffer"; keyword-tuned meta/OG/Twitter;
  expanded Organization JSON-LD (NYC/Long Island/Valley Stream/USA,
  +1-929-385-7597, info@noelchauffer.com).
- Full-screen hero (82vh): "Travel in Comfort." white / "Arrive in
  Style." gold, subtitle "Premium Chauffeur Services Across New York.",
  gold "Book Your Ride" button. (Headline restored on the new order —
  supersedes the 2026-11-20 headline removal.)
- Fleet showcase (#fleet): 4 cards, real live rates only — Business
  Class Sedan (3 pax/2 bags, $9/mile, $109.16/hr), Business SUV (5/5,
  $10/mile, $134.73/hr), First Class Luxury ($171.66/hr), Luxury SUV
  (First Class SUV, First Class fares — display variant, NOT a new
  pricing class). Book Now scrolls to #book.
- Feature strip: Luxury Fleet, Airport Transfers, Secure Payments, Live
  Tracking, 24/7 Support (black strip, gold icons). No stats, no
  invented figures. No testimonials anywhere.
- Corporate section linking to /corporate-car-service.
- Blue retired (`--blue: #0b5fff` → `#c9a227`); booking submit + active
  ride tab now gold gradient.
- Footer: street address removed → "Valley Stream, NY · Phone:
  929-385-7597 · Email: info@noelchauffer.com" (city only).

## Airport / corporate pages
- JFK, LaGuardia, Newark, Corporate: dark luxury hero band (airport.jpg,
  gold rule, "Book Your Ride"). Newark title/meta retuned to "Newark
  Airport Car Service — EWR Airport Transfers"; corporate to "Corporate
  Chauffeur Service NYC". Flight details, terminal info, 60-min free
  waiting, FAQs, JSON-LD untouched.

## Owner dashboard — MATHS (added 2026-12-11, "Admin dashboard math dalna")
All figures come from the real booking records, never sample numbers.
Formulas use the existing live code — no new rates invented.

### Formula box (top of Summary)
- **Profit per ride** = fare total + waiting charge − driver pay − tax
  (live `booking_profit()` in app.py — unchanged).
- **Driver pay** = slab pay for the ride's miles + vehicle class + toll
  (live `driver_slab_pay()` + toll in pricing.py — unchanged).
- **Weekly driver pay** — 7-day weeks anchored Mon 16 Nov 2026
  (week 1 = 16–22 Nov, week 2 = 23–29 Nov, …). Each week's pay is due
  **14 days after that week starts**: week 1 due 30 Nov, week 2 due
  7 Dec, week 3 due 14 Dec, and so on.
- **Total revenue** = customer payments received (fare + waiting, not
  refunded). **Pending payments** = driver earnings still owed on
  completed, unpaid rides.

### ⚠️ RULE CHANGE — needs the owner's eyes before any live deploy
The due date was **7 days** after the week starts (owner decision
2026-11-20, changed from 14). The 2026-12-11 order puts it back to
**14 days** (week 1 due 30 Nov). Implemented in the preview only:
`payouts.py` `PAYOUT_INTERVAL_DAYS` 7 → 14, docstrings updated,
`tests/test_payouts.py` updated to match. This changes the shared
payout-week code, so the driver earnings API due dates move too —
but the driver app's own static text still says "7 days"
(`static/js/driver.js`, `static/driver.html`) and was NOT edited
(driver app out of scope). If the 14-day rule goes live, that driver
text must be updated in a separate driver-app pass.

### New totals cards (second row under Summary)
Total bookings · Today's bookings · Upcoming · Completed · Cancelled ·
Total revenue · Pending payments. Served by new fields on
`GET /api/owner/summary` (`total_bookings`, `today_bookings`,
`upcoming`, `completed`, `cancelled`, `total_revenue`,
`pending_payments` — existing fields unchanged). "Today"/"upcoming"
use the America/New_York calendar date.

### Per-ride breakdown
- Bookings table gains a **Tax** column (fare, driver share, toll,
  waiting, extra dist., tax, profit).
- Booking detail panel gains a Tax row + a **maths line** with that
  ride's own numbers, e.g. "Maths: $194.36 fare total + $10.00 waiting
  − $132.46 driver pay (slab + toll) − $0.00 tax = $71.90 profit".

### Per-week breakdown
- Driver payouts table gains **Fares, Waiting, Driver pay, Tax, Owner
  profit** columns per week, from new fields on
  `GET /api/owner/payouts` (`total_fares`, `total_waiting`,
  `total_tax`, `total_profit` — computed with the same live
  `booking_profit`/`booking_tax` functions). Section note updated to
  the 14-day rule.

## Verification (preview worktree, local SQLite test DB)
- `tests/test_payouts.py`: **22 passed** (133s).
- `verify_owner_math.py` (seeded data, kept in worktree for re-runs):
  completed ride fare $194.36 + waiting $10.00 − driver $132.46 − tax
  $0.00 = **$71.90 profit** ✓; week Nov 16–22 due **2026-11-30**
  (start + 14 days) ✓; summary totals 3 bookings / 1 today / 1 upcoming /
  1 completed / 1 cancelled / revenue $204.36 / pending $132.46 ✓.
- Earlier local Flask checks (before the maths addition): `/`,
  `/jfk-airport-transfers`, `/laguardia-airport-transfers`,
  `/newark-airport-transfers`, `/corporate-car-service`, `/driver`,
  `/app`, `/owner`, `/sitemap.xml`, `/robots.txt`, all 3 logo SVGs,
  customer.css, driver.css — all 200; booking creation POST
  /api/bookings → 201; fare preview JFK→Times Square sedan $194.36,
  First $333.20 (live engine values).
- `tests/test_booking_search.py` + `tests/test_clear_rides.py`: **25 passed,
  1 failed** — the failure is
  `test_dashboard_search_box_and_pager_present` at the owner-*app* assertion
  (line 350: `getOwnerBookings({ q: debouncedQuery, page })` in
  `src/app/(tabs)/rides.tsx`), which does not exist in this worktree — the
  owner app lives in a separate repo. Pre-existing, unrelated to the
  dashboard-maths change; all dashboard-side assertions in that test passed.
- Full test suite: **COMPLETE — 11 failed, 1106 passed, 3 warnings,
  1249 subtests passed in 52:16** (log `full-pytest-2026-12-11.log`).
  Same 11 failures and same pass count as the earlier run — the
  dashboard-maths addition introduced **zero new failures**.
  The in-flight full run from the last handover (proc_2c71afe3b335)
  produced NO output — its log file was empty (0 lines) after a
  runtime restart, outcome unknown and not recoverable. The VM was
  replaced in the meantime (pytest/flask gone); environment restored
  (`pip install -r requirements.txt` + pytest 9.2.0) and the fresh
  full run above is the verified result.
- **Triage of all 11 failures — 7 redesign-caused, 4 pre-existing.**
  - REDESIGN-CAUSED (7), two root causes:
    - (a) SEO title/description retunes (4 tests):
      `test_homepage_seo_keywords` title (new title drops "Black Car
      Service") and description (new meta drops "black car service");
      `test_seo_pages` corporate title (retuned to "Corporate
      Chauffeur Service NYC — Business Car Service", test expects the
      old "Corporate Car Service — Business Chauffeur Service"; og:title
      still carries the old wording — title/og mismatch); `test_airport_pages`
      Newark title (retuned to "Newark Airport Car Service — EWR
      Airport Transfers", test expects "Newark Airport Transfers —
      Luxury Chauffeur & Black Car Service"). Fix options: restore the
      old titles/descriptions, or update the 4 tests to the new
      keyword set — owner decision, not yet applied.
    - (b) Fleet showcase hardcodes $ rates in static index.html
      (3 tests): `test_bookings_paused`
      `test_static_pages_show_live_prices_and_no_paused_notice`
      (expects no `$` figures in static index.html — totals are
      filled by JS at runtime; fleet cards now show $9/$10/$109/
      $134/$171); `test_class_pricing`
      `test_no_rates_or_breakdown_words_in_customer_driver_files`
      (bans $9/$10/"per mile" in customer files); `test_customer_referral_link`
      `test_no_referrer_benefit_wording` (bans $5/$10/$20 in
      index.html so nothing reads as a referrer promise; fleet card
      shows $10/mile). Fix options: render fleet prices via JS at
      runtime from the live pricing API (keeps the design AND the
      no-$-in-static-HTML rule, matching how booking totals already
      work), or update the 3 tests to allow fleet-card figures.
  - PRE-EXISTING (4):
    - `test_remove_driver` / `test_remove_ride`
      `test_remove_button_present_in_dashboard_and_app` — dashboard-side
      assertions pass; only the owner-*app* assertions fail
      (`removeDriver`/`removeBooking` not in
      `~/workspace/noel-chauffer-owner-app/src/api/client.ts`, a
      separate repo checkout outside this worktree). The app's own
      client header confirms the Dec 10 owner decision: clear-rides /
      remove-booking / remove-driver were deliberately removed from
      dashboard AND server ("Drivers rehne doh, baqi sab hata do"),
      so these two tests are stale relative to that decision, not
      broken by this redesign.
    - `test_booking_search`
      `test_dashboard_search_box_and_pager_present` — owner-app
      assertion on `src/app/(tabs)/rides.tsx`, which does not exist
      in the owner-app checkout; dashboard-side assertions pass.
    - `test_stripe_payments` `test_mark_paid_allowed_with_bank` —
      404 "No completed trips in this week for this driver": the test
      completes a ride "now" and posts `week_index: 0` (Nov 16–22),
      but today is Dec 11 so the trip lands in week 3; time-brittle,
      fails on pristine HEAD today too. My due-date change cannot
      cause it — week grouping (anchor + 7-day grid) is untouched,
      only `due_date` changed.

## Preserved (unchanged)
Customer accounts, booking records, auth, permissions, APIs, DB
connections, Stripe/test-mode payment panel, all booking logic,
driver app + portal, airport-page content (flight details, terminals,
60-min waiting, FAQs), no fake testimonials/stats, no plate on car
photos, no home address public, no green in driver app except
WhatsApp chat green.

## Files changed (preview branch only)
`payouts.py`, `app.py`, `tests/test_payouts.py`,
`static/owner.html`, `static/js/owner.js`, `static/css/owner.css`,
plus the earlier redesign files (`static/index.html`,
`static/jfk/laguardia/newark-airport-transfers.html`,
`static/corporate-car-service.html`, `static/customer-app.html`,
`static/css/customer.css`, `static/css/customer-app.css`,
`static/js/customer.js`, `static/js/customer-app.js`,
`static/img/logo-noel*.svg`). `static/js/driver.js` reverted to HEAD.
New: `verify_owner_math.py`, this report.

## Still needed before go-live (owner decision)
1. Confirm the 14-day payout rule (reverses the 2026-11-20 7-day rule).
2. Triage the 11 earlier full-suite failures (redesign vs pre-existing).
3. Preview screenshots (no playwright/chromium in VM; try
   `hatch-chromium-sandbox` in /opt/hatch/bin — untested) + owner
   review on his phone.
4. If 14-day rule goes live, update the driver app's "7 days" text in
   a separate driver-app pass.
