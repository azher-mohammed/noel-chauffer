/* Noel Chauffer — customer site logic.
   Talks only to the /api/* contract. Bookings are LIVE (owner decision
   2026-11-20: Blacklane prices + slab driver pay): the booking form
   submits, the options screen shows each class total, and the card
   payment opens from the booking status. Existing rides keep their
   status, chauffeur, chat and map views. */
(function () {
  "use strict";

  var state = {
    rideType: "one_way",
    isReturnTrip: false,
    returnBookingId: null,
    bookingId: null,
    bookingPhone: "",
    booking: null,
    pollTimer: null,
    paid: false,
    map: null,
    marker: null,
    mapReady: false,
    pickupPlace: null,
    dropoffPlace: null,
    returnPickupPlace: null,
    returnDropoffPlace: null,
    returnPickupManual: false,
    returnDropoffManual: false,
    /* Blacklane-style pickers (owner decision 2026-11-22): the date
       and time the customer picked in the custom calendar / time
       list, in server format (YYYY-MM-DD / HH:MM). The visible
       inputs show "11/24/2026" / "7:10 AM" (USA format). */
    dateIso: "",
    timeValue: "",
    /* Passengers dropdown (owner, 2026-12-03): 1–6, like the
       Date and Time fields. Default 1; sent with every booking. */
    passengers: 1,
    flightNumber: null,
    flightResolved: false,
    /* Airport pickup choice (owner order 2026-12-23): inside vs
       curbside, curbside pre-selected; sent only for an airport
       pickup, same price either way. */
    pickupType: "curbside",
    returnPickupType: "curbside",
    /* Owner order 2026-12-23: both options show first; once the
       customer taps one, the other disappears and only the chosen
       one stays. Tapping the chosen one again brings both back so
       the customer can change their mind. */
    pickupTypeChosen: false,
    returnPickupTypeChosen: false,
    pendingPayload: null,
    selectedClass: "sedan",
    /* Blacklane-style hourly (owner decision 2026-11-20): the class
       the customer picked on the form for a By-the-hour ride. */
    hourlyClass: "sedan",
    classBooking: null,
    classPhone: "",
    lastChatSig: "",
    chatLanguage: "en",
    chatLangInitFor: null,
    /* Stripe.js payment state. payMode: null = not decided yet,
       false = card payments unavailable, "test" = test mode (old
       raw-card form, server fakes the authorization), "stripe" =
       configured (Stripe.js Card Element; raw card details are
       NEVER read — Stripe's iframe holds them and only a
       PaymentMethod id (pm_...) ever leaves the browser). */
    stripe: null,
    cardElement: null,
    squareCard: null,
    squarePayments: null,
    payMode: null,
    testModePaid: false,
    payInitForBooking: null,
    savedCards: [],
    /* Contact OTP (owner order 2026-12-20): required channels come
       from the server; tokens are earned by typing the emailed /
       texted code and sent with the booking. */
    otpRequired: [],
    otpTokens: {},
    otpDestinations: {}
  };

  /* Customer-facing class names. Internal keys stay "sedan"/"suv". */
  var CLASS_LABELS = { sedan: "Business Class", suv: "Business SUV", first: "First Class" };
  /* Language switcher (owner decision 2026-11-22): T() translates a
     customer-facing string through /static/js/i18n.js when it is
     loaded, and falls back to the English literal otherwise — so the
     site behaves exactly as before with no dictionary present. */
  function T(key, fallback, vars) {
    try {
      if (window.NoelI18n && window.NoelI18n.t) {
        var out = window.NoelI18n.t(key, vars);
        if (out && out !== key) return out;
      }
    } catch (e) { /* fall through to the English literal */ }
    return fallback;
  }

  /* Language switcher: when the language changes, re-paint every
     JS-driven string (the static HTML is rewritten by i18n.js). */
  document.addEventListener("noel-language-changed", function () {
    try { paintClassDetails(); } catch (e) {}
    try { paintClassBreakdown(); } catch (e) {}
    try { paintHourlyTotals(); } catch (e) {}
    try { paintHourlyClassSelection(); } catch (e) {}
    if (state.booking) { try { renderBooking(state.booking); } catch (e) {} }
    if (state.dateIso) {
      var d = $("bk-date");
      if (d) d.value = fmtDateDisplay(state.dateIso);
    }
    var dp = $("bk-date-picker");
    if (dp && !dp.classList.contains("hidden")) { try { renderDatePicker(); } catch (e) {} }
  });
  /* Blacklane-style hourly rates, in cents (owner decision 2026-11-20,
     "same same Blacklane jaisa"): per-class totals from the live
     Blacklane quote 2026-11-20 (2-hour totals Business $218.32, SUV
     $269.46, First $343.31). First is 17165.5 cents/hour ($343.31 / 2),
     kept at half-cent precision so the 2-hour total is exactly
     Blacklane's $343.31 — the server prices the same way. Totals are
     computed in whole cents so the card totals always match the
     server to the cent. */
  var HOURLY_RATE_CENTS = { sedan: 10916, suv: 13473, first: 17165.5 };
  var HOURLY_MILES_PER_HOUR = 25;
  function hourlyTotalCents(cls, hours) {
    return Math.round(HOURLY_RATE_CENTS[cls] * hours);
  }
  function paintHourlyTotals() {
    var h = parseInt($("bk-hours").value, 10);
    if (isNaN(h) || h < 2) h = 2;
    if (h > 24) h = 24;
    ["sedan", "suv", "first"].forEach(function (cls) {
      var el = $("hr-total-" + cls);
      if (el) el.textContent = "$" + (hourlyTotalCents(cls, h) / 100).toFixed(2);
    });
    var note = $("hr-miles-note");
    if (note) note.textContent = T("class.hourly_miles_note", "Includes " + (h * HOURLY_MILES_PER_HOUR) + " miles of travel (" + HOURLY_MILES_PER_HOUR + " miles per hour) — taxes and tolls included.", { miles: h * HOURLY_MILES_PER_HOUR, mph: HOURLY_MILES_PER_HOUR });
    paintHourlyBreakdown();
  }
  /* Hourly price breakdown (owner decision 2026-11-21 ~18:56 EST:
     every ride gets a breakdown, one-way and hourly). The hourly
     rate is all-in — taxes and tolls are inside the per-hour rate —
     so the breakdown is Base fare (hours x rate) + Total. */
  function paintHourlyBreakdown() {
    var box = $("hourly-class-breakdown");
    if (!box) return;
    var h = parseInt($("bk-hours").value, 10);
    if (isNaN(h) || h < 2) h = 2;
    if (h > 24) h = 24;
    var total = hourlyTotalCents(state.hourlyClass, h) / 100;
    box.innerHTML = '<div class="breakdown-row"><span>' + T("class.base_fare", "Base fare") + '</span><span>' + esc(money(total)) + '</span></div>'
      + '<div class="breakdown-row breakdown-total"><span>' + T("class.total", "Total") + '</span><span>' + esc(money(total)) + '</span></div>';
  }
  function paintHourlyClassSelection() {
    ["sedan", "suv", "first"].forEach(function (cls) {
      var opt = $("hr-class-" + cls);
      if (!opt) return;
      var selected = state.hourlyClass === cls;
      opt.classList.toggle("selected", selected);
      opt.setAttribute("aria-checked", selected ? "true" : "false");
    });
    var cont = $("hourly-class-continue");
    if (cont) cont.textContent = T("class.select_class", "Select " + (CLASS_LABELS[state.hourlyClass] || "Business Class"), { label: CLASS_LABELS[state.hourlyClass] || "Business Class" });
    paintHourlyBreakdown();
  }
  function classLabelFor(b) {
    if (!b) return "";
    return b.vehicle_class_label || CLASS_LABELS[b.vehicle_class] || "";
  }
  function summaryText(b) {
    var text = rideLabel(b);
    var cls = classLabelFor(b);
    if (cls) text += " · " + cls;
    if (b.ride_type !== "hourly") text += " · " + rideTypeLabel(b);
    if (whenLabel(b)) text += " · " + whenLabel(b);
    return text;
  }

  function $(id) { return document.getElementById(id); }
  function show(el) { if (el) el.classList.remove("hidden"); syncFlowState(); }
  function hide(el) { if (el) el.classList.add("hidden"); syncFlowState(); }
  /* Second-page strip (owner 2026-11-22): once the customer has
     moved past the booking form — flight number, class choice,
     payment or confirmation — NOTHING shows below the booking flow:
     no homepage sections, no footer link columns. Only the
     "powered by" line and the black footer with the address stay.
     The homepage (booking-form state) is untouched — the owner
     decides its fate later. The signal is any post-form step being
     visible; show()/hide() are the single choke point, so every
     transition — back-buttons, cancel, and a reload with a live
     ride — re-syncs it automatically. */
  function syncFlowState() {
    var inFlow = ["flight-step", "hourly-class-step", "class-step",
                  "pay-panel", "thankyou-block", "status-card"].some(function (id) {
      var el = document.getElementById(id);
      return el && !el.classList.contains("hidden");
    });
    document.body.classList.toggle("in-booking-flow", inFlow);
  }
/* ---------- Hamburger menu (Blacklane-style, owner 2026-11-22) ---------- */
  /* Circular three-lines button, narrow width only; opens a
     full-screen dark overlay. Only one accordion section stays open
     at a time. "Sign in" opens the sign-in dialog (owner decision
     2026-11-23, permanent login) — see initMenuSignin below; the
     language is a working scroll-down picker (owner decision
     2026-11-22) — the button shows the current language, the
     dropdown lists every language and filters as you type. */
  (function initMenu() {
    var menuBtn = $("menu-btn");
    var mobileMenu = $("mobile-menu");
    if (!menuBtn || !mobileMenu) return;
    function openMenu() {
      show(mobileMenu);
      document.body.style.overflow = "hidden";
      menuBtn.setAttribute("aria-expanded", "true");
    }
    function closeMenu() {
      hide(mobileMenu);
      document.body.style.overflow = "";
      menuBtn.setAttribute("aria-expanded", "false");
    }
    menuBtn.addEventListener("click", openMenu);
    var closeBtn = $("menu-close");
    if (closeBtn) closeBtn.addEventListener("click", closeMenu);
    mobileMenu.querySelectorAll(".menu-group-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var group = btn.getAttribute("data-menu-group");
        var sub = mobileMenu.querySelector('[data-menu-sub="' + group + '"]');
        var isOpen = sub && !sub.classList.contains("hidden");
        mobileMenu.querySelectorAll(".menu-sub").forEach(function (s) { s.classList.add("hidden"); });
        mobileMenu.querySelectorAll(".menu-group-btn").forEach(function (b) { b.setAttribute("aria-expanded", "false"); });
        if (!isOpen && sub) {
          sub.classList.remove("hidden");
          btn.setAttribute("aria-expanded", "true");
        }
      });
    });
    mobileMenu.querySelectorAll(".menu-sub a, .menu-link[href]").forEach(function (a) {
      a.addEventListener("click", closeMenu);
    });
    /* Language picker (owner decision 2026-11-22): built into the
       menu's language slot by i18n.js. */
    if (window.NoelI18n && window.NoelI18n.buildPicker) {
      var langSlot = $("menu-lang-slot");
      if (langSlot) window.NoelI18n.buildPicker(langSlot);
    }
  })();
  /* ---------- Menu "Sign in": Blacklane-style email login ----------
     Owner order 2026-12-23, like Blacklane: type email, tap
     Continue, a 6-digit code is emailed (valid 5 minutes), the
     code screen asks for it, typing it signs the customer in.
     Resend code option on the code screen. No password, no
     Google/Apple/Facebook. Permanent login (owner 2026-11-23):
     once signed in, the customer stays signed in on this browser
     (~365 days) until Sign out — the menu item then reads
     "Signed in as <email>" and the dialog shows Sign out. The
     label is set by JS (no data-i18n on it) and re-set on every
     language change, so a language switch never wipes it. */
  (function initMenuSignin() {
    var btn = $("menu-signin-btn");
    var label = $("menu-signin-label");
    var dialog = $("menu-signin-dialog");
    if (!btn || !label || !dialog) return;
    var formView = $("menu-signin-form");
    var codeView = $("menu-signin-code-view");
    var signedView = $("menu-signedin-view");
    var emailInput = $("menu-signin-email");
    var codeInput = $("menu-signin-code");
    var codeHint = $("menu-signin-code-hint");
    var err = $("menu-signin-error");
    var codeErr = $("menu-signin-code-error");
    var submitBtn = $("menu-signin-submit");
    var codeSubmitBtn = $("menu-signin-code-submit");
    var resendBtn = $("menu-signin-resend");
    var backBtn = $("menu-signin-back");
    var signoutBtn = $("menu-signout");
    var signedEmail = $("menu-signedin-email");
    var loginEmail = "";
    var sending = false;
    var verifying = false;
    var resendTimer = null;
    function openDialog() {
      show(dialog);
      document.body.style.overflow = "hidden";
    }
    function closeDialog() {
      hide(dialog);
      document.body.style.overflow = "";
    }
    function showStep(step) {
      hide(formView); hide(codeView); hide(signedView);
      show(step === "code" ? codeView :
           step === "signed" ? signedView : formView);
    }
    function refresh() {
      return fetch("/api/customers/me")
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j && j.signed_in && j.email) {
            label.textContent = T("app.signed_in_as", "Signed in as") + " " + j.email;
            if (signedEmail) signedEmail.textContent = j.email;
            showStep("signed");
          } else {
            label.textContent = T("menu.sign_in", "Sign in");
            if (!loginEmail) showStep("email");
          }
          if (err) err.textContent = "";
        })
        .catch(function () {
          label.textContent = T("menu.sign_in", "Sign in");
        });
    }
    function postJson(path, body) {
      return fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      }).then(function (r) {
        return r.json().then(function (j) { return { ok: r.ok, j: j }; });
      });
    }
    function startResendWait() {
      if (!resendBtn) return;
      var wait = 30;
      resendBtn.disabled = true;
      resendBtn.textContent = "Resend code (" + wait + "s)";
      clearInterval(resendTimer);
      resendTimer = setInterval(function () {
        wait -= 1;
        if (wait <= 0) {
          clearInterval(resendTimer);
          resendBtn.disabled = false;
          resendBtn.textContent = "Resend code";
        } else {
          resendBtn.textContent = "Resend code (" + wait + "s)";
        }
      }, 1000);
    }
    function sendCode(isResend) {
      var email = (isResend ? loginEmail : emailInput.value.trim());
      if (!email || email.indexOf("@") === -1) {
        err.textContent = "Please enter a valid email address.";
        return;
      }
      if (sending) return;
      sending = true;
      if (submitBtn) submitBtn.disabled = true;
      if (resendBtn) resendBtn.disabled = true;
      (isResend ? codeErr : err).textContent = "";
      postJson("/api/contact-otp/send",
               { channel: "email", destination: email })
        .then(function (res) {
          sending = false;
          if (submitBtn) submitBtn.disabled = false;
          if (!res.ok) {
            (isResend ? codeErr : err).textContent =
              (res.j && (res.j.error || res.j.message)) ||
              "We could not send the code. Please try again.";
            if (resendBtn) resendBtn.disabled = false;
            return;
          }
          loginEmail = email;
          if (codeHint) {
            codeHint.textContent =
              "Enter the 6-digit code we sent to " + email +
              ". It is valid for 5 minutes.";
          }
          if (codeInput) { codeInput.value = ""; }
          if (codeErr) codeErr.textContent = "";
          showStep("code");
          startResendWait();
          if (codeInput) codeInput.focus();
        })
        .catch(function () {
          sending = false;
          if (submitBtn) submitBtn.disabled = false;
          if (resendBtn) resendBtn.disabled = false;
          (isResend ? codeErr : err).textContent =
            T("status.reach_booking",
              "Could not reach the booking service. Please try again.");
        });
    }
    function verifyCode() {
      var code = codeInput ? codeInput.value.trim() : "";
      if (!loginEmail || code.length !== 6 || verifying) return;
      verifying = true;
      if (codeSubmitBtn) codeSubmitBtn.disabled = true;
      if (codeErr) codeErr.textContent = "";
      postJson("/api/customers/login-code",
               { email: loginEmail, code: code })
        .then(function (res) {
          verifying = false;
          if (codeSubmitBtn) codeSubmitBtn.disabled = false;
          if (!res.ok) {
            codeErr.textContent =
              (res.j && (res.j.error || res.j.message)) ||
              "That code is not correct. Please try again.";
            return;
          }
          /* Logged in. The same code also verifies the email for
             booking, so no second code is asked in the form. */
          if (res.j.verification_token) {
            state.otpTokens.email = res.j.verification_token;
            state.otpDestinations.email = loginEmail;
            var bkEmail = $("bk-email");
            if (bkEmail && !bkEmail.value.trim()) {
              bkEmail.value = loginEmail;
            }
            var otpEl = $("otp-status");
            if (otpEl) otpEl.textContent = "Email verified.";
          }
          loginEmail = "";
          refresh();
        })
        .catch(function () {
          verifying = false;
          if (codeSubmitBtn) codeSubmitBtn.disabled = false;
          codeErr.textContent =
            T("status.reach_booking",
              "Could not reach the booking service. Please try again.");
        });
    }
    btn.addEventListener("click", function () {
      /* Close the mobile menu first, then open the dialog. */
      var mobileMenu = $("mobile-menu");
      if (mobileMenu) hide(mobileMenu);
      document.body.style.overflow = "";
      refresh().then(openDialog, openDialog);
    });
    var closeBtn = $("menu-signin-close");
    if (closeBtn) closeBtn.addEventListener("click", closeDialog);
    dialog.addEventListener("click", function (e) {
      if (e.target === dialog) closeDialog();
    });
    if (submitBtn) submitBtn.addEventListener("click", function () {
      sendCode(false);
    });
    if (emailInput) emailInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); sendCode(false); }
    });
    if (codeSubmitBtn) codeSubmitBtn.addEventListener("click", verifyCode);
    if (resendBtn) resendBtn.addEventListener("click", function () {
      sendCode(true);
    });
    if (backBtn) backBtn.addEventListener("click", function () {
      loginEmail = "";
      if (codeErr) codeErr.textContent = "";
      showStep("email");
      if (emailInput) emailInput.focus();
    });
    if (codeInput) codeInput.addEventListener("input", function () {
      codeInput.value = codeInput.value.replace(/\D/g, "").slice(0, 6);
      if (codeInput.value.length === 6) verifyCode();
    });
    if (signoutBtn) signoutBtn.addEventListener("click", function () {
      fetch("/api/customers/signout", { method: "POST" })
        .then(function () { loginEmail = ""; refresh(); })
        .catch(function () { refresh(); });
    });
    document.addEventListener("noel-language-changed", refresh);
    window.NoelMenuSignin = { refresh: refresh };
    refresh();
  })();
  /* Bookings are LIVE (owner decision 2026-11-20: Blacklane prices
     + slab driver pay, "Driver aur customer dono live kar do").
     The server still enforces the pause either way. */
  var BOOKINGS_PAUSED = false;
  function money(n) {
    if (n === null || n === undefined || isNaN(Number(n))) return "";
    return "$" + Number(n).toFixed(2);
  }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function rideLabel(b) {
    if (!b) return "";
    if (b.ride_type === "hourly") {
      return T("form.by_hour", "By the hour") + (b.hours ? " · " + b.hours + T("class.hour_suffix", " hour(s)") : "") +
        T("status.pickup_prefix", " · Pickup: ") + (b.pickup || "");
    }
    return (b.pickup || "") + "  →  " + (b.dropoff || "");
  }
  /* "Return trip" is a second one-way booking made through
     the return-trip button (owner decision 2026-11-20): it
     must display as "Return trip", never "One way". */
  function rideTypeLabel(b) {
    if (!b) return "";
    if (b.ride_type === "hourly") return T("form.by_hour", "By the hour");
    if (b.is_return) return T("status.return_trip_label", "Return trip");
    return T("status.one_way_label", "One way");
  }
  /* USA display formats (owner rule): every user-visible date is
     MM/DD/YYYY and every time is h:mm AM/PM. API/DB values stay
     ISO (YYYY-MM-DD / HH:MM) and are converted only for display. */
  function usDate(s) {
    if (!s) return "";
    var m = String(s).match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return String(s);
    return m[2] + "/" + m[3] + "/" + m[1];
  }
  function usTime(s) {
    if (!s) return "";
    var m = String(s).match(/^(\d{1,2}):(\d{2})/);
    if (!m) return String(s);
    var h = parseInt(m[1], 10);
    var ap = h >= 12 ? "PM" : "AM";
    h = h % 12 || 12;
    return h + ":" + m[2] + " " + ap;
  }
  function usWhen(dateStr, timeStr) {
    return [usDate(dateStr), usTime(timeStr)].filter(Boolean).join(" \u00b7 ");
  }
  function whenLabel(b) {
    if (!b) return "";
    return usWhen(b.date, b.time);
  }
  function statusLabel(status) {
    var map = {
      awaiting_payment: T("status.awaiting_payment", "Payment needed to confirm your ride"),
      offered: T("status.offered", "Finding your chauffeur…"),
      accepted: T("status.accepted", "Chauffeur confirmed"),
      en_route: T("status.en_route", "Your chauffeur is on the way"),
      arrived: T("status.arrived", "Your chauffeur has arrived"),
      started: T("status.started", "Your ride is under way"),
      on_trip: T("status.on_trip", "Your ride is under way"),
      in_progress: T("status.in_progress", "Your ride is under way"),
      completed: T("status.completed", "Ride completed — thank you"),
      cancelled: T("status.cancelled", "This booking was cancelled"),
      canceled: T("status.cancelled", "This booking was cancelled"),
      no_show: T("status.no_show", "Marked as a no-show")
    };
    return map[status] || String(status || "");
  }

  /* Round trip return addresses (owner 2026-12-14): return pickup
     follows the outward drop-off and return destination follows
     the outward pickup automatically, until the customer edits a
     return field themselves — then that field stays as they set it. */
  function syncReturnAddresses() {
    if (state.rideType !== "round_trip") return;
    if (!state.returnPickupManual) {
      state.returnPickupPlace = state.dropoffPlace;
      if ($("bk-return-pickup")) $("bk-return-pickup").value = $("bk-dropoff") ? $("bk-dropoff").value : "";
      setFieldError("bk-return-pickup", "bk-return-pickup-error", false);
    }
    if (!state.returnDropoffManual) {
      state.returnDropoffPlace = state.pickupPlace;
      if ($("bk-return-dropoff")) $("bk-return-dropoff").value = $("bk-pickup") ? $("bk-pickup").value : "";
      setFieldError("bk-return-dropoff", "bk-return-dropoff-error", false);
    }
  }

  /* ---------- Ride-type tabs ---------- */
  var tabs = document.querySelectorAll(".ride-tab");
  tabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      tabs.forEach(function (t) {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");
      state.rideType = tab.getAttribute("data-ride-type");
      state.isReturnTrip = false;
      if (state.rideType === "round_trip") {
        /* Round trip (owner order 2026-12-11): same form as one
           way, plus return date/time. By the hour is the third
           tab (owner correction 2026-12-11: keep it too). */
        show($("field-dropoff"));
        hide($("field-hours"));
        hide($("hourly-class-step"));
        show($("field-contact"));
        show($("field-return"));
        syncReturnAddresses();
      } else if (state.rideType === "hourly") {
        hide($("field-return"));
        hide($("field-dropoff"));
        show($("field-hours"));
        hide($("hourly-class-step"));
        paintHourlyClassSelection();
        paintHourlyTotals();
        /* Hourly class/rates show ONLY after View options (owner
           decision 2026-11-21), on a separate step — never on the
           first screen. Name/phone/email stay on the booking form:
           one-way rides ask them on the options page instead
           (Blacklane-style). */
        show($("field-contact"));
      } else {
        show($("field-dropoff"));
        hide($("field-hours"));
        hide($("hourly-class-step"));
        show($("field-contact"));
        hide($("field-return"));
      }
      updateFlightField();
    });
  });

  /* Hourly class picker (Blacklane-style hourly, owner decision
     2026-11-20): the three class cards on the hourly class step
     (shown only after View options, owner decision 2026-11-21).
     Picking one sets the class sent with the booking; the totals
     on the cards follow the hours input. */
  ["sedan", "suv", "first"].forEach(function (cls) {
    var opt = $("hr-class-" + cls);
    if (opt) opt.addEventListener("click", function () {
      state.hourlyClass = cls;
      paintHourlyClassSelection();
    });
  });
  var hoursInput = $("bk-hours");
  if (hoursInput) hoursInput.addEventListener("input", paintHourlyTotals);

  /* ---------- Blacklane-style date + time pickers ---------- */
  /* Date: a dark November-calendar popup (owner decision 2026-11-22).
     Past dates are dimmed, struck through and unselectable; today is
     the first enabled date; picking a date sets "11/24/2026" (USA MM/DD/YYYY)
     and closes the picker. Time: a dropdown list, every 10
     minutes, 12:00 AM–11:50 PM (144 options). The server still
     blocks past dates/times on submit, and the time field is full
     width like the Date field. */
  /* Language switcher: month/day names follow the site language
     (window.NOEL_CAL in i18n.js); English when i18n.js is absent. */
  function monthsFull() { var t = (window.NoelI18n && window.NoelI18n.cal) ? window.NoelI18n.cal("months_full") : null; return t || ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]; }
  function daysShort() { var t = (window.NoelI18n && window.NoelI18n.cal) ? window.NoelI18n.cal("days_short") : null; return t || ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]; }
  function fmtDateDisplay(iso) {
    /* USA format MM/DD/YYYY (e.g. 11/24/2026). */
    var p = iso.split("-");
    return p[1] + "/" + p[2] + "/" + p[0];
  }
  function isoParts(iso) {
    var p = (iso || "").split("-");
    return { y: Number(p[0]), m: Number(p[1]) - 1, d: Number(p[2]) };
  }
  var datePicker = $("bk-date-picker");
  var dateView = null; // {y, m} 0-based month, set on first open
  function renderDatePicker() {
    var today = todayNY();
    var tp = isoParts(today);
    if (!dateView) dateView = { y: tp.y, m: tp.m };
    var first = new Date(dateView.y, dateView.m, 1);
    var daysInMonth = new Date(dateView.y, dateView.m + 1, 0).getDate();
    var prevDisabled = dateView.y === tp.y && dateView.m === tp.m;
    var html = '<div class="dp-head">'
      + '<button type="button" class="dp-nav" id="bk-dp-prev" aria-label="' + T("form.prev_month", "Previous month") + '"' + (prevDisabled ? " disabled" : "") + '>&#8249;</button>'
      + '<span class="dp-title">' + monthsFull()[dateView.m] + " " + dateView.y + '</span>'
      + '<button type="button" class="dp-nav" id="bk-dp-next" aria-label="' + T("form.next_month", "Next month") + '">&#8250;</button></div>';
    html += '<div class="dp-grid">';
    daysShort().map(function (d) { return d.slice(0, 2); }).forEach(function (d) { html += '<span class="dp-dow">' + d + '</span>'; });
    var i;
    for (i = 0; i < first.getDay(); i++) html += '<span class="dp-day empty"></span>';
    for (i = 1; i <= daysInMonth; i++) {
      var iso = dateView.y + "-" + String(dateView.m + 1).padStart(2, "0") + "-" + String(i).padStart(2, "0");
      var cls = "dp-day";
      if (iso < today) cls += " past";
      if (iso === today) cls += " today";
      if (iso === state.dateIso) cls += " selected";
      html += '<button type="button" class="' + cls + '" data-date="' + iso + '"' + (iso < today ? " disabled" : "") + '>' + i + '</button>';
    }
    html += '</div>';
    datePicker.innerHTML = html;
    var prev = $("bk-dp-prev");
    if (prev) prev.addEventListener("click", function (e) {
      e.stopPropagation();
      if (dateView.m === 0) { dateView = { y: dateView.y - 1, m: 11 }; } else { dateView.m -= 1; }
      renderDatePicker();
    });
    var next = $("bk-dp-next");
    if (next) next.addEventListener("click", function (e) {
      e.stopPropagation();
      if (dateView.m === 11) { dateView = { y: dateView.y + 1, m: 0 }; } else { dateView.m += 1; }
      renderDatePicker();
    });
    datePicker.querySelectorAll(".dp-day[data-date]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.dateIso = btn.getAttribute("data-date");
        $("bk-date").value = fmtDateDisplay(state.dateIso);
        closeDatePicker();
      });
    });
  }
  function openDatePicker() { renderDatePicker(); show(datePicker); }
  function closeDatePicker() { hide(datePicker); }
  /* 144 options: every 10 minutes across the full day, USA
     12-hour format h:mm AM/PM ("7:10 AM"). */
  var TIME_OPTIONS = [];
  (function () {
    var h, m;
    for (h = 0; h < 24; h++) {
      for (m = 0; m < 60; m += 10) {
        var ap = h < 12 ? "AM" : "PM";
        var hh = h % 12; if (hh === 0) hh = 12;
        TIME_OPTIONS.push({
          value: String(h).padStart(2, "0") + ":" + String(m).padStart(2, "0"),
          label: hh + ":" + String(m).padStart(2, "0") + " " + ap
        });
      }
    }
  })();
  var timeList = $("bk-time-list");
  function renderTimeList() {
    timeList.innerHTML = TIME_OPTIONS.map(function (o) {
      return '<li><button type="button" data-time="' + o.value + '"' + (o.value === state.timeValue ? ' class="selected"' : "") + '>' + o.label + '</button></li>';
    }).join("");
    timeList.querySelectorAll("button").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.timeValue = btn.getAttribute("data-time");
        $("bk-time").value = btn.textContent;
        closeTimeList();
      });
    });
  }
  function openTimeList() {
    renderTimeList();
    show(timeList);
    var sel = timeList.querySelector("button.selected");
    if (sel) sel.scrollIntoView({ block: "nearest" });
  }
  function closeTimeList() { hide(timeList); }
  /* Passengers dropdown (owner, 2026-12-03): the 1–6 number
     circles were rejected; a clean dropdown like the Date and
     Time fields — a readonly input showing "1 passenger" that
     opens the 1–6 options in the same popup list. */
  var PASSENGER_OPTIONS = [1, 2, 3, 4, 5, 6];
  function passengerLabel(n) {
    return n + (n === 1 ? " passenger" : " passengers");
  }
  var passengersList = $("bk-passengers-list");
  function renderPassengersList() {
    passengersList.innerHTML = PASSENGER_OPTIONS.map(function (n) {
      return '<li><button type="button" data-passengers="' + n + '"' + (n === state.passengers ? ' class="selected"' : "") + '>' + passengerLabel(n) + '</button></li>';
    }).join("");
    passengersList.querySelectorAll("button").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.passengers = parseInt(btn.getAttribute("data-passengers"), 10);
        $("bk-passengers").value = passengerLabel(state.passengers);
        closePassengersList();
      });
    });
  }
  function openPassengersList() {
    renderPassengersList();
    show(passengersList);
    var sel = passengersList.querySelector("button.selected");
    if (sel) sel.scrollIntoView({ block: "nearest" });
  }
  function closePassengersList() { hide(passengersList); }
  $("bk-date").addEventListener("click", function () {
    closeTimeList();
    closePassengersList();
    if (datePicker.classList.contains("hidden")) { openDatePicker(); } else { closeDatePicker(); }
  });
  $("bk-time").addEventListener("click", function () {
    closeDatePicker();
    closePassengersList();
    if (timeList.classList.contains("hidden")) { openTimeList(); } else { closeTimeList(); }
  });
  $("bk-passengers").addEventListener("click", function () {
    closeDatePicker();
    closeTimeList();
    if (passengersList.classList.contains("hidden")) { openPassengersList(); } else { closePassengersList(); }
  });
  document.addEventListener("click", function (e) {
    if (datePicker && !datePicker.classList.contains("hidden")
        && !$("bk-date").contains(e.target) && !datePicker.contains(e.target)) closeDatePicker();
    if (timeList && !timeList.classList.contains("hidden")
        && !$("bk-time").contains(e.target) && !timeList.contains(e.target)) closeTimeList();
    if (passengersList && !passengersList.classList.contains("hidden")
        && !$("bk-passengers").contains(e.target) && !passengersList.contains(e.target)) closePassengersList();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { closeDatePicker(); closeTimeList(); closePassengersList(); }
  });

  /* Flight-number field (Blacklane-style, owner decision 2026-11-22):
     shown between Date and Pickup time when ANY airport (or terminal)
     is picked, pickup or drop-off; hidden again otherwise. */
  function isAirportPlace(p) {
    return !!(p && (p.airport || p.kind === "airport" || p.kind === "terminal"));
  }
  function updateFlightField() {
    var showIt = state.rideType === "hourly"
      ? isAirportPlace(state.pickupPlace)
      : (isAirportPlace(state.pickupPlace) || isAirportPlace(state.dropoffPlace));
    if (showIt) { show($("field-flight")); }
    else { hide($("field-flight")); $("bk-flight").value = ""; }
    /* Inside / Curbside choice: only when the PICKUP is an
       airport (owner order 2026-12-23). The return choice shows
       only on a round trip whose return pickup is an airport. */
    if (isAirportPlace(state.pickupPlace)) { show($("field-pickup-type")); }
    else { hide($("field-pickup-type")); }
    if (state.rideType === "round_trip" && isAirportPlace(state.returnPickupPlace)) {
      show($("field-return-pickup-type"));
    } else { hide($("field-return-pickup-type")); }
  }
  function paintPickupType() {
    ["inside", "curbside"].forEach(function (v) {
      var btn = $("pickup-type-" + v);
      if (btn) {
        btn.classList.toggle("selected", state.pickupType === v);
        btn.setAttribute("aria-checked", state.pickupType === v ? "true" : "false");
        /* Only the chosen option stays visible (owner 2026-12-23). */
        btn.classList.toggle("hidden",
          state.pickupTypeChosen && state.pickupType !== v);
      }
      var rbtn = $("return-pickup-type-" + v);
      if (rbtn) {
        rbtn.classList.toggle("selected", state.returnPickupType === v);
        rbtn.setAttribute("aria-checked", state.returnPickupType === v ? "true" : "false");
        rbtn.classList.toggle("hidden",
          state.returnPickupTypeChosen && state.returnPickupType !== v);
      }
    });
  }
  ["inside", "curbside"].forEach(function (v) {
    var btn = $("pickup-type-" + v);
    if (btn) btn.addEventListener("click", function () {
      if (state.pickupTypeChosen && state.pickupType === v) {
        state.pickupTypeChosen = false; /* tap again: show both */
      } else {
        state.pickupType = v; state.pickupTypeChosen = true;
      }
      paintPickupType();
    });
    var rbtn = $("return-pickup-type-" + v);
    if (rbtn) rbtn.addEventListener("click", function () {
      if (state.returnPickupTypeChosen && state.returnPickupType === v) {
        state.returnPickupTypeChosen = false;
      } else {
        state.returnPickupType = v; state.returnPickupTypeChosen = true;
      }
      paintPickupType();
    });
  });
  /* Red "This field is required" under the field + red underline. */
  function setFieldError(inputId, errorId, on) {
    var input = $(inputId), errorEl = $(errorId);
    if (input) input.classList.toggle("field-invalid", on);
    if (errorEl) errorEl.classList.toggle("hidden", !on);
  }

  /* ---------- USA address search (autocomplete only) ---------- */
  /* Typing in Pickup / Drop-off shows USA-only suggestions below the
     field, including airport terminals (with arrivals/departures
     entries where the map data has them). Picking a suggestion fills
     the field and stores its coordinates, which are sent with the
     booking so the fare is priced for exactly the place picked.
     There is deliberately NO map inside the booking form and NO
     pin-drop. The post-accept live tracking map further down is
     separate and untouched. Suggestions show address text only —
     never any fare. */

  function clearBookingPlaces() {
    state.pickupPlace = null;
    state.dropoffPlace = null;
    state.returnPickupPlace = null;
    state.returnDropoffPlace = null;
    state.returnPickupManual = false;
    state.returnDropoffManual = false;
    state.flightNumber = null;
    state.flightResolved = false;
    state.pendingPayload = null;
  }

  /* A ride is live while a booking is being tracked and its status is
     not a terminal one. While a ride is live the customer sees ONLY
     that ride: the booking form stays hidden, and the form cannot be
     re-submitted into a duplicate booking. */
  var TERMINAL_RIDE_STATUSES = ["cancelled", "canceled", "completed", "no_show"];
  function hasActiveRide() {
    if (!state.bookingId) return false;
    if (!state.booking) return true;
    return TERMINAL_RIDE_STATUSES.indexOf(state.booking.status || "") === -1;
  }

  /* Fresh empty booking form: used whenever the customer starts a NEW
     booking (Book another ride, or after a cancellation) so the
     previous ride's values can never be re-submitted as a duplicate.
     The only pre-filled return is the return-trip button, which sets
     its swapped addresses itself, after this reset. */
  function clearBookingForm() {
    ["bk-name", "bk-phone", "bk-email", "bk-pickup", "bk-dropoff",
     "bk-date", "bk-time", "bk-referral"
    ].forEach(function (id) { var el = $(id); if (el) el.value = ""; });
    $("bk-hours").value = "2";
    state.dateIso = "";
    state.timeValue = "";
    /* Passengers dropdown resets to its default with the rest of
       the form, so a new booking never inherits the last ride's
       passenger count. */
    state.passengers = 1;
    $("bk-passengers").value = "1 passenger";
    $("bk-flight").value = "";
    state.pickupType = "curbside";
    state.returnPickupType = "curbside";
    state.pickupTypeChosen = false;
    state.returnPickupTypeChosen = false;
    paintPickupType();
    hide($("field-pickup-type"));
    hide($("field-return-pickup-type"));
    setFieldError("bk-pickup", "bk-pickup-error", false);
    setFieldError("bk-dropoff", "bk-dropoff-error", false);
    hide($("field-flight"));
    document.body.classList.remove("class-step-open");
    state.hourlyClass = "sedan";
    paintHourlyClassSelection();
    paintHourlyTotals();
    $("booking-error").textContent = "";
    var btn = $("book-submit");
    btn.disabled = false;
    btn.textContent = T("form.view_options", "View options");
    tabs.forEach(function (t) {
      var active = t.getAttribute("data-ride-type") === "one_way";
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", active ? "true" : "false");
    });
    state.rideType = "one_way";
    state.isReturnTrip = false;
    state.returnBookingId = null;
    show($("field-dropoff"));
    hide($("field-hours"));
    hide($("hourly-class-step"));
    show($("field-contact"));
    hide($("field-return"));
    if ($("bk-return-date")) $("bk-return-date").value = "";
    if ($("bk-return-time")) $("bk-return-time").value = "";
    if ($("bk-return-pickup")) $("bk-return-pickup").value = "";
    if ($("bk-return-dropoff")) $("bk-return-dropoff").value = "";
    setFieldError("bk-return-pickup", "bk-return-pickup-error", false);
    setFieldError("bk-return-dropoff", "bk-return-dropoff-error", false);
    clearBookingPlaces();
  }

  /* Suggestion bias (owner 2026-11-22): nearest-first from the
     customer's location when the browser shares it; the server
     defaults to New York City when it does not. Asked once, on
     first focus of an address field — denied/unavailable falls back
     silently to the NYC default, never asked again. */
  var userLocation = null;
  var locationTried = false;
  function requestUserLocation() {
    if (locationTried || !navigator.geolocation) return;
    locationTried = true;
    try {
      navigator.geolocation.getCurrentPosition(function (pos) {
        if (pos && pos.coords) {
          userLocation = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        }
      }, function () { /* denied/unavailable: server defaults to NYC */ },
      { timeout: 5000, maximumAge: 600000 });
    } catch (e) { /* geolocation unavailable */ }
  }

  function attachPlaces(inputId, listId, kind) {
    var input = $(inputId);
    var list = $(listId);
    var timer = null;
    var seq = 0;
    var controller = null;
    var activeIndex = -1;
    var items = [];

    function closeList() {
      hide(list);
      list.innerHTML = "";
      items = [];
      activeIndex = -1;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    }
    function clearStored() {
      if (kind === "pickup") { state.pickupPlace = null; }
      else if (kind === "dropoff") { state.dropoffPlace = null; }
      else if (kind === "return_pickup") { state.returnPickupPlace = null; state.returnPickupManual = true; }
      else if (kind === "return_dropoff") { state.returnDropoffPlace = null; state.returnDropoffManual = true; }
      /* Editing an address re-arms the flight-number step, so a changed
         airport address is asked about again on the next submit. */
      state.flightResolved = false;
      updateFlightField();
      setFieldError(input.id, input.id + "-error", false);
      if (kind === "pickup" || kind === "dropoff") syncReturnAddresses();
    }
    function choose(item) {
      input.value = item.display_name;
      if (kind === "pickup") { state.pickupPlace = item; }
      else if (kind === "dropoff") { state.dropoffPlace = item; }
      else if (kind === "return_pickup") { state.returnPickupPlace = item; state.returnPickupManual = true; }
      else if (kind === "return_dropoff") { state.returnDropoffPlace = item; state.returnDropoffManual = true; }
      setFieldError(input.id, input.id + "-error", false);
      if (kind === "pickup" || kind === "dropoff") syncReturnAddresses();
      updateFlightField();
      closeList();
    }
    /* Suggestion type icon (Blacklane look): plane for airports and
       terminals, hotel for hotels, pin for plain addresses. */
    function placeIcon(item) {
      var k = item.kind || (item.airport ? "airport" : "address");
      if (k === "airport" || k === "terminal") {
        return '<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true"><path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z"/></svg>';
      }
      if (k === "hotel") {
        return '<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true"><path d="M7 13c1.66 0 3-1.34 3-3S8.66 7 7 7s-3 1.34-3 3 1.34 3 3 3zm12-6h-8v7H3V5H1v15h2v-3h18v3h2v-9c0-2.21-1.79-4-4-4z"/></svg>';
      }
      return '<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true"><path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5c-1.66 0-3-1.34-3-3s1.34-3 3-3 3 1.34 3 3-1.34 3-3 3z"/></svg>';
    }
    function paintActive() {
      var btns = list.querySelectorAll("button");
      btns.forEach(function (b, i) {
        b.classList.toggle("active", i === activeIndex);
        b.setAttribute("aria-selected", i === activeIndex ? "true" : "false");
      });
      if (activeIndex >= 0 && btns[activeIndex]) {
        input.setAttribute("aria-activedescendant", btns[activeIndex].id);
      } else {
        input.removeAttribute("aria-activedescendant");
      }
    }
    function render(results) {
      items = results;
      activeIndex = -1;
      list.innerHTML = "";
      if (!results.length) { closeList(); return; }
      results.forEach(function (item, idx) {
        /* Blacklane look: the FULL address as the bold main line and
           the same text smaller/grey beneath it, with a type icon on
           the left. Suggestions still come from Photon/Nominatim
           (owner dropped Google Places 2026-11-22) — no "powered by
           Google" line anywhere. */
        var li = document.createElement("li");
        var btn = document.createElement("button");
        btn.type = "button";
        btn.setAttribute("role", "option");
        btn.setAttribute("aria-selected", "false");
        btn.id = listId + "-opt-" + idx;
        var icon = document.createElement("span");
        icon.className = "places-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.innerHTML = placeIcon(item);
        btn.appendChild(icon);
        var textWrap = document.createElement("span");
        textWrap.className = "places-text";
        var mainEl = document.createElement("span");
        mainEl.className = "places-main";
        mainEl.textContent = item.display_name;
        textWrap.appendChild(mainEl);
        var detEl = document.createElement("span");
        detEl.className = "places-detail";
        detEl.textContent = item.display_name;
        textWrap.appendChild(detEl);
        btn.appendChild(textWrap);
        /* mousedown fires before the input loses focus, so a tap or
           click always lands on the suggestion. */
        btn.addEventListener("mousedown", function (e) {
          e.preventDefault();
          choose(item);
        });
        li.appendChild(btn);
        list.appendChild(li);
      });
      show(list);
      input.setAttribute("aria-expanded", "true");
    }
    function search(query) {
      var mySeq = ++seq;
      if (controller) controller.abort();
      controller = new AbortController();
      var url = "/api/places/search?q=" + encodeURIComponent(query) + "&limit=12";
      if (userLocation) {
        url += "&lat=" + userLocation.lat + "&lon=" + userLocation.lon;
      }
      fetch(url, { signal: controller.signal })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (mySeq !== seq) return;
          render((j && Array.isArray(j.results)) ? j.results : []);
        })
        .catch(function () {
          if (mySeq === seq) closeList();
        });
    }

    input.addEventListener("focus", requestUserLocation);
    input.addEventListener("input", function () {
      clearStored();
      if (timer) clearTimeout(timer);
      var q = input.value.trim();
      if (q.length < 3) { closeList(); return; }
      timer = setTimeout(function () { search(input.value.trim()); }, 350);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { closeList(); return; }
      if (list.classList.contains("hidden") || !items.length) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        var dir = e.key === "ArrowDown" ? 1 : -1;
        activeIndex = (activeIndex + dir + items.length) % items.length;
        paintActive();
      } else if (e.key === "Enter" && activeIndex >= 0) {
        e.preventDefault();
        choose(items[activeIndex]);
      }
    });
    input.addEventListener("blur", function () {
      setTimeout(function () {
        if (!list.contains(document.activeElement)) closeList();
      }, 150);
    });
    document.addEventListener("click", function (e) {
      if (!list.contains(e.target) && e.target !== input) closeList();
    });
  }

  attachPlaces("bk-pickup", "bk-pickup-list", "pickup");
  attachPlaces("bk-dropoff", "bk-dropoff-list", "dropoff");
  attachPlaces("bk-return-pickup", "bk-return-pickup-list", "return_pickup");
  attachPlaces("bk-return-dropoff", "bk-return-dropoff-list", "return_dropoff");

  /* Past dates and times cannot be booked (owner decision
     2026-11-20). All comparisons use America/New_York, the service
     area: the date picker starts at today, and submitting a past
     date — or today at a time already gone — is refused. */
  function todayNY() {
    var parts = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
    var y, m, d;
    parts.forEach(function (p) { if (p.type === "year") y = p.value; if (p.type === "month") m = p.value; if (p.type === "day") d = p.value; });
    return y + "-" + m + "-" + d;
  }
  function nowTimeNY() {
    var parts = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date());
    var h, mi;
    parts.forEach(function (p) { if (p.type === "hour") h = p.value; if (p.type === "minute") mi = p.value; });
    return h + ":" + mi;
  }

  /* ---------- Email verification code (owner 2026-12-23) ----------
     A 6-digit code is emailed to the customer, valid 5 minutes.
     Typing the full code verifies it at once; the same button
     then offers Resend code (30-second wait between sends, the
     server also limits sends). SMS comes later. */
  function otpDestination(channel) {
    return $(channel === "email" ? "bk-email" : "bk-phone").value.trim();
  }
  function otpStatus(msg) { var el = $("otp-status"); if (el) el.textContent = msg; }
  function otpPost(path, body) {
    return fetch(path, { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.error || "Something went wrong.");
        return j; }); });
  }
  var otpResendTimer = null;
  function otpSend(channel) {
    var dest = otpDestination(channel);
    if (!dest || (channel === "email" && dest.indexOf("@") < 0)) {
      otpStatus(channel === "email" ?
        "Enter your email first." : "Enter your phone number first.");
      return;
    }
    var btn = $(channel === "email" ? "otp-email-send" : "otp-phone-send");
    if (btn) btn.disabled = true;
    otpStatus("Sending code...");
    otpPost("/api/contact-otp/send", { channel: channel, destination: dest })
      .then(function (j) {
        var mins = j.expires_in_minutes || 5;
        otpStatus(channel === "email" ?
          "Code sent to your email. It is valid for " + mins +
            " minutes — enter the 6-digit code." :
          "Code sent. It is valid for " + mins + " minutes.");
        $(channel === "email" ? "otp-email-code" : "otp-phone-code").focus();
        /* Resend code option: after a short wait the button
           becomes Resend code so a fresh code can be asked for. */
        if (btn) {
          var wait = 30;
          btn.textContent = "Resend code (" + wait + "s)";
          clearInterval(otpResendTimer);
          otpResendTimer = setInterval(function () {
            wait -= 1;
            if (wait <= 0) {
              clearInterval(otpResendTimer);
              btn.disabled = false;
              btn.textContent = "Resend code";
            } else {
              btn.textContent = "Resend code (" + wait + "s)";
            }
          }, 1000);
        }
      })
      .catch(function (e) {
        otpStatus(e.message);
        if (btn) { btn.disabled = false; btn.textContent = "Resend code"; }
      });
  }
  var otpVerifying = {};
  function otpVerify(channel) {
    var dest = otpDestination(channel);
    var code = $(channel === "email" ? "otp-email-code" : "otp-phone-code").value.trim();
    if (state.otpTokens[channel] && state.otpDestinations[channel] === dest) {
      return Promise.resolve(true);
    }
    if (!code) return Promise.resolve(false);
    /* One verify at a time: auto-verify on the 6th digit plus an
       autofill/paste double-fire must not send the same code
       twice (owner screenshot 2026-12-23: the second send showed
       "Something went wrong" over a good code). */
    if (otpVerifying[channel]) return otpVerifying[channel];
    otpVerifying[channel] = otpPost("/api/contact-otp/verify",
                   { channel: channel, destination: dest, code: code })
      .then(function (j) {
        state.otpTokens[channel] = j.verification_token;
        state.otpDestinations[channel] = dest;
        otpStatus(channel === "email" ? "Email verified." : "Phone verified.");
        return true;
      })
      .catch(function (e) { otpStatus(e.message); return false; })
      .then(function (ok) { delete otpVerifying[channel]; return ok; });
    return otpVerifying[channel];
  }
  fetch("/api/contact-otp/config").then(function (r) { return r.json(); })
    .then(function (cfg) {
      state.otpRequired = cfg.required_channels || [];
      if (!state.otpRequired.length) return;
      show($("otp-verify"));
      if (state.otpRequired.indexOf("email") < 0) hide($("otp-email-row"));
      if (state.otpRequired.indexOf("phone") >= 0) show($("otp-phone-row"));
    }).catch(function () { /* verification UI stays hidden */ });
  $("otp-email-send").addEventListener("click", function () { otpSend("email"); });
  $("otp-phone-send").addEventListener("click", function () { otpSend("phone"); });
  /* Typing the full 6-digit code verifies it right away. */
  ["email", "phone"].forEach(function (channel) {
    var input = $(channel === "email" ? "otp-email-code" : "otp-phone-code");
    if (!input) return;
    input.addEventListener("input", function () {
      input.value = input.value.replace(/\D/g, "").slice(0, 6);
      if (input.value.length === 6) otpVerify(channel);
    });
  });
  /* Changing the email after verifying means verifying again. */
  $("bk-email").addEventListener("input", function () {
    if (state.otpDestinations.email &&
        state.otpDestinations.email !== otpDestination("email")) {
      delete state.otpTokens.email;
      delete state.otpDestinations.email;
      otpStatus("Email changed — please send a new code.");
    }
  });

  /* ---------- Create a booking ---------- */
  $("booking-form").addEventListener("submit", function (e) {
    e.preventDefault();
    /* While a ride is live the form is hidden; this guard stops any
       re-submit of the same ride (double tap, restored page) from
       creating a duplicate booking. A fresh booking first clears the
       ride state — see Book another ride / return trip / cancel. */
    if (hasActiveRide()) return;
    var err = $("booking-error");
    err.textContent = "";
    /* Bookings are PAUSED while prices are being updated (owner
       decision 2026-11-20): nothing is submitted. */
    if (BOOKINGS_PAUSED) {
      err.textContent = T("form.paused_msg", "Bookings are paused while we update our prices. Please check back soon.");
      return;
    }
    var payload = {
      pickup: $("bk-pickup").value.trim(),
      date: state.dateIso,
      time: state.timeValue,
      ride_type: state.rideType,
      /* Passengers dropdown (owner, 2026-12-03): sent with every
         booking, one-way and hourly; the server defaults to 1. */
      passengers: state.passengers || 1
    };
    /* Name, phone and email are asked on the options page for
       one-way rides (Blacklane-style). Hourly rides ask them on the
       form, and pick their class on the separate class step. */
    payload.customer_name = $("bk-name").value.trim();
    payload.phone = $("bk-phone").value.trim();
    payload.email = $("bk-email").value.trim();
    if (state.rideType === "one_way" || state.rideType === "round_trip") {
      payload.dropoff = $("bk-dropoff").value.trim();
      if (state.isReturnTrip) payload.is_return = true;
      if (state.rideType === "round_trip") {
        payload.return_date = $("bk-return-date").value;
        payload.return_time = $("bk-return-time").value;
        payload.return_pickup = $("bk-return-pickup").value.trim();
        payload.return_dropoff = $("bk-return-dropoff").value.trim();
      }
      var ref = $("bk-referral").value.trim();
      if (ref) payload.referral_code = ref;
    } else {
      /* Blacklane-style hourly (owner decision 2026-11-20): 2 to 24
         hours. The class is picked on the separate class step after
         View options (owner decision 2026-11-21), not here. */
      var h = parseInt($("bk-hours").value, 10);
      if (isNaN(h) || h < 2 || h > 24) {
        err.textContent = T("form.hourly_hours_error", "Hourly bookings need 2 to 24 hours.");
        return;
      }
      payload.hours = h;
    }
    /* When the customer picked a suggestion, send its coordinates so
       the fare is priced for exactly the place picked — the server
       never has to re-resolve the address text. Typed text without
       a pick is rejected above (a suggestion must be picked), and
       editing a field clears the stored pick (see clearStored). */
    if (state.pickupPlace && isFinite(state.pickupPlace.lat) && isFinite(state.pickupPlace.lon)) {
      payload.pickup_lat = state.pickupPlace.lat;
      payload.pickup_lng = state.pickupPlace.lon;
    }
    if ((state.rideType === "one_way" || state.rideType === "round_trip") && state.dropoffPlace && isFinite(state.dropoffPlace.lat) && isFinite(state.dropoffPlace.lon)) {
      payload.dropoff_lat = state.dropoffPlace.lat;
      payload.dropoff_lng = state.dropoffPlace.lon;
    }
    if (state.rideType === "round_trip" && state.returnPickupPlace && isFinite(state.returnPickupPlace.lat) && isFinite(state.returnPickupPlace.lon)) {
      payload.return_pickup_lat = state.returnPickupPlace.lat;
      payload.return_pickup_lng = state.returnPickupPlace.lon;
    }
    if (state.rideType === "round_trip" && state.returnDropoffPlace && isFinite(state.returnDropoffPlace.lat) && isFinite(state.returnDropoffPlace.lon)) {
      payload.return_dropoff_lat = state.returnDropoffPlace.lat;
      payload.return_dropoff_lng = state.returnDropoffPlace.lon;
    }
    /* Flight number from the in-form field (Blacklane-style, owner
       order 2026-11-22): the field only shows for airport picks, so
       it is sent only when filled in. */
    var flightInput = $("bk-flight");
    if (flightInput && flightInput.value.trim()) payload.flight_number = flightInput.value.trim();
    /* Airport pickup choice (owner order 2026-12-23): sent only
       for an airport pickup; the driver sees it on the job. */
    if (isAirportPlace(state.pickupPlace)) payload.pickup_type = state.pickupType;
    if (state.rideType === "round_trip" && isAirportPlace(state.returnPickupPlace)) {
      payload.return_pickup_type = state.returnPickupType;
    }
    /* A suggestion must be picked, not just typed (owner decision
       2026-11-22, Blacklane-style): typed-but-unselected text does
       not count — View options stops with a red "This field is
       required" under the field and a red underline on it. */
    var pickupPicked = !!state.pickupPlace;
    var dropoffPicked = (state.rideType !== "one_way" && state.rideType !== "round_trip") || !!state.dropoffPlace;
    setFieldError("bk-pickup", "bk-pickup-error", !pickupPicked);
    setFieldError("bk-dropoff", "bk-dropoff-error", (state.rideType === "one_way" || state.rideType === "round_trip") && !dropoffPicked);
    if (!pickupPicked) { $("bk-pickup").focus(); return; }
    if (!dropoffPicked) { $("bk-dropoff").focus(); return; }
    if (state.rideType === "round_trip") {
      setFieldError("bk-return-pickup", "bk-return-pickup-error", !state.returnPickupPlace);
      setFieldError("bk-return-dropoff", "bk-return-dropoff-error", !state.returnDropoffPlace);
      if (!state.returnPickupPlace) { $("bk-return-pickup").focus(); return; }
      if (!state.returnDropoffPlace) { $("bk-return-dropoff").focus(); return; }
    }
    if (!payload.date || !payload.time) {
      err.textContent = T("form.choose_date_time", "Please choose a date and time.");
      return;
    }
    if (state.rideType === "round_trip") {
      if (!payload.return_date || !payload.return_time) {
        err.textContent = "Please choose a return date and time.";
        return;
      }
      if (payload.return_date + "T" + payload.return_time <= payload.date + "T" + payload.time) {
        err.textContent = "Return pickup must be after your first ride.";
        return;
      }
    }
    /* Past dates and times cannot be booked (owner decision
       2026-11-20): an old date — or today at a time already gone —
       is refused here, before anything is sent. */
    var today = todayNY();
    if (payload.date < today) {
      err.textContent = T("form.past_date", "Please choose a date from today onwards. Past dates cannot be booked.");
      return;
    }
    if (payload.date === today && payload.time <= nowTimeNY()) {
      err.textContent = T("form.past_time", "Please choose a time later than now. Past times cannot be booked.");
      return;
    }
    if (!payload.customer_name || !payload.phone || !payload.email) {
      err.textContent = T("class.fill_details", "Please fill in your name, phone and email.");
      return;
    }
    /* Flight number: BACK in the booking form by owner order
       2026-11-22 (Blacklane-style, in-form field between Date and
       Pickup time, airport picks only). The separate step code below
       (showFlightStep and friends) stays in place, unused; the
       server still accepts flight_number. */
    /* Contact codes must verify before the booking is created
       (owner order 2026-12-20). */
    var proceed = function () {
      if (state.otpRequired.length) {
        payload.contact_verification_required = true;
        payload.verification_tokens = state.otpTokens;
      }
      if (state.rideType === "hourly") {
        showHourlyClassStep(payload);
      } else {
        sendBooking(payload);
      }
    };
    if (!state.otpRequired.length) { proceed(); return; }
    Promise.all(state.otpRequired.map(otpVerify)).then(function (oks) {
      if (oks.every(Boolean)) { proceed(); return; }
      err.textContent = "Please verify your " +
        state.otpRequired.map(function (c) {
          return c === "email" ? "email" : "phone number"; }).join(" and ") +
        " with the code we sent.";
    });
  });

  /* Flight-number step: shown after the booking form for airport rides. */
  function showFlightStep(sides, payload) {
    state.pendingPayload = payload;
    if (sides.pickup) {
      $("flight-step-title").textContent = T("form.flight_title", "Add your flight number");
      $("flight-step-text").textContent = T("form.flight_text_pickup", "Your chauffeur will meet you at the right terminal.");
    } else {
      $("flight-step-title").textContent = T("form.flight_title_optional", "Add your flight number (optional)");
      $("flight-step-text").textContent = T("form.flight_text_dropoff", "This helps your chauffeur take you to the right departure terminal.");
    }
    $("flight-step-airport").textContent = sides.pickup ? payload.pickup : (payload.dropoff || "");
    $("flight-number").value = state.flightNumber || "";
    hide($("booking-card"));
    show($("flight-step"));
    $("flight-step").scrollIntoView({ behavior: "smooth", block: "start" });
    $("flight-number").focus();
  }

  function proceedFromFlightStep() {
    hide($("flight-step"));
    show($("booking-card"));
    var payload = state.pendingPayload;
    state.pendingPayload = null;
    if (!payload) return;
    if (state.flightNumber) payload.flight_number = state.flightNumber;
    sendBooking(payload);
  }

  $("flight-continue").addEventListener("click", function () {
    state.flightNumber = $("flight-number").value.trim() || null;
    state.flightResolved = true;
    proceedFromFlightStep();
  });
  $("flight-skip").addEventListener("click", function () {
    state.flightNumber = null;
    state.flightResolved = true;
    proceedFromFlightStep();
  });
  $("flight-back").addEventListener("click", function () {
    hide($("flight-step"));
    show($("booking-card"));
    $("booking-card").scrollIntoView({ behavior: "smooth", block: "start" });
  });

  /* Hourly class step (owner decision 2026-11-21): the class, the
     per-class rates and the miles note show ONLY after View options.
     The booking does not exist yet — the class is picked here, then
     the booking is created with it. Back returns to the form with
     its values kept; nothing was created, so nothing is cancelled. */
  function showHourlyClassStep(payload) {
    state.pendingPayload = payload;
    $("hourly-class-trip-summary").textContent =
      T("form.by_hour", "By the hour") + " · " + payload.hours + T("class.hour_suffix", " hour(s)") + T("status.pickup_prefix", " · Pickup: ") + payload.pickup;
    $("hourly-class-error").textContent = "";
    paintHourlyTotals();
    paintHourlyClassSelection();
    hide($("booking-card"));
    /* No footer on the booking (class) page. */
    document.body.classList.add("class-step-open");
    show($("hourly-class-step"));
    $("hourly-class-step").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  $("hourly-class-continue").addEventListener("click", function () {
    var payload = state.pendingPayload;
    if (!payload) return;
    payload.vehicle_class = state.hourlyClass;
    state.pendingPayload = null;
    sendBooking(payload);
  });
  $("hourly-class-back").addEventListener("click", function () {
    state.pendingPayload = null;
    hide($("hourly-class-step"));
    document.body.classList.remove("class-step-open");
    show($("booking-card"));
    $("booking-card").scrollIntoView({ behavior: "smooth", block: "start" });
  });

  /* Choose your experience: a SEPARATE options page after the booking
     form. The booking already exists, unpaid;
     the customer picks a class — each option shows its total —
     and then continues to the card payment. Sedan (Business Class)
     is pre-selected. Back cancels the unpaid booking and returns
     to the form to edit. */
  function paintClassSelection() {
    ["sedan", "suv", "first"].forEach(function (cls) {
      var opt = $("class-option-" + cls);
      var selected = state.selectedClass === cls;
      opt.classList.toggle("selected", selected);
      opt.setAttribute("aria-checked", selected ? "true" : "false");
    });
    paintClassBreakdown();
    paintClassDetails();
  }

  /* Blacklane-style class details (owner decision 2026-11-22):
     "Explore <Class> details" line, 5-slide highlights carousel
     (first slide: the class photo + "Clean, quiet, and
     executive-level comfort."; the rest are Noel's own short
     lines) and Capacity tabs. No pricing
     changed here — the breakdown values are the existing ones. */
  var CLASS_PHOTOS = { sedan: "/static/img/car-business.jpg?v=20261212", suv: "/static/img/car-suv.jpg?v=20261212", first: "/static/img/car-first.jpg?v=20261212" };
  var CLASS_CAPACITY = { sedan: { bags: 2, seats: 3 }, suv: { bags: 5, seats: 5 }, first: { bags: 2, seats: 3 } };
  var HIGHLIGHTS = [
    { photo: true, caption: "Clean, quiet, and executive-level comfort." },
    { title: "Professional chauffeurs", text: "Polite, experienced chauffeurs who know the roads and respect your time." },
    { title: "On-time pickups", text: "Your chauffeur plans the route and arrives on time, every time." },
    { title: "Recent high-end cars", text: "Clean, comfortable, recent cars, ready for every ride." },
    { title: "Arrive fully charged", text: "Phone chargers in every car, so your phone is full when you arrive." }
  ];
  var hlIndex = 0;
  function paintClassDetails() {
    var label = CLASS_LABELS[state.selectedClass] || "Business Class";
    var explore = $("class-explore");
    if (explore) explore.textContent = T("class.explore_class", "Explore " + label + " details", { label: label });
    var cap = CLASS_CAPACITY[state.selectedClass] || CLASS_CAPACITY.sedan;
    var bags = $("class-cap-luggage-count");
    if (bags) bags.textContent = T("class.carry_on", cap.bags + " x Carry-on", { n: cap.bags });
    var seats = $("class-cap-seating-count");
    if (seats) seats.textContent = T("class.passengers_count", cap.seats + " passengers", { n: cap.seats });
    var track = $("class-highlights-track");
    if (track) {
      var photo = CLASS_PHOTOS[state.selectedClass] || CLASS_PHOTOS.sedan;
      track.innerHTML = HIGHLIGHTS.map(function (h, i) {
        if (h.photo) {
          return '<div class="hl-slide"><figure><img src="' + esc(photo) + '" alt="' + esc(label) + ' car"><figcaption>' + esc(T("class.hl" + i + "_caption", h.caption)) + '</figcaption></figure></div>';
        }
        return '<div class="hl-slide"><div class="hl-slide-text"><h4>' + esc(T("class.hl" + i + "_title", h.title)) + '</h4><p>' + esc(T("class.hl" + i + "_text", h.text)) + '</p></div></div>';
      }).join("");
      track.style.transform = "translateX(-" + (hlIndex * 100) + "%)";
      /* Size the track to the active slide (owner 2026-11-23): the
         track mixes tall photo slides with short text slides; a
         flex track stays as tall as the tallest slide, so a text
         slide left a big dead gap above the dots. */
      var activeSlide = track.children[hlIndex];
      if (activeSlide) track.style.height = activeSlide.offsetHeight + "px";
    }
    var dots = $("class-hl-dots");
    if (dots) {
      dots.innerHTML = HIGHLIGHTS.map(function (h, i) {
        return '<button type="button" class="hl-dot' + (i === hlIndex ? " active" : "") + '" data-hl="' + i + '" role="tab" aria-label="' + T("class.highlight_n", "Highlight " + (i + 1), { n: i + 1 }) + '"></button>';
      }).join("");
      dots.querySelectorAll(".hl-dot").forEach(function (d) {
        d.addEventListener("click", function () {
          hlIndex = Number(d.getAttribute("data-hl"));
          paintClassDetails();
        });
      });
    }
  }
  var hlPrev = $("class-hl-prev");
  if (hlPrev) hlPrev.addEventListener("click", function () {
    hlIndex = (hlIndex + HIGHLIGHTS.length - 1) % HIGHLIGHTS.length;
    paintClassDetails();
  });
  var hlNext = $("class-hl-next");
  if (hlNext) hlNext.addEventListener("click", function () {
    hlIndex = (hlIndex + 1) % HIGHLIGHTS.length;
    paintClassDetails();
  });
  /* Keep the track sized to the active slide when the viewport
     changes (text reflows, slide heights change). */
  window.addEventListener("resize", function () {
    var tr = $("class-highlights-track");
    if (tr && tr.children[hlIndex]) tr.style.height = tr.children[hlIndex].offsetHeight + "px";
  });
  document.querySelectorAll("#class-step .cap-tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      var which = tab.getAttribute("data-cap-tab");
      document.querySelectorAll("#class-step .cap-tab").forEach(function (t) {
        var active = t === tab;
        t.classList.toggle("active", active);
        t.setAttribute("aria-selected", active ? "true" : "false");
      });
      var luggage = $("class-cap-luggage"), seating = $("class-cap-seating");
      if (luggage) luggage.classList.toggle("hidden", which !== "luggage");
      if (seating) seating.classList.toggle("hidden", which !== "seating");
    });
  });

  /* Price breakdown for the selected class (Blacklane-style): the
     fare composition the customer pays, in the owner's line order
     (2026-11-21 ~18:56 EST) — Base fare, Airport access fee (only
     on airport rides), Black car fee, Sales tax, Congestion (NY
     State + MTA), Toll (only when the route has one), then Total.
     Only lines above $0 are shown; the total always matches the
     class option's total. No refund line in the breakdown. */
  function paintClassBreakdown() {
    var box = $("class-breakdown");
    if (!box) return;
    var b = (state.classBreakdowns || {})[state.selectedClass];
    if (!b) { box.innerHTML = ""; return; }
    var rows = [[T("class.base_fare", "Base fare"), money(b.base)]];
    if (Number(b.airport_access) > 0) rows.push([T("class.airport_fee", "Airport access fee"), money(b.airport_access)]);
    if (Number(b.black_car_fee) > 0) rows.push([T("class.black_car_fee", "Black car fee"), money(b.black_car_fee)]);
    if (Number(b.sales_tax) > 0) rows.push([T("class.sales_tax", "Sales tax"), money(b.sales_tax)]);
    if (Number(b.ny_congestion) > 0) rows.push([T("class.ny_congestion", "NY State congestion surcharge"), money(b.ny_congestion)]);
    if (Number(b.mta_congestion) > 0) rows.push([T("class.mta_congestion", "MTA congestion surcharge"), money(b.mta_congestion)]);
    if (Number(b.toll) > 0) rows.push([T("class.toll", "Toll"), money(b.toll)]);
    if (Number(b.referral_discount) > 0) rows.push([T("class.referral_discount_row", "Referral discount"), "−" + money(b.referral_discount)]);
    var html = rows.map(function (r) {
      return '<div class="breakdown-row"><span>' + esc(r[0]) + '</span><span>' + esc(r[1]) + '</span></div>';
    }).join("");
    html += '<div class="breakdown-row breakdown-total"><span>' + T("class.total", "Total") + '</span><span>' + esc(money(b.total)) + '</span></div>';
    box.innerHTML = html;
  }

  function showClassStep(booking, phone) {
    state.classBooking = booking;
    state.classPhone = phone;
    state.selectedClass = booking.vehicle_class || "sedan";
    $("class-trip-summary").textContent = summaryText(booking);
    /* First Class is offered only when the booking's class totals
       include it (Blacklane mode — the legacy engine has no First
       Class rate, so the option stays hidden there). */
    var firstAvailable = !!(booking.class_totals && booking.class_totals.first != null);
    if (!firstAvailable && state.selectedClass === "first") state.selectedClass = "sedan";
    if (firstAvailable) { show($("class-option-first")); } else { hide($("class-option-first")); }
    /* Each option shows its total (Blacklane mode, owner decision
       2026-11-20): the total the customer will pay, with the 5%
       first-ride referral discount already applied when granted. */
    var totals = booking.class_totals || {};
    $("class-total-sedan").textContent = totals.sedan != null ? money(totals.sedan) : "";
    $("class-total-suv").textContent = totals.suv != null ? money(totals.suv) : "";
    $("class-total-first").textContent = totals.first != null ? money(totals.first) : "";
    /* Per-class fare breakdowns for the options page (Blacklane
       mode only; legacy bookings carry none). */
    state.classBreakdowns = booking.class_breakdowns || {};
    /* 5% first-ride referral discount (owner decision 2026-11-18):
       the note shows only when this booking actually got the
       discount. */
    if (booking.referral_discount && Number(booking.referral_discount) > 0) {
      show($("class-discount-note"));
    } else {
      hide($("class-discount-note"));
    }
    /* Contact is asked here (Blacklane-style): start empty — the
       booking was created without it. No sign-in anywhere in this
       flow (owner decision 2026-12-05): the name, phone and email
       typed here are enough. */
    $("class-name").value = $("bk-name").value.trim();
    $("class-phone").value = $("bk-phone").value.trim();
    $("class-email").value = $("bk-email").value.trim();
    $("class-error").textContent = "";
    paintClassSelection();
    hide($("booking-card"));
    /* No footer on the booking (class) page. */
    document.body.classList.add("class-step-open");
    show($("class-step"));
    $("class-step").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  ["sedan", "suv", "first"].forEach(function (cls) {
    $("class-option-" + cls).addEventListener("click", function () {
      state.selectedClass = cls;
      paintClassSelection();
    });
  });

  /* ---------- Continue (owner 2026-12-05: NO sign-in) ----------
     ONE Continue button below the email field saves the contact
     and continues to payment with the selected class. No sign-in
     anywhere in this flow — the name, phone and email typed above
     are enough (reversal of the 2026-11-22 compulsory sign-in). */
  $("class-signin-continue").addEventListener("click", function () {
    var booking = state.classBooking;
    if (!booking) return;
    var err = $("class-signin-error");
    err.textContent = "";
    var btn = $("class-signin-continue");
    /* Contact (Blacklane-style): name, phone and email are asked on
       this page, after the class is picked. They are saved first —
       the invoice and driver messages need them, and saving the
       phone decides the referral discount — then the class change
       (if any) and payment follow. */
    var contactName = $("class-name").value.trim();
    var contactPhone = $("class-phone").value.trim();
    var contactEmail = $("class-email").value.trim();
    if (!contactName || !contactPhone || !contactEmail || contactEmail.indexOf("@") === -1) {
      err.textContent = T("class.fill_details", "Please fill in your name, phone and email.");
      return;
    }
    function proceedWith(updated) {
      hide($("class-step"));
      document.body.classList.remove("class-step-open");
      /* The booking form stays hidden once the ride exists: the
         customer sees only the ride from here on. A new booking
         comes from the separate "Book another ride" button. */
      hide($("booking-card"));
      state.classBooking = null;
      startTracking(updated, state.classPhone);
    }
    function saveContact(next) {
      fetch("/api/bookings/" + encodeURIComponent(booking.id) + "/contact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ customer_name: contactName, phone: contactPhone, email: contactEmail })
      })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, status: r.status, j: j }; }); })
        .then(function (res) {
          if (!res.ok || !res.j.booking) {
            /* Stale/deleted booking (rides cleared while choosing):
               recreate it from the form payload + contact, then retry. */
            if (res.status === 404 && state.classPayload && !booking._recreated) {
              var payload = Object.assign({}, state.classPayload, {
                customer_name: contactName, phone: contactPhone, email: contactEmail
              });
              fetch("/api/bookings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
              })
                .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
                .then(function (res2) {
                  if (!res2.ok || !res2.j.booking) {
                    btn.disabled = false;
                    err.textContent = (res2.j && (res2.j.error || res2.j.message)) || T("class.details_save_failed", "Your details could not be saved. Please try again.");
                    return;
                  }
                  booking = res2.j.booking;
                  booking._recreated = true;
                  state.classBooking = booking;
                  state.classPayload = payload;
                  saveContact(next);
                })
                .catch(function () {
                  btn.disabled = false;
                  err.textContent = T("status.reach_booking", "Could not reach the booking service. Please try again.");
                });
              return;
            }
            btn.disabled = false;
            err.textContent = (res.j && (res.j.error || res.j.message)) || T("class.details_save_failed", "Your details could not be saved. Please try again.");
            return;
          }
          state.classPhone = contactPhone;
          next(res.j.booking);
        })
        .catch(function () {
          btn.disabled = false;
          err.textContent = T("status.reach_booking", "Could not reach the booking service. Please try again.");
        });
    }
    function continueToPayment() {
      saveContact(function (withContact) {
        if (state.selectedClass === (withContact.vehicle_class || "sedan")) {
          proceedWith(withContact);
          return;
        }
        fetch("/api/bookings/" + encodeURIComponent(withContact.id) + "/vehicle-class", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ vehicle_class: state.selectedClass })
        })
          .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
          .then(function (res) {
            btn.disabled = false;
            if (!res.ok || !res.j.booking) {
              err.textContent = (res.j && (res.j.error || res.j.message)) || T("class.select_failed", "That class could not be selected. Please try again.");
              return;
            }
            proceedWith(res.j.booking);
          })
          .catch(function () {
            btn.disabled = false;
            err.textContent = T("status.reach_booking", "Could not reach the booking service. Please try again.");
          });
      });
    }
    /* Continue saves the contact and proceeds to payment — no
       sign-in anywhere in this flow (owner decision 2026-12-05). */
    btn.disabled = true;
    continueToPayment();
  });

  $("class-back").addEventListener("click", function () {
    var booking = state.classBooking;
    var phone = state.classPhone;
    state.classBooking = null;
    state.classPhone = "";
    hide($("class-step"));
    document.body.classList.remove("class-step-open");
    show($("booking-card"));
    $("booking-card").scrollIntoView({ behavior: "smooth", block: "start" });
    /* The booking was created but never paid: cancel it so it never
       reaches drivers, then the customer edits the form and submits
       again. A failed cancel is harmless — unpaid bookings are never
       sent to drivers. */
    if (booking && booking.id && phone) {
      fetch("/api/bookings/" + encodeURIComponent(booking.id) + "/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone: phone })
      }).catch(function () { /* ignore */ });
    }
  });

  function sendBooking(payload) {
    state.classPayload = payload;
    var err = $("booking-error");
    var btn = $("book-submit");
    btn.disabled = true;
    btn.textContent = T("form.sending", "Sending your request…");
    fetch("/api/bookings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        btn.disabled = false;
        btn.textContent = T("form.view_options", "View options");
        if (!res.ok || !res.j.booking || !res.j.booking.id) {
          err.textContent = (res.j && (res.j.error || res.j.message)) || T("form.something_wrong", "Something went wrong. Please try again.");
          /* The error lives on the booking form: if the customer
             came from the hourly class step, bring the form back so
             the error is visible. (One-way failures already show
             the form, so this is a no-op there.) */
          hide($("hourly-class-step"));
          show($("booking-card"));
          return;
        }
        var booking = res.j.booking;
        state.returnBookingId = booking.return_booking_id || null;
        /* One-way rides go to the separate options screen first (pick a
           class); hourly rides picked their class on the class step
           and go straight to the payment step. */
        if (booking.ride_type === "one_way" && booking.class_totals) {
          showClassStep(booking, payload.phone);
        } else {
          startTracking(booking, payload.phone);
        }
      })
      .catch(function () {
        btn.disabled = false;
        btn.textContent = T("form.view_options", "View options");
        err.textContent = T("status.reach_payment_check", "Could not reach the booking service. Please check your connection and try again.");
        hide($("hourly-class-step"));
        show($("booking-card"));
      });
  }

  function startTracking(booking, phone) {
    stopPolling();
    document.body.classList.remove("class-step-open");
    state.bookingId = booking.id;
    state.bookingPhone = phone;
    state.booking = booking;
    state.paid = false;
    state.testModePaid = false;
    state.payInitForBooking = null;
    state.flightNumber = null;
    state.flightResolved = false;
    state.pendingPayload = null;
    /* The booking form stays hidden while the ride is live: the
       customer sees only this ride (status, chauffeur, chat, map)
       until it ends or they pick "Book another ride". */
    hide($("booking-card"));
    hide($("hourly-class-step"));
    hide($("thankyou-block"));
    hide($("invoice-panel"));
    hide($("pay-panel"));
    hide($("driver-block"));
    hide($("chat-panel"));
    hide($("total-box"));
    hide($("map-wrap"));
    hide($("cancel-result"));
    $("status-flight").textContent = "";
    hide($("status-flight"));
    show($("status-finding"));
    show($("status-actions"));
    show($("status-card"));
    $("status-summary").textContent = summaryText(booking);
    $("status-card").scrollIntoView({ behavior: "smooth", block: "start" });
    /* The total and the card payment box open from renderBooking. */
    renderBooking(booking);
    pollOnce();
    state.pollTimer = setInterval(pollOnce, 3000);
  }

  function stopPolling() {
    if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
  }

  function pollOnce() {
    if (!state.bookingId) return;
    fetch("/api/bookings/" + encodeURIComponent(state.bookingId))
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (j && j.booking) {
          state.booking = j.booking;
          renderBooking(j.booking);
          loadChatIfOpen(j.booking);
          var st = j.booking.status;
          if (st === "cancelled" || st === "canceled" || st === "completed" || st === "no_show") {
            stopPolling();
          }
        }
      })
      .catch(function () { /* keep polling; a failed check changes nothing on screen */ });
  }

  function renderBooking(b) {
    $("status-summary").textContent = summaryText(b);
    var flightEl = $("status-flight");
    if (b.flight_number) {
      var flightText = T("status.flight_prefix", "Flight: ") + b.flight_number;
      if (b.airline_name) flightText += " · " + b.airline_name;
      if (b.terminal) flightText += " · " + b.terminal;
      if (b.pickup_type_label) flightText += " · " + b.pickup_type_label;
      flightEl.textContent = flightText;
      show(flightEl);
    } else if (b.pickup_type_label) {
      flightEl.textContent = b.pickup_type_label;
      show(flightEl);
    } else {
      flightEl.textContent = "";
      hide(flightEl);
    }
    var hasDriver = !!(b.driver && b.driver.name);
    var st = b.status || "";

    if (hasDriver) {
      hide($("status-finding"));
      show($("driver-block"));
      $("driver-name").textContent = b.driver.name || "";
      var carBits = [];
      if (b.driver.car_year) carBits.push(b.driver.car_year);
      if (b.driver.car_model) carBits.push(b.driver.car_model);
      if (b.driver.car_colour) carBits.push(b.driver.car_colour);
      $("driver-car").textContent = carBits.join(" · ");
      $("driver-plate").textContent = b.driver.plate || "";
      var ph = $("driver-phone");
      ph.textContent = b.driver.phone || "";
      ph.href = b.driver.phone ? "tel:" + b.driver.phone.replace(/[^+0-9]/g, "") : "";
      var img = $("driver-photo");
      var src = b.driver.photo_url || ("/api/bookings/" + encodeURIComponent(b.id) + "/driver-photo");
      if (img.getAttribute("src") !== src) img.setAttribute("src", src);
      img.onerror = function () { img.style.visibility = "hidden"; };
      img.onload = function () { img.style.visibility = "visible"; };
      $("driver-status-line").textContent = statusLabel(st);
    } else {
      show($("status-finding"));
      hide($("driver-block"));
      if (st === "awaiting_payment") {
        $("status-heading").textContent = T("status.total_ready", "Your total is ready");
        $("status-message").textContent = T("status.pay_below", "Please pay by card below — your chauffeur will be assigned right after payment.");
      } else {
        $("status-heading").textContent = T("status.finding", "Finding your chauffeur…");
        $("status-message").textContent = statusLabel(st) || T("status.request_with_us", "Your request is with us. Please keep this page open.");
      }
    }

    /* The single total: shown from the moment the booking exists. The
       card payment box opens with it; only after payment is the
       booking sent to drivers, so no payment step exists later. */
    if (b.total !== null && b.total !== undefined) {
      show($("total-box"));
      $("total-amount").textContent = money(b.total);
      $("pay-amount-label").textContent = money(b.total);
    } else {
      hide($("total-box"));
    }
    if (st === "awaiting_payment") {
      hide($("pay-open-btn"));
      show($("pay-panel"));
      initPayment();
    } else {
      hide($("pay-panel"));
      hide($("pay-open-btn"));
    }

    /* Live map: ONLY when the API says tracking is visible. */
    var tr = b.tracking || {};
    if (tr.visible && tr.lat !== null && tr.lat !== undefined && tr.lng !== null && tr.lng !== undefined) {
      show($("map-wrap"));
      renderMap(Number(tr.lat), Number(tr.lng), b);
    } else {
      hide($("map-wrap"));
    }

    /* Thank-you once the ride is paid for (payment confirms the
       booking; the chauffeur is assigned after payment). */
    if (state.paid || st === "offered" || st === "accepted" || st === "en_route" || st === "arrived" || st === "started" || st === "on_trip" || st === "in_progress" || st === "completed") {
      showThankYou(b);
    }
    if (b.invoice) {
      show($("invoice-panel"));
      var invTotal = (b.invoice.total !== null && b.invoice.total !== undefined) ? b.invoice.total : b.total;
      $("invoice-total").textContent = money(invTotal);
      if (b.invoice.waiting_charge) {
        show($("invoice-waiting-row"));
        $("invoice-waiting").textContent = money(b.invoice.waiting_charge);
      } else {
        hide($("invoice-waiting-row"));
      }
      if (b.invoice.extra_distance_charge) {
        show($("invoice-extra-row"));
        $("invoice-extra").textContent = money(b.invoice.extra_distance_charge);
      } else {
        hide($("invoice-extra-row"));
      }
      $("invoice-grand").textContent = money(invTotal);
    }

    if (st === "cancelled" || st === "canceled") {
      hide($("status-actions"));
      hide($("pay-panel"));
      hide($("pay-open-btn"));
      hide($("total-box"));
      $("status-heading").textContent = T("status.booking_cancelled", "Booking cancelled");
      $("status-message").textContent = T("status.cancelled", "This booking was cancelled.");
      show($("status-finding"));
    }
    if (st === "completed") {
      hide($("status-actions"));
      hide($("pay-panel"));
    }
  }

  /* ---------- In-app chat with the chauffeur (text only) ---------- */
  /* Opens once a driver has accepted; messages carry text only and
     the customer sees no prices anywhere. The
     chat rides on the same polling loop as the booking status. */
  var CHAT_OPEN_STATUSES = ["accepted", "en_route", "arrived", "in_progress"];
  function chatOpenFor(b) {
    return !!(b && b.driver && b.driver.name && CHAT_OPEN_STATUSES.indexOf(b.status || "") !== -1);
  }
  /* Declared chat language: one picker, plain labels, default
     English. The server translates each message ONCE at send time
     into the other side's picked language and stores it; reads
     never translate. Same codes/labels as the driver picker and
     translation.CHAT_LANGUAGES — keep all three in step. */
  var CHAT_LANGUAGES = ["en", "ur-Latn", "es", "fr", "ar", "hi", "bn", "pt"];
  var CHAT_LANG_KEY = "noel-chat-language";
  function validChatLanguage(v) {
    return CHAT_LANGUAGES.indexOf(v) !== -1 ? v : "en";
  }
  function initChatLanguage(b) {
    if (state.chatLangInitFor === state.bookingId) return;
    state.chatLangInitFor = state.bookingId;
    var saved = null;
    try { saved = window.localStorage.getItem(CHAT_LANG_KEY); } catch (e) { /* private mode */ }
    state.chatLanguage = validChatLanguage(saved || (b && b.chat_language) || "en");
    var sel = $("ride-chat-language");
    if (sel) sel.value = state.chatLanguage;
  }
  function saveChatLanguage() {
    var sel = $("ride-chat-language");
    if (!sel) return;
    state.chatLanguage = validChatLanguage(sel.value);
    try { window.localStorage.setItem(CHAT_LANG_KEY, state.chatLanguage); } catch (e) { /* private mode */ }
    /* Persist for this booking so the chauffeur's replies are
       translated into the picked language. Failures are silent:
       the picker value still travels with every send and poll. */
    if (state.bookingId && state.bookingPhone) {
      fetch("/api/bookings/" + encodeURIComponent(state.bookingId) + "/chat-language", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone: state.bookingPhone, language: state.chatLanguage })
      }).catch(function () { /* keep chatting; language rides along anyway */ });
    }
    state.lastChatSig = "";
    loadChatIfOpen(state.booking);
  }
  function loadChatIfOpen(b) {
    if (!chatOpenFor(b) || !state.bookingId || !state.bookingPhone) {
      hide($("chat-panel"));
      return;
    }
    show($("chat-panel"));
    initChatLanguage(b);
    fetch("/api/bookings/" + encodeURIComponent(state.bookingId) + "/messages?phone=" +
          encodeURIComponent(state.bookingPhone) + "&language=" +
          encodeURIComponent(state.chatLanguage))
      .then(function (r) { return r.json(); })
      .then(function (j) { renderChat(j.messages || []); })
      .catch(function () { /* keep the current messages on a failed check */ });
  }
  function renderChat(messages) {
    var sig = messages.map(function (m) { return m.id + ":" + (m.text || "").length + ":" + (m.translated ? "1" : "0"); }).join("|");
    if (sig === state.lastChatSig) return;
    state.lastChatSig = sig;
    var box = $("chat-messages");
    box.innerHTML = "";
    if (!messages.length) {
      box.innerHTML = '<p class="chat-empty">' + esc(T("status.chat_empty", "No messages yet. Your chauffeur can read your messages here.")) + '</p>';
      return;
    }
    messages.forEach(function (m) {
      var div = document.createElement("div");
      var mine = m.sender === "customer";
      div.className = "chat-msg " + (mine ? "mine" : "theirs");
      div.innerHTML = '<span class="who">' + (mine ? T("status.you", "You") : T("status.chauffeur_word", "Chauffeur")) + "</span>" +
        '<span class="txt">' + esc(m.text) + "</span>";
      box.appendChild(div);
    });
    box.scrollTop = box.scrollHeight;
  }
  function sendChat() {
    if (!state.bookingId || !state.bookingPhone) return;
    var input = $("chat-input");
    var text = input.value.trim();
    if (!text) return;
    var btn = $("chat-send");
    btn.disabled = true;
    fetch("/api/bookings/" + encodeURIComponent(state.bookingId) + "/messages", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ phone: state.bookingPhone, text: text, language: state.chatLanguage })
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        btn.disabled = false;
        if (res.ok) {
          input.value = "";
          loadChatIfOpen(state.booking);
        }
      })
      .catch(function () { btn.disabled = false; });
  }
  $("chat-send").addEventListener("click", sendChat);
  $("chat-input").addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); sendChat(); }
  });
  var rideChatLang = $("ride-chat-language");
  if (rideChatLang) rideChatLang.addEventListener("change", saveChatLanguage);

  function showThankYou(b) {
    show($("thankyou-block"));
    $("thankyou-summary").textContent =
      "Ride confirmed: " + summaryText(b) + ".";
    /* Test-mode payments say so on the booked view — never presented
       as a real charge. */
    var testNote = $("thankyou-test-note");
    if (testNote) {
      if (state.testModePaid) show(testNote); else hide(testNote);
    }
    if (b.ride_type === "one_way") { show($("return-trip-btn")); } else { hide($("return-trip-btn")); }
  }

  /* ---------- Referral link prefill (no visible referral UI) ---------- */
  /* The visible referral UI was removed (owner decision 2026-11-21),
     but already-shared referral links keep working: the shareable
     link carries the same code the booking form accepts:
     https://noelchauffer.com/?ref=CODE (built from the current
     origin so it works on every host). The CUSTOMER shares the link
     himself (WhatsApp, message, etc.) — the system sends nothing to
     friends. A friend arriving via a referral link gets the code
     prefilled — no typing needed. No validation here: the booking
     endpoint rejects unknown codes as usual, so a bad link can never
     break the page. The 5% first-ride discount for the new customer
     still applies server-side. */
  (function prefillReferralFromUrl() {
    var ref = (new URLSearchParams(window.location.search).get("ref") || "").trim();
    if (!ref) return;
    var field = $("bk-referral");
    if (field && !field.value) field.value = ref;
  })();

  /* ---------- Payment: test mode or Stripe.js, decided by the server ---------- */
  /* The owner's merchant Stripe account is DISABLED (charges and
     payouts off, rejected.fraud), so live card payments CANNOT
     activate until he resolves that with Stripe. Until then the
     site keeps working in TEST MODE: GET /api/stripe/publishable-key
     returns configured=false + test_mode=true, and the OLD raw-card
     form is shown with its TEST MODE label; the server fakes the
     authorization exactly as before and the booking proceeds to
     drivers. When configured=true (keys added — test keys work,
     live keys are blocked by the disabled account), the Stripe.js
     flow below is used instead and raw card fields are NEVER sent.
     If the server reports neither (configured=false, no test_mode),
     card payment is unavailable: the not-set-up message shows and
     Pay stays disabled. No fake success is ever claimed as real. */
  var STRIPE_NOT_CONFIGURED = "Card payments are not set up yet. Please try again later.";
  var stripeJsPromise = null;
  function loadStripeJs() {
    if (window.Stripe) return Promise.resolve();
    if (stripeJsPromise) return stripeJsPromise;
    stripeJsPromise = new Promise(function (resolve, reject) {
      var s = document.createElement("script");
      s.src = "https://js.stripe.com/v3";
      s.async = true;
      s.onload = function () { resolve(); };
      s.onerror = function () { reject(new Error("Stripe.js failed to load")); };
      document.head.appendChild(s);
    });
    return stripeJsPromise;
  }

  var squareJsPromise = null;
  function loadSquareJs(url) {
    if (window.Square) return Promise.resolve();
    if (squareJsPromise) return squareJsPromise;
    squareJsPromise = new Promise(function (resolve, reject) {
      var s = document.createElement("script");
      s.src = url;
      s.async = true;
      s.onload = function () { resolve(); };
      s.onerror = function () { reject(new Error("Square SDK failed to load")); };
      document.head.appendChild(s);
    });
    return squareJsPromise;
  }

  /* Fetch the publishable key, then show the right payment form.
     Runs at most once per booking; renderBooking calls it on every
     poll, so the guard below is what keeps it cheap. */
  function initPayment() {
    if (!state.bookingId || state.payInitForBooking === state.bookingId) return;
    state.payInitForBooking = state.bookingId;
    var err = $("pay-error");
    var unavailable = $("pay-unavailable");
    var loading = $("pay-loading");
    var submit = $("pay-submit");
    err.textContent = "";
    hide(unavailable);
    hide($("pay-test-mode"));
    hide($("pay-stripe-mode"));
    $("pay-saved-list").innerHTML = "";
    show(loading);
    submit.disabled = true;
    fetch("/api/payments/config")
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok, j: j }; });
      })
      .then(function (res) {
        if (!res.ok) throw new Error("publishable key request failed");
        if (res.j && res.j.provider === "square" && res.j.configured === true) {
          state.payMode = "square";
          state.squareConfig = res.j;
          return loadSquareJs(res.j.sdk_url).then(function () { return "square"; });
        }
        if (res.j && res.j.configured === true && res.j.publishable_key) {
          state.payMode = "stripe";
          return loadStripeJs().then(function () { return res.j.publishable_key; });
        }
        if (res.j && res.j.configured === false && res.j.test_mode === true) {
          /* Test mode: the old raw-card form, with its TEST MODE
             label. The server fakes the authorization. */
          state.payMode = "test";
          hide(loading);
          show($("pay-test-mode"));
          submit.disabled = false;
          return null;
        }
        state.payMode = false;
        hide(loading);
        show(unavailable);
        unavailable.textContent = STRIPE_NOT_CONFIGURED;
        submit.disabled = true;
        return null;
      })
      .then(function (pk) {
        if (!pk) return;
        if (pk === "square") {
          if (!window.Square) {
            hide(loading);
            err.textContent = T("status.pay_start_failed", "Could not start the secure payment form. Please try again.");
            return;
          }
          var cfg = state.squareConfig || {};
          state.squarePayments = window.Square.payments(cfg.application_id, cfg.location_id);
          return state.squarePayments.card().then(function (card) {
            state.squareCard = card;
            return card.attach("#pay-card-element");
          }).then(function () {
            hide(loading);
            show($("pay-stripe-mode"));
            /* Apple Pay (Square Web Payments SDK): shown only when
               the device/browser supports it. Token goes through
               the same /pay hold flow as card. */
            try {
              var total = (state.booking && state.booking.total) || "0.00";
              var req = state.squarePayments.paymentRequest({
                countryCode: "US", currencyCode: "USD",
                total: { amount: String(Number(total).toFixed(2)), label: "Noel Chauffer" }
              });
              state.squarePayments.applePay(req).then(function (applePay) {
                show($("pay-apple-pay-wrap"));
                document.getElementById("pay-apple-pay-wrap").addEventListener("click", function (event) {
                  event.preventDefault();
                    applePay.tokenize().then(function (result) {
                      if (result.status !== "OK") {
                        err.textContent = (result.errors && result.errors[0] && result.errors[0].message) || "Apple Pay could not be completed.";
                        return;
                      }
                      postPay({ source_id: result.token, save_card: false })
                        .then(function (res) { return handlePayResponse(res, false); });
                    });
                  });
              }).catch(function () { hide($("pay-apple-pay-wrap")); });
              /* Google Pay (Square Web Payments SDK, owner
                 2026-12-14): web only — iOS app uses Apple Pay.
                 Shown only when browser/account supports it; token
                 goes through the same /pay hold flow as card. */
              var gReq = state.squarePayments.paymentRequest({
                countryCode: "US", currencyCode: "USD",
                total: { amount: String(Number(total).toFixed(2)), label: "Noel Chauffer" }
              });
              state.squarePayments.googlePay(gReq).then(function (googlePay) {
                show($("pay-google-pay-wrap"));
                return googlePay.attach("#pay-google-pay", { buttonColor: "black", buttonType: "short", buttonSizeMode: "fill", buttonRadius: 8 }).then(function () {
                  document.getElementById("pay-google-pay-wrap").addEventListener("click", function (event) {
                    event.preventDefault();
                    googlePay.tokenize().then(function (result) {
                      if (result.status !== "OK") {
                        err.textContent = (result.errors && result.errors[0] && result.errors[0].message) || "Google Pay could not be completed.";
                        return;
                      }
                      postPay({ source_id: result.token, save_card: false })
                        .then(function (res) { return handlePayResponse(res, false); });
                    });
                  });
                });
              }).catch(function () { hide($("pay-google-pay-wrap")); });
            } catch (e) { hide($("pay-apple-pay-wrap")); hide($("pay-google-pay-wrap")); }
            show($("pay-save-card-row"));
            submit.disabled = false;
            loadSavedCards();
          });
        }
        if (!state.stripe) {
          try { state.stripe = window.Stripe(pk); } catch (e) { state.stripe = null; }
        }
        if (!state.stripe) {
          hide(loading);
          err.textContent = T("status.pay_start_failed", "Could not start the secure payment form. Please try again.");
          return;
        }
        if (!state.cardElement) {
          var elements = state.stripe.elements();
          state.cardElement = elements.create("card", {
            style: {
              base: {
                color: "#161617",
                fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
                fontSize: "16px",
                "::placeholder": { color: "#8a8a8a" }
              },
              invalid: { color: "#a83232" }
            }
          });
          state.cardElement.mount("#pay-card-element");
          state.cardElement.on("change", function (ev) {
            if (ev.error) err.textContent = ev.error.message;
          });
        } else {
          state.cardElement.clear();
        }
        hide(loading);
        show($("pay-stripe-mode"));
        show($("pay-save-card-row"));
        submit.disabled = false;
        loadSavedCards();
      })
      .catch(function () {
        if (state.payMode === false) return; /* not-set-up message already shown */
        hide(loading);
        err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
        submit.disabled = true;
      });
  }

  function savedCardLabel(c) {
    var brand = c.brand ? String(c.brand).charAt(0).toUpperCase() + String(c.brand).slice(1) : "Card";
    var exp = (c.exp_month && c.exp_year) ? " · Expires " + String(c.exp_month).padStart(2, "0") + "/" + c.exp_year : "";
    return brand + " •••• " + (c.last4 || "••••") + exp;
  }
  /* Which saved card (if any) the customer picked; null = a new card. */
  function selectedSavedCardId() {
    var checked = document.querySelector('input[name="pay-saved-card"]:checked');
    if (!checked || checked.value === "new") return null;
    return checked.value;
  }
  function updatePayMethodVisibility() {
    if (selectedSavedCardId()) {
      hide($("pay-new-card-field"));
      hide($("pay-save-card-row"));
    } else {
      show($("pay-new-card-field"));
      show($("pay-save-card-row"));
    }
  }
  /* Saved cards for this booking's phone, listed ABOVE the Card
     Element. "Use a different card" is the default, so a saved card
     is only ever charged when the customer picks it. Only brand /
     last4 / expiry are ever shown — no full card details exist here. */
  function loadSavedCards() {
    var box = $("pay-saved-cards");
    var list = $("pay-saved-list");
    if (!state.bookingPhone) { hide(box); return; }
    fetch("/api/customers/cards?phone=" + encodeURIComponent(state.bookingPhone))
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function (j) {
        var cards = (j && Array.isArray(j.cards)) ? j.cards : [];
        state.savedCards = cards;
        list.innerHTML = "";
        if (!cards.length) { hide(box); return; }
        show(box);
        cards.forEach(function (c) {
          var label = document.createElement("label");
          label.className = "saved-card-option";
          var radio = document.createElement("input");
          radio.type = "radio";
          radio.name = "pay-saved-card";
          radio.value = String(c.id);
          radio.addEventListener("change", updatePayMethodVisibility);
          label.appendChild(radio);
          label.appendChild(document.createTextNode(savedCardLabel(c)));
          var remove = document.createElement("button");
          remove.type = "button";
          remove.className = "remove-saved-card";
          remove.textContent = T("status.remove", "Remove");
          remove.addEventListener("click", function (e) {
            e.preventDefault();
            e.stopPropagation();
            if (!window.confirm(T("status.remove_card_confirm", "Remove this saved card?"))) return;
            fetch("/api/customers/cards/" + encodeURIComponent(c.id) + "?phone=" +
                  encodeURIComponent(state.bookingPhone), { method: "DELETE" })
              .then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (jj) { return { ok: r.ok, j: jj }; });
              })
              .then(function (res) {
                if (!res.ok) {
                  $("pay-error").textContent = (res.j && (res.j.error || res.j.message)) || T("status.remove_card_failed", "That card could not be removed.");
                  return;
                }
                loadSavedCards();
              })
              .catch(function () {
                $("pay-error").textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
              });
          });
          label.appendChild(remove);
          list.appendChild(label);
        });
        var fresh = document.createElement("label");
        fresh.className = "saved-card-option";
        var freshRadio = document.createElement("input");
        freshRadio.type = "radio";
        freshRadio.name = "pay-saved-card";
        freshRadio.value = "new";
        freshRadio.checked = true;
        freshRadio.addEventListener("change", updatePayMethodVisibility);
        fresh.appendChild(freshRadio);
        fresh.appendChild(document.createTextNode("Use a different card"));
        list.appendChild(fresh);
        updatePayMethodVisibility();
      })
      .catch(function () { hide(box); });
  }

  /* One pay attempt against the server. `alreadyConfirmed` stops a
     second needs_action round-trip from looping forever. */
  function handlePayResponse(res, alreadyConfirmed) {
    var btn = $("pay-submit");
    var err = $("pay-error");
    if (res.j && res.j.needs_action && res.j.client_secret && !alreadyConfirmed) {
      if (!res.j.payment_intent_id) {
        btn.disabled = false;
        btn.textContent = T("status.pay", "Pay");
        err.textContent = T("status.pay_confirm_missing", "Payment needs confirmation, but no confirmation was provided. Please try again.");
        return Promise.resolve();
      }
      btn.textContent = T("status.confirming", "Confirming…");
      return state.stripe.confirmCardPayment(res.j.client_secret)
        .then(function (result) {
          if (result.error) {
            btn.disabled = false;
            btn.textContent = T("status.pay", "Pay");
            err.textContent = result.error.message || T("status.card_confirm_failed", "Your card could not be confirmed. Please try again.");
            return;
          }
          btn.textContent = T("status.processing", "Processing…");
          return fetch("/api/bookings/" + encodeURIComponent(state.bookingId) + "/pay/confirm", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ payment_intent_id: res.j.payment_intent_id })
          })
            .then(function (r) {
              return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok, j: j }; });
            })
            .then(function (res2) { return handlePayResponse(res2, true); })
            .catch(function () {
              btn.disabled = false;
              btn.textContent = T("status.pay", "Pay");
              err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
            });
        })
        .catch(function () {
          btn.disabled = false;
          btn.textContent = T("status.pay", "Pay");
          err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
        });
    }
    btn.disabled = false;
    btn.textContent = T("status.pay", "Pay");
    if (!res.ok || !res.j || !res.j.payment) {
      /* Decline / Stripe error: the server's message, verbatim. The
         booking stays awaiting_payment and is never sent to drivers. */
      err.textContent = (res.j && (res.j.error || res.j.message)) || T("status.pay_failed", "Payment could not be completed. Please try again.");
      return Promise.resolve();
    }
    state.paid = true;
    /* The /pay response carries test_mode:true in test mode (or
       payment.test) — the booked view then says so, never passing
       a faked authorization off as a real charge. */
    state.testModePaid = !!(res.j.test_mode || (res.j.payment && res.j.payment.test));
    hide($("pay-panel"));
    hide($("pay-open-btn"));
    if (res.j.booking && res.j.booking.status) {
      state.booking = Object.assign({}, state.booking, res.j.booking);
    }
    showThankYou(state.booking || {});
    $("thankyou-block").scrollIntoView({ behavior: "smooth", block: "center" });
    pollOnce();
    return Promise.resolve();
  }

  function postPay(body) {
    return fetch("/api/bookings/" + encodeURIComponent(state.bookingId) + "/pay", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok, j: j }; });
      });
  }

  var payOpenBtn = $("pay-open-btn");
  if (payOpenBtn) payOpenBtn.addEventListener("click", function () {
    show($("pay-panel"));
    $("pay-panel").scrollIntoView({ behavior: "smooth", block: "center" });
    initPayment();
  });

  /* Test mode: the old raw-card submit, exactly as before. Only used
     while the server reports test_mode=true (no Stripe keys
     configured). The server fakes the authorization; the booked view
     says "Test mode — no real charge". */
  function submitTestPayment() {
    var err = $("pay-error");
    var payload = {
      card_number: $("pay-number").value.replace(/[\s-]/g, ""),
      card_exp: $("pay-exp").value.trim(),
      card_cvc: $("pay-cvc").value.trim(),
      card_name: $("pay-name").value.trim()
    };
    if (!payload.card_number || !payload.card_exp || !payload.card_cvc || !payload.card_name) {
      err.textContent = T("status.fill_card_fields", "Please fill in all card fields.");
      return;
    }
    var btn = $("pay-submit");
    btn.disabled = true;
    btn.textContent = T("status.processing_test", "Processing (test mode)…");
    postPay(payload)
      .then(function (res) { return handlePayResponse(res, false); })
      .catch(function () {
        btn.disabled = false;
        btn.textContent = T("status.pay", "Pay");
        err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
      });
  }

  $("pay-form").addEventListener("submit", function (e) {
    e.preventDefault();
    if (!state.bookingId) return;
    var err = $("pay-error");
    err.textContent = "";
    if (state.payMode === false) {
      show($("pay-unavailable"));
      return;
    }
    if (state.payMode === "test") {
      submitTestPayment();
      return;
    }
    if (state.payMode === "square") {
      if (!state.squareCard) {
        err.textContent = T("status.pay_loading_wait", "The secure payment form is still loading. Please wait a moment and try again.");
        return;
      }
      var sbtn = $("pay-submit");
      sbtn.disabled = true;
      sbtn.textContent = T("status.processing", "Processing…");
      var sSavedId = selectedSavedCardId();
      if (sSavedId) {
        postPay({ saved_card_id: parseInt(sSavedId, 10) })
          .then(function (res) { return handlePayResponse(res, false); })
          .catch(function () {
            sbtn.disabled = false;
            sbtn.textContent = T("status.pay", "Pay");
            err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
          });
        return;
      }
      state.squareCard.tokenize().then(function (result) {
        if (result.status !== "OK") {
          sbtn.disabled = false;
          sbtn.textContent = T("status.pay", "Pay");
          err.textContent = (result.errors && result.errors[0] && result.errors[0].message) ||
            T("status.check_card", "Please check your card details and try again.");
          return;
        }
        return postPay({
          source_id: result.token,
          save_card: $("pay-save-card").checked
        }).then(function (res) { return handlePayResponse(res, false); });
      }).catch(function () {
        sbtn.disabled = false;
        sbtn.textContent = T("status.pay", "Pay");
        err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
      });
      return;
    }
    if (state.payMode !== "stripe") {
      err.textContent = T("status.pay_loading_wait", "The secure payment form is still loading. Please wait a moment and try again.");
      return;
    }
    if (!state.stripe || !state.cardElement) {
      err.textContent = T("status.pay_loading_wait", "The secure payment form is still loading. Please wait a moment and try again.");
      return;
    }
    var btn = $("pay-submit");
    btn.disabled = true;
    btn.textContent = T("status.processing", "Processing…");
    var savedId = selectedSavedCardId();
    if (savedId) {
      /* A saved card: only its server-side id is sent — never any
         card details. */
      postPay({ saved_card_id: parseInt(savedId, 10) })
        .then(function (res) { return handlePayResponse(res, false); })
        .catch(function () {
          btn.disabled = false;
          btn.textContent = T("status.pay", "Pay");
          err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
        });
      return;
    }
    /* A new card: Stripe.js turns the Card Element into a
       PaymentMethod id in the browser. Only that id (pm_...) is
       sent to the server — never the card number, expiry or CVC. */
    state.stripe.createPaymentMethod({
      type: "card",
      card: state.cardElement,
      billing_details: { name: (state.booking && state.booking.customer_name) || undefined }
    })
      .then(function (result) {
        if (result.error) {
          btn.disabled = false;
          btn.textContent = T("status.pay", "Pay");
          err.textContent = result.error.message || T("status.check_card", "Please check your card details and try again.");
          return;
        }
        return postPay({
          payment_method_id: result.paymentMethod.id,
          save_card: $("pay-save-card").checked
        })
          .then(function (res) { return handlePayResponse(res, false); })
          .catch(function () {
            btn.disabled = false;
            btn.textContent = T("status.pay", "Pay");
            err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
          });
      })
      .catch(function () {
        btn.disabled = false;
        btn.textContent = T("status.pay", "Pay");
        err.textContent = T("status.reach_payment", "Could not reach the payment service. Please try again.");
      });
  });

  /* ---------- Cancel ---------- */
  $("cancel-booking-btn").addEventListener("click", function () {
    if (!state.bookingId) return;
    if (!window.confirm(T("status.cancel_confirm", "Cancel this booking? The cancellation rules on this page apply."))) return;
    fetch("/api/bookings/" + encodeURIComponent(state.bookingId) + "/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ phone: state.bookingPhone })
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        var line = $("cancel-result");
        show(line);
        if (!res.ok) {
          line.textContent = (res.j && (res.j.error || res.j.message)) || T("status.cancel_failed", "Cancellation could not be completed.");
          return;
        }
        stopPolling();
        /* The API returns booleans: refund / charge_kept, not amounts. */
        var bits = ["Booking cancelled."];
        if (res.j.refund) bits.push("Your payment will be refunded.");
        if (res.j.charge_kept) bits.push("The full price applies under the cancellation rules.");
        line.textContent = bits.join(" ");
        hide($("status-actions"));
        hide($("pay-panel"));
        hide($("total-box"));
        hide($("thankyou-block"));
        show($("status-finding"));
        $("status-message").textContent = T("status.cancelled", "This booking was cancelled.");
        /* No ride is live any more: the form returns, fresh and
           empty, so the customer can book again without the old
           ride's values — and the submit guard no longer blocks it. */
        state.bookingId = null;
        state.booking = null;
        state.paid = false;
        clearBookingForm();
        show($("booking-card"));
      })
      .catch(function () {
        var line = $("cancel-result");
        show(line);
        line.textContent = T("status.reach_booking", "Could not reach the booking service. Please try again.");
      });
  });

  /* ---------- Return trip / new booking ---------- */
  $("return-trip-btn").addEventListener("click", function () {
    var b = state.booking;
    if (!b) return;
    /* Round-trip pair (owner order 2026-12-11): the return leg was
       already booked with the outward ride — open it so the
       customer pays for the return leg next. */
    var pairedId = state.returnBookingId || b.return_booking_id;
    if (pairedId && pairedId !== b.id) {
      var phone = state.bookingPhone;
      state.returnBookingId = null;
      fetch("/api/bookings/" + encodeURIComponent(pairedId))
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j && j.booking) startTracking(j.booking, phone);
        })
        .catch(function () { /* ignore */ });
      return;
    }
    stopPolling();
    hide($("status-card"));
    hide($("thankyou-block"));
    hide($("invoice-panel"));
    show($("booking-card"));
    tabs.forEach(function (t) {
      var active = t.getAttribute("data-ride-type") === "one_way";
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", active ? "true" : "false");
    });
    state.rideType = "one_way";
    state.isReturnTrip = true;
    show($("field-dropoff"));
    hide($("field-hours"));
    show($("field-contact"));
    hide($("field-return"));
    $("bk-pickup").value = b.dropoff || "";
    $("bk-dropoff").value = b.pickup || "";
    $("bk-date").value = "";
    $("bk-time").value = "";
    $("bk-referral").value = "";
    /* The swapped addresses keep their picked suggestions (with
       coordinates), so the must-pick rule still passes — the
       customer only re-picks if the page was reloaded since the
       first booking. The flight field follows the swapped places. */
    var prevPickup = state.pickupPlace;
    var prevDropoff = state.dropoffPlace;
    clearBookingPlaces();
    state.pickupPlace = prevDropoff;
    state.dropoffPlace = prevPickup;
    state.dateIso = "";
    state.timeValue = "";
    $("bk-flight").value = "";
    updateFlightField();
    state.bookingId = null;
    state.booking = null;
    state.paid = false;
    $("booking-card").scrollIntoView({ behavior: "smooth", block: "start" });
    $("bk-date").focus();
  });

  /* ---------- Book another ride: the SEPARATE option ---------- */
  /* The only way back to the booking form once a ride exists (the
     return-trip button is the other, for the ride home). It opens a
     FRESH EMPTY form — the previous ride's values are cleared, so
     tapping "View options" can only ever create a new booking. */
  $("new-booking-btn").addEventListener("click", function () {
    stopPolling();
    hide($("status-card"));
    hide($("thankyou-block"));
    hide($("invoice-panel"));
    state.bookingId = null;
    state.booking = null;
    state.paid = false;
    clearBookingForm();
    show($("booking-card"));
    $("booking-card").scrollIntoView({ behavior: "smooth", block: "start" });
    $("bk-date").focus();
  });

  /* ---------- Live map (Leaflet, with text fallback) ---------- */
  function renderMap(lat, lng, booking) {
    var fallback = $("map-fallback");
    var mapEl = $("map");
    if (typeof window.L === "undefined") {
      mapEl.classList.add("hidden");
      show(fallback);
      fallback.textContent = T("status.map_unavailable", "Live map is unavailable right now. Your chauffeur is on the way to {place}.", { place: booking.pickup || T("status.your_pickup_point", "your pickup point") });
      return;
    }
    hide(fallback);
    mapEl.classList.remove("hidden");
    if (!state.mapReady) {
      /* USA-only map (owner order 2026-11-21): maxBounds keeps the
         view inside the USA (continental US + Alaska + Hawaii), so
         the user cannot pan away to France or anywhere else abroad.
         The initial view is still the chauffeur's position at
         zoom 14; tiles, markers and behaviour are unchanged. */
      state.map = window.L.map("map", {
        maxBounds: [[18.9, -171.8], [71.4, -66.9]],
        maxBoundsViscosity: 1.0
      }).setView([lat, lng], 14);
      /* Esri World Street Map tiles (free, no API key): CARTO's
         basemap now returns "API KEY REQUIRED" placeholder tiles, so
         the tracking map showed the pin on a blank grid. Esri tiles
         need no key and render streets/labels. Note tile order z/y/x. */
      window.L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}", {
        maxZoom: 19,
        attribution: "Tiles \u00a9 Esri \u2014 Esri, DeLorme, NAVTEQ"
      }).addTo(state.map);
      state.marker = window.L.marker([lat, lng]).addTo(state.map);
      state.marker.bindPopup("Your chauffeur").openPopup();
      state.mapReady = true;
    } else {
      state.marker.setLatLng([lat, lng]);
      state.map.panTo([lat, lng]);
    }
    setTimeout(function () { if (state.map) state.map.invalidateSize(); }, 150);
  }


  /* ---------- Chat widget (scripted answers only) ---------- */
  /* The support widget is a SEPARATE chat from the ride chat above:
     it is available always, with no booking and no trip. Its element
     IDs are prefixed support-chat-* so they can never collide with
     the ride chat's chat-panel/chat-messages/chat-input IDs — the
     duplicate IDs were why tapping "Chat with us" looked dead:
     getElementById returned the ride-chat elements and the floating
     panel never opened. */
  var chatPanel = $("support-chat-panel");
  var chatMessages = $("support-chat-messages");
  var chatOpened = false;
  /* Talk to Support (owner order 2026-12-22): customer support only,
     in place of the old floating buttons. Driver support is separate. */
  var supportAudience = "customer";
  var supportSpeak = false;
  function speakReply(text) {
    if (!supportSpeak || !("speechSynthesis" in window)) return;
    try {
      window.speechSynthesis.cancel();
      var u = new SpeechSynthesisUtterance(text);
      u.lang = "en-US"; u.rate = 1;
      var voices = window.speechSynthesis.getVoices() || [];
      for (var i = 0; i < voices.length; i++) {
        if (/en[-_]US/i.test(voices[i].lang)) { u.voice = voices[i]; break; }
      }
      window.speechSynthesis.speak(u);
      if (window.speechSynthesis.paused) window.speechSynthesis.resume();
    } catch (e) { /* voice is optional */ }
  }

  /* Support thread (owner 2026-12-23): Clara answers first, owner
     can reply in the same thread; browser keeps the thread key and
     polls for owner replies while the panel is open. */
  var seenOwnerMsgIds = {};
  function supportThreadKey() {
    try { return localStorage.getItem("noel-support-thread") || ""; }
    catch (e) { return ""; }
  }
  function pollOwnerReplies() {
    var key = supportThreadKey();
    if (!key || chatPanel.classList.contains("hidden")) return;
    fetch("/api/support-chat/thread/" + encodeURIComponent(key))
      .then(function (r) { return r.json(); })
      .then(function (j) {
        (j.messages || []).forEach(function (m) {
          if (m.sender === "owner" && !seenOwnerMsgIds[m.id]) {
            seenOwnerMsgIds[m.id] = true;
            addMsg("bot", m.text);
          }
        });
      }).catch(function () {});
  }
  setInterval(pollOwnerReplies, 8000);

  function openChat() {
    show(chatPanel);
    chatOpened = true; /* Clara stays silent until customer writes (owner 2026-12-22) */
    $("support-chat-input").focus();
    pollOwnerReplies();
  }
  function closeChat() { hide(chatPanel); }
  function addMsg(who, text) {
    var div = document.createElement("div");
    div.className = "msg " + who;
    div.textContent = text;
    chatMessages.appendChild(div);
    chatMessages.scrollTop = chatMessages.scrollHeight;
    if (who === "bot") speakReply(text);
  }
  function answer(text) {
    var t = text.toLowerCase();
    var has = function () {
      for (var i = 0; i < arguments.length; i++) {
        if (t.indexOf(arguments[i]) !== -1) return true;
      }
      return false;
    };
    if (supportAudience === "driver") {
      if (has("base")) {
        return "Thanks for asking. I have passed your question to the support team and they will get back to you.";
      }
      if (has("earn", "salary", "income", "per week", "how much")) {
        return "You can make $2,500 per week. Jobs are offered to nearby drivers and the first driver to accept gets the job.";
      }
      if (has("register", "sign up", "join", "apply")) {
        return "Register at noelchauffer.com/driver or in the driver app. After your documents and car are in, registration takes 24 hours, then you are complete and good to drive.";
      }
      if (has("document", "licence", "license", "tlc", "insurance", "inspection")) {
        return "Documents are photo-only — upload clear photos in the driver app or at noelchauffer.com/driver. In New York / Long Island you need your TLC documents, including FH-1 insurance.";
      }
      if (has("payout", "paid", "bank", "mercury", "money")) {
        return "Driver pay runs Monday to Sunday. Payout is due 14 days after the week starts and is sent automatically to your bank through the secure Mercury link.";
      }
      if (has("cancel", "block")) {
        return "Cancelling inside 2 hours of pickup for a fault reason means a 48-hour block. A genuine reason — breakdown, accident, medical or family emergency — means no block.";
      }
      return "I can answer about driver registration, documents, earnings, payout and cancelling a job. Anything about your own account, write it here and the owner will check it.";
    }
    if (has("service", "services", "offer")) {
      return "We do airport transfers to and from JFK, LaGuardia and Newark, point-to-point rides, round trips and by-the-hour hire. Where would you like to go?";
    }
    if (has("open", "24/7", "24 hours", "when are you")) {
      return "We are open 24 hours, every day. Would you like me to help you book a ride?";
    }
    if (has("paus")) {
      return T("chat.ans_paused", "No — bookings are open. Enter your pickup and drop-off in the booking form to see your fare.");
    }
    if (has("cancel", "refund")) {
      return T("chat.ans_cancel", "Cancellation is free if you cancel more than 1 hour before pickup. If you cancel 1 hour or less before pickup, the cancellation is not refundable.");
    }
    if (has("wait", "airport", "late", "delay")) {
      return T("chat.ans_wait", "Waiting is free for 60 minutes at airports and 15 minutes at other pickups. After that, waiting charges apply.");
    }
    if (has("price", "cost", "much", "total", "charge", "pay", "payment")) {
      return T("chat.ans_price", "Enter your pickup and drop-off in the booking form above, choose your experience, and you will see the total for each class before you pay.");
    }
    if (has("lost", "left", "forgot", "belonging", "item")) {
      return T("chat.ans_lost", "I am sorry to hear that. Please report it here as soon as you can, and within 7 days. The driver checks the car after every ride. Unclaimed items go to the police station after one week.");
    }
    if (has("problem", "complaint", "issue", "unhappy", "escalat", "manager", "owner")) {
      return T("chat.ans_problem", "I am sorry about that. I will escalate this to the owner, who will look into it personally. Please tell me your pickup date and time and what happened.");
    }
    if (has("driver", "chauffeur", "phone", "email", "detail", "contact")) {
      return T("chat.ans_driver", "As soon as your chauffeur accepts, you will see their name, phone number, car, colour and plate number on this page — and the same details are sent to your phone and email.");
    }
    if (has("car", "vehicle", "sedan", "suv", "type", "class")) {
      return T("chat.ans_car", "Our rides come in three classes — Business Class, Business SUV and First Class — recent high-end cars, clean, comfortable, and prepared for every ride, with phone chargers on board.");
    }
    if (has("return", "round trip", "back", "come back")) {
      return T("chat.ans_return", "For a return journey, simply book a second one-way ride. After you pay for your first ride, this page offers you a return booking with the addresses already swapped for you.");
    }
    if (has("hour", "hourly", "by the hour")) {
      return T("chat.ans_hourly", "Choose the “By the hour” tab in the booking form, pick a vehicle class and how many hours you need (minimum 2 hours). Your chauffeur stays with you for the hours you book, with 25 miles of travel included per hour.");
    }
    if (has("refer", "friend", "code")) {
      return T("chat.ans_refer", "If a friend referred you, open their referral link — it takes you to the booking form with their code already filled in, and your first booking gets 5% off.");
    }
    if (has("book", "reserve", "ride", "pickup", "how")) {
      return T("chat.ans_book", "Enter your pickup and drop-off, date and time in the booking form above, choose your experience, and pay by card — your chauffeur is assigned right after payment.");
    }
    if (has("hello", "hi", "hey", "salam")) {
      return T("chat.ans_hello", "Hi there, welcome to Noel Chauffer. How can I help you today?");
    }
    if (has("human", "person", "agent", "support", "help")) {
      return T("chat.ans_human", "I am here with you. Tell me what you need, and I will help you right now.");
    }
    return T("chat.ans_default", "I am happy to help. Are you booking a ride, or is it about a ride you already booked?");
  }
  /* Complete front desk (owner order 2026-12-22): Clara Reed
     books the ride for real (creates the booking, NC number,
     then the class/payment step), cancels/changes by NC + phone,
     and answers every other intent. A NEW intent always wins
     over an in-progress capture — saying "I want to cancel my
     booking" mid-booking must never be eaten as a phone number. */
  var BOOKING_STEPS = [
    ["name", "Lovely. May I have your full name?"],
    ["phone", "Thank you. What is the best phone number for your chauffeur?"],
    ["email", "And your email for the booking confirmation?"],
    ["pickup", "Perfect. Where should we pick you up?"],
    ["dropoff", "Got it. And where are you going?"],
    ["date", "What date is the ride? (for example 12/25/2026)"],
    ["time", "What time should the chauffeur arrive? (for example 5:00 PM)"],
    ["passengers", "How many passengers?"],
    ["bags", "How many bags?"],
    ["flight", "If it is an airport pickup, what is your flight number? Type skip if not."],
    ["pickup_type", "Last one — for an airport pickup, should your chauffeur meet you inside the terminal with a name board, or outside at the curb? Type inside or curbside. Type skip if it is not an airport pickup."]
  ];
  var bookingCapture = null;
  var claraGreeted = false;
  var actionCapture = null; /* {type: cancel|change, step, data} */
  function parseDateInput(q) {
    var m = q.trim().match(/^(\d{1,2})[\/\-](\d{1,2})[\/\-](\d{4})$/);
    if (m) return m[3] + "-" + ("0" + m[1]).slice(-2) + "-" + ("0" + m[2]).slice(-2);
    if (/^\d{4}-\d{2}-\d{2}$/.test(q.trim())) return q.trim();
    return null;
  }
  function parseTimeInput(q) {
    var m = q.trim().match(/^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$/i);
    if (!m) return null;
    var h = parseInt(m[1], 10), min = m[2] ? parseInt(m[2], 10) : 0;
    if (m[3]) {
      if (/pm/i.test(m[3]) && h < 12) h += 12;
      if (/am/i.test(m[3]) && h === 12) h = 0;
    }
    if (h > 23 || min > 59) return null;
    return ("0" + h).slice(-2) + ":" + ("0" + min).slice(-2);
  }
  function startBookingCapture() {
    actionCapture = null;
    bookingCapture = { step: 0, data: {} };
    addMsg("bot", "Of course, I will book that for you. " + BOOKING_STEPS[0][1]);
  }
  function finishBookingCapture() {
    var d = bookingCapture.data;
    if (/^skip$/i.test(d.flight || "")) d.flight = "";
    var pt = String(d.pickup_type || "").toLowerCase();
    d.pickupType = pt.indexOf("inside") !== -1 ? "inside"
      : (pt.indexOf("curb") !== -1 ? "curbside" : null);
    addMsg("bot", "One moment, I am creating your booking…");
    fetch("/api/bookings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        pickup: d.pickup, dropoff: d.dropoff, date: d.isoDate, time: d.isoTime,
        ride_type: "one_way", customer_name: d.name, phone: d.phone,
        email: d.email, passengers: parseInt(d.passengers, 10) || 1,
        flight_number: d.flight || null,
        pickup_type: d.pickupType
      })
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (!res.ok || !res.j.booking) {
          var msg = (res.j && res.j.error) || "I could not create the booking.";
          addMsg("bot", msg + " Please check the pickup and drop-off addresses and tell me the pickup again, or type stop.");
          bookingCapture.step = 3; /* back to pickup */
          return;
        }
        var b = res.j.booking;
        bookingCapture = null;
        /* Bags note for the owner (no bags column on bookings). */
        fetch("/api/support-lead", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: d.name + " (" + (b.booking_code || b.id) + ")",
            phone: d.phone, pickup: d.pickup, dropoff: d.dropoff,
            date: d.date, time: d.time, passengers: d.passengers,
            bags: d.bags, flight: d.flight })
        }).catch(function () {});
        addMsg("bot", "Done, " + d.name + " — your booking is created. Booking number: " +
          (b.booking_code || ("#" + b.id)) + ". " + d.pickup + " to " + d.dropoff +
          " on " + d.date + " at " + d.time + ". The single total is $" +
          Number(b.total).toFixed(2) + ". I am opening the payment step now — " +
          "choose your class and pay by card to confirm. No sign-in needed, and " +
          "your chauffeur is assigned right after payment. Your payment link: " +
          window.location.origin + "/?booking=" + b.id);
        if ($("bk-name")) $("bk-name").value = d.name;
        if ($("bk-phone")) $("bk-phone").value = d.phone;
        if ($("bk-email")) $("bk-email").value = d.email;
        closeChat();
        showClassStep(b, d.phone);
      })
      .catch(function () {
        addMsg("bot", "I could not reach the booking service. Please try again in a moment, or use the booking form above.");
      });
  }
  function captureAnswer(q) {
    var key = BOOKING_STEPS[bookingCapture.step][0];
    if (key === "phone" && q.replace(/\D/g, "").length < 7) {
      addMsg("bot", "That phone number looks too short. Please type the full number."); return;
    }
    if (key === "email" && q.indexOf("@") === -1) {
      addMsg("bot", "That email does not look right. Please type your full email address."); return;
    }
    if (key === "date") {
      var iso = parseDateInput(q);
      if (!iso) { addMsg("bot", "Please type the date like 12/25/2026."); return; }
      bookingCapture.data.isoDate = iso;
    }
    if (key === "time") {
      var isoT = parseTimeInput(q);
      if (!isoT) { addMsg("bot", "Please type the time like 5:00 PM."); return; }
      bookingCapture.data.isoTime = isoT;
    }
    bookingCapture.data[key] = q;
    bookingCapture.step += 1;
    if (bookingCapture.step >= BOOKING_STEPS.length) { finishBookingCapture(); return; }
    addMsg("bot", BOOKING_STEPS[bookingCapture.step][1]);
  }
  /* Cancel / change flow: NC number, then phone verification. */
  function startActionCapture(type, q) {
    bookingCapture = null;
    actionCapture = { type: type, step: "code", data: {} };
    var m = q.match(/NC[-\s]?(\d{6})/i);
    if (type === "cancel") {
      addMsg("bot", "Cancellation is free more than 1 hour before pickup, with a full refund / hold release. Within 1 hour of pickup, the full price applies.");
    }
    if (m) {
      actionCapture.data.booking_code = "NC-" + m[1];
      actionCapture.step = "phone";
      addMsg("bot", "Thank you. To verify it is your booking, what phone number did you book with?");
    } else {
      addMsg("bot", "Please tell me your booking number — it looks like NC-123456 and is in your booking email.");
    }
  }
  function actionAnswer(q) {
    var a = actionCapture;
    if (a.step === "code") {
      var m = q.match(/NC[-\s]?(\d{6})/i);
      if (!m) { addMsg("bot", "I need the booking number like NC-123456. You will find it in your booking email."); return; }
      a.data.booking_code = "NC-" + m[1];
      a.step = "phone";
      addMsg("bot", "Thank you. To verify it is your booking, what phone number did you book with?");
      return;
    }
    if (a.step === "phone") {
      if (q.replace(/\D/g, "").length < 7) {
        addMsg("bot", "That phone number looks too short. Please type the full number you booked with."); return;
      }
      a.data.phone = q;
      if (a.type === "cancel") { submitAction({}); return; }
      a.step = "detail";
      addMsg("bot", "Verified details received. What should I change? For example: new time 6:00 PM, new date 12/26/2026, or new pickup address followed by the address. You can write it in one message.");
      return;
    }
    /* change detail: parse date/time/address from one message */
    var payload = {};
    var dm = q.match(/(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{4})/);
    if (dm) payload.date = dm[1];
    var tm = q.match(/(\d{1,2}(?::\d{2})?\s*(?:am|pm))/i);
    if (tm) payload.time = tm[1];
    var pm = q.match(/new pickup(?: address)?[:\s]+(.+)/i);
    if (pm) payload.pickup = pm[1].trim();
    var dd = q.match(/new (?:drop-?off|destination)(?: address)?[:\s]+(.+)/i);
    if (dd) payload.dropoff = dd[1].trim();
    if (!payload.date && !payload.time && !payload.pickup && !payload.dropoff) {
      addMsg("bot", "Please write the change like: new time 6:00 PM — or new date 12/26/2026 — or new pickup address, then the address.");
      return;
    }
    submitAction(payload);
  }
  function submitAction(extra) {
    var a = actionCapture;
    var body = { action: a.type, booking_code: a.data.booking_code, phone: a.data.phone };
    Object.keys(extra).forEach(function (k) { body[k] = extra[k]; });
    fetch("/api/support-action", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (res.ok && res.j.answer) {
          actionCapture = null;
          addMsg("bot", res.j.answer);
        } else {
          addMsg("bot", (res.j && res.j.error) || "I could not do that. Please check the booking number and phone and try again.");
          if (a.step === "phone") { /* stay, let them retry phone */ }
        }
      })
      .catch(function () { addMsg("bot", "I could not reach the booking service. Please try again in a moment."); });
  }
  function detectIntent(q) {
    var t = q.toLowerCase();
    if (/\b(cancel|cancellation|refund|money back)\b/.test(t) &&
        !/rule|policy|what is|how does/.test(t)) return "cancel";
    if (/\b(change|reschedule|edit|move my|wrong address|wrong time|new time|new date)\b/.test(t) &&
        /booking|ride|pickup|time|date|address/.test(t)) return "change";
    if (/\b(book|reserve|appointment)\b/.test(t) &&
        !/cancel|change|edit|status|where|rule|policy/.test(t)) return "book";
    if (/services|offer|cost|price|much|open|hours|waiting|wait|lost|forgot|left|complaint|problem|human|person|agent|status|where is|driver|chauffeur/.test(t)) return "faq";
    return null;
  }
  function handleQuestion(q) {
    if (!q) return;
    addMsg("user", q);
    var firstMsg = !claraGreeted;
    claraGreeted = true;
    var ql = q.toLowerCase();
    if (/how are (you|u|i)|how is it going|how do you feel/.test(ql)) {
      addMsg("bot", firstMsg ? "Hi, I am Clara Reed. I am good, thanks for asking. How can I help you today?" : "I am good, thanks for asking. How can I help you?");
      return;
    }
    if (/^(hi|hello|hey|salam|assalamualaikum)[!. ]*$/.test(ql.trim())) {
      addMsg("bot", "Hi there, I am Clara Reed from Noel Chauffer Support. How can I help you today?");
      return;
    }
    if (/thank|shukriya/.test(ql) && !bookingCapture && !actionCapture) {
      addMsg("bot", "You are very welcome. Anything else I can do for you?");
      return;
    }
    if (/worried|stressed|frustrated|angry|upset|nervous/.test(ql) && !bookingCapture && !actionCapture) {
      addMsg("bot", "I am sorry you are dealing with that. Tell me what happened, and I will help you sort it out.");
      return;
    }
    if (/^(stop|never mind|forget it)$/i.test(q.trim())) {
      bookingCapture = null; actionCapture = null;
      addMsg("bot", "No problem, I have stopped that. How else can I help?");
      return;
    }
    var intent = detectIntent(q);
    /* New intent wins over any in-progress capture, except an
       answer that is plainly the requested detail (NC code /
       phone / change detail while in the action flow). */
    if (actionCapture && intent && intent !== actionCapture.type &&
        actionCapture.step !== "detail") {
      actionCapture = null;
    } else if (actionCapture) {
      actionAnswer(q); return;
    }
    if (bookingCapture && intent) {
      bookingCapture = null; /* fall through to the new intent */
    } else if (bookingCapture) {
      captureAnswer(q); return;
    }
    if (intent === "cancel") { startActionCapture("cancel", q); return; }
    if (intent === "change") { startActionCapture("change", q); return; }
    if (intent === "book") { startBookingCapture(); return; }
    fetch("/api/support-chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: q, audience: supportAudience, booking_id: state.bookingId || null, thread_key: supportThreadKey() })
    }).then(function (r) { return r.json(); })
      .then(function (j) {
        if (j && j.thread_key) {
          try { localStorage.setItem("noel-support-thread", j.thread_key); } catch (e) {}
        }
        var a = (j && j.answer) || answer(q); addMsg("bot", firstMsg ? "Hi, I am Clara Reed. " + a : a);
      })
      .catch(function () { addMsg("bot", firstMsg ? "Hi, I am Clara Reed. " + answer(q) : answer(q)); });
  }
  /* Typed messages also reach the owner (owner dashboard, "Support
     messages"), so a problem or lost item is actually seen — the
     scripted answers already promise owner escalation. Fire-and-
     forget: a failed POST changes nothing in the widget, and the
     scripted answer above is never gated on it. Chip taps are FAQ
     navigation, not messages, so only typed text is reported. */
  function reportToOwner(q) {
    if (!q) return;
    fetch("/api/support-messages", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: q })
    }).catch(function () { /* widget answers work with or without the server */ });
  }

  if ($("front-desk-fab")) { $("front-desk-fab").addEventListener("click", function () {
    if (chatPanel.classList.contains("hidden")) { openChat(); } else { closeChat(); }
  }); }
  $("chat-close").addEventListener("click", closeChat);
  if ($("open-chat-btn")) { $("open-chat-btn").addEventListener("click", openChat); }
  if ($("support-new-chat")) { $("support-new-chat").addEventListener("click", function () {
    chatMessages.innerHTML = "";
    bookingCapture = null;
    actionCapture = null;
    claraGreeted = false; /* silent until customer writes */
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    $("support-chat-input").focus();
  }); }
  if ($("support-speaker")) { $("support-speaker").addEventListener("click", function () {
    supportSpeak = !supportSpeak;
    this.classList.toggle("active", supportSpeak);
    this.setAttribute("aria-pressed", supportSpeak ? "true" : "false");
    if (!("speechSynthesis" in window)) {
      supportSpeak = false;
      addMsg("bot", "Voice replies are not supported in this browser. Please read my replies here.");
      return;
    }
    if (!supportSpeak) { window.speechSynthesis.cancel(); return; }
    /* iOS unlock: speak inside the tap itself. */
    window.speechSynthesis.cancel();
    var u = new SpeechSynthesisUtterance("Voice replies are on.");
    u.lang = "en-US"; u.rate = 1;
    window.speechSynthesis.speak(u);
    if (window.speechSynthesis.paused) window.speechSynthesis.resume();
  }); }
  var supportRec = null;
  if ($("support-mic")) { $("support-mic").addEventListener("click", function () {
    var btn = this;
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      addMsg("bot", "Voice typing is not supported in this browser. On iPhone, please open noelchauffer.com in Safari and tap the microphone, or type your message here.");
      return;
    }
    if (supportRec) { try { supportRec.stop(); } catch (e) {} return; }
    function begin() {
      var rec = new SR();
      supportRec = rec;
      rec.lang = "en-US";
      rec.interimResults = true;
      rec.continuous = false;
      btn.classList.add("active");
      btn.textContent = "🔴";
      var finalText = "";
      rec.onresult = function (ev) {
        var interim = "";
        for (var i = ev.resultIndex; i < ev.results.length; i++) {
          if (ev.results[i].isFinal) finalText += ev.results[i][0].transcript;
          else interim += ev.results[i][0].transcript;
        }
        $("support-chat-input").value = finalText || interim;
      };
      rec.onerror = function (ev) {
        var why = ev && ev.error;
        if (why === "not-allowed" || why === "service-not-allowed") {
          addMsg("bot", "Microphone permission is blocked. Please allow microphone access for this site in your browser settings, then tap the microphone again. Or type your message here.");
        } else if (why === "no-speech") {
          addMsg("bot", "I did not hear anything. Please tap the microphone and speak again, close to the phone.");
        } else if (why !== "aborted") {
          addMsg("bot", "Voice typing stopped (" + (why || "error") + "). Please tap the microphone and try again, or type your message here.");
        }
      };
      rec.onend = function () {
        btn.classList.remove("active"); btn.textContent = "🎤"; supportRec = null;
        var said = (finalText || $("support-chat-input").value || "").trim();
        $("support-chat-input").value = "";
        if (said) handleQuestion(said);
      };
      try { rec.start(); } catch (e) {
        btn.classList.remove("active"); btn.textContent = "🎤"; supportRec = null;
        addMsg("bot", "Voice typing could not start. Please tap the microphone again, or type your message here.");
      }
    }
    /* Ask mic permission first so iPhone shows the Allow prompt. */
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
        stream.getTracks().forEach(function (t) { t.stop(); });
        begin();
      }).catch(function () {
        addMsg("bot", "Microphone permission is blocked. Please allow microphone access for this site in your browser settings, then tap the microphone again. Or type your message here.");
      });
    } else { begin(); }
  }); }
  $("support-chat-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var input = $("support-chat-input");
    var q = input.value.trim();
    input.value = "";
    handleQuestion(q);
  });

  /* Tracking deep link (owner 2026-12-13): /?booking=<id> reopens
     the ride status panel — chauffeur, live map, chat — so a
     customer (or the owner demoing) can come back to tracking
     after closing the page. */
  (function openBookingFromLink() {
    var id = (new URLSearchParams(window.location.search).get("booking") || "").trim();
    if (!/^\d+$/.test(id)) return;
    fetch("/api/bookings/" + encodeURIComponent(id))
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (j && j.booking) startTracking(j.booking, null);
      })
      .catch(function () { /* bad link: homepage stays as-is */ });
  })();
})();
