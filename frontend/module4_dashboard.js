/* Module 4: Dashboard
 * Calls the endpoints in module4_dashboard.py under /api/dashboard/*.
 * Exposes window.initModule4(selector) and window.clearModule4().
 */
(function () {
  "use strict";

  const TOKEN_KEY = "usmove_token";

  // Role strings exactly as /api/users/me returns them (same as index.html)
  const ROLE_DRIVER = "Driver";
  const ROLE_ADMIN = "System Administrator";

  let root = null; // container of the dashboard currently being rendered

  const $ = (sel) => root.querySelector(sel);

  // ---------- helpers ----------
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const money = (v) => `RM ${Number(v || 0).toFixed(2)}`;
  const km = (v) => (v == null ? "-" : `${Number(v).toFixed(2)} km`);
  const dt = (s) =>
    s ? new Date(s).toLocaleString("en-MY", { dateStyle: "medium", timeStyle: "short" }) : "-";

  async function api(path, params = {}) {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v) qs.set(k, v);
    });
    const url = "/api" + path + (qs.toString() ? "?" + qs.toString() : "");

    const res = await fetch(url, {
      headers: { Authorization: "Bearer " + (sessionStorage.getItem(TOKEN_KEY) || "") },
    });

    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      try {
        const body = await res.json();
        if (typeof body.detail === "string") msg = body.detail;
        else if (Array.isArray(body.detail)) msg = body.detail[0].msg;
      } catch (_) {
        /* no JSON body */
      }
      throw new Error(msg);
    }
    return res.json();
  }

  const stat = (label, value) => `
    <div class="bg-slate-50 rounded-lg p-4">
      <div class="text-sm text-slate-500">${esc(label)}</div>
      <div class="text-2xl font-bold">${esc(value)}</div>
    </div>`;

  const grid = (inner) => `<div class="grid grid-cols-2 md:grid-cols-4 gap-4">${inner}</div>`;

  // Cells must already be escaped by the caller
  const table = (headers, rows) =>
    rows.length
      ? `<div class="overflow-x-auto">
           <table class="min-w-full text-sm">
             <thead><tr>${headers
               .map((h) => `<th class="text-left p-2 border-b">${esc(h)}</th>`)
               .join("")}</tr></thead>
             <tbody>${rows
               .map((r) => `<tr>${r.map((c) => `<td class="p-2 border-b">${c}</td>`).join("")}</tr>`)
               .join("")}</tbody>
           </table>
         </div>`
      : `<p class="text-slate-500">No records for this period.</p>`;

  const card = (title, id) => `
    <section class="bg-white rounded-xl shadow p-5">
      <h3 class="font-semibold text-lg mb-3">${esc(title)}</h3>
      <div id="${id}" class="text-slate-600">Loading...</div>
    </section>`;

  const showError = (el, e) => {
    el.innerHTML = `<p class="text-red-700">${esc(e.message)}</p>`;
  };

  // ---------- renderers (DB03 - DB07) ----------
   async function renderPersonal(el, f, role) {
     const d = await api("/dashboard/personal", f);

     if (role === ROLE_DRIVER) {
       const x = d.as_driver;
       el.innerHTML = x
         ? grid(
             stat("Completed trips", x.completed_trips) +
               stat("Upcoming trips", x.upcoming_trips) +
               stat("Cancelled trips", x.cancelled_trips) +
               stat("Distance driven", km(x.distance_driven_km))
           )
         : `<p class="text-slate-500">No driver activity yet.</p>`;
       return;
     }

     const p = d.as_passenger;
     el.innerHTML = grid(
       stat("Completed trips", p.completed_trips) +
         stat("Upcoming bookings", p.upcoming_bookings) +
         stat("Cancelled bookings", p.cancelled_bookings) +
         stat("Distance travelled", km(p.distance_travelled_km))
     );
   }

  async function renderBookings(el, f) {
    const rows = await api("/dashboard/passenger/bookings", f);
    el.innerHTML = table(
      ["Trip", "Departure", "Seats", "Estimated fare", "Final fare", "Trip status", "Booking", "Payment"],
      rows.map((b) => [
        esc(`${b.origin} to ${b.destination}`),
        esc(dt(b.departure_datetime)),
        esc(b.seats_booked),
        esc(money(b.estimated_fare)),
        esc(b.finalized_fare == null ? "-" : money(b.finalized_fare)),
        esc(b.trip_status),
        esc(b.booking_status),
        esc(b.payment_status),
      ])
    );
  }

  async function renderDriverTrips(el, f) {
    const rows = await api("/dashboard/driver/trips", f);
    el.innerHTML = table(
      ["Trip", "Departure", "Status", "Seats (occupied/total)", "Passengers", "Total fare", "Per passenger", "Distance"],
      rows.map((t) => [
        esc(`${t.origin} to ${t.destination}`),
        esc(dt(t.departure_datetime)),
        esc(t.status),
        esc(`${t.seats_occupied}/${t.total_seats}`),
        esc(t.passenger_count),
        esc(money(t.total_fare)),
        esc(money(t.fare_per_passenger)),
        esc(km(t.distance_km)),
      ])
    );
  }

  async function renderEarnings(el, f) {
    const e = await api("/dashboard/driver/earnings", f);
    el.innerHTML = grid(
      stat("Trips", e.trips_count) +
        stat("Expected fare", money(e.total_expected_fare)) +
        stat("Payments received", money(e.payments_received)) +
        stat("Outstanding", money(e.outstanding_balance))
    );
  }

  function ratingSummary(reviews) {
    const count = reviews.length;
    const average = count ? reviews.reduce((sum, r) => sum + Number(r.rating), 0) / count : 0;
    const full = Math.round(average);
    const bars = [5, 4, 3, 2, 1].map((star) => {
      const n = reviews.filter((r) => Number(r.rating) === star).length;
      const pct = count ? Math.round((n / count) * 100) : 0;
      return `
        <div class="flex items-center gap-2 text-xs text-slate-600">
          <span class="w-6 text-right">${star}★</span>
          <span class="h-2 flex-1 overflow-hidden rounded-full bg-slate-100"><span class="block h-full rounded-full bg-amber-400" style="width:${pct}%"></span></span>
          <span class="w-6">${n}</span>
        </div>`;
    }).join("");
    return `
      <div class="mb-4 grid grid-cols-1 gap-4 rounded-xl bg-amber-50/60 p-4 sm:grid-cols-[auto_1fr] sm:items-center">
        <div class="text-center sm:pr-6">
          <p class="text-4xl font-extrabold text-slate-900">${count ? average.toFixed(1) : "–"}</p>
          <p class="text-lg leading-none text-amber-500">${"★".repeat(full)}<span class="text-slate-300">${"★".repeat(5 - full)}</span></p>
          <p class="mt-1 text-xs text-slate-500">${count ? `Overall rating · ${count} review${count === 1 ? "" : "s"}` : "No ratings yet"}</p>
        </div>
        <div class="space-y-1">${bars}</div>
      </div>`;
  }

  async function renderDriverReviews(el, driverId) {
    const reviews = await api(`/reviews/driver/${driverId}`);
    el.innerHTML = ratingSummary(reviews) + (reviews.length
      ? `<div class="space-y-3">${reviews.map((review) => `
          <article class="rounded-lg border border-slate-200 p-4">
            <div class="flex items-center justify-between gap-3">
              <span class="font-bold text-amber-700">${esc(review.rating)}/5 ★</span>
              <span class="text-xs text-slate-500">${esc(dt(review.created_at))}</span>
            </div>
            <p class="mt-2 whitespace-pre-wrap text-sm text-slate-700">${esc(review.comment)}</p>
          </article>`).join("")}</div>`
      : `<p class="text-slate-500">No passenger reviews yet.</p>`);
  }

    async function renderSuggestion(el) {
      el.innerHTML = `
        <p class="text-sm text-slate-600">
          Passengers can find and request your published trips from their ride search.
          Create or manage trips in Driver Mode.
        </p>`;
    }

  async function renderAdmin(el, f) {
    const a = await api("/dashboard/admin/overview", f);
    const cards = grid(
      stat("Trips offered", a.trips_offered) +
        stat("Passengers matched", a.passengers_matched) +
        stat("Seats occupied", a.seats_occupied) +
        stat("Completed bookings", a.completed_bookings) +
        stat("Cancelled bookings", a.cancelled_bookings) +
        stat("Shared distance", km(a.shared_distance_km))
    );
    const trend = table(
      ["Date", "Trips offered", "Completed bookings"],
      a.trends.map((t) => [esc(t.date), esc(t.trips_offered), esc(t.bookings_completed)])
    );
    el.innerHTML = cards + `<h4 class="font-medium mt-6 mb-2">Daily trend</h4>` + trend;
  }

  // ---------- layout by role ----------
   function plan(role, userId) {
     if (role === ROLE_ADMIN) {
       return [["m4-admin", "Campus-wide overview", renderAdmin]];
     }
     if (role === ROLE_DRIVER) {
       return [
         ["m4-suggest", "Suggested for you", renderSuggestion],
         ["m4-personal", "My driver activity", (el, f) => renderPersonal(el, f, role)],
         ["m4-driver-trips", "My published trips", renderDriverTrips],
         ["m4-earnings", "Earnings summary", renderEarnings],
         ["m4-driver-reviews", "Passenger reviews", (el) => renderDriverReviews(el, userId)],
       ];
     }
     return [
       ["m4-personal", "My activity", (el, f) => renderPersonal(el, f, role)],
       ["m4-bookings", "My booking and fare history", renderBookings],
     ];
   }

  async function load(role, userId) {
    const form = $("#m4-filter");
    const f = {
      start_date: form.elements.start_date.value,
      end_date: form.elements.end_date.value,
    };

    const jobs = plan(role, userId);
    $("#m4-sections").innerHTML = jobs.map(([id, title]) => card(title, id)).join("");

    await Promise.all(
      jobs.map(([id, , fn]) => {
        const el = $("#" + id);
        return fn(el, f).catch((e) => showError(el, e));
      })
    );
  }

  // ---------- entry points ----------
  window.initModule4 = async function (selector = "#m4-root") {
    root = document.querySelector(selector);
    if (!root) return;

    root.innerHTML = `
      <div class="space-y-6">
        <h2 id="m4-title" class="text-xl font-extrabold text-slate-900">Dashboard</h2>
        <div id="m4-home-action"></div>
        <form id="m4-filter" class="flex flex-wrap gap-3 items-end bg-white p-4 rounded-2xl border border-slate-200/80 shadow-sm">
          <label class="text-xs font-bold text-slate-600">Start date
            <input type="date" name="start_date" class="block mt-1 border border-slate-200 rounded-xl px-3 py-2 text-sm">
          </label>
          <label class="text-xs font-bold text-slate-600">End date
            <input type="date" name="end_date" class="block mt-1 border border-slate-200 rounded-xl px-3 py-2 text-sm">
          </label>
          <button type="submit" class="bg-purple-900 hover:bg-purple-800 text-white font-bold px-5 py-2.5 rounded-xl text-xs transition">Apply</button>
          <button type="button" id="m4-clear" class="border border-slate-200 font-bold px-5 py-2.5 rounded-xl text-xs text-slate-600 hover:bg-slate-50 transition">Clear</button>
        </form>
        <div id="m4-sections" class="space-y-6"></div>
      </div>`;

    let role;
    let userId;
    try {
      const me = await api("/users/me");
      role = me.role;
      userId = me.user_id;
      if (role === ROLE_DRIVER) {
        $("#m4-title").textContent = "Driver Dashboard";
        $("#m4-home-action").innerHTML = `
          <section class="bg-emerald-50 border border-emerald-200 rounded-2xl p-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 class="font-bold text-emerald-950">Manage your campus trips</h3>
              <p class="text-sm text-emerald-800 mt-1">Create a trip or review passenger booking requests.</p>
            </div>
            <button type="button" onclick="switchStudentTab('driver')" class="rounded-xl bg-emerald-700 px-4 py-2.5 text-sm font-bold text-white">Create or manage trips</button>
          </section>`;
      } else if (role === ROLE_ADMIN) {
        $("#m4-title").textContent = "Administrator Dashboard";
      } else {
        $("#m4-title").textContent = "Passenger Dashboard";
        $("#m4-home-action").innerHTML = `
          <section class="bg-purple-50 border border-purple-200 rounded-2xl p-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 class="font-bold text-purple-950">Find your next campus ride</h3>
              <p class="text-sm text-purple-800 mt-1">Search available trips and review recommendations from drivers.</p>
            </div>
            <button type="button" onclick="switchStudentTab('rides')" class="rounded-xl bg-purple-900 px-4 py-2.5 text-sm font-bold text-white">Book a trip</button>
          </section>`;
      }
    } catch (e) {
      $("#m4-sections").innerHTML = `<p class="text-red-700">${esc(e.message)}</p>`;
      return;
    }

    const form = $("#m4-filter");
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      load(role, userId);
    });
    $("#m4-clear").addEventListener("click", () => {
      form.reset();
      load(role, userId);
    });

    load(role, userId);
  };

  // Call on logout so the previous user's figures are not left in the DOM
  window.clearModule4 = function () {
    ["#m4-root", "#m4-admin-root"].forEach((sel) => {
      const el = document.querySelector(sel);
      if (el) el.innerHTML = "";
    });
  };
})();