/* Driver review pop-up and rating helpers
 * - Opens a "Rate your ride" pop-up for a booking that is paid and completed but not yet reviewed.
 * - Uses the existing endpoint POST /api/bookings/{booking_id}/review (no backend changes).
 * Exposes:
 *   window.maybePromptDriverReview(bookings, trips, reviewByBooking, onDone)
 *   window.openDriverReviewPopup(booking, driverName, onDone)
 *   window.driverRatingBadge(average, count)  -> small HTML snippet for trip / booking cards
 */
(function () {
  "use strict";

  const PAID_STATUSES = ["Pending", "Recorded"]; // payment submitted (cash waits for driver) or confirmed
  const LATER_KEY = "usmove_review_later";        // bookings the passenger chose to rate later (this session)
  const LABELS = ["", "Very poor", "Poor", "Okay", "Good", "Excellent"];

  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function laterSet() {
    try { return new Set(JSON.parse(sessionStorage.getItem(LATER_KEY) || "[]")); } catch (_) { return new Set(); }
  }
  function rememberLater(bookingId) {
    const set = laterSet(); set.add(Number(bookingId));
    sessionStorage.setItem(LATER_KEY, JSON.stringify([...set]));
  }

  async function postReview(bookingId, rating, comment) {
    const token = localStorage.getItem("usmove_token") || "";
    const res = await fetch(`/api/bookings/${bookingId}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ rating, comment }),
    });
    const text = await res.text();
    const data = text ? JSON.parse(text) : {};
    if (!res.ok) {
      throw new Error(Array.isArray(data.detail) ? data.detail[0].msg : data.detail || "Could not submit review.");
    }
    return data;
  }

  // ---------- small helper used by trip and booking cards ----------
  window.driverRatingBadge = function (average, count) {
    const n = Number(count || 0);
    if (!n) {
      return `<span class="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-bold text-slate-600">New driver · no ratings yet</span>`;
    }
    const avg = Number(average || 0);
    return `<span class="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-bold text-amber-700">★ ${avg.toFixed(1)} <span class="font-semibold text-amber-600/80">(${n} review${n === 1 ? "" : "s"})</span></span>`;
  };

  // ---------- pop-up ----------
  window.openDriverReviewPopup = function (booking, driverName, onDone) {
    if (document.getElementById("reviewPopup")) return;
    const route = `${booking.origin} → ${booking.destination}`;
    const when = new Date(booking.departure_datetime).toLocaleString("en-MY", { dateStyle: "medium", timeStyle: "short" });

    const wrap = document.createElement("div");
    wrap.id = "reviewPopup";
    wrap.className = "fixed inset-0 z-50 flex items-end justify-center bg-slate-900/50 p-4 backdrop-blur-sm sm:items-center";
    wrap.innerHTML = `
      <div role="dialog" aria-modal="true" aria-labelledby="reviewPopupTitle"
           class="w-full max-w-md rounded-3xl bg-white p-6 shadow-2xl">
        <p class="text-xs font-bold uppercase tracking-[0.14em] text-violet-600">Ride completed</p>
        <h3 id="reviewPopupTitle" class="mt-1 text-lg font-extrabold text-slate-900">How was your ride with ${esc(driverName || "your driver")}?</h3>
        <p class="mt-1 text-xs text-slate-500">${esc(route)} · ${esc(when)}</p>

        <div class="mt-5 flex justify-center gap-1" role="radiogroup" aria-label="Rating">
          ${[1, 2, 3, 4, 5].map((n) => `
            <button type="button" data-star="${n}" role="radio" aria-checked="false" aria-label="${n} star${n === 1 ? "" : "s"}"
                    class="text-4xl leading-none text-slate-300 transition hover:scale-110 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500 rounded">★</button>`).join("")}
        </div>
        <p id="reviewPopupLabel" class="mt-1 h-5 text-center text-sm font-semibold text-amber-700">Tap a star to rate</p>

        <label class="mt-4 block text-xs font-bold text-slate-700" for="reviewPopupComment">Your review</label>
        <textarea id="reviewPopupComment" maxlength="1000" rows="3" placeholder="Was the driver on time, friendly and safe?"
                  class="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm focus:border-violet-500 focus:bg-white focus:outline-none"></textarea>
        <p id="reviewPopupError" class="mt-1 hidden text-xs font-semibold text-rose-700"></p>

        <div class="mt-5 flex gap-2">
          <button type="button" id="reviewPopupLater" class="flex-1 rounded-xl border border-slate-200 px-4 py-3 text-sm font-bold text-slate-600 hover:bg-slate-50">Maybe later</button>
          <button type="button" id="reviewPopupSubmit" class="flex-1 rounded-xl bg-purple-900 px-4 py-3 text-sm font-bold text-white hover:bg-purple-800 disabled:opacity-50" disabled>Submit review</button>
        </div>
      </div>`;
    document.body.appendChild(wrap);

    let rating = 0;
    const stars = [...wrap.querySelectorAll("[data-star]")];
    const label = wrap.querySelector("#reviewPopupLabel");
    const submit = wrap.querySelector("#reviewPopupSubmit");
    const comment = wrap.querySelector("#reviewPopupComment");
    const error = wrap.querySelector("#reviewPopupError");

    function paint(value) {
      stars.forEach((s) => {
        const on = Number(s.dataset.star) <= value;
        s.classList.toggle("text-amber-400", on);
        s.classList.toggle("text-slate-300", !on);
        s.setAttribute("aria-checked", String(Number(s.dataset.star) === rating));
      });
      label.textContent = value ? `${value}/5 · ${LABELS[value]}` : "Tap a star to rate";
    }
    function update() { submit.disabled = !rating || !comment.value.trim(); }
    function close() { document.removeEventListener("keydown", onKey); wrap.remove(); }
    function later() { rememberLater(booking.booking_id); close(); }
    function onKey(e) { if (e.key === "Escape") later(); }

    stars.forEach((s) => {
      s.addEventListener("mouseenter", () => paint(Number(s.dataset.star)));
      s.addEventListener("mouseleave", () => paint(rating));
      s.addEventListener("click", () => { rating = Number(s.dataset.star); paint(rating); update(); comment.focus(); });
    });
    comment.addEventListener("input", update);
    wrap.querySelector("#reviewPopupLater").addEventListener("click", later);
    wrap.addEventListener("click", (e) => { if (e.target === wrap) later(); });
    document.addEventListener("keydown", onKey);

    submit.addEventListener("click", async () => {
      submit.disabled = true;
      error.classList.add("hidden");
      try {
        const review = await postReview(booking.booking_id, rating, comment.value.trim());
        close();
        window.showAlert?.(review.rating <= 2
          ? "Review submitted. The driver received a warning."
          : "Thanks for rating your driver!");
        if (typeof onDone === "function") await onDone();
      } catch (err) {
        error.textContent = err.message;
        error.classList.remove("hidden");
        update();
      }
    });

    stars[4].focus();
  };

  // ---------- decide whether to show the pop-up ----------
  window.maybePromptDriverReview = function (bookings, trips, reviewByBooking, onDone) {
    const later = laterSet();
    const due = bookings.find((b) =>
      b.booking_status === "Completed"
      && PAID_STATUSES.includes(b.payment_status)
      && !reviewByBooking.has(Number(b.booking_id))
      && !later.has(Number(b.booking_id)));
    if (!due) return;
    const driverName = trips.get(due.trip_id)?.driver_name;
    window.openDriverReviewPopup(due, driverName, onDone);
  };

  // ---------- check automatically, on any tab ----------
  // Runs after login, after returning from Stripe, and every 15 s, so the pop-up appears
  // as soon as a paid ride is completed by the driver, without opening My Bookings.
  let roleFor = { token: null, role: null };
  let checking = false;

  async function get(url, token) {
    const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` } });
    if (!res.ok) throw new Error(`${res.status}`);
    return res.json();
  }

  function refreshBookingsIfShown() {
    const root = document.getElementById("module3-passenger-root");
    if (root && root.children.length && typeof window.loadModule3PassengerBookings === "function") {
      return window.loadModule3PassengerBookings();
    }
    if (root && root.children.length && typeof loadModule3PassengerBookings === "function") {
      return loadModule3PassengerBookings(); // global function from module3_booking.js
    }
  }

  async function checkForDueReview() {
    const token = localStorage.getItem("usmove_token");
    if (!token || checking || document.hidden || document.getElementById("reviewPopup")) return;
    checking = true;
    try {
      if (roleFor.token !== token) {
        const me = await get("/api/users/me", token);
        roleFor = { token, role: me.role };
      }
      if (roleFor.role !== "Passenger") return;
      const [bookings, reviews] = await Promise.all([
        get("/api/dashboard/passenger/bookings", token),
        get("/api/reviews/my", token),
      ]);
      const reviewed = new Set(reviews.map((r) => Number(r.booking_id)));
      const later = laterSet();
      const due = bookings.find((b) =>
        b.booking_status === "Completed"
        && PAID_STATUSES.includes(b.payment_status)
        && !reviewed.has(Number(b.booking_id))
        && !later.has(Number(b.booking_id)));
      if (!due || document.getElementById("reviewPopup")) return;
      const trip = await get(`/api/trips/${due.trip_id}`, token).catch(() => ({}));
      if (localStorage.getItem("usmove_token") !== token) return; // logged out meanwhile
      window.openDriverReviewPopup(due, trip.driver_name, refreshBookingsIfShown);
    } catch (_) {
      // not logged in / network issue: try again on the next check
    } finally {
      checking = false;
    }
  }

  window.checkForDueReview = checkForDueReview;
  setTimeout(checkForDueReview, 1500);
  setInterval(checkForDueReview, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) checkForDueReview(); });
})();
