/* Noel Chauffer — owner dashboard logic (redesign Phase 2).
   Luxury 8-tab dashboard: Overview, Analytics, Bookings, Drivers,
   Payments, Profit, Notifications, Support.
   Every money figure shown here comes from the API. Profit is never
   recomputed in this file and no pricing figure is hard-coded; the
   only arithmetic is chart scaling and summing payout rows already
   displayed. All user data is escaped before it reaches the page. */
(function () {
  "use strict";

  function $(id) { return document.getElementById(id); }
  function show(el) { if (el) el.classList.remove("hidden"); }
  function hide(el) { if (el) el.classList.add("hidden"); }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function money(n) {
    if (n === null || n === undefined || n === "" || isNaN(Number(n))) return "—";
    var v = Number(n);
    var s = Math.abs(v).toLocaleString("en-US", {
      minimumFractionDigits: 2, maximumFractionDigits: 2
    });
    return (v < 0 ? "-$" : "$") + s;
  }
  function numOr(n, fallback) {
    var v = Number(n);
    return isNaN(v) ? (fallback || 0) : v;
  }
  function pick(obj, keys) {
    for (var i = 0; i < keys.length; i++) {
      if (obj && obj[keys[i]] !== null && obj[keys[i]] !== undefined) return obj[keys[i]];
    }
    return null;
  }
  function asList(j, key) {
    if (Array.isArray(j)) return j;
    if (j && Array.isArray(j[key])) return j[key];
    return [];
  }
  function maskBank(value) {
    var s = String(value || "");
    if (!s) return "—";
    if (s.indexOf("•") !== -1 || s.indexOf("*") !== -1) return s;
    var digits = s.replace(/\D/g, "");
    if (!digits) return "Saved";
    if (digits.length <= 4) return "••••" + digits;
    return "••••" + digits.slice(-4);
  }
  function fmtTime(s) {
    if (!s) return "";
    var m = String(s).match(/^(\d{1,2}):(\d{2})/);
    if (!m) return String(s);
    var h = parseInt(m[1], 10);
    var ap = h >= 12 ? "PM" : "AM";
    h = h % 12 || 12;
    return h + ":" + m[2] + " " + ap;
  }
  function whenLabel(b) {
    return [fmtDate(b.date), fmtTime(b.time)].filter(Boolean).join(" · ");
  }
  /* USA style: "2026-12-10" -> "12/10/2026" (parsed by hand, no
     timezone shift). Anything else is returned as-is. */
  function fmtDate(s) {
    if (!s) return "";
    var m = String(s).match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return String(s);
    return m[2] + "/" + m[3] + "/" + m[1];
  }
  function fmtDateShort(s) {
    /* USA rule: full MM/DD/YYYY everywhere, even chart labels. */
    return fmtDate(s);
  }
  /* ISO timestamp -> "12/10/2026 · 9:30 AM" in the viewer's timezone. */
  function fmtWhen(s) {
    if (!s) return "";
    /* Date-only values: format as-is, no timezone day shift. */
    if (/^\d{4}-\d{2}-\d{2}$/.test(String(s))) return fmtDate(s);
    /* Bare HH:MM values: USA h:mm AM/PM. */
    if (/^\d{1,2}:\d{2}/.test(String(s))) return fmtTime(s);
    var d = new Date(s);
    if (isNaN(d.getTime())) return String(s);
    var mm = d.getMonth() + 1, dd = d.getDate();
    var date = (mm < 10 ? "0" : "") + mm + "/" + (dd < 10 ? "0" : "") + dd +
               "/" + d.getFullYear();
    var h = d.getHours(), min = d.getMinutes();
    var ampm = h >= 12 ? "PM" : "AM";
    h = h % 12 || 12;
    return date + " · " + h + ":" + (min < 10 ? "0" : "") + min + " " + ampm;
  }
  function statusLabel(status) {
    var map = {
      awaiting_payment: "Awaiting payment",
      offered: "Waiting for driver",
      accepted: "Accepted",
      en_route: "En route",
      arrived: "Arrived",
      in_progress: "Active ride",
      completed: "Completed",
      cancelled: "Cancelled",
      no_show: "No-show"
    };
    return map[status] || String(status || "—").replace(/_/g, " ");
  }
  function statusPill(status) {
    var cls = "offered";
    if (status === "completed") cls = "completed";
    else if (status === "cancelled" || status === "no_show") cls = "cancelled";
    else if (status === "accepted" || status === "en_route" ||
             status === "arrived" || status === "in_progress") cls = "active";
    return '<span class="pill ' + cls + '">' + esc(statusLabel(status)) + "</span>";
  }

  var toastTimer = null;
  function toast(msg) {
    var t = $("toast");
    if (!t) return;
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove("show"); }, 3800);
  }

  /* ---------- API helper: 401 anywhere means the PIN session is
     gone, so the dashboard closes back to the PIN gate. PIN-guarded
     actions use postWithPin below instead, where 401 means the
     re-entered PIN was wrong. ---------- */
  function api(path, options) {
    options = options || {};
    options.credentials = "same-origin";
    if (options.body !== undefined && typeof options.body !== "string") {
      options.method = options.method || "POST";
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(options.body);
    }
    return fetch(path, options).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (r.status === 401) backToPinGate();
        return { ok: r.ok, status: r.status, j: j };
      });
    });
  }

  /* ---------- Tabs: 8 sections, sidebar + mobile bottom nav ---------- */
  var TABS = ["overview", "analytics", "bookings", "drivers", "fleet",
              "customers", "finance", "payments", "profit",
              "notifications", "support"];
  function showTab(name) {
    if (TABS.indexOf(name) === -1) name = "overview";
    TABS.forEach(function (t) {
      var panel = $("tab-" + t);
      if (panel) { if (t === name) show(panel); else hide(panel); }
    });
    Array.prototype.forEach.call(document.querySelectorAll(".tab-btn"), function (btn) {
      var active = btn.getAttribute("data-tab") === name;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  Array.prototype.forEach.call(document.querySelectorAll(".tab-btn"), function (btn) {
    btn.addEventListener("click", function () {
      showTab(btn.getAttribute("data-tab"));
      closeMenu();
    });
  });
  function closeMenu() {
    document.body.classList.remove("nav-open");
    var t = $("menu-toggle");
    if (t) { t.setAttribute("aria-expanded", "false"); t.setAttribute("aria-label", "Open menu"); }
  }
  (function () {
    var toggle = $("menu-toggle"), overlay = $("menu-overlay");
    if (toggle) toggle.addEventListener("click", function () {
      var open = document.body.classList.toggle("nav-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      toggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    });
    if (overlay) overlay.addEventListener("click", closeMenu);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeMenu(); });
  })();
  Array.prototype.forEach.call(document.querySelectorAll("[data-goto-tab]"), function (el) {
    el.addEventListener("click", function () { showTab(el.getAttribute("data-goto-tab")); });
  });

  function setBadge(ids, n) {
    ids.forEach(function (id) {
      var el = $(id);
      if (!el) return;
      el.textContent = n ? String(n) : "";
      el.classList.toggle("hidden", !n);
    });
  }
  function setCountBadge(id, n) {
    var el = $(id);
    if (!el) return;
    el.textContent = String(n);
    el.classList.toggle("zero", !n);
  }

  /* ---------- Overview "Needs attention" counts ----------
     Each loader reports its count here; every row jumps to its tab. */
  var attention = { support: 0, expiry: 0, flags: 0, payouts: 0, urgent: 0 };
  function renderAttention() {
    var box = $("attention-list");
    if (!box) return;
    var rows = [
      ["Urgent notifications", attention.urgent, "notifications"],
      ["Support messages needing attention", attention.support, "support"],
      ["Documents expiring soon", attention.expiry, "drivers"],
      ["Flagged documents", attention.flags, "drivers"],
      ["Unpaid payout weeks", attention.payouts, "payments"]
    ];
    box.innerHTML = rows.map(function (r) {
      return '<button type="button" class="mini-row" data-goto-tab="' + r[2] + '">' +
        "<span>" + esc(r[0]) + "</span>" +
        '<span class="count-badge' + (r[1] ? "" : " zero") + '">' + r[1] + "</span></button>";
    }).join("");
    Array.prototype.forEach.call(box.querySelectorAll("[data-goto-tab]"), function (el) {
      el.addEventListener("click", function () { showTab(el.getAttribute("data-goto-tab")); });
    });
  }

  /* Overview "Latest rides": the newest bookings from page 1. */
  function renderTodayList(list) {
    var box = $("today-list");
    if (!box) return;
    if (!list.length) { box.innerHTML = '<div class="empty">No bookings yet.</div>'; return; }
    var rows = list.slice(0, 5).map(function (b) {
      var route = b.route || "";
      var pickup = b.pickup || (route.split("→")[0] || "").trim();
      var drop = b.dropoff || b.drop_off || (route.split("→")[1] || "").trim();
      var num = b.booking_number || b.number || (b.id ? "#" + b.id : "—");
      return "<tr><td>" + esc(num) + "</td><td>" + esc(b.customer_name || b.name || "—") +
        "</td><td>" + esc(pickup || "—") + "</td><td>" + esc(drop || "—") +
        "</td><td>" + esc(whenLabel(b)) + "</td><td>" + statusPill(b.status) +
        '</td><td><button type="button" class="btn ghost sm" data-goto-tab="bookings">View</button></td></tr>';
    }).join("");
    box.innerHTML = '<table class="recent-table"><thead><tr><th>#</th><th>Customer</th><th>Pickup</th><th>Drop-off</th><th>Time</th><th>Status</th><th>Action</th></tr></thead><tbody>' + rows + "</tbody></table>";
    Array.prototype.forEach.call(box.querySelectorAll("[data-goto-tab]"), function (el) {
      el.addEventListener("click", function () { showTab(el.getAttribute("data-goto-tab")); });
    });
  }

  function renderTopDrivers() {
    var box = $("top-drivers");
    if (!box) return;
    if (!allDrivers.length) { box.innerHTML = '<div class="empty">No drivers registered yet.</div>'; return; }
    var ranked = allDrivers.slice().sort(function (a, b) {
      var sa = driverStats[String(a.id)] || {}, sb = driverStats[String(b.id)] || {};
      return numOr(sb.completed_rides) - numOr(sa.completed_rides) ||
             numOr(sb.total_earnings) - numOr(sa.total_earnings);
    }).slice(0, 5);
    box.innerHTML = ranked.map(function (d) {
      var st = driverStats[String(d.id)] || {};
      return '<div class="top-driver"><div class="avatar"><span>' + esc(driverInitials(d.name)) + "</span>" +
        '<img src="/api/owner/drivers/' + encodeURIComponent(d.id) + '/photo" alt="" onerror="this.remove()"></div>' +
        "<div><div class=\"td-name\">" + esc(d.name || "Driver") + '</div><div class="sub">' +
        numOr(st.completed_rides) + " Rides | " + esc(money(st.total_earnings || 0)) + "</div></div></div>";
    }).join("");
  }

  function renderBookingStatus(completed, upcoming, cancelled) {
    var box = $("booking-status-donut"), leg = $("booking-status-legend");
    if (!box) return;
    completed = numOr(completed); upcoming = numOr(upcoming); cancelled = numOr(cancelled);
    var total = completed + upcoming + cancelled;
    var parts = [["Completed", completed, "#3ecf8e"], ["Upcoming", upcoming, "#6db3ff"], ["Cancelled", cancelled, "#ff8a3d"]];
    var cx = 110, cy = 110, r = 86, ir = 58, out = "";
    if (!total) {
      out = '<circle cx="110" cy="110" r="72" fill="none" stroke="rgba(255,255,255,.10)" stroke-width="28"/>';
    } else {
      var a0 = -Math.PI / 2;
      parts.forEach(function (pt) {
        if (!pt[1]) return;
        var a1 = a0 + 2 * Math.PI * pt[1] / total;
        if (a1 - a0 >= 2 * Math.PI - 0.0001) a1 = a0 + 2 * Math.PI - 0.0001;
        function P(a, rr) { return (cx + rr * Math.cos(a)).toFixed(1) + "," + (cy + rr * Math.sin(a)).toFixed(1); }
        var large = (a1 - a0) > Math.PI ? 1 : 0;
        out += '<path d="M' + P(a0, r) + " A" + r + "," + r + " 0 " + large + " 1 " + P(a1, r) +
          " L" + P(a1, ir) + " A" + ir + "," + ir + " 0 " + large + " 0 " + P(a0, ir) +
          ' Z" fill="' + pt[2] + '"><title>' + pt[0] + " " + pt[1] + "</title></path>";
        a0 = a1;
      });
    }
    box.innerHTML = '<svg class="chart" viewBox="0 0 220 220" style="max-width:220px;margin:auto" role="img" aria-label="Booking status">' + out +
      '<text x="110" y="108" text-anchor="middle" fill="#fff" font-size="26" font-weight="700">' + total + '</text>' +
      '<text x="110" y="130" text-anchor="middle" class="axis">Total</text></svg>';
    if (leg) leg.innerHTML = parts.map(function (pt) {
      var pct = total ? Math.round(pt[1] * 100 / total) : 0;
      return '<div class="status-row"><i style="background:' + pt[2] + '"></i>' + pt[0] +
        " <span>" + pt[1] + " (" + pct + "%)</span></div>";
    }).join("");
  }

  /* Overview "Latest alerts": the 3 newest events. */
  function renderDashAlerts(list) {
    var box = $("dash-alerts");
    if (!box) return;
    if (!list.length) { box.innerHTML = '<div class="empty">No alerts yet.</div>'; return; }
    box.innerHTML = list.slice(0, 3).map(function (a) {
      var text = a.message || a.text || a.event || a.type || "";
      var when = a.created_at || a.timestamp || a.time || "";
      return '<div class="mini-row"><div><div>' + esc(text) + '</div><div class="sub">' +
        esc(fmtWhen(when)) + "</div></div></div>";
    }).join("");
  }

  /* ---------- PIN login: fresh PIN check on every visit ----------
     Owner decision 2026-11-23: no auto-login on page load (the old
     checkSession opened the dashboard whenever a session cookie
     existed). Every visit starts at the PIN gate and the dashboard
     only opens after the PIN is typed here and checked server-side. */
  function backToPinGate(message) {
    hide($("dashboard"));
    show($("pin-gate"));
    var err = $("pin-error");
    if (err) err.textContent = message || "Your session expired. Please enter your PIN again.";
    var input = $("pin-input");
    if (input) { input.value = ""; input.focus(); }
  }

  $("send-code").addEventListener("click", function () {
    var err = $("pin-error"); err.textContent = "";
    var email = $("email-input").value.trim();
    if (!email) { err.textContent = "Enter your email first."; return; }
    fetch("/api/owner/login/request-code", {method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify({email:email})})
      .then(function(r){return r.json().then(function(j){return{ok:r.ok,j:j};});})
      .then(function(res){ err.textContent = res.ok ? "Code sent. Check your email." : ((res.j&&res.j.error)||"Could not send code."); if(res.ok) $("pin-input").focus(); })
      .catch(function(){ err.textContent = "Could not reach the service."; });
  });

  $("pin-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var err = $("pin-error");
    err.textContent = "";
    var pin = $("pin-input").value.trim();
    var email = $("email-input").value.trim();
    if (!email || !pin) { err.textContent = "Enter your email and the code."; return; }
    var btn = $("pin-submit");
    btn.disabled = true;
    fetch("/api/owner/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ email: email, code: pin })
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }).catch(function () { return { ok: r.ok, j: {} }; }); })
      .then(function (res) {
        btn.disabled = false;
        if (!res.ok) {
          err.textContent = (res.j && res.j.error) || "Wrong code. Please try again.";
          $("pin-input").value = "";
          $("pin-input").focus();
          return;
        }
        $("pin-input").value = "";
        loadSummaryThenEnter();
      })
      .catch(function () {
        btn.disabled = false;
        err.textContent = "Could not reach the service. Please try again.";
      });
  });

  function loadSummaryThenEnter() {
    api("/api/owner/summary")
      .then(function (res) {
        if (!res.ok) { backToPinGate(); return; }
        enterDashboard(res.j);
      })
      .catch(function () { backToPinGate(); });
  }

  function enterDashboard(summary) {
    hide($("pin-gate"));
    show($("dashboard"));
    showTab("overview");
    renderGreeting();
    renderSummary(summary);
    renderAttention();
    runPickupReminders();
    loadAnalytics();
    loadBookings();
    loadPayouts();
    loadProfit();
    loadNotifications();
    loadAlerts();
    loadOutbox();
    loadSupportMessages();
    loadDrivers();
    loadFleet();
    loadCustomers();
    loadFinance();
    loadDriverStats();
    loadRemovedDrivers();
    loadDriverReferrals();
    loadDocumentFlags();
    runExpiryAlerts();
    loadExpiringDocuments();
    preparePayoutRequests();
  }

  function renderGreeting() {
    var now = new Date();
    var h = now.getHours();
    var word = h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
    /* Welcome heading is static in photo layout */
    var days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
    $("overview-date").textContent = days[now.getDay()] + ", " +
      String(now.getMonth() + 1).padStart(2, "0") + "/" +
      String(now.getDate()).padStart(2, "0") + "/" + now.getFullYear() +
      " · Noel Chauffer at a glance";
  }

  function doLogout() {
    fetch("/api/owner/logout", { method: "POST", credentials: "same-origin" })
      .then(function () { window.location.reload(); })
      .catch(function () { window.location.reload(); });
  }
  $("logout-btn").addEventListener("click", doLogout);
  Array.prototype.forEach.call(document.querySelectorAll("[data-logout]"), function (el) {
    el.addEventListener("click", doLogout);
  });

  /* 1-hour pickup reminder trigger (owner decision 2026-11-18):
     when the dashboard loads, run the reminder check for every
     driver (fire-and-forget, silent) so reminders queue whenever
     the owner has the dashboard open — no cron, no new
     infrastructure. The check is idempotent; the outbox, alerts
     and notifications reload afterwards so queued reminders show. */
  function runPickupReminders() {
    fetch("/api/owner/run-pickup-reminders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: "{}"
    })
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function () { loadOutbox(); loadAlerts(); loadNotifications(); })
      .catch(function () { /* reminders never break the dashboard */ });
  }

  /* 10-day document expiry alerts (owner decision 2026-11-19):
     same fire-and-forget pattern as the pickup reminders — run the
     check when the dashboard loads, then reload the outbox and the
     expiring-documents list so queued alerts show at once. */
  function runExpiryAlerts() {
    fetch("/api/owner/run-expiry-alerts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: "{}"
    })
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function () { loadOutbox(); loadExpiringDocuments(); })
      .catch(function () { /* expiry alerts never break the dashboard */ });
  }

  /* Mercury payout preparation (owner approved 2026-12-13): when
     the dashboard loads, prepare any payout request whose Friday
     prepare date has arrived (fire-and-forget, silent). Preparing
     moves no money — the owner approves in the Mercury app. The
     check is idempotent (one request per driver + week). */
  function preparePayoutRequests() {
    fetch("/api/owner/prepare-payout-requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: "{}"
    })
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function (j) { if (j && j.count) loadPayouts(); })
      .catch(function () { /* payout prep never breaks the dashboard */ });
  }

  /* ---------- Summary (all-time strip on Overview) ---------- */
  var summaryData = null;
  function renderSummary(s) {
    s = s || {};
    var inner = s.summary || s;
    summaryData = inner;
    $("sum-gross").textContent = money(pick(inner, ["gross", "gross_revenue", "revenue", "total_collected"]));
    $("sum-profit").textContent = money(pick(inner, ["profit", "net_profit", "total_profit"]));
    $("sum-owed").textContent = money(pick(inner, ["driver_owed", "driver_payable", "owed_to_drivers", "unpaid_driver_earnings"]));
    var counts = inner.counts || {};
    var rides = pick(inner, ["ride_count", "rides", "total_rides", "booking_count", "bookings"]);
    if ((rides === null || rides === undefined) && counts && typeof counts === "object") {
      var total = 0;
      Object.keys(counts).forEach(function (k) { total += Number(counts[k]) || 0; });
      rides = total;
    }
    $("sum-rides").textContent = (rides === null || rides === undefined) ? "—" : String(rides);
    var bits = [];
    var completed = pick(inner, ["completed", "completed_rides"]);
    if (completed === null && counts.completed !== undefined) completed = counts.completed;
    var cancelled = pick(inner, ["cancelled", "cancelled_rides"]);
    if (cancelled === null && counts.cancelled !== undefined) cancelled = counts.cancelled;
    var active = pick(inner, ["active", "active_rides", "upcoming"]);
    if (active === null && counts) {
      var n = 0;
      ["awaiting_payment", "offered", "accepted", "en_route", "arrived", "in_progress"].forEach(function (k) {
        n += Number(counts[k]) || 0;
      });
      active = n;
    }
    if (completed !== null && completed !== undefined) bits.push(completed + " completed");
    if (active !== null && active !== undefined) bits.push(active + " active");
    if (cancelled !== null && cancelled !== undefined) bits.push(cancelled + " cancelled");
    $("sum-rides-hint").textContent = bits.join(" · ");
    /* Totals cards (owner order 2026-12-11): all from the real records,
       via the new /api/owner/summary fields. */
    var setVal = function (id, v) {
      var el = $(id);
      if (el) el.textContent = (v === null || v === undefined) ? "—" : String(v);
    };
    var setMoney = function (id, v) {
      var el = $(id);
      if (el) el.textContent = money(v);
    };
    setVal("sum-total-bookings", pick(inner, ["total_bookings", "total_rides", "booking_count", "bookings"]));
    setVal("sum-today-bookings", pick(inner, ["today_bookings", "today", "todays_bookings"]));
    setVal("sum-upcoming", pick(inner, ["upcoming", "upcoming_rides"]));
    setVal("sum-completed", completed);
    setVal("sum-cancelled", cancelled);
    setMoney("sum-revenue", pick(inner, ["total_revenue", "gross", "gross_revenue", "revenue"]));
    setMoney("sum-pending", pick(inner, ["pending_payments", "driver_owed", "driver_payable", "owed_to_drivers"]));
    renderBookingStatus(completed, pick(inner, ["upcoming", "upcoming_rides"]), cancelled);
    /* Pending-payments card falls back to driver_owed until the
       analytics cards arrive. */
    if (!analyticsCards) {
      var owed = pick(inner, ["driver_owed"]);
      if (owed !== null) {
        $("card-pending-payments").textContent = money(owed);
        $("pay-pending").textContent = money(owed);
      }
    }
  }
  function loadSummaryThenEnterSoft() {
    api("/api/owner/summary")
      .then(function (res) { if (res.ok) renderSummary(res.j); })
      .catch(function () { /* ignore */ });
  }

  /* ---------- Analytics + Overview cards/charts ----------
     GET /api/owner/analytics?range=today|week|month|custom&from=&to=
     Cards (today revenue/profit, totals, drivers, pending payments)
     feed the 7 Overview stat cards; totals + daily/weekly/monthly
     series feed the Analytics tab and the Overview chart. Charts
     are inline SVG — no external library. */
  var analyticsRange = "week";
  var analyticsCards = null;
  var RANGE_LABELS = {
    today: "Today", week: "This week", month: "This month", custom: "Custom range"
  };

  function analyticsUrl() {
    var url = "/api/owner/analytics?range=" + encodeURIComponent(analyticsRange);
    if (analyticsRange === "custom") {
      var from = $("analytics-from").value;
      var to = $("analytics-to").value;
      if (from) url += "&from=" + encodeURIComponent(from);
      if (to) url += "&to=" + encodeURIComponent(to);
    }
    return url;
  }

  function loadAnalytics() {
    api(analyticsUrl())
      .then(function (res) {
        if (!res.ok) { renderAnalyticsEmpty(); return; }
        renderAnalytics(res.j || {});
      })
      .catch(function () { renderAnalyticsEmpty(); });
  }

  function renderAnalyticsEmpty() {
    ["card-today-revenue", "card-today-profit", "analytics-revenue",
     "analytics-profit", "analytics-driver", "analytics-payments"].forEach(function (id) {
      $(id).textContent = money(0);
    });
    ["card-total-bookings", "card-completed-rides", "card-active-rides",
     "card-available-drivers", "analytics-rides"].forEach(function (id) {
      $(id).textContent = "0";
    });
    if (!summaryData) {
      $("card-pending-payments").textContent = money(0);
      $("pay-pending").textContent = money(0);
    }
    var note = '<div class="empty">No completed, paid rides yet — ' + money(0) + ".</div>";
    $("overview-chart").innerHTML = note;
    $("chart-daily").innerHTML = note;
    $("chart-weekly").innerHTML = note;
    $("chart-monthly").innerHTML = note;
    $("overview-donut").innerHTML = donutChart(0, 0, 0);
    $("analytics-donut").innerHTML = donutChart(0, 0, 0);
    $("analytics-range-note").textContent = "";
  }

  function renderAnalytics(j) {
    var cards = j.cards || {};
    analyticsCards = cards;
    $("card-today-revenue").textContent = money(cards.today_revenue);
    $("card-today-profit").textContent = money(cards.today_profit);
    $("card-total-bookings").textContent = String(numOr(cards.total_bookings));
    $("card-completed-rides").textContent = String(numOr(cards.completed_rides));
    $("card-active-rides").textContent = String(numOr(cards.active_rides));
    $("card-available-drivers").textContent = String(numOr(cards.available_drivers));
    $("card-pending-payments").textContent = money(cards.pending_driver_payments);
    $("pay-pending").textContent = money(cards.pending_driver_payments);
    $("card-pending-hint").textContent = numOr(cards.pending_driver_payments) > 0
      ? "Unpaid driver earnings" : "Nothing owed right now";

    var totals = j.totals || {};
    $("analytics-revenue").textContent = money(totals.revenue);
    $("analytics-profit").textContent = money(totals.profit);
    $("analytics-driver").textContent = money(totals.driver_earnings);
    $("analytics-payments").textContent = money(totals.customer_payments);
    $("analytics-rides").textContent = String(numOr(totals.rides));

    var rangeName = RANGE_LABELS[j.range || analyticsRange] || "Selected period";
    var span = "";
    if (j.from && j.to) {
      span = j.from === j.to ? fmtDate(j.from)
        : fmtDate(j.from) + " – " + fmtDate(j.to);
    }
    $("analytics-range-note").textContent = rangeName + (span ? " · " + span : "");
    $("overview-chart-title").textContent = "Monthly Earnings";
    var ma = $("monthly-amount"); if (ma) ma.textContent = money(totals.revenue);

    var daily = asList(j, "series_daily").map(function (d) {
      return { label: fmtDateShort(d.date), title: fmtDate(d.date),
               revenue: numOr(d.revenue), profit: numOr(d.profit) };
    });
    var weekly = asList(j, "series_weekly").map(function (w) {
      return { label: fmtDateShort(w.week_start) + " wk",
               title: "Week " + fmtDate(w.week_start) + " – " + fmtDate(w.week_end),
               revenue: numOr(w.revenue), profit: numOr(w.profit) };
    });
    var monthly = asList(j, "series_monthly").map(function (m) {
      var label = String(m.month || "");
      var mm = label.match(/^(\d{4})-(\d{2})/);
      if (mm && MONTHS[Number(mm[2]) - 1]) label = MONTHS[Number(mm[2]) - 1] + " " + mm[1];
      return { label: label, title: label,
               revenue: numOr(m.revenue), profit: numOr(m.profit) };
    });

    $("overview-chart").innerHTML = barChart(daily, "ov");
    $("chart-daily").innerHTML = barChart(daily, "dy");
    $("chart-weekly").innerHTML = barChart(weekly, "wk");
    $("chart-monthly").innerHTML = barChart(monthly, "mo");
    var donut = donutChart(numOr(totals.profit), numOr(totals.driver_earnings),
                           numOr(totals.customer_payments));
    $("overview-donut").innerHTML = donut;
    $("analytics-donut").innerHTML = donut;
  }

  /* Inline-SVG grouped bars: gold revenue bar with a green profit
     bar in front. Honest zero state: flat baseline + note. */
  function barChart(data, uid) {
    if (!data.length) {
      return '<div class="empty">No completed, paid rides in this period yet — ' +
        money(0) + ".</div>";
    }
    var h = 230, w = 760, padL = 52, padB = 30, padT = 14;
    var iw = w - padL - 14, ih = h - padB - padT;
    var max = 0, anyValue = false;
    data.forEach(function (d) {
      max = Math.max(max, d.revenue, d.profit);
      if (d.revenue || d.profit) anyValue = true;
    });
    max = Math.max(max * 1.15, 4);
    var bw = iw / data.length;
    var gap = Math.min(14, bw * 0.32);
    var s = '<svg class="chart" viewBox="0 0 ' + w + " " + h + '" role="img" aria-label="Revenue and profit chart">';
    for (var i = 0; i <= 4; i++) {
      var y = padT + ih - (ih * i / 4);
      var v = Math.round(max * i / 4);
      s += '<line x1="' + padL + '" y1="' + y + '" x2="' + (w - 8) + '" y2="' + y +
        '" stroke="rgba(255,255,255,.07)"/>' +
        '<text class="axis" x="' + (padL - 8) + '" y="' + (y + 4) +
        '" text-anchor="end">$' + v.toLocaleString("en-US") + "</text>";
    }
    data.forEach(function (d, idx) {
      var x = padL + idx * bw + gap / 2;
      var wdt = Math.max(bw - gap, 2);
      var rh = ih * Math.max(d.revenue, 0) / max;
      var ph = ih * Math.max(d.profit, 0) / max;
      s += '<rect class="bar" x="' + x.toFixed(1) + '" y="' + (padT + ih - rh).toFixed(1) +
        '" width="' + wdt.toFixed(1) + '" height="' + Math.max(rh, 1).toFixed(1) +
        '" rx="5" fill="url(#goldGrad-' + uid + ')"><title>' +
        esc(d.title) + " revenue " + esc(money(d.revenue)) + "</title></rect>";
      s += '<rect class="bar" x="' + (x + wdt * 0.22).toFixed(1) + '" y="' +
        (padT + ih - ph).toFixed(1) + '" width="' + (wdt * 0.56).toFixed(1) +
        '" height="' + Math.max(ph, 1).toFixed(1) +
        '" rx="4" fill="#3ecf8e" opacity=".9"><title>' +
        esc(d.title) + " profit " + esc(money(d.profit)) + "</title></rect>";
      if (data.length <= 14 || idx % 2 === 0) {
        s += '<text class="axis" x="' + (x + wdt / 2).toFixed(1) + '" y="' + (h - 8) +
          '" text-anchor="middle">' + esc(d.label) + "</text>";
      }
    });
    s += '<defs><linearGradient id="goldGrad-' + uid + '" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0" stop-color="#e6c98a"/><stop offset="1" stop-color="#a97f38"/>' +
      "</linearGradient></defs></svg>";
    if (!anyValue) {
      s += '<p class="zero-note">No completed, paid rides in this period yet — ' +
        money(0) + " revenue, " + money(0) + " profit.</p>";
    }
    return s;
  }

  /* Donut: net profit vs driver share; centre = customer payments
     (server total). All-zero shows an empty ring and $0.00. */
  function donutChart(profit, driver, payments) {
    var cx = 110, cy = 110, r = 86, ir = 56;
    var parts = [
      ["Net profit", Math.max(profit, 0), "#3ecf8e"],
      ["Driver share", Math.max(driver, 0), "#c9a45c"]
    ];
    var total = parts[0][1] + parts[1][1];
    var out = "";
    if (!total) {
      out = '<circle cx="' + cx + '" cy="' + cy + '" r="' + ((r + ir) / 2) +
        '" fill="none" stroke="rgba(255,255,255,.10)" stroke-width="' + (r - ir) + '"/>';
    } else {
      var a0 = -Math.PI / 2;
      parts.forEach(function (p) {
        if (!p[1]) return;
        var a1 = a0 + 2 * Math.PI * p[1] / total;
        if (a1 - a0 >= 2 * Math.PI - 0.0001) a1 = a0 + 2 * Math.PI - 0.0001;
        function pt(a, rr) {
          return (cx + rr * Math.cos(a)).toFixed(1) + "," + (cy + rr * Math.sin(a)).toFixed(1);
        }
        var large = (a1 - a0) > Math.PI ? 1 : 0;
        out += '<path d="M' + pt(a0, r) + " A" + r + "," + r + " 0 " + large + " 1 " + pt(a1, r) +
          " L" + pt(a1, ir) + " A" + ir + "," + ir + " 0 " + large + " 0 " + pt(a0, ir) +
          ' Z" fill="' + p[2] + '" opacity=".92"><title>' + esc(p[0]) + " " +
          esc(money(p[1])) + "</title></path>";
        a0 = a1;
      });
    }
    return '<svg class="chart" viewBox="0 0 220 220" style="max-width:240px;margin:auto" role="img" aria-label="Customer payments split">' +
      out +
      '<text x="110" y="104" text-anchor="middle" fill="#fff" font-size="21" font-weight="650">' +
      esc(money(payments)) + "</text>" +
      '<text x="110" y="126" text-anchor="middle" class="axis">customer payments</text></svg>';
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-range]"), function (btn) {
    btn.addEventListener("click", function () {
      analyticsRange = btn.getAttribute("data-range");
      Array.prototype.forEach.call(document.querySelectorAll("[data-range]"), function (b) {
        b.classList.toggle("active", b === btn);
      });
      if (analyticsRange === "custom") {
        show($("custom-range"));
        if (!$("analytics-from").value || !$("analytics-to").value) {
          var today = new Date();
          var iso = function (d) {
            return d.getFullYear() + "-" +
              String(d.getMonth() + 1).padStart(2, "0") + "-" +
              String(d.getDate()).padStart(2, "0");
          };
          if (!$("analytics-to").value) $("analytics-to").value = iso(today);
          if (!$("analytics-from").value) {
            $("analytics-from").value = iso(new Date(today.getTime() - 13 * 86400000));
          }
        }
      } else {
        hide($("custom-range"));
        loadAnalytics();
      }
    });
  });
  $("analytics-apply").addEventListener("click", function () {
    var from = $("analytics-from").value;
    var to = $("analytics-to").value;
    if (from && to && from > to) {
      toast("From date is after the to date — please fix the range.");
      return;
    }
    loadAnalytics();
  });

  /* ---------- Bookings: server search + pages, client filter/sort --
     At 10,000 rides the dashboard must NOT load every booking at
     once (owner decision 2026-11-19). The list loads 10 rows at a
     time, newest first, and the search box queries the server
     (GET /api/owner/bookings?q=…&page=…), debounced 300 ms as the
     owner types. The status filter and sorting apply to the page
     shown. Tapping a row opens the booking detail modal. */
  function breakdownFields(b) {
    var inv = b.invoice || {};
    return {
      paid: pick(b, ["customer_paid", "customer_total", "total", "amount", "charged"]),
      fare: pick(b, ["fare", "fare_amount", "base_fare"]),
      driver: pick(b, ["driver_earnings", "driver_share", "driver_pay", "driver_amount"]),
      toll: pick(b, ["toll", "toll_amount"]) !== null ? pick(b, ["toll", "toll_amount"]) : pick(inv, ["toll"]),
      waiting: pick(b, ["waiting_charge", "waiting"]) !== null ? pick(b, ["waiting_charge", "waiting"]) : pick(inv, ["waiting_charge"]),
      extra: pick(b, ["extra_distance_charge", "extra_distance"]) !== null ? pick(b, ["extra_distance_charge", "extra_distance"]) : pick(inv, ["extra_distance_charge"]),
      profit: pick(b, ["profit", "owner_profit", "net"]),
      tax: pick(b, ["tax"]),
      referral_discount: pick(b, ["referral_discount"])
    };
  }

  var bookingsPage = 1;
  var bookingsQuery = "";
  var bookingsTotalPages = 1;
  var bookingsTotal = 0;
  var bookingsSearchTimer = null;
  var bookingsRows = [];
  var BOOKINGS_PER_PAGE = 10;

  function bookingsUrl() {
    var url = "/api/owner/bookings?page=" + bookingsPage + "&per_page=" + BOOKINGS_PER_PAGE;
    if (bookingsQuery) url += "&q=" + encodeURIComponent(bookingsQuery);
    return url;
  }

  function renderBookingsPager() {
    var pager = $("bookings-pager");
    if (!pager) return;
    if (bookingsTotal === 0) { hide(pager); return; }
    show(pager);
    $("bookings-page-info").textContent =
      "Page " + bookingsPage + " of " + Math.max(bookingsTotalPages, 1) +
      " · " + bookingsTotal + " ride" + (bookingsTotal === 1 ? "" : "s");
    $("bookings-prev").disabled = bookingsPage <= 1;
    $("bookings-next").disabled = bookingsPage >= bookingsTotalPages;
  }

  function visibleBookings() {
    var status = $("bookings-status").value;
    var sort = $("bookings-sort").value;
    var rows = bookingsRows.filter(function (b) {
      return !status || b.status === status;
    });
    rows = rows.slice();
    if (sort === "oldest") {
      rows.sort(function (a, b) {
        return String(a.date || "") < String(b.date || "") ? -1 :
               String(a.date || "") > String(b.date || "") ? 1 : (a.id - b.id);
      });
    } else if (sort === "newest") {
      rows.sort(function (a, b) {
        return String(a.date || "") > String(b.date || "") ? -1 :
               String(a.date || "") < String(b.date || "") ? 1 : (b.id - a.id);
      });
    } else if (sort === "amount_desc" || sort === "amount_asc") {
      rows.sort(function (a, b) {
        var d = numOr(breakdownFields(a).paid) - numOr(breakdownFields(b).paid);
        return sort === "amount_desc" ? -d : d;
      });
    } else if (sort === "profit_desc") {
      rows.sort(function (a, b) {
        return numOr(breakdownFields(b).profit) - numOr(breakdownFields(a).profit);
      });
    }
    return rows;
  }

  function renderBookings() {
    var body = $("bookings-body");
    var rows = visibleBookings();
    body.innerHTML = "";
    if (!rows.length) {
      show($("bookings-empty"));
      $("bookings-empty").textContent = bookingsQuery
        ? "No rides match that search."
        : ($("bookings-status").value
            ? "No rides with this status on this page."
            : "No bookings yet.");
      renderBookingsPager();
      return;
    }
    hide($("bookings-empty"));
    rows.forEach(function (b) {
      var f = breakdownFields(b);
      var driverName = (b.driver && b.driver.name) || b.driver_name ||
        (b.assigned_driver_name ? "Assigned: " + b.assigned_driver_name : "— unassigned —");
      var route = b.route || ((b.pickup || "") + (b.dropoff ? " → " + b.dropoff : ""));
      var classBit = b.vehicle_class_label || "";
      var typeBit = b.ride_type === "hourly"
        ? "By the hour" + (b.hours ? " · " + b.hours + " h" : "")
        : (b.is_return ? "Return trip" : "");
      var tr = document.createElement("tr");
      tr.className = "row";
      tr.innerHTML =
        '<td data-label="Booking"><b>' + esc(b.booking_number || ("#" + b.id)) + "</b>" +
          '<div class="sub">#' + esc(String(b.id)) + "</div>" +
          (classBit ? '<div class="sub">' + esc(classBit) + "</div>" : "") +
          (typeBit ? '<div class="sub">' + esc(typeBit) + "</div>" : "") + "</td>" +
        '<td data-label="Customer">' + esc(b.customer_name || b.name || "—") +
          '<div class="sub">' + esc(b.phone || "") + "</div></td>" +
        '<td data-label="Route" style="min-width:190px">' + esc(route) + "</td>" +
        '<td data-label="Date &amp; time" style="white-space:nowrap">' + esc(whenLabel(b)) + "</td>" +
        '<td data-label="Driver">' + esc(driverName) + "</td>" +
        '<td class="num" data-label="Customer paid">' + esc(money(f.paid)) + "</td>" +
        '<td class="num" data-label="Driver share">' + esc(money(f.driver)) + "</td>" +
        '<td class="num" data-label="Toll">' + esc(money(f.toll)) + "</td>" +
        '<td class="num" data-label="Waiting">' + esc(money(f.waiting)) + "</td>" +
        '<td class="num" data-label="Extra dist.">' + esc(money(f.extra)) + "</td>" +
        '<td class="num" data-label="Tax">' + esc(money(f.tax)) + "</td>" +
        '<td class="num profit-num" data-label="Net profit">' + esc(money(f.profit)) + "</td>" +
        '<td data-label="Status">' + statusPill(b.status) + "</td>" +
        '<td data-label="Toll entry"><span class="toll-entry">' +
          '<input class="toll-input" type="number" min="0" step="0.01" value="' +
          esc(f.toll !== null && f.toll !== undefined ? f.toll : "") +
          '" aria-label="Toll for booking ' + esc(String(b.id)) + '">' +
          '<button class="btn sm toll-save" type="button">Save</button></span></td>' +
        '<td data-label=""><button class="btn ghost sm view-btn" type="button">View</button></td>';
      tr.addEventListener("click", function (e) {
        if (e.target.closest(".toll-entry")) return;
        loadBookingDetail(b.id);
      });
      tr.querySelector(".view-btn").addEventListener("click", function (e) {
        e.stopPropagation();
        loadBookingDetail(b.id);
      });
      tr.querySelector(".toll-save").addEventListener("click", function (e) {
        e.stopPropagation();
        saveToll(b.id, tr.querySelector(".toll-input").value);
      });
      tr.querySelector(".toll-input").addEventListener("click", function (e) {
        e.stopPropagation();
      });
      body.appendChild(tr);
    });
    renderBookingsPager();
  }

  function loadBookings() {
    api(bookingsUrl())
      .then(function (res) {
        if (!res.ok) throw new Error("bookings");
        var j = res.j;
        var list = asList(j, "bookings");
        /* The Overview shows the newest rides; a search only changes
           the Bookings tab, never the overview. */
        if (!bookingsQuery && bookingsPage === 1) renderTodayList(list);
        if (j && typeof j === "object" && !Array.isArray(j)) {
          bookingsTotal = Number(j.total) || 0;
          bookingsTotalPages = Number(j.pages) || 1;
          if (j.page && Number(j.page) !== bookingsPage) bookingsPage = Number(j.page);
        } else {
          bookingsTotal = list.length;
          bookingsTotalPages = 1;
        }
        bookingsRows = list;
        renderBookings();
      })
      .catch(function () {
        bookingsRows = [];
        $("bookings-body").innerHTML = "";
        show($("bookings-empty"));
        $("bookings-empty").textContent = "Could not load bookings.";
        renderBookingsPager();
      });
  }

  $("bookings-search").addEventListener("input", function () {
    clearTimeout(bookingsSearchTimer);
    bookingsSearchTimer = setTimeout(function () {
      bookingsQuery = $("bookings-search").value.trim();
      bookingsPage = 1;
      loadBookings();
    }, 300);
  });
  $("bookings-status").addEventListener("change", renderBookings);
  $("bookings-sort").addEventListener("change", renderBookings);
  $("bookings-prev").addEventListener("click", function () {
    if (bookingsPage <= 1) return;
    bookingsPage -= 1;
    loadBookings();
  });
  $("bookings-next").addEventListener("click", function () {
    if (bookingsPage >= bookingsTotalPages) return;
    bookingsPage += 1;
    loadBookings();
  });

  function saveToll(id, value, after) {
    var toll = value === "" ? 0 : Number(value);
    if (isNaN(toll) || toll < 0) { toast("Toll must be a number, 0 or more."); return; }
    api("/api/owner/bookings/" + encodeURIComponent(id) + "/toll", { body: { toll: toll } })
      .then(function (res) {
        if (res.ok) {
          toast("Toll saved for booking #" + id + ".");
          loadBookings();
          loadSummaryThenEnterSoft();
          loadAnalytics();
          if (after) after(true);
        } else {
          toast((res.j && res.j.error) || "Could not save the toll.");
          if (after) after(false);
        }
      })
      .catch(function () {
        toast("Could not save the toll.");
        if (after) after(false);
      });
  }

  /* ---------- Booking detail modal ---------- */
  function closeBookingDetail() { hide($("booking-detail-backdrop")); }
  $("booking-detail-backdrop").addEventListener("click", function (e) {
    if (e.target === $("booking-detail-backdrop")) closeBookingDetail();
  });

  function loadBookingDetail(id) {
    api("/api/owner/bookings/" + encodeURIComponent(id))
      .then(function (res) {
        if (!res.ok) { toast("Could not load booking #" + id + "."); return; }
        renderBookingDetail(res.j.booking || res.j);
      })
      .catch(function () { toast("Could not load booking #" + id + "."); });
  }

  function renderBookingDetail(b) {
    var f = breakdownFields(b);
    var driver = b.driver || {};
    var panel = $("booking-detail");
    var rows = [
      ["Booking", (b.booking_number || ("#" + (b.id || ""))) + " (#" + (b.id || "") + ")"],
      ["Status", statusLabel(b.status)],
      ["Pickup", b.pickup || "—"],
      ["Drop-off", b.dropoff || (b.ride_type === "hourly" ? "By the hour" : "—")],
      ["Date / time", whenLabel(b) || "—"],
      ["Ride type", b.ride_type === "hourly"
        ? "By the hour" + (b.hours ? " · " + b.hours + " hour(s)" : "")
        : (b.is_return ? "Return trip" : "One way")],
      ["Vehicle class", b.vehicle_class_label || "—"],
      ["Passengers", (b.passengers !== null && b.passengers !== undefined) ? String(b.passengers) : "—"],
      ["Miles", (b.miles !== null && b.miles !== undefined) ? String(b.miles) : "—"],
      ["Flight", b.flight_number
        ? (b.flight_number + (b.airline_name ? " · " + b.airline_name : "") +
           (b.terminal ? " · " + b.terminal : "")) : "—"],
      ["Customer", b.customer_name || b.name || "—"],
      ["Customer phone", b.phone || b.customer_phone || "—"],
      ["Customer email", b.email || b.customer_email || "—"],
      ["Referral code", b.referral_code_used || b.referral_code || "—"],
      ["Referral discount", money(f.referral_discount)],
      ["Driver", driver.name || b.driver_name || "—"],
      ["Driver phone", driver.phone || "—"],
      ["Car", [driver.car_year, driver.car_model, driver.car_colour].filter(Boolean).join(" · ") || "—"],
      ["Plate", driver.plate || "—"],
      ["Assigned driver", b.assigned_driver_name || "— (broadcast to all matching drivers)"],
      ["Completed at", b.completed_at ? fmtWhen(b.completed_at) : "—"],
      ["Payout paid", b.payout_paid ? "Yes" : "No"]
    ];
    panel.innerHTML =
      '<div class="close-row"><button type="button" class="btn ghost sm detail-close">Close</button></div>' +
      "<h3>Booking " + esc(b.booking_number || ("#" + String(b.id || ""))) +
      (b.vehicle_class_label ? " — " + esc(b.vehicle_class_label) : "") + "</h3>" +
      "<p>" + statusPill(b.status) + " &nbsp;" + esc(whenLabel(b)) + "</p>" +
      '<div class="detail-grid">' + rows.map(function (r) {
        return "<div><div class=\"k\">" + esc(r[0]) + "</div><div>" + esc(r[1]) + "</div></div>";
      }).join("") + "</div>" +
      '<div class="profit-lines">' +
        '<div class="row"><span>Customer payment</span><span class="pos amt">' + esc(money(f.paid)) + "</span></div>" +
        '<div class="row"><span>Fare</span><span class="amt">' + esc(money(f.fare)) + "</span></div>" +
        '<div class="row"><span>Driver share (incl. toll ' + esc(money(f.toll)) + ')</span><span class="neg amt">− ' + esc(money(f.driver)) + "</span></div>" +
        '<div class="row"><span>Waiting charge' +
          (b.waiting_minutes ? " (" + esc(String(b.waiting_minutes)) + " min)" : "") +
          '</span><span class="amt">' + esc(money(f.waiting)) + "</span></div>" +
        '<div class="row"><span>Extra distance charge' +
          (b.extra_miles !== null && b.extra_miles !== undefined
            ? " (" + esc(String(b.extra_miles)) + " extra miles)" : "") +
          '</span><span class="amt">' + esc(money(f.extra)) + "</span></div>" +
        '<div class="row"><span>Tax</span><span class="amt">' + esc(money(f.tax)) + "</span></div>" +
        '<div class="row total"><span>Net profit</span><span class="amt">' + esc(money(f.profit)) + "</span></div>" +
      "</div>" +
      /* Per-ride maths (owner order 2026-12-11): the formula with
         this ride's own numbers, so the profit is never a mystery
         total. Customer paid = fare total; profit = fare total +
         waiting − driver pay − tax. */
      "<div class=\"math-line\">Maths: " + esc(money(f.paid)) + " fare total + " +
      esc(money(f.waiting)) + " waiting − " + esc(money(f.driver)) +
      " driver pay (slab + toll) − " + esc(money(f.tax)) + " tax = " +
      esc(money(f.profit)) + " profit</div>";
    panel.querySelector(".detail-close").addEventListener("click", closeBookingDetail);

    /* Toll edit (kept from the old dashboard; the server refuses
       toll changes after a ride is completed and says why). */
    var tollBox = document.createElement("div");
    tollBox.className = "detail-section";
    tollBox.innerHTML = "<h4>Toll for this ride</h4>" +
      '<div class="toll-edit"><input type="number" min="0" step="0.01" class="detail-toll-input" value="' +
      esc(f.toll !== null && f.toll !== undefined ? f.toll : "") +
      '" aria-label="Toll for this booking">' +
      '<button type="button" class="btn sm">Save toll</button></div>' +
      '<p class="zero-note">The toll is collected from the customer and passed to the driver — it never counts as profit.</p>';
    tollBox.querySelector("button").addEventListener("click", function () {
      saveToll(b.id, tollBox.querySelector(".detail-toll-input").value, function (ok) {
        if (ok) loadBookingDetail(b.id);
      });
    });
    panel.appendChild(tollBox);

    /* Edit + Cancel (owner order 2026-12-15): when a customer asks
       to change or cancel a ride, the owner edits/cancels it right
       here. Cancel asks refund-or-keep explicitly — money never
       moves on a guess. Completed/cancelled/no-show: no options. */
    if (["cancelled", "completed", "no_show"].indexOf(b.status) === -1) {
      var editBox = document.createElement("div");
      editBox.className = "detail-section";
      var cls = b.vehicle_class || "sedan";
      editBox.innerHTML = "<h4>Edit this booking</h4>" +
        '<div class="edit-grid">' +
        '<div><label>Customer name</label><input class="e-name" value="' + esc(b.customer_name || "") + '"></div>' +
        '<div><label>Customer phone</label><input class="e-phone" value="' + esc(b.phone || "") + '"></div>' +
        '<div><label>Customer email</label><input class="e-email" value="' + esc(b.email || "") + '"></div>' +
        '<div><label>Passengers</label><input class="e-passengers" type="number" min="1" max="20" value="' + esc(b.passengers || 1) + '"></div>' +
        '<div><label>Pickup</label><input class="e-pickup" value="' + esc(b.pickup || "") + '"></div>' +
        '<div><label>Drop-off</label><input class="e-dropoff" value="' + esc(b.dropoff || "") + '"></div>' +
        '<div><label>Date (MM/DD/YYYY)</label><input class="e-date" value="' + esc(fmtDate(b.date)) + '"></div>' +
        '<div><label>Time (AM/PM)</label><input class="e-time" value="' + esc(fmtTime(b.time)) + '"></div>' +
        '<div><label>Vehicle class</label><select class="e-class">' +
        '<option value="sedan"' + (cls === "sedan" ? " selected" : "") + '>Business Class</option>' +
        '<option value="suv"' + (cls === "suv" ? " selected" : "") + '>Business SUV</option>' +
        '<option value="first"' + (cls === "first" ? " selected" : "") + '>First Class</option>' +
        "</select></div>" +
        '<div><label>Flight number</label><input class="e-flight" value="' + esc(b.flight_number || "") + '"></div>' +
        "</div>" +
        '<div class="edit-actions"><button type="button" class="btn sm e-save">Save changes</button></div>' +
        '<p class="zero-note">Changing pickup/drop-off or class recalculates the fare.</p>';
      editBox.querySelector(".e-save").addEventListener("click", function () {
        var q = function (s) { return editBox.querySelector(s).value.trim(); };
        api("/api/owner/bookings/" + encodeURIComponent(b.id) + "/edit", { body: {
          customer_name: q(".e-name"), phone: q(".e-phone"), email: q(".e-email"),
          passengers: Number(q(".e-passengers")) || 1,
          pickup: q(".e-pickup"), dropoff: q(".e-dropoff"),
          date: q(".e-date"), time: q(".e-time"),
          vehicle_class: q(".e-class"), flight_number: q(".e-flight")
        } }).then(function (res) {
          if (res.ok) {
            toast("Booking " + (b.booking_number || ("#" + b.id)) + " updated.");
            loadBookings(); loadBookingDetail(b.id);
          } else {
            toast((res.j && res.j.error) || "Could not save the changes.");
          }
        }).catch(function () { toast("Could not save the changes."); });
      });
      panel.appendChild(editBox);

      var cancelBox = document.createElement("div");
      cancelBox.className = "detail-section";
      cancelBox.innerHTML = "<h4>Cancel this booking</h4>" +
        '<p class="zero-note">Customer asked to cancel? Choose: refund the customer in full, or keep the full charge.</p>' +
        '<div class="edit-actions">' +
        '<button type="button" class="btn sm c-refund">Cancel + refund customer</button>' +
        '<button type="button" class="btn sm danger c-keep">Cancel + keep charge</button></div>';
      var doCancel = function (refund) {
        var label = b.booking_number || ("#" + b.id);
        if (!window.confirm("Cancel booking " + label + (refund
          ? " and refund the customer in full?"
          : " and keep the full charge?"))) return;
        api("/api/owner/bookings/" + encodeURIComponent(b.id) + "/cancel",
            { body: { refund: refund } })
          .then(function (res) {
            if (res.ok) {
              toast("Booking " + label + " cancelled" +
                (res.j && res.j.refund ? " — refunded." :
                 res.j && res.j.refund_pending ? " — refund pending, check payments." :
                 " — charge kept."));
              loadBookings(); loadSummaryThenEnterSoft(); loadBookingDetail(b.id);
            } else {
              toast((res.j && res.j.error) || "Could not cancel this booking.");
            }
          }).catch(function () { toast("Could not cancel this booking."); });
      };
      cancelBox.querySelector(".c-refund").addEventListener("click", function () { doCancel(true); });
      cancelBox.querySelector(".c-keep").addEventListener("click", function () { doCancel(false); });
      panel.appendChild(cancelBox);
    }

    /* Dispatcher-lite: on a paid booking still waiting for a driver,
       the owner can assign it to one specific driver — or clear the
       assignment to broadcast it again. */
    if (b.status === "offered") {
      var assignBox = document.createElement("div");
      assignBox.className = "detail-section";
      assignBox.innerHTML = "<h4>Assign a driver</h4>";
      var wrap = document.createElement("div");
      wrap.className = "assign-box";
      var sel = document.createElement("select");
      sel.setAttribute("aria-label", "Assign to a driver");
      var none = document.createElement("option");
      none.value = "";
      none.textContent = "Choose a driver…";
      sel.appendChild(none);
      (allDrivers || []).forEach(function (d) {
        var opt = document.createElement("option");
        opt.value = String(d.id);
        opt.textContent = d.name + " — " + (d.car_model || d.car || "") +
          (d.vehicle_class_label ? " (" + d.vehicle_class_label + ")" : "");
        if (b.assigned_driver_id && Number(b.assigned_driver_id) === Number(d.id)) opt.selected = true;
        sel.appendChild(opt);
      });
      var assignBtn = document.createElement("button");
      assignBtn.className = "btn sm";
      assignBtn.type = "button";
      assignBtn.textContent = "Assign to this driver";
      assignBtn.addEventListener("click", function () {
        if (!sel.value) { toast("Choose a driver first."); return; }
        assignBooking(b.id, Number(sel.value));
      });
      wrap.appendChild(sel);
      wrap.appendChild(assignBtn);
      var acceptBtn = document.createElement("button");
      acceptBtn.className = "btn sm"; acceptBtn.type = "button";
      acceptBtn.textContent = "Accept booking";
      acceptBtn.addEventListener("click", function () {
        if (!sel.value) { toast("Choose a driver first."); return; }
        api("/api/owner/bookings/" + encodeURIComponent(b.id) + "/accept",
            { body: { driver_id: Number(sel.value) } }).then(function (res) {
          if (!res.ok) { toast((res.j && res.j.error) || "Could not accept."); return; }
          toast("Booking accepted."); loadBookings(); loadBookingDetail(b.id);
        });
      });
      wrap.appendChild(acceptBtn);
      var rejectBtn = document.createElement("button");
      rejectBtn.className = "btn danger sm"; rejectBtn.type = "button";
      rejectBtn.textContent = "Reject booking";
      rejectBtn.addEventListener("click", function () {
        if (!window.confirm("Reject this booking and refund the customer in full?")) return;
        api("/api/owner/bookings/" + encodeURIComponent(b.id) + "/reject", { body: {} })
          .then(function (res) {
            if (!res.ok) { toast((res.j && res.j.error) || "Could not reject."); return; }
            toast("Booking rejected."); loadBookings(); loadBookingDetail(b.id);
          });
      });
      wrap.appendChild(rejectBtn);
      if (b.assigned_driver_id) {
        var clearBtn = document.createElement("button");
        clearBtn.className = "btn ghost sm";
        clearBtn.type = "button";
        clearBtn.textContent = "Clear assignment (broadcast again)";
        clearBtn.addEventListener("click", function () { assignBooking(b.id, null); });
        wrap.appendChild(clearBtn);
      }
      assignBox.appendChild(wrap);
      panel.appendChild(assignBox);
    }

    /* Test dispatch (owner order 2026-12-13): demo driver accept +
       live tracking with NO real payment. One tap dispatches this
       booking as driver Azher from JFK via the owner-only
       test-dispatch endpoint (PIN session already required to be
       here); afterwards the tracking link opens the customer view. */
    if (b.status === "awaiting_payment" || b.status === "offered") {
      var testBox = document.createElement("div");
      testBox.className = "detail-section";
      testBox.innerHTML = "<h4>Test dispatch (no payment)</h4>" +
        '<p class="zero-note">Demo only: driver Azher accepts and ' +
        "comes on the way from JFK so live tracking can be seen. " +
        "No card is charged.</p>";
      var testBtn = document.createElement("button");
      testBtn.className = "btn sm";
      testBtn.type = "button";
      testBtn.textContent = "Test dispatch — driver Azher";
      testBtn.addEventListener("click", function () {
        testBtn.disabled = true;
        testBtn.textContent = "Dispatching…";
        api("/api/owner/bookings/" + encodeURIComponent(b.id) + "/test-dispatch",
            { body: { driver_name: "Azher", lat: 40.6413, lng: -73.7781 } })
          .then(function (res) {
            if (res.ok) {
              toast("Test dispatch done — driver Azher is on the way. No payment taken.");
              loadBookings();
              var url = (res.j && res.j.tracking_url) || ("/?booking=" + b.id);
              var link = document.createElement("a");
              link.href = url;
              link.textContent = "Open live tracking";
              link.className = "btn sm";
              link.style.display = "inline-block";
              link.style.marginLeft = "8px";
              testBtn.replaceWith(link);
            } else {
              testBtn.disabled = false;
              testBtn.textContent = "Test dispatch — driver Azher";
              toast((res.j && res.j.error) || "Test dispatch failed.");
            }
          })
          .catch(function () {
            testBtn.disabled = false;
            testBtn.textContent = "Test dispatch — driver Azher";
            toast("Test dispatch failed.");
          });
      });
      testBox.appendChild(testBtn);
      panel.appendChild(testBox);
    }

    /* Payments recorded for this booking. */
    if (Array.isArray(b.payments) && b.payments.length) {
      var payBox = document.createElement("div");
      payBox.className = "detail-section";
      payBox.innerHTML = "<h4>Payments</h4>" + b.payments.map(function (p) {
        var bits = [money(p.amount), p.status || ""];
        if (p.brand || p.last4) bits.push([p.brand, p.last4 ? "••••" + p.last4 : ""].filter(Boolean).join(" "));
        if (p.test) bits.push("test");
        return '<div class="feed-item"><div class="grow"><div class="body">' +
          esc(bits.filter(Boolean).join(" · ")) + '</div></div>' +
          '<time>' + esc(fmtWhen(p.created_at)) + "</time></div>";
      }).join("");
      panel.appendChild(payBox);
    }

    /* Ride events. */
    if (Array.isArray(b.events) && b.events.length) {
      var evBox = document.createElement("div");
      evBox.className = "detail-section";
      evBox.innerHTML = "<h4>Ride events</h4>" + b.events.map(function (e) {
        return '<div class="feed-item"><div class="grow"><div class="body">' +
          esc(e.message || e.type || "") + '</div></div>' +
          '<time>' + esc(fmtWhen(e.created_at)) + "</time></div>";
      }).join("");
      panel.appendChild(evBox);
    }

    /* Emergency cancels inside the 2-hour window (owner decision
       2026-11-18): read-only information — reason, automatic
       judgment, suspension or not. No action required. */
    if (Array.isArray(b.emergency_cancels) && b.emergency_cancels.length) {
      var ecBox = document.createElement("div");
      ecBox.className = "detail-section emergency-cancels";
      var ecHtml = "<h4>Emergency cancels</h4>";
      b.emergency_cancels.forEach(function (c) {
        ecHtml += '<div class="emergency-cancel">' +
          "<div><strong>" + esc(c.driver_name || "Driver") + "</strong> — " + esc(fmtWhen(c.created_at)) + "</div>" +
          "<div>Reason: " + esc(c.reason_label || c.reason || "") +
          (c.detail ? " — " + esc(c.detail) : "") + "</div>" +
          "<div>Automatic judgment: " + esc(c.judgment || "") +
          (c.flagged ? " (flagged for owner review)" : "") + "</div>" +
          "<div>" + (c.suspended_until
            ? "Driver app blocked until " + esc(fmtWhen(c.suspended_until))
            : "No suspension") + "</div></div>";
      });
      ecBox.innerHTML = ecHtml;
      panel.appendChild(ecBox);
    }

    show($("booking-detail-backdrop"));
  }

  function assignBooking(id, driverId) {
    api("/api/owner/bookings/" + encodeURIComponent(id) + "/assign",
        { body: { driver_id: driverId } })
      .then(function (res) {
        if (res.ok) {
          toast(driverId ? "Driver assigned to booking #" + id + "."
                         : "Assignment cleared — booking #" + id + " is broadcast again.");
          loadBookings();
          loadBookingDetail(id);
        } else {
          toast((res.j && res.j.error) || "Could not assign that driver.");
        }
      })
      .catch(function () { toast("Could not assign that driver."); });
  }

  /* ---------- Profit tab ----------
     Daily / Weekly / Monthly / Till date sub-tabs. Every figure
     comes from GET /api/owner/profit; nothing is calculated here.
     The per-ride table pages 10 at a time, like Bookings. */
  var profitPeriod = "tilldate";
  var profitPage = 1;
  var profitTotalPages = 1;
  var profitTotal = 0;
  var PROFIT_PER_PAGE = 10;
  var PROFIT_LABELS = { daily: "Daily", weekly: "Weekly", monthly: "Monthly", tilldate: "Till date" };

  function profitPeriodLabel(j, period) {
    if (period === "daily") return "Today";
    if (period === "weekly") return fmtDate(j.week_start) + " – " + fmtDate(j.week_end);
    if (period === "monthly") return j.month_label || "This month";
    return "All time";
  }

  function renderProfit(j) {
    var periods = j.periods || {};
    var active = periods[j.period] || periods.tilldate || {};
    var label = profitPeriodLabel(j, j.period || "tilldate");
    $("profit-total").textContent = money(pick(active, ["profit"]));
    $("profit-total-hint").textContent = label;
    $("profit-paid").textContent = money(pick(active, ["customer_paid"]));
    $("profit-paid-hint").textContent = "Customer payments · " + label;
    $("profit-driver").textContent = money(pick(active, ["driver_pay"]));
    $("profit-rides").textContent = String(pick(active, ["rides"]) || 0);
    $("profit-rides-heading").textContent = "Rides · " + (PROFIT_LABELS[j.period] || "Till date");
    $("profit-breakdown-title").textContent =
      "How this profit is calculated — " + label;
    $("profit-line-paid").textContent = money(pick(active, ["customer_paid"]));
    $("profit-line-driver").textContent = "− " + money(pick(active, ["driver_pay"]));
    $("profit-line-total").textContent = money(pick(active, ["profit"]));

    $("profit-periods").innerHTML = ["daily", "weekly", "monthly", "tilldate"].map(function (p) {
      var row = periods[p] || {};
      var name = PROFIT_LABELS[p] +
        (p === "weekly" && j.week_start ? " (" + fmtDateShort(j.week_start) + " – " + fmtDateShort(j.week_end) + ")" : "") +
        (p === "monthly" && j.month_label ? " (" + j.month_label + ")" : "");
      return '<div class="row"><span>' + esc(name) +
        ' <span class="small">· ' + esc(String(row.rides || 0)) + " rides</span></span>" +
        '<span class="amt' + (p === j.period ? " pos" : "") + '">' +
        esc(money(row.profit)) + "</span></div>";
    }).join("");

    var list = asList(j, "rides");
    var body = $("profit-body");
    body.innerHTML = "";
    if (!list.length) {
      show($("profit-empty"));
      $("profit-empty").textContent = "No completed & paid rides in this period yet — " + money(0) + " profit.";
      renderProfitPager();
      return;
    }
    hide($("profit-empty"));
    list.forEach(function (r) {
      var tr = document.createElement("tr");
      tr.className = "row";
      tr.innerHTML =
        '<td data-label="Ride">' + esc(r.route || "—") +
          '<div class="sub">#' + esc(String(r.id)) +
          (r.vehicle_class_label ? " · " + esc(r.vehicle_class_label) : "") + "</div></td>" +
        '<td data-label="Customer">' + esc(r.customer_name || "—") + "</td>" +
        '<td data-label="Date">' + esc(fmtDate(r.date)) + "</td>" +
        '<td class="num" data-label="Customer paid">' + esc(money(r.customer_paid)) + "</td>" +
        '<td class="num" data-label="Driver got">' + esc(money(r.driver_earnings)) + "</td>" +
        '<td class="num profit-num" data-label="Profit">' + esc(money(r.profit)) + "</td>";
      tr.addEventListener("click", function () { loadBookingDetail(r.id); });
      body.appendChild(tr);
    });
    renderProfitPager();
  }

  function renderProfitPager() {
    var pager = $("profit-pager");
    if (!pager) return;
    if (profitTotal === 0) { hide(pager); return; }
    show(pager);
    $("profit-page-info").textContent =
      "Page " + profitPage + " of " + Math.max(profitTotalPages, 1) +
      " · " + profitTotal + " ride" + (profitTotal === 1 ? "" : "s");
    $("profit-prev").disabled = profitPage <= 1;
    $("profit-next").disabled = profitPage >= profitTotalPages;
  }

  function loadProfit() {
    api("/api/owner/profit?period=" + encodeURIComponent(profitPeriod) +
        "&page=" + profitPage + "&per_page=" + PROFIT_PER_PAGE)
      .then(function (res) {
        if (!res.ok) throw new Error("profit");
        var j = res.j;
        profitTotal = Number(j.total_rides) || 0;
        profitTotalPages = Number(j.pages) || 1;
        if (j.page && Number(j.page) !== profitPage) profitPage = Number(j.page);
        if (j.period) profitPeriod = j.period;
        renderProfit(j);
      })
      .catch(function () {
        $("profit-body").innerHTML = "";
        show($("profit-empty"));
        $("profit-empty").textContent = "Could not load profit.";
        renderProfitPager();
      });
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-profit-period]"), function (btn) {
    btn.addEventListener("click", function () {
      var period = btn.getAttribute("data-profit-period");
      if (!PROFIT_LABELS[period] || period === profitPeriod) return;
      profitPeriod = period;
      profitPage = 1;
      Array.prototype.forEach.call(document.querySelectorAll("[data-profit-period]"), function (b) {
        var active = b.getAttribute("data-profit-period") === period;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", active ? "true" : "false");
      });
      loadProfit();
    });
  });
  $("profit-prev").addEventListener("click", function () {
    if (profitPage <= 1) return;
    profitPage -= 1;
    loadProfit();
  });
  $("profit-next").addEventListener("click", function () {
    if (profitPage >= profitTotalPages) return;
    profitPage += 1;
    loadProfit();
  });

  /* ---------- Generic confirmation modal ---------- */
  var confirmAction = null;
  function openConfirm(title, bodyHtml, okLabel, action) {
    $("confirm-title").textContent = title;
    $("confirm-body").innerHTML = bodyHtml;
    $("confirm-error").textContent = "";
    $("confirm-ok").textContent = okLabel || "Confirm";
    $("confirm-ok").disabled = false;
    confirmAction = action;
    show($("confirm-modal"));
  }
  function closeConfirm() {
    confirmAction = null;
    hide($("confirm-modal"));
  }
  $("confirm-cancel").addEventListener("click", closeConfirm);
  $("confirm-modal").addEventListener("click", function (e) {
    if (e.target === $("confirm-modal")) closeConfirm();
  });
  $("confirm-ok").addEventListener("click", function () {
    if (confirmAction) confirmAction();
  });

  /* ---------- Driver payouts (Payments tab) ----------
     Weekly tallies per driver, each due 14 days after its week
     starts. Mark-as-paid asks in a confirmation modal first;
     the statement link downloads that week's CSV. */
  function loadPayouts() {
    api("/api/owner/payouts")
      .then(function (res) {
        if (!res.ok) throw new Error("payouts");
        var list = asList(res.j, "payouts");
        var body = $("payouts-body");
        body.innerHTML = "";
        var paidTotal = 0;
        var nextDue = null;
        attention.payouts = 0;
        list.forEach(function (p) {
          var paid = p.paid === true || p.status === "paid";
          if (paid) paidTotal += numOr(p.total_earnings);
          else {
            attention.payouts += 1;
            if (p.due_date && (!nextDue || p.due_date < nextDue)) nextDue = p.due_date;
          }
        });
        $("pay-paid-total").textContent = money(paidTotal);
        $("pay-next-due").textContent = nextDue ? fmtDate(nextDue) : "—";
        renderAttention();
        if (!list.length) {
          show($("payouts-empty"));
          $("payouts-empty").textContent = "No completed rides yet — nothing owed, " + money(0) + ".";
          return;
        }
        hide($("payouts-empty"));
        list.forEach(function (p) {
          var paid = p.paid === true || p.status === "paid";
          var driverName = p.driver_name || "Driver";
          var ridesHtml = "";
          if (Array.isArray(p.rides) && p.rides.length) {
            ridesHtml = "<details><summary class=\"small\" style=\"cursor:pointer;padding:4px 0\">" +
              p.rides.length + " ride" + (p.rides.length === 1 ? "" : "s") + "</summary>" +
              p.rides.map(function (r) {
                return '<div class="small">#' + esc(String(r.id)) + " · " +
                  esc(fmtDate(r.completed_date || r.date)) + " · " + esc(r.route || "") +
                  " · " + esc(money(r.earnings)) + "</div>";
              }).join("") + "</details>";
          }
          var statementUrl = "/api/owner/payouts/statement?driver_id=" +
            encodeURIComponent(p.driver_id) + "&week_index=" + encodeURIComponent(p.index);
          var tr = document.createElement("tr");
          tr.innerHTML =
            '<td data-label="Driver"><b>' + esc(driverName) + "</b>" +
              '<div class="sub">' + esc(p.driver_phone || "") + "</div>" +
              (p.payout_ready === false
                ? '<div class="sub" style="color:var(--amber)">Bank details needed before payout</div>' : "") +
              ridesHtml + "</td>" +
            '<td data-label="Payout week">' + esc(fmtDate(p.start)) + " – " + esc(fmtDate(p.end)) + "</td>" +
            '<td data-label="Due date">' + esc(fmtDate(p.due_date)) + "</td>" +
            '<td class="num" data-label="Rides">' + esc(String(pick(p, ["ride_count", "rides"]) || 0)) + "</td>" +
            '<td class="num" data-label="Fares">' + esc(money(pick(p, ["total_fares", "fares"]))) + "</td>" +
            '<td class="num" data-label="Waiting">' + esc(money(pick(p, ["total_waiting", "waiting"]))) + "</td>" +
            '<td class="num" data-label="Tax">' + esc(money(pick(p, ["total_tax", "tax"]))) + "</td>" +
            '<td class="num" data-label="Owner profit">' + esc(money(pick(p, ["total_profit", "profit"]))) + "</td>" +
            '<td class="num" data-label="Amount">' +
              '<div class="sub">Gross pay ' + esc(money(p.gross_pay)) + "</div>" +
              '<div class="sub">− Bank charge ' + esc(money(p.bank_charge)) + "</div>" +
              '<div style="font-weight:650">= Net pay ' + esc(money(p.net_pay)) + "</div>" +
              (p.payout_request
                ? '<div class="sub">' + esc(payoutRequestLabel(p)) + "</div>"
                : (p.mercury_recipient_ready === false
                    ? '<div class="sub" style="color:var(--amber)">Mercury recipient needed</div>' : "")) +
              "</td>" +
            '<td data-label="Status"><span class="pill ' + (paid ? "paid" : "unpaid") + '">' +
              (paid ? "Paid" : "Unpaid") + "</span></td>" +
            '<td data-label=""><span class="feed-actions" style="margin:0;justify-content:flex-end">' +
              (paid ? "" : '<button class="btn sm mark-paid-btn" type="button">Mark as paid</button>') +
              '<a class="btn ghost sm" href="' + esc(statementUrl) + '">Statement</a>' +
            "</span></td>";
          if (!paid) {
            tr.querySelector(".mark-paid-btn").addEventListener("click", function () {
              confirmMarkPayoutPaid(p, driverName);
            });
          }
          body.appendChild(tr);
        });
      })
      .catch(function () {
        $("payouts-body").innerHTML = "";
        show($("payouts-empty"));
        $("payouts-empty").textContent = "Could not load payouts.";
      });
  }

  function payoutRequestLabel(p) {
    var r = p.payout_request || {};
    if (r.is_test) return "Test request only — no money moved";
    if (r.status === "awaiting_recipient") return "Request prepared — Mercury recipient needed";
    if (r.status === "prepared") return "Request prepared — approve in Mercury app";
    if (r.status === "awaiting_owner_approval") return "Mercury request sent — approve in Mercury app";
    if (r.status === "paid") return "Paid";
    return "Request: " + (r.status || "");
  }

  function confirmMarkPayoutPaid(p, driverName) {
    var amount = money(pick(p, ["total_earnings", "total", "amount"]));
    openConfirm("Mark this payout as paid?",
      "<p>Driver: <b style=\"color:#fff\">" + esc(driverName) + "</b><br>" +
      "Week: " + esc(fmtDate(p.start)) + " – " + esc(fmtDate(p.end)) +
      " · due " + esc(fmtDate(p.due_date)) + "<br>" +
      "Rides: " + esc(String(pick(p, ["ride_count", "rides"]) || 0)) + "<br>" +
      "Gross pay: " + esc(money(p.gross_pay)) +
      " − Bank charge: " + esc(money(p.bank_charge)) +
      " = Net pay: <b style=\"color:#fff\">" + esc(money(p.net_pay)) + "</b></p>" +
      "<p style=\"margin-top:10px\">Only confirm after you have actually paid the driver. " +
      "This updates the records; it does not send money.</p>",
      "Yes, paid " + amount,
      function () {
        $("confirm-ok").disabled = true;
        api("/api/owner/payouts/mark-paid",
            { body: { driver_id: p.driver_id, week_index: p.index } })
          .then(function (res) {
            if (res.ok) {
              closeConfirm();
              toast("Week marked paid for " + driverName + ".");
              loadPayouts();
              loadSummaryThenEnterSoft();
              loadBookings();
              loadAnalytics();
              loadDriverStats();
            } else {
              $("confirm-ok").disabled = false;
              $("confirm-error").textContent =
                (res.j && res.j.error) || "Could not mark this week paid.";
            }
          })
          .catch(function () {
            $("confirm-ok").disabled = false;
            $("confirm-error").textContent = "Could not mark this week paid.";
          });
      });
  }

  /* ---------- Notifications (urgent first) ----------
     GET /api/owner/notifications -> {notifications, urgent_count,
     unread_support}. Badges on the nav follow urgent + unread. */
  function notificationIcon(type, priority) {
    if (priority === "urgent" || priority === "high") return "!";
    var t = String(type || "");
    if (t.indexOf("booking") !== -1) return "▤";
    if (t.indexOf("cancel") !== -1) return "✕";
    if (t.indexOf("document") !== -1 || t.indexOf("expir") !== -1) return "◷";
    if (t.indexOf("driver") !== -1) return "◎";
    if (t.indexOf("payout") !== -1 || t.indexOf("payment") !== -1) return "$";
    if (t.indexOf("support") !== -1) return "✉";
    return "♪";
  }

  /* 🗑 delete button on each alert/notification card (owner
     2026-12-22). Deletes only that card; the booking/support
     record behind it is kept. */
  function deleteAlertButton(key) {
    if (!key) return "";
    return '<button type="button" class="notif-delete-btn" ' +
      'data-delete-notification="' + esc(String(key)) + '" ' +
      'aria-label="Delete this alert" title="Delete">🗑</button>';
  }
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest
      ? ev.target.closest("[data-delete-notification]") : null;
    if (!btn) return;
    var key = btn.getAttribute("data-delete-notification");
    if (!window.confirm("Delete this alert?")) return;
    btn.disabled = true;
    api("/api/owner/notifications/delete", { body: { id: key } })
      .then(function (res) {
        if (res.ok) {
          var row = btn.closest(".feed-item, .mini-row");
          if (row) row.remove();
          loadNotifications();
          loadAlerts();
        } else {
          btn.disabled = false;
          window.alert("Could not delete this alert. Please try again.");
        }
      })
      .catch(function () {
        btn.disabled = false;
        window.alert("Could not delete this alert. Please try again.");
      });
  });

  function loadNotifications() {
    api("/api/owner/notifications")
      .then(function (res) {
        var feed = $("notifications-feed");
        if (!res.ok) {
          feed.innerHTML = '<div class="empty">No notifications yet.</div>';
          return;
        }
        var j = res.j || {};
        var list = asList(j, "notifications").slice();
        /* Urgent first, then newest — even if the server order differs. */
        var rank = { urgent: 0, high: 1, normal: 2, low: 3 };
        list.sort(function (a, b) {
          var ra = rank[String(a.priority || "normal").toLowerCase()];
          var rb = rank[String(b.priority || "normal").toLowerCase()];
          if (ra === undefined) ra = 2;
          if (rb === undefined) rb = 2;
          if (ra !== rb) return ra - rb;
          return String(b.created_at || "") < String(a.created_at || "") ? -1 : 1;
        });
        var urgent = (j.urgent_count !== undefined && j.urgent_count !== null)
          ? Number(j.urgent_count)
          : list.filter(function (n) {
              var p = String(n.priority || "").toLowerCase();
              return p === "urgent" || p === "high";
            }).length;
        attention.urgent = urgent;
        setBadge(["nav-notif-badge", "bottom-notif-badge", "top-notif-badge"], urgent);
        if (j.unread_support !== undefined && j.unread_support !== null) {
          setBadge(["nav-support-badge", "bottom-support-badge"], Number(j.unread_support));
        }
        renderAttention();
        if (!list.length) {
          feed.innerHTML = '<div class="empty">No notifications yet. Booking problems, cancellations, expiring documents and unpaid payouts will appear here.</div>';
          return;
        }
        feed.innerHTML = list.map(function (n) {
          var p = String(n.priority || "normal").toLowerCase();
          var urgentItem = p === "urgent" || p === "high";
          var title = n.title || n.message || n.type || "Notification";
          var detail = n.title ? (n.message || "") : "";
          return '<div class="feed-item">' +
            '<div class="feed-ico' + (urgentItem ? " urgent" : p === "normal" ? "" : " warn") + '">' +
              esc(notificationIcon(n.type, p)) + "</div>" +
            '<div class="grow">' +
              (urgentItem ? '<div class="urgent-tag">Urgent</div>' : "") +
              '<div class="t">' + esc(title) + "</div>" +
              (detail ? '<div class="d">' + esc(detail) + "</div>" : "") +
              (n.booking_id ? '<div class="d">Booking #' + esc(String(n.booking_id)) + "</div>" : "") +
            "</div>" +
            "<time>" + esc(fmtWhen(n.created_at)) + "</time>" +
            deleteAlertButton(n.id) + "</div>";
        }).join("");
      })
      .catch(function () {
        $("notifications-feed").innerHTML = '<div class="empty">Could not load notifications.</div>';
      });
  }

  /* ---------- Booking alerts (preserved feed) ---------- */
  function loadAlerts() {
    api("/api/owner/alerts")
      .then(function (res) {
        if (!res.ok) throw new Error("alerts");
        var list = asList(res.j, "alerts");
        var feed = $("alerts-feed");
        renderDashAlerts(list);
        if (!list.length) { feed.innerHTML = '<div class="empty">No alerts yet.</div>'; return; }
        feed.innerHTML = list.map(function (a) {
          var text = a.message || a.text || a.event || a.type || "";
          var when = a.created_at || a.timestamp || a.time || "";
          var ref = a.booking_id ? " · Booking #" + a.booking_id : "";
          return '<div class="feed-item"><div class="feed-ico">▤</div>' +
            '<div class="grow"><div class="body">' + esc(text) + "</div>" +
            '<div class="d">' + esc(ref.replace(/^ · /, "")) + "</div></div>" +
            "<time>" + esc(fmtWhen(when)) + "</time>" +
            deleteAlertButton(a.id ? "booking-event-" + a.id : "") +
            "</div>";
        }).join("");
      })
      .catch(function () { $("alerts-feed").innerHTML = '<div class="empty">Could not load alerts.</div>'; });
  }

  /* ---------- Messages outbox (preserved, Support tab) ---------- */
  function loadOutbox() {
    api("/api/owner/outbox")
      .then(function (res) {
        if (!res.ok) throw new Error("outbox");
        var list = asList(res.j, "messages");
        if (!list.length) list = asList(res.j, "outbox");
        var feed = $("outbox-feed");
        if (!list.length) { feed.innerHTML = '<div class="empty">No messages recorded yet.</div>'; return; }
        feed.innerHTML = list.map(function (m) {
          var channel = m.channel || m.type || "Message";
          var to = m.recipient || m.to || m.phone || m.email || "";
          var when = m.created_at || m.timestamp || m.time || "";
          var body = m.body || m.message || m.text || "";
          var subject = m.subject ? '<div class="t">' + esc(m.subject) + "</div>" : "";
          var state = m.sent_at ? "Sent" : "Queued";
          return '<div class="feed-item"><div class="grow">' +
            '<div class="ch">' + esc(channel) + (to ? " → " + esc(to) : "") + " · " + state + "</div>" +
            subject + '<div class="body">' + esc(body) + "</div></div>" +
            "<time>" + esc(fmtWhen(when)) + "</time></div>";
        }).join("");
      })
      .catch(function () { $("outbox-feed").innerHTML = '<div class="empty">Could not load the outbox.</div>'; });
  }

  /* ---------- Support messages ----------
     Filters: All / Unread / Flagged / Lost items. Mark-read and a
     reply box per message; replies are stored with the message —
     chat messages carry no customer contact details, so nothing is
     delivered to the customer (the server says so in its note). */
  var supportMessages = [];
  var supportFilter = "all";

  function isLostItem(m) {
    var cat = String(m.category || "").toLowerCase();
    if (cat.indexOf("lost") !== -1) return true;
    return /\b(lost|forgot|left behind|left my|left in)\b/i.test(String(m.text || ""));
  }

  function loadSupportMessages() {
    api("/api/owner/support-messages")
      .then(function (res) {
        if (!res.ok) throw new Error("support");
        supportMessages = asList(res.j, "messages");
        attention.support = supportMessages.filter(function (m) { return !!m.flagged; }).length;
        var unread = supportMessages.filter(function (m) { return !m.read; }).length;
        setBadge(["nav-support-badge", "bottom-support-badge"], unread);
        renderAttention();
        renderSupportMessages();
      })
      .catch(function () {
        $("support-feed").innerHTML = '<div class="empty">Could not load support messages.</div>';
      });
  }

  function renderSupportMessages() {
    var feed = $("support-feed");
    var list = supportMessages.filter(function (m) {
      if (supportFilter === "unread") return !m.read;
      if (supportFilter === "flagged") return !!m.flagged;
      if (supportFilter === "lost") return isLostItem(m);
      return true;
    });
    if (!list.length) {
      feed.innerHTML = '<div class="empty">' +
        (supportMessages.length
          ? "No messages in this filter."
          : "No support messages yet.") + "</div>";
      return;
    }
    feed.innerHTML = "";
    list.forEach(function (m) {
      var item = document.createElement("div");
      item.className = "feed-item";
      var tags = [];
      if (m.flagged) tags.push('<span class="pill cancelled">Flagged</span>');
      if (isLostItem(m)) tags.push('<span class="pill offered">Lost item</span>');
      if (!m.read) tags.push('<span class="pill active">Unread</span>');
      if (m.category && !isLostItem(m)) {
        tags.push('<span class="pill">' + esc(String(m.category).replace(/_/g, " ")) + "</span>");
      }
      item.innerHTML =
        '<div class="feed-ico' + (m.flagged ? " urgent" : "") + '">✉</div>' +
        '<div class="grow">' +
          (tags.length ? '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px">' +
            tags.join("") + "</div>" : "") +
          '<div class="body">' + esc(m.text || "") + "</div>" +
          (m.reply_text
            ? '<div class="stored-reply"><span class="small">Your stored reply' +
              (m.replied_at ? " · " + esc(fmtWhen(m.replied_at)) : "") + "</span><br>" +
              esc(m.reply_text) + "</div>"
            : "") +
          '<div class="feed-actions">' +
            (!m.read ? '<button type="button" class="btn ghost sm mark-read-btn">Mark read</button>' : "") +
            '<button type="button" class="btn sm reply-toggle-btn">Reply</button>' +
          "</div>" +
          '<div class="reply-box hidden">' +
            '<textarea aria-label="Reply to this support message" placeholder="Write your reply…"></textarea>' +
            '<div class="reply-note">Stored with the message only — this chat carries no customer ' +
            "contact details, so the reply cannot be delivered to the customer.</div>" +
            '<div class="feed-actions" style="margin:0">' +
              '<button type="button" class="btn sm send-reply-btn">Save reply</button>' +
              '<span class="reply-note reply-result"></span>' +
            "</div>" +
          "</div>" +
        "</div>" +
        "<time>" + esc(fmtWhen(m.created_at)) + "</time>";

      var readBtn = item.querySelector(".mark-read-btn");
      if (readBtn) {
        readBtn.addEventListener("click", function () {
          readBtn.disabled = true;
          api("/api/owner/support-messages/" + encodeURIComponent(m.id) + "/read",
              { method: "POST", body: {} })
            .then(function (res) {
              if (res.ok) { loadSupportMessages(); loadNotifications(); }
              else { readBtn.disabled = false; toast("Could not mark that message read."); }
            })
            .catch(function () {
              readBtn.disabled = false;
              toast("Could not mark that message read.");
            });
        });
      }
      var replyBox = item.querySelector(".reply-box");
      item.querySelector(".reply-toggle-btn").addEventListener("click", function () {
        replyBox.classList.toggle("hidden");
        if (!replyBox.classList.contains("hidden")) {
          replyBox.querySelector("textarea").focus();
        }
      });
      item.querySelector(".send-reply-btn").addEventListener("click", function () {
        var text = replyBox.querySelector("textarea").value.trim();
        var result = replyBox.querySelector(".reply-result");
        if (!text) { result.textContent = "Write a reply first."; return; }
        var btn = item.querySelector(".send-reply-btn");
        btn.disabled = true;
        api("/api/owner/support-messages/" + encodeURIComponent(m.id) + "/reply",
            { body: { text: text } })
          .then(function (res) {
            btn.disabled = false;
            if (res.ok) {
              var note = (res.j && res.j.note) ||
                "Reply stored. No customer contact on file, so it was not delivered.";
              toast(note);
              loadSupportMessages();
              loadNotifications();
            } else {
              result.textContent = (res.j && res.j.error) || "Could not save the reply.";
            }
          })
          .catch(function () {
            btn.disabled = false;
            result.textContent = "Could not save the reply.";
          });
      });
      feed.appendChild(item);
    });
  }

  /* ---------- Owner chatbot (ride-aware, PIN-gated server side) ---------- */
  var botForm = $("owner-chatbot-form");
  if (botForm) {
    botForm.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var input = $("owner-chatbot-input");
      var out = $("owner-chatbot-answer");
      var text = input.value.trim();
      if (!text) { out.textContent = "Type a question first — e.g. Where is the driver? NC-123456"; return; }
      var btn = $("owner-chatbot-ask");
      btn.disabled = true;
      out.textContent = "Checking the ride…";
      api("/api/owner/chatbot", { body: { text: text } })
        .then(function (res) {
          btn.disabled = false;
          out.textContent = res.ok && res.j && res.j.answer
            ? res.j.answer
            : ((res.j && res.j.error) || "Chatbot could not answer. Try again.");
        })
        .catch(function () {
          btn.disabled = false;
          out.textContent = "Chatbot could not answer. Try again.";
        });
    });
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-support-filter]"), function (btn) {
    btn.addEventListener("click", function () {
      supportFilter = btn.getAttribute("data-support-filter");
      Array.prototype.forEach.call(document.querySelectorAll("[data-support-filter]"), function (b) {
        b.classList.toggle("active", b === btn);
      });
      renderSupportMessages();
    });
  });

  /* ---------- PIN re-confirmation ----------
     Clear-drivers and restore ask for the PIN again at that moment.
     The PIN is sent to the server with the action and checked there;
     a signed-in session alone is never enough. A wrong PIN leaves
     everything exactly as it was. */
  var pinConfirmAction = null;
  function openPinConfirm(title, text, action) {
    pinConfirmAction = action;
    $("pin-confirm-title").textContent = title;
    $("pin-confirm-text").textContent = text;
    $("pin-confirm-error").textContent = "";
    $("pin-confirm-input").value = "";
    show($("pin-confirm-modal"));
    $("pin-confirm-input").focus();
  }
  function closePinConfirm() {
    pinConfirmAction = null;
    hide($("pin-confirm-modal"));
  }
  $("pin-confirm-cancel").addEventListener("click", closePinConfirm);
  $("pin-confirm-modal").addEventListener("click", function (e) {
    if (e.target === $("pin-confirm-modal")) closePinConfirm();
  });
  $("pin-confirm-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var pin = $("pin-confirm-input").value.trim();
    if (!pin) { $("pin-confirm-error").textContent = "Please enter your PIN."; return; }
    var action = pinConfirmAction;
    if (!action) { closePinConfirm(); return; }
    action(pin, function (wrongPin, message) {
      if (wrongPin) {
        $("pin-confirm-error").textContent = message ||
          "Wrong PIN. Nothing was changed.";
        $("pin-confirm-input").value = "";
        $("pin-confirm-input").focus();
      } else {
        closePinConfirm();
      }
    });
  });

  /* POST a PIN-guarded action. done receives { ok, status, j };
     status 401 here means the re-entered PIN was wrong. */
  function postWithPin(url, pin, done) {
    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ pin: pin })
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, status: r.status, j: j }; }).catch(function () { return { ok: r.ok, status: r.status, j: {} }; }); })
      .then(function (res) { done(res); })
      .catch(function () { done({ ok: false, status: 0, j: {} }); });
  }

  /* ---------- Removed drivers + Restore ----------
     Every driver removed from the dashboard leaves a snapshot in
     GET /api/owner/removed-drivers, newest first. Restoring brings
     the driver back with the same name, phone, email and car — but
     documents are gone, so the driver must re-upload all documents
     and set a new password before going available. Restore asks for
     the PIN again; a 409 means that phone or email is registered
     to another driver by now, and nothing changes. */
  function loadRemovedDrivers() {
    api("/api/owner/removed-drivers")
      .then(function (res) {
        if (!res.ok) throw new Error("removed");
        var list = asList(res.j, "removed_drivers");
        var feed = $("removed-feed");
        setCountBadge("removed-count", list.length);
        if (!list.length) { feed.innerHTML = '<div class="empty">No drivers removed yet.</div>'; return; }
        feed.innerHTML = "";
        list.forEach(function (r) {
          var item = document.createElement("div");
          item.className = "feed-item";
          var carBits = [r.car_year, r.car].filter(Boolean).join(" · ");
          var who = [r.name, r.phone].filter(Boolean).join(" · ") || "Unknown driver";
          item.innerHTML =
            '<div class="feed-ico">◎</div><div class="grow">' +
            '<div class="ch">Removed' + (r.removed_via === "bulk" ? " · Remove all" : "") + "</div>" +
            '<div class="t">' + esc(who) + "</div>" +
            '<div class="d">' +
              (r.email ? esc(r.email) + "<br>" : "") +
              (carBits ? esc(carBits) : "") +
              (r.plate ? " · Plate " + esc(r.plate) : "") +
              (r.state ? "<br>" + esc(r.state) + (r.city ? " · " + esc(r.city) : "") : "") +
            "</div>" +
            '<div class="feed-actions"><button type="button" class="btn ghost sm restore-btn">Restore driver</button></div>' +
            "</div>" +
            (r.removed_at ? "<time>Removed " + esc(fmtDate(r.removed_at)) + "</time>" : "");
          item.querySelector(".restore-btn").addEventListener("click", function () {
            restoreRemovedDriver(r);
          });
          feed.appendChild(item);
        });
      })
      .catch(function () { $("removed-feed").innerHTML = '<div class="empty">Could not load removed drivers.</div>'; });
  }

  function restoreRemovedDriver(r) {
    openPinConfirm("Enter PIN to restore driver",
      "Restore " + (r.name || "this driver") + "? The driver comes back with the same name, phone, email and car. Documents are gone — the driver must re-upload all documents and set a new password before going available. Bookings stay unlinked.",
      function (pin, finish) {
        postWithPin("/api/owner/removed-drivers/" + encodeURIComponent(r.id) + "/restore", pin, function (res) {
          if (res.status === 401) { finish(true); return; }
          finish(false);
          if (!res.ok) {
            toast((res.j && res.j.error) ||
              "That phone or email is already registered to another driver.");
            return;
          }
          toast((r.name || "Driver") + " restored. Documents must be re-uploaded.");
          loadRemovedDrivers();
          loadDrivers();
          loadDriverStats();
          loadSummaryThenEnterSoft();
          loadAnalytics();
        });
      });
  }

  /* ---------- Documents expiring soon ----------
     Owner decision 2026-11-19: every stored document expiring
     within 10 days, plus expired ones (registration paused).
     Read-only information — no action, no approval step. */
  function loadExpiringDocuments() {
    api("/api/owner/expiring-documents")
      .then(function (res) {
        if (!res.ok) throw new Error("expiry");
        var list = asList(res.j, "documents");
        var feed = $("expiry-feed");
        attention.expiry = list.length;
        setCountBadge("expiry-count", list.length);
        renderAttention();
        if (!list.length) { feed.innerHTML = '<div class="empty">No documents expiring in the next 10 days.</div>'; return; }
        feed.innerHTML = list.map(function (d) {
          var who = [d.driver_name, d.phone].filter(Boolean).join(" · ") || "Unknown driver";
          var when = d.days_left < 0
            ? "Expired " + fmtDate(d.expires_on) + " — registration paused"
            : d.days_left === 0 ? "Expires today"
            : d.days_left === 1 ? "Expires tomorrow"
            : "Expires in " + d.days_left + " days";
          return '<div class="feed-item">' +
            '<div class="feed-ico' + (d.status === "expired" ? " urgent" : " warn") + '">◷</div>' +
            '<div class="grow"><div class="ch">' +
              (d.status === "expired" ? "Expired" : "Expiring soon") + "</div>" +
            '<div class="t">' + esc(d.label || d.doc_type || "") + " — " + esc(when) + "</div>" +
            '<div class="d">' + esc(who) +
              (d.alert_sent ? " · Driver alerted" : "") + "</div></div>" +
            "<time>" + esc(fmtDate(d.expires_on)) + "</time></div>";
        }).join("");
      })
      .catch(function () { $("expiry-feed").innerHTML = '<div class="empty">Could not load expiring documents.</div>'; });
  }

  /* ---------- Flagged documents ----------
     Owner decision 2026-11-19: registration attempts rejected by
     the duplicate, photo-sanity or expiry checks. Read-only. */
  function loadDocumentFlags() {
    api("/api/owner/document-flags")
      .then(function (res) {
        if (!res.ok) throw new Error("flags");
        var list = asList(res.j, "flags");
        var feed = $("flags-feed");
        attention.flags = list.length;
        setCountBadge("flags-count", list.length);
        renderAttention();
        if (!list.length) { feed.innerHTML = '<div class="empty">No flagged documents yet.</div>'; return; }
        var reasons = {
          duplicate_other_driver: "Same photo already used on another driver account",
          duplicate_same_driver: "Same photo in two document slots",
          blank_photo: "Photo looks blank or unreadable",
          tiny_photo: "Photo too small",
          unreadable_photo: "Photo could not be read",
          expired: "Document expired",
          missing_expiry: "No expiry date given",
          invalid_expiry: "Expiry date not readable"
        };
        feed.innerHTML = list.map(function (f) {
          var who = [f.name, f.phone].filter(Boolean).join(" · ") || "Unknown driver";
          return '<div class="feed-item"><div class="feed-ico warn">!</div>' +
            '<div class="grow"><div class="ch">Needs attention</div>' +
            '<div class="t">' + esc(reasons[f.reason] || f.reason || "Flagged") +
              " — " + esc(f.doc_label || f.doc_type || "") + "</div>" +
            '<div class="d">' + esc(who) +
              (f.detail ? " · " + esc(f.detail) : "") + "</div></div>" +
            (f.created_at ? "<time>" + esc(fmtWhen(f.created_at)) + "</time>" : "") +
            "</div>";
        }).join("");
      })
      .catch(function () { $("flags-feed").innerHTML = '<div class="empty">Could not load flagged documents.</div>'; });
  }

  /* ---------- Driver referrals (Payments tab) ----------
     Owner decision 2026-11-18: who referred whom, jobs counted
     (out of each referred driver's first 15), dollars earned.
     Read-only; tracking only — no money moves here. */
  function loadDriverReferrals() {
    api("/api/owner/driver-referrals")
      .then(function (res) {
        if (!res.ok) throw new Error("referrals");
        var j = res.j;
        var list = asList(j, "referrals");
        var feed = $("referrals-feed");
        if (!list.length) { feed.innerHTML = '<div class="empty">No driver referrals yet.</div>'; return; }
        var total = pick(j, ["total_earned"]);
        var jobs = pick(j, ["total_jobs_counted"]);
        var head = "";
        if (total !== undefined && total !== null) {
          head = '<div class="feed-item"><div class="grow"><div class="body">' +
            "Total referral earnings: <strong>" + esc(money(total)) + "</strong>" +
            (jobs !== undefined && jobs !== null
              ? " · " + esc(String(jobs)) + " rides counted" : "") +
            "</div></div></div>";
        }
        feed.innerHTML = head + list.map(function (r) {
          return '<div class="feed-item"><div class="feed-ico">◎</div>' +
            '<div class="grow"><div class="body"><strong>' +
            esc(r.referrer_name || "Driver") + "</strong> → " +
            esc(r.referred_driver_name || "Driver") + " — " +
            esc(String(r.jobs_counted)) + " of 15 rides · " + esc(money(r.earned)) +
            "</div></div>" +
            (r.registered_at ? "<time>Registered " + esc(fmtDate(r.registered_at)) + "</time>" : "") +
            "</div>";
        }).join("");
      })
      .catch(function () { $("referrals-feed").innerHTML = '<div class="empty">Could not load driver referrals.</div>'; });
  }

  /* ---------- Drivers + document viewer ----------
     Cards with photo (initials fallback), contact, vehicle, document
     status + expiry pills + view links, availability, registration
     status, and earnings/payment history from driver-stats. */
  var allDrivers = [];
  var driverStats = {};

  /* Document types as the API returns them in `docs` (status strings)
     and `doc_ids` (row ids for the viewer). The profile picture has
     no document row: it is served from the driver photo endpoint.
     Only the types present in a driver's own `docs` get a chip, so
     every driver shows exactly his state's list. */
  var DOC_TYPES = [
    { key: "profile_picture", label: "Profile Picture", photo: true },
    { key: "dmv_license", label: "DMV driving license" },
    { key: "tlc_license", label: "TLC License" },
    { key: "fh1_insurance", label: "FH-1 Insurance Card" },
    { key: "registration", label: "Commercial Vehicle Registration" },
    { key: "vehicle_permit", label: "TLC-for-hire Vehicle Permit" },
    { key: "nj_qualification", label: "MVC Letter of Qualification" },
    { key: "nj_municipal_license", label: "Municipal License to Operate" },
    { key: "nj_limo_registration", label: "Limousine Vehicle Registration" },
    { key: "nj_insurance", label: "Insurance Certificate" },
    { key: "vehicle_registration", label: "Vehicle Registration" },
    { key: "insurance_card", label: "Insurance Card" },
    { key: "al_certificate", label: "Certificate of Intrastate Authority (APSC)" },
    { key: "al_form_e", label: "Form E (Insurance Filing)" },
    { key: "ca_tcp_permit", label: "Charter-Party Carrier (TCP) Certificate/Permit (Class A, B or P)" },
    { key: "ca_driver_statement", label: "Driver Statement of Application (Form PL739-A)" },
    { key: "ca_commercial_registration", label: "Commercial Vehicle Registration (Form PL664)" },
    { key: "ca_inspection_declaration", label: "Vehicle Inspection Declaration (Form PL668)" },
    { key: "co_ll_permit", label: "Luxury Limousine (LL) Permit" },
    { key: "co_inspection", label: "Vehicle Inspection" },
    { key: "co_form_e", label: "Form E (Insurance Filing)" },
    { key: "ct_livery_permit", label: "Livery Permit (CT DOT)" },
    { key: "de_certificate", label: "Certificate of Public Convenience and Necessity" },
    { key: "de_limo_registration", label: "Limousine Registration" },
    { key: "de_inspection", label: "Vehicle Inspection" },
    { key: "dc_drivers_record", label: "Driver's Record" },
    { key: "dc_ssc", label: "Social Security Card" },
    { key: "dc_residency", label: "Proof of Residency" },
    { key: "dc_medical_form", label: "Medical History / Physical Examination Form" },
    { key: "dc_face_id", label: "For-Hire Operators (Face ID) License" },
    { key: "dc_public_vehicle_license", label: "Public Vehicle-for-Hire License" },
    { key: "dc_inspection", label: "DMV Inspection" },
    { key: "ga_carrier_certificate", label: "Limousine Carrier Certificate (Georgia DPS)" },
    { key: "ga_insurance_certificate", label: "Certificate of Insurance" },
    { key: "hi_carrier_certificate", label: "Motor Carrier Certificate / Permit (Form 92-001)" },
    { key: "hi_vehicle_inventory", label: "Vehicle Inventory List (Exhibit B)" },
    { key: "hi_tax_clearance", label: "Tax Clearance Certificate" },
    { key: "ks_certificate", label: "Certificate of Convenience and Necessity (KCC)" },
    { key: "ky_limousine_certificate", label: "Limousine Certificate" },
    { key: "ky_vehicle_license", label: "Motor Carrier Vehicle License" },
    { key: "ky_inspection", label: "Vehicle Inspection" },
    { key: "me_registration", label: "Vehicle Registration with HIRE Plates (Class TX)" },
    { key: "me_jb_filing", label: "Insurance Certificate for For-Hire Passenger Vehicle (JB Filing)" },
    { key: "md_for_hire_license", label: "Passenger-for-Hire Driver's License (PSC)" },
    { key: "md_inspection_certificate", label: "Vehicle Inspection Certificate" },
    { key: "mi_carrier_license", label: "Limousine Carrier License" },
    { key: "mn_permit", label: "Limousine Service Permit (MnDOT)" },
    { key: "mn_inspection", label: "Vehicle Inspection" },
    { key: "mn_form_e", label: "Form E (Insurance Filing)" },
    { key: "mo_authority", label: "Motor Carrier Operating Authority (MoDOT)" },
    { key: "ne_medical_certificate", label: "Medical Certificate" },
    { key: "ne_carrier_authority", label: "Common / Contract Carrier Authority (PSC)" },
    { key: "nv_drivers_permit", label: "Driver's Permit (NTA)" },
    { key: "nv_cpcn", label: "Certificate of Public Convenience and Necessity (CPCN)" },
    { key: "nm_inspection", label: "Vehicle Inspection" },
    { key: "oh_livery_registration", label: "Vehicle Registration (Livery Plates)" },
    { key: "pa_driving_history", label: "Driving History (3-Year Record)" },
    { key: "pa_criminal_history", label: "Criminal History Record" },
    { key: "pa_certificate", label: "Certificate of Public Convenience (PUC)" },
    { key: "pa_inspection", label: "Vehicle Inspection" },
    { key: "pa_form_e", label: "Form E (Insurance Filing)" },
    { key: "ri_operator_license", label: "Taxi-LPMV-PMV Operator's License" },
    { key: "ri_driving_record", label: "Driving Record" },
    { key: "ri_criminal_record", label: "Record of Criminal Convictions" },
    { key: "sc_driving_record", label: "Certified Driving Record (3 Years)" },
    { key: "sc_charter_certificate", label: "Class C Charter Certificate" },
    { key: "sc_ls_registration", label: "Vehicle Registration (LS Plates)" },
    { key: "sc_form_e", label: "Form E (Insurance Filing)" },
    { key: "tn_citizenship_proof", label: "Proof of Citizenship or Lawful Permanent Residency" },
    { key: "tn_residency_proof", label: "Proof of Tennessee Residency" },
    { key: "va_authority", label: "For-Hire Intrastate Operating Authority" },
    { key: "va_title", label: "Vehicle Title (Virginia)" },
    { key: "va_for_hire_registration", label: "For-Hire Vehicle Registration" },
    { key: "va_authority_registration", label: "Operating Authority Registration" },
    { key: "wa_medical_certificate", label: "Medical Examiner's Certificate" },
    { key: "wa_driving_record", label: "Driving Record" },
    { key: "wa_carrier_license", label: "Limousine Carrier License" },
    { key: "wa_vehicle_certificate", label: "Limousine Vehicle Certificate" },
    { key: "wa_chauffeur_addendum", label: "Limousine Carrier Chauffeur Addendum" },
    { key: "wa_fh_registration", label: "Vehicle Registration Certificate (Use Class F/H)" },
    { key: "wa_inspection_report", label: "Vehicle Inspection Report" },
    { key: "wa_insurance_certificate", label: "Certificate of Insurance" },
    { key: "dallas_commercial_insurance", label: "Commercial Insurance Certificate" },
    { key: "dallas_driver_permit", label: "Dallas Driver Permit" },
    { key: "dallas_limo_permit", label: "City Limo Permit (Dallas / Fort Worth)" },
    { key: "buffalo_taxi_driver_license", label: "City of Buffalo Taxi Driver License" },
    { key: "buffalo_insurance_certificate", label: "Certificate of Automobile Liability Insurance" },
    { key: "buffalo_inspection_report", label: "Vehicle Inspection Report" },
    { key: "rochester_taxi_driver_license", label: "City of Rochester Taxicab Driver License" },
    { key: "rochester_hack_certificate", label: "Taxicab License Certificate (Hack Plate Certificate)" },
    { key: "rochester_insurance", label: "Proof of Insurance" },
    { key: "syracuse_hack_license", label: "Taxi (Hack) License" },
    { key: "syracuse_ground_transportation", label: "Ground Transportation License" },
    { key: "syracuse_for_hire_insurance", label: "Proof of For-Hire Insurance" },
    { key: "wctlc_driver_permit", label: "WCTLC For-Hire Driver Permit" },
    { key: "wctlc_vehicle_permit", label: "WCTLC For-Hire Vehicle Permit" },
    { key: "wctlc_insurance", label: "Proof of Adequate Insurance" },
    { key: "wctlc_defensive_driving", label: "Defensive Driving Course Proof of Completion" },
    { key: "birmingham_operator_permit", label: "City of Birmingham Operator's Permit" },
    { key: "huntsville_chauffeur_license", label: "City of Huntsville Chauffeur License" },
    { key: "mobile_chauffeur_license", label: "City of Mobile Chauffeur License" },
    { key: "montgomery_chauffeur_license", label: "City of Montgomery Chauffeur License" },
    { key: "miami_chauffeur_registration", label: "Miami-Dade Chauffeur Registration" },
    { key: "orlando_driver_permit", label: "City of Orlando Driver Permit" },
    { key: "orlando_insurance", label: "Certificate of Insurance (City as Additional Insured)" },
    { key: "tallahassee_driver_permit", label: "City of Tallahassee Driver Permit" },
    { key: "tampa_pvdl", label: "Public Vehicle Driver License (Hillsborough County)" },
    { key: "tampa_transcript", label: "Seven-Year Driver License Transcript" },
    { key: "baton_rouge_chauffeur_license", label: "City of Baton Rouge Chauffeur License" },
    { key: "baton_rouge_driving_record", label: "Official Driving Record" },
    { key: "baton_rouge_clearance", label: "Clearance Certificate" },
    { key: "new_orleans_driver_permit", label: "CPNC Driver Permit (New Orleans)" },
    { key: "new_orleans_mvr", label: "Certified MVR (Within 30 Days)" },
    { key: "mvfha_driver_permit", label: "MVFHA Driver Permit" },
    { key: "charlotte_pvh_permit", label: "PVH Driver Permit (Charlotte)" },
    { key: "charlotte_driving_record", label: "Driving Record" },
    { key: "durham_pvfh_permit", label: "PVFH Driver Permit (Durham)" },
    { key: "charleston_chauffeur_license", label: "Chauffeur License (Charleston)" },
    { key: "charleston_driving_record", label: "Certified 10-Year Driving Record" },
    { key: "nashville_opvh_permit", label: "MTLC OPVH Driver Permit" },
    { key: "nashville_mvr", label: "Motor Vehicle Record (Within 30 Days)" },
    { key: "chicago_chauffeur_license", label: "Restricted Livery Public Chauffeur License (Chicago)" },
    { key: "chicago_livery_vehicle_license", label: "Livery Vehicle License (Chicago)" },
    { key: "chicago_insurance_certificate", label: "Commercial Insurance Certificate (Chicago)" },
    { key: "rockford_taxi_driver_license", label: "Taxi Cab Driver License (Rockford)" },
    { key: "springfield_il_taxi_driver_license", label: "Taxicab Driver License (Springfield, IL)" },
    { key: "evansville_taxi_driver_license", label: "City of Evansville Taxicab Driver License" },
    { key: "indianapolis_operator_license", label: "Operator License (Indianapolis)" },
    { key: "indianapolis_training_certificate", label: "Taxi Training Course Certificate (Indianapolis)" },
    { key: "indianapolis_bmv_record", label: "Certified BMV Driving Record (Within 10 Days)" },
    { key: "minneapolis_taxi_driver_license", label: "Taxi Driver License (Minneapolis)" },
    { key: "minneapolis_training_certificate", label: "Taxi Driver Training Certificate (Minneapolis)" },
    { key: "rochester_mn_taxi_driver_license", label: "Taxicab Driver License (Rochester, MN)" },
    { key: "saint_paul_taxi_driver_license", label: "Taxicab Driver License (Saint Paul)" },
    { key: "saint_paul_training_proof", label: "Taxicab Driver Training Course Completion Proof" },
    { key: "columbia_chauffeur_license", label: "Chauffeur License (Columbia)" },
    { key: "independence_vehicle_driver_permit", label: "Vehicle Driver Permit (Independence)" },
    { key: "jefferson_city_taxi_driver_permit", label: "Taxi Driver Permit (Jefferson City)" },
    { key: "jefferson_city_driving_record", label: "Certified Driving Record (Missouri DOR)" },
    { key: "kansas_city_driver_certificate", label: "Vehicle-for-Hire Driver Certificate (Kansas City)" },
    { key: "kansas_city_operating_record", label: "State Operating Record (Missouri)" },
    { key: "saint_louis_mtc_license", label: "MTC Driver License (Saint Louis)" },
    { key: "saint_louis_driver_history", label: "Missouri Driver History Report (Within 10 Days)" },
    { key: "lincoln_taxi_driver_license", label: "Taxicab Driver License (Lincoln)" },
    { key: "kenosha_taxi_driver_license", label: "Taxi Driver License (Kenosha)" },
    { key: "madison_ppv_permit", label: "Public Passenger Vehicle Driver Permit (Madison)" },
    { key: "milwaukee_ppv_license", label: "Public Passenger Vehicle Driver License (Milwaukee)" },
    { key: "columbus_vfh_license", label: "Vehicle for Hire Driver License (Columbus)" },
    { key: "columbus_bmv_abstract", label: "Certified Ohio BMV Driver Abstract (Within 30 Days)" },
    { key: "portland_me_livery_license", label: "Portland Livery Driver License" },
    { key: "south_portland_taxi_driver_license", label: "South Portland Taxicab Driver License" },
    { key: "lowell_hackney_license", label: "Hackney License (Lowell)" },
    { key: "springfield_ma_chauffeur_license", label: "Chauffeur License (Springfield, MA)" },
    { key: "worcester_taxi_livery_license", label: "Taxi-Livery Driver License (Worcester)" },
    { key: "jersey_city_limo_driver_license", label: "Jersey City Limousine Driver License" },
    { key: "philadelphia_limo_certificate", label: "PPA Limousine Driver Certificate" },
    { key: "little_rock_gt_driver_permit", label: "Ground Transportation Service Driver Permit (Little Rock)" },
    { key: "springdale_taxi_driver_permit", label: "Taxicab Driver Permit (Springdale)" },
    { key: "boise_cts_driver_license", label: "Commercial Transportation Service Driver License (Boise)" },
    { key: "idaho_falls_operator_license", label: "Public Transportation Operator License (Idaho Falls)" },
    { key: "okc_vfh_driver_permit", label: "Vehicle-for-Hire Driver Permit (Oklahoma City)" },
    { key: "tulsa_chauffeur_license", label: "City of Tulsa Chauffeur License" },
    { key: "tulsa_mvr", label: "MVR Report (Within 30 Days)" },
    { key: "austin_chauffeur_permit", label: "Chauffeur Permit (Austin)" },
    { key: "houston_vfh_driver_license", label: "City-Issued Vehicle-for-Hire Driver License (Houston)" },
    { key: "san_antonio_driver_permit", label: "City of San Antonio Driver Permit (Vehicles for Hire)" },
    { key: "st_george_for_hire_permit", label: "For-Hire Driver Permit (St. George)" },
    { key: "cheyenne_pt_driver_permit", label: "Public Transportation Driver Permit (Cheyenne)" },
    { key: "gillette_pt_driver_permit", label: "Public Transportation Driver Permit (Gillette)" },
    { key: "clark_county_business_license", label: "Clark County Business License" },
    { key: "portland_or_certification", label: "Executive Town Car Driver Certification (Portland)" },
    { key: "portland_or_business_license", label: "City of Portland Business License" }
  ];

  function docIsComplete(value) {
    if (value === true) return true;
    if (!value) return false;
    if (typeof value === "string") {
      var v = value.toLowerCase();
      return v === "completed" || v === "complete" || v === "approved" || v === "verified";
    }
    if (typeof value === "object") {
      var st = String(value.status || value.state || "").toLowerCase();
      return st === "completed" || st === "complete" || st === "approved" || st === "verified" ||
        !!(value.url || value.path || value.document_id || value.id);
    }
    return false;
  }

  function driverInitials(name) {
    var parts = String(name || "D").trim().split(/\s+/);
    var s = (parts[0] || "D").charAt(0);
    if (parts.length > 1) s += parts[parts.length - 1].charAt(0);
    return s.toUpperCase();
  }

  function loadDriverStats() {
    api("/api/owner/driver-stats")
      .then(function (res) {
        driverStats = {};
        if (res.ok) {
          asList(res.j, "drivers").forEach(function (s) {
            driverStats[String(s.driver_id)] = s;
          });
        }
        if (allDrivers.length) { renderDrivers(); renderTopDrivers(); }
      })
      .catch(function () { /* cards show $0 / 0 until stats load */ });
  }

  /* Move driver photos to Cloudflare (owner order 2026-12-14): one click
     calls the existing PIN-gated migration endpoint and shows the
     counts. Idempotent server-side; BLOBs are never deleted. */
  (function () {
    var btn = $("migrate-photos-btn");
    if (!btn) return;
    btn.addEventListener("click", function () {
      var out = $("migrate-photos-result");
      btn.disabled = true;
      btn.textContent = "Moving photos…";
      if (out) out.textContent = "";
      api("/api/owner/migrate-photos-to-r2", { method: "POST", body: {} })
        .then(function (res) {
          btn.disabled = false;
          btn.textContent = "Move driver photos to Cloudflare";
          if (res.ok && res.j && res.j.migrated && res.j.r2_configured === false) {
            var notReady = "Cloudflare is not connected yet. Photos were not moved.";
            if (out) out.textContent = notReady;
            toast(notReady);
          } else if (res.ok && res.j && res.j.migrated) {
            var msg = "Done — documents copied: " + (res.j.documents_copied || 0) +
              ", profiles copied: " + (res.j.profiles_copied || 0) +
              ", already in Cloudflare: " + (res.j.already_in_r2 || 0) +
              ", failed: " + (res.j.failed || 0) + "." +
              (res.j.first_error ? " Error: " + res.j.first_error : "");
            if (out) out.textContent = msg;
            toast("Driver photos moved to Cloudflare.");
          } else {
            var err = (res.j && res.j.error) || "Could not move the photos.";
            if (out) out.textContent = err;
            toast(err);
          }
        })
        .catch(function () {
          btn.disabled = false;
          btn.textContent = "Move driver photos to Cloudflare";
          if (out) out.textContent = "Could not move the photos.";
          toast("Could not move the photos.");
        });
    });
  })();

  function loadDrivers() {
    api("/api/owner/drivers")
      .then(function (res) {
        if (!res.ok) throw new Error("drivers");
        allDrivers = asList(res.j, "drivers");
        renderDrivers(); renderTopDrivers();
      })
      .catch(function () {
        $("drivers-list").innerHTML = '<div class="empty">Could not load drivers.</div>';
      });
  }

  function renderDrivers() {
    var box = $("drivers-list");
    if (!allDrivers.length) {
      box.innerHTML = '<div class="card empty">No drivers registered yet.</div>';
      return;
    }
    box.innerHTML = "";
    allDrivers.forEach(function (d) {
      var stats = driverStats[String(d.id)] || {};
      var docs = d.docs || d.documents || {};
      var docIds = d.doc_ids || {};
      var expiries = d.doc_expiries || {};
      var docsDone = 0, docsTotal = 0, docsExpired = 0;
      var todayStr = new Date().toISOString().slice(0, 10);
      DOC_TYPES.forEach(function (spec) {
        if (docs[spec.key] === undefined) return;
        docsTotal += 1;
        if (docIsComplete(docs[spec.key])) {
          docsDone += 1;
          if (expiries[spec.key] && expiries[spec.key] < todayStr) docsExpired += 1;
        }
      });
      var registration = docsExpired
        ? "Registration paused — expired document"
        : (docsTotal && docsDone === docsTotal
            ? "Registration: complete"
            : "Registration: documents remaining");
      var carBits = d.car || [d.car_year, d.car_model, d.car_colour].filter(Boolean).join(" · ");
      if (d.car && d.car_year) carBits = d.car_year + " · " + d.car;
      var bank = d.bank_masked || "";
      var photoUrl = "/api/owner/drivers/" + encodeURIComponent(d.id) + "/photo";
      var place = [d.city, d.state].filter(Boolean).join(", ");

      var card = document.createElement("div");
      card.className = "card driver-card";
      card.innerHTML =
        '<div class="driver-top">' +
          '<div class="avatar"><span>' + esc(driverInitials(d.name)) + "</span>" +
            '<img src="' + esc(photoUrl) + '" alt="" onerror="this.remove()"></div>' +
          "<div><h3>" + esc(d.name || "Driver") + "</h3>" +
            '<div class="avail ' + (d.available ? "on" : "off") + '">' +
              (d.available ? "● Available now" : "○ Offline") + "</div>" +
            '<div class="small">' + esc(registration) + "</div>" +
          "</div></div>" +
        '<div class="kv">' +
          "<div><span>Vehicle</span>" + esc(carBits || "—") + "</div>" +
          "<div><span>Class</span>" + esc(d.vehicle_class_label || d.vehicle_class || "—") + "</div>" +
          "<div><span>Phone</span>" + esc(d.phone || "—") + "</div>" +
          "<div><span>Email</span>" + esc(d.email || "—") + "</div>" +
          "<div><span>City / State</span>" + esc(place || "—") + "</div>" +
          "<div><span>Plate</span>" + esc(d.plate || "—") + "</div>" +
          "<div><span>Bank account</span>" + esc((d.bank_name ? d.bank_name + " " : "") + maskBank(bank)) + "</div>" +
          "<div><span>Bank holder</span>" + esc(d.bank_holder_name || "—") + "</div>" +
          "<div><span>Completed rides</span>" + esc(String(numOr(stats.completed_rides))) + "</div>" +
          "<div><span>Total earnings</span>" + esc(money(stats.total_earnings || 0)) + "</div>" +
          "<div><span>Paid</span>" + esc(money(stats.paid_amount || 0)) + "</div>" +
          "<div><span>Unpaid</span>" + esc(money(stats.unpaid_amount || 0)) + "</div>" +
        "</div>";

      /* Documents stay collapsed behind one line ("Documents (5 of 7
         complete)") — the owner opens one driver at a time. */
      var chips = document.createElement("div");
      chips.className = "doc-chips";
      DOC_TYPES.forEach(function (spec) {
        if (docs[spec.key] === undefined) return;
        var done = docIsComplete(docs[spec.key]);
        var expDate = expiries[spec.key];
        var state = "missing", icon = "✕", suffix = " — Items remaining";
        if (done) {
          state = "ok"; icon = "✓"; suffix = " — Completed";
          if (expDate) {
            var daysLeft = Math.round(
              (new Date(expDate + "T00:00:00Z") - new Date(todayStr + "T00:00:00Z")) / 86400000);
            if (expDate < todayStr) {
              state = "missing"; icon = "✕";
              suffix = " — Expired " + fmtDate(expDate);
            } else if (daysLeft <= 10) {
              state = "warn"; icon = "◷";
              suffix = " — Expires " + fmtDate(expDate) + " (in " + daysLeft +
                (daysLeft === 1 ? " day" : " days") + ")";
            } else {
              suffix = " — Completed · Expires " + fmtDate(expDate);
            }
          }
        }
        var chip = document.createElement("span");
        chip.className = "doc-chip " + state;
        chip.textContent = icon + " " + spec.label + suffix;
        var viewUrl = null;
        if (done) {
          if (spec.photo) viewUrl = photoUrl;
          else if (docIds[spec.key]) {
            viewUrl = "/api/owner/documents/" + encodeURIComponent(docIds[spec.key]);
          }
        }
        if (viewUrl) {
          var viewBtn = document.createElement("button");
          viewBtn.type = "button";
          viewBtn.textContent = "View";
          viewBtn.addEventListener("click", function () {
            openViewer(spec.label + " — " + (d.name || "Driver"), viewUrl);
          });
          chip.appendChild(viewBtn);
        }
        chips.appendChild(chip);
      });
      var docsWrap = document.createElement("details");
      docsWrap.className = "driver-docs";
      var docsSummary = document.createElement("summary");
      docsSummary.textContent = "Documents (" + docsDone + " of " + docsTotal + " complete)";
      docsWrap.appendChild(docsSummary);
      docsWrap.appendChild(chips);
      card.appendChild(docsWrap);

      /* Weekly payment history from driver-stats. */
      var history = Array.isArray(stats.payment_history) ? stats.payment_history : [];
      var histWrap = document.createElement("details");
      histWrap.className = "payment-history";
      var histSummary = document.createElement("summary");
      histSummary.textContent = "Payment history (" + history.length +
        (history.length === 1 ? " week" : " weeks") + ")";
      histWrap.appendChild(histSummary);
      if (!history.length) {
        var empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = "No payout weeks yet — " + money(0) + " earned.";
        histWrap.appendChild(empty);
      } else {
        var feed = document.createElement("div");
        feed.className = "feed";
        feed.innerHTML = history.map(function (w) {
          return '<div class="feed-item"><div class="grow">' +
            '<div class="body">' + esc(fmtDate(w.week_start)) + " – " + esc(fmtDate(w.week_end)) +
            ' <span class="pill ' + (w.paid ? "paid" : "unpaid") + '">' +
            (w.paid ? "Paid" : "Unpaid") + "</span></div>" +
            '<div class="d">' + esc(String(w.rides || 0)) + " rides · due " +
            esc(fmtDate(w.due_date)) + "</div></div>" +
            '<div style="font-weight:650;white-space:nowrap">' +
            esc(money(w.total_earnings)) + "</div></div>";
        }).join("");
        histWrap.appendChild(feed);
      }
      card.appendChild(histWrap);

      var actions = document.createElement("div");
      actions.className = "feed-actions";
      actions.innerHTML = '<button type="button" class="btn ghost sm">Payment weeks</button>';
      actions.querySelector("button").addEventListener("click", function () {
        showTab("payments");
      });
      card.appendChild(actions);
      box.appendChild(card);
    });
  }

  function openViewer(title, url) {
    $("viewer-title").textContent = title;
    var body = $("viewer-body");
    body.innerHTML = "";
    var img = document.createElement("img");
    img.alt = title;
    img.src = url;
    img.onerror = function () {
      body.innerHTML = "";
      var frame = document.createElement("iframe");
      frame.src = url;
      frame.title = title;
      body.appendChild(frame);
      var p = document.createElement("p");
      p.innerHTML = 'If the document does not display, <a href="' + esc(url) +
        '" target="_blank" rel="noopener">open it in a new tab</a>.';
      body.appendChild(p);
    };
    body.appendChild(img);
    show($("viewer-backdrop"));
  }
  $("viewer-close").addEventListener("click", function () { hide($("viewer-backdrop")); });
  $("viewer-backdrop").addEventListener("click", function (e) {
    if (e.target === $("viewer-backdrop")) hide($("viewer-backdrop"));
  });

  /* Escape closes any open modal. */
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    closeBookingDetail();
    hide($("viewer-backdrop"));
    closeConfirm();
    closePinConfirm();
  });


  /* ---------- Premium: Fleet / Customers / Finance ---------- */
  var fleetVehicles = [], allCustomers = [];
  function loadFleet() {
    api("/api/owner/fleet").then(function (res) {
      fleetVehicles = res.ok ? asList(res.j, "vehicles") : [];
      renderFleet();
    }).catch(function () { fleetVehicles = []; renderFleet(); });
  }
  function renderFleet() {
    var box = $("fleet-list"); if (!box) return;
    if (!fleetVehicles.length) { box.innerHTML = '<div class="empty">No vehicles yet. Add one above.</div>'; return; }
    box.innerHTML = fleetVehicles.map(function (v) {
      var maint = (v.maintenance || []).map(function (m) {
        return '<div class="mini-row"><span>' + esc(fmtDate(m.date)) + " · " + esc(m.note) + '</span><span>' + esc(money(m.cost)) + "</span></div>";
      }).join("");
      var actions = "";
      if (v.id) {
        actions = '<div class="feed-actions">' +
          '<button type="button" class="btn ghost sm" data-fleet-maint="' + v.id + '">Add maintenance</button>' +
          '<button type="button" class="btn ghost sm" data-fleet-toggle="' + v.id + '">' +
          (v.availability === "available" ? "Mark maintenance" : "Mark available") + "</button>" +
          '<button type="button" class="btn danger sm" data-fleet-delete="' + v.id + '">Delete</button></div>';
      }
      return '<div class="card"><div class="driver-top"><div class="avatar">🚘</div><div><h3>' +
        esc((v.year ? v.year + " " : "") + (v.model || "Vehicle")) + '</h3><div class="avail ' +
        (v.availability === "available" ? "on" : "off") + '">' + esc(v.availability || "") + "</div></div></div>" +
        '<div class="kv"><div><span>Registration</span>' + esc(v.registration || "—") + '</div>' +
        '<div><span>Colour</span>' + esc(v.colour || "—") + '</div>' +
        '<div><span>Class</span>' + esc(v.vehicle_class || "—") + '</div>' +
        '<div><span>Driver</span>' + esc(v.driver_name || "Unassigned") + "</div></div>" +
        (maint ? '<div class="compact-list" style="margin-top:12px">' + maint + "</div>" : "") + actions + "</div>";
    }).join("");
    Array.prototype.forEach.call(box.querySelectorAll("[data-fleet-delete]"), function (btn) {
      btn.addEventListener("click", function () {
        if (!window.confirm("Delete this fleet vehicle?")) return;
        api("/api/owner/fleet/" + btn.getAttribute("data-fleet-delete"), { method: "DELETE" })
          .then(function () { toast("Vehicle deleted."); loadFleet(); });
      });
    });
    Array.prototype.forEach.call(box.querySelectorAll("[data-fleet-toggle]"), function (btn) {
      btn.addEventListener("click", function () {
        var id = btn.getAttribute("data-fleet-toggle");
        var v = fleetVehicles.filter(function (x) { return String(x.id) === id; })[0];
        api("/api/owner/fleet/" + id, { method: "PATCH", body: { availability: v && v.availability === "available" ? "maintenance" : "available" } })
          .then(function () { loadFleet(); });
      });
    });
    Array.prototype.forEach.call(box.querySelectorAll("[data-fleet-maint]"), function (btn) {
      btn.addEventListener("click", function () {
        var note = window.prompt("Maintenance note (e.g. Oil service)");
        if (!note) return;
        var cost = window.prompt("Cost ($) — leave blank for 0") || "0";
        api("/api/owner/fleet/" + btn.getAttribute("data-fleet-maint") + "/maintenance",
            { body: { note: note, cost: cost } })
          .then(function () { toast("Maintenance saved."); loadFleet(); });
      });
    });
  }
  var fleetForm = $("fleet-form");
  if (fleetForm) fleetForm.addEventListener("submit", function (e) {
    e.preventDefault();
    api("/api/owner/fleet", { body: {
      model: $("fleet-model").value, year: $("fleet-year").value,
      registration: $("fleet-registration").value, colour: $("fleet-colour").value,
      vehicle_class: $("fleet-class").value, availability: $("fleet-availability").value
    } }).then(function (res) {
      if (!res.ok) { toast((res.j && res.j.error) || "Could not add vehicle."); return; }
      fleetForm.reset(); toast("Vehicle added."); loadFleet();
    });
  });

  function loadCustomers() {
    api("/api/owner/customers").then(function (res) {
      allCustomers = res.ok ? asList(res.j, "customers") : [];
      renderCustomers();
    }).catch(function () { allCustomers = []; renderCustomers(); });
  }
  function renderCustomers() {
    var box = $("customers-list"); if (!box) return;
    var q = (($("customers-search") || {}).value || "").toLowerCase();
    var list = allCustomers.filter(function (c) {
      return !q || ((c.name || "") + " " + (c.email || "") + " " + (c.phone || "")).toLowerCase().indexOf(q) !== -1;
    });
    if (!list.length) { box.innerHTML = '<div class="empty">No customers yet.</div>'; return; }
    box.innerHTML = list.map(function (c) {
      var history = (c.history || []).slice(0, 5).map(function (h) {
        return '<div class="mini-row"><span>' + esc(fmtDate(h.date)) + " · " + esc(h.pickup || "") +
          (h.dropoff ? " → " + esc(h.dropoff) : "") + '</span>' + statusPill(h.status) + "</div>";
      }).join("");
      return '<div class="card"><div class="driver-top"><div class="avatar">' +
        esc((c.name || "?").charAt(0).toUpperCase()) + '</div><div><h3>' + esc(c.name || "Customer") +
        (c.vip ? ' <span class="pill paid">VIP</span>' : "") + '</h3><div class="sub">' +
        esc(c.email || "") + (c.phone ? " · " + esc(c.phone) : "") + "</div></div></div>" +
        '<div class="kv"><div><span>Bookings</span>' + esc(c.bookings) + '</div>' +
        '<div><span>Completed</span>' + esc(c.completed) + '</div>' +
        '<div><span>Cancelled</span>' + esc(c.cancelled) + '</div>' +
        '<div><span>Total spending</span>' + esc(money(c.total_spending)) + '</div>' +
        '<div><span>Last booking</span>' + esc(fmtDate(c.last_booking)) + "</div></div>" +
        (history ? '<div class="compact-list" style="margin-top:12px">' + history + "</div>" : "") + "</div>";
    }).join("");
  }
  var custSearch = $("customers-search");
  if (custSearch) custSearch.addEventListener("input", renderCustomers);

  function loadFinance() {
    api("/api/owner/finance").then(function (res) {
      if (!res.ok) return;
      renderFinance(res.j || {});
    }).catch(function () {});
  }
  function renderFinance(j) {
    var box = $("finance-cards"); if (!box) return;
    box.innerHTML = ["daily", "weekly", "monthly"].map(function (name) {
      var p = j[name] || {};
      return '<div class="card stat hero"><div class="label">' + name + ' revenue</div>' +
        '<div class="value">' + esc(money(p.revenue)) + '</div><div class="delta">Profit ' +
        esc(money(p.profit)) + " · Driver " + esc(money(p.driver_payments)) +
        " · Expenses " + esc(money(p.expenses)) + " · Pending " +
        esc(money(p.pending_balances)) + " · " + esc(p.rides || 0) + " rides</div></div>";
    }).join("");
    var feed = $("expenses-feed"); if (!feed) return;
    var expenses = j.expenses || [];
    if (!expenses.length) { feed.innerHTML = '<div class="empty">No expenses yet.</div>'; return; }
    feed.innerHTML = expenses.map(function (e) {
      return '<div class="feed-item"><div class="grow"><div class="t">' + esc(e.category) +
        " · " + esc(money(e.amount)) + '</div><div class="d">' + esc(fmtDate(e.date)) +
        (e.note ? " · " + esc(e.note) : "") + '</div></div>' +
        '<button type="button" class="notif-delete-btn" data-expense-delete="' + e.id +
        '" aria-label="Delete expense">🗑</button></div>';
    }).join("");
    Array.prototype.forEach.call(feed.querySelectorAll("[data-expense-delete]"), function (btn) {
      btn.addEventListener("click", function () {
        if (!window.confirm("Delete this expense?")) return;
        api("/api/owner/finance/expenses/" + btn.getAttribute("data-expense-delete"), { method: "DELETE" })
          .then(function () { toast("Expense deleted."); loadFinance(); });
      });
    });
  }
  var expenseForm = $("expense-form");
  if (expenseForm) expenseForm.addEventListener("submit", function (e) {
    e.preventDefault();
    api("/api/owner/finance/expenses", { body: {
      date: $("expense-date").value, category: $("expense-category").value,
      note: $("expense-note").value, amount: $("expense-amount").value
    } }).then(function (res) {
      if (!res.ok) { toast((res.j && res.j.error) || "Could not add expense."); return; }
      expenseForm.reset(); toast("Expense added."); loadFinance();
    });
  });


  /* No auto-login on page load (owner decision 2026-11-23): the PIN
     gate is visible by default and the dashboard stays hidden until
     the PIN is typed and checked server-side. */
})();
