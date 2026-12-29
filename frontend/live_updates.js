/* Live updates: keeps passenger and driver screens in sync without pressing Refresh.
 * Every few seconds it checks the bookings of the logged-in user. When something changes it
 *   - shows a short message (accepted, driver arrived, trip started, completed, paid, ...)
 *   - refreshes the lists that are on screen (My bookings, search results, driver requests, driver trips)
 *   - passenger: opens Rides > My bookings when a request is accepted or a ride is completed
 * Uses existing endpoints only:
 *   passenger: /api/dashboard/passenger/bookings
 *   driver:    /api/bookings/driver, /api/payments/driver, /api/trips/my
 */
(function () {
  "use strict";

  const INTERVAL_MS = 8000;
  let session = { token: null, role: null };
  let previous = null; // last snapshot, null until the first check after login
  let busy = false;

  async function get(url) {
    const res = await fetch(url, { headers: { Authorization: `Bearer ${session.token}` } });
    if (!res.ok) { const err = new Error(`${res.status}`); err.status = res.status; throw err; }
    return res.json();
  }

  // Stripe can't send its "paid" webhook to a laptop, so ask the server to check with Stripe
  let lastStripeSync = 0;
  async function syncStripe() {
    if (Date.now() - lastStripeSync < 15000) return;
    lastStripeSync = Date.now();
    try {
      await fetch("/api/payments/stripe/sync", { method: "POST", headers: { Authorization: `Bearer ${session.token}` } });
    } catch (e) { /* try again next time */ }
  }

  const visible = (id) => {
    const el = document.getElementById(id);
    return Boolean(el && el.offsetParent !== null);
  };
  // don't redraw a list while the user is choosing or typing inside it
  const userIsEditing = (rootId) => {
    const root = document.getElementById(rootId);
    const active = document.activeElement;
    return Boolean(root && active && root.contains(active) && ["SELECT", "INPUT", "TEXTAREA"].includes(active.tagName));
  };
  // never let a slow screen refresh (e.g. waiting for GPS) freeze the update loop
  const soon = (work) => Promise.race([
    Promise.resolve().then(work).catch((error) => console.warn("Live refresh failed:", error)),
    new Promise((resolve) => setTimeout(resolve, 4000)),
  ]);
  const say = (lines) => { if (lines.length) window.showAlert?.(lines.join(" ")); };
  const route = (b) => `${b.origin} → ${b.destination}`;

  // ---------- passenger ----------
  function passengerStage(b) {
    if (b.booking_status !== "Confirmed") return b.booking_status;
    if (b.trip_status === "Ongoing") return "Ongoing";
    return b.driver_arrived_at ? "Arrived" : "Confirmed";
  }

  async function checkPassenger() {
    syncStripe(); // runs in the background; the result shows on the next check
    const bookings = await get("/api/dashboard/passenger/bookings");
    const now = new Map(bookings.map((b) => [b.booking_id, { stage: passengerStage(b), pay: b.payment_status, b }]));
    if (!previous) { previous = now; return; }

    const messages = [];
    let openBookings = false;
    now.forEach(({ stage, pay, b }, id) => {
      const before = previous.get(id) || { stage: "Pending", pay: "Unpaid" };
      if (before.stage !== stage) {
        const text = {
          Confirmed: `✅ Your ride ${route(b)} was accepted.`,
          Arrived: `📍 Your driver has arrived at ${b.origin}.`,
          Ongoing: `🚗 Your trip to ${b.destination} has started.`,
          Completed: `🏁 Trip to ${b.destination} completed.${pay === "Recorded" ? "" : " Please pay for your ride."}`,
          Rejected: `Your request for ${route(b)} was declined.`,
          Cancelled: `Your booking for ${route(b)} was cancelled.`,
        }[stage];
        if (text) messages.push(text);
        if (stage === "Confirmed" || stage === "Completed") openBookings = true;
      }
      if (before.pay !== pay && pay === "Recorded") messages.push("💳 Payment confirmed.");
    });
    const changed = messages.length > 0 || now.size !== previous.size;
    previous = now;
    if (!changed) return;

    say(messages);
    const typingSomewhere = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName);
    if (openBookings && !typingSomewhere && typeof window.showStudentTab === "function" && typeof window.switchPassengerRideView === "function") {
      window.showStudentTab("rides");
      await soon(() => window.switchPassengerRideView("bookings")); // also reloads My bookings
    } else if (visible("passengerBookingPanel") && !userIsEditing("module3-passenger-root")) {
      await soon(() => window.loadModule3PassengerBookings?.());
    } else if (visible("passengerRideSearchPanel") && !userIsEditing("module2-passenger-root")) {
      await soon(() => window.refreshModule2Results?.());
    }
    window.checkForDueReview?.();
  }

  // ---------- driver ----------
  async function checkDriver() {
    syncStripe(); // runs in the background; the result shows on the next check
    const [bookings, payments, trips] = await Promise.all([
      get("/api/bookings/driver"),
      get("/api/payments/driver").catch(() => []),
      get("/api/trips/my").catch(() => []),
    ]);
    const now = {
      bookings: new Map(bookings.map((b) => [b.booking_id, b.status])),
      payments: new Map(payments.map((p) => [p.payment_id, `${p.status}:${p.method}`])),
      trips: trips.map((t) => `${t.trip_id}:${t.status}:${t.available_seats}:${t.arrived_at || ""}`).join("|"),
      tripState: new Map(trips.map((t) => [t.trip_id, { status: t.status, arrived: Boolean(t.arrived_at), t }])),
    };

    // GPS runs for every active trip that has a confirmed passenger, on any page,
    // so arrival / start / finish can be detected automatically
    const tripsWithPassengers = new Set(bookings.filter((b) => b.status === "Confirmed").map((b) => b.trip_id));
    trips
      .filter((t) => ["Active", "Ongoing"].includes(t.status) && tripsWithPassengers.has(t.trip_id))
      .forEach((t) => window.module3EnsureLocationSharing?.(t.trip_id, "driver"));

    if (!previous) { previous = now; return; }

    const messages = [];
    let newRequests = 0;
    now.bookings.forEach((status, id) => {
      const before = previous.bookings.get(id);
      if (before === undefined && status === "Pending") newRequests += 1;
      else if (before && before !== status && status === "Cancelled") messages.push("A passenger cancelled a booking.");
    });
    now.tripState.forEach(({ status, arrived, t }, id) => {
      const before = previous.tripState?.get(id);
      if (!before) return;
      if (!before.arrived && arrived && status === "Active") messages.push(`📍 You've arrived at ${t.origin}. Your passengers were told.`);
      if (before.status !== "Ongoing" && status === "Ongoing") messages.push(`🚗 Trip to ${t.destination} started.`);
      if (before.status !== "Completed" && status === "Completed") messages.push("🏁 Trip completed. Your passengers can now pay.");
    });
    if (newRequests) messages.unshift(`🔔 ${newRequests} new booking request${newRequests === 1 ? "" : "s"}.`);
    now.payments.forEach((value, id) => {
      const [status, method] = value.split(":");
      const before = (previous.payments.get(id) || "").split(":")[0];
      if (status === "Recorded" && before !== "Recorded") messages.push("💳 A passenger payment was received.");
      else if (status === "Pending" && !before && method === "Cash") messages.push("💵 A passenger will pay you in cash. Confirm it after you receive the money.");
    });
    const changed = messages.length > 0
      || [...now.bookings].some(([id, s]) => previous.bookings.get(id) !== s)
      || now.trips !== previous.trips;
    previous = now;
    if (!changed) return;

    if (visible("module3-driver-root") && !userIsEditing("module3-driver-root")) {
      await soon(() => window.module3ReloadDriverBookingsKeepingFilters?.());
    }
    if (visible("m2DriverTrips") && typeof window.loadModule2DriverTrips === "function") {
      await soon(() => window.loadModule2DriverTrips());
    }
    say(messages);
  }

  // ---------- loop ----------
  async function tick() {
    const token = sessionStorage.getItem("usmove_token");
    if (!token) { session = { token: null, role: null }; previous = null; return; }
    if (busy || document.hidden) return;
    busy = true;
    try {
      if (session.token !== token) {
        session = { token, role: null };
        previous = null;
        session.role = (await get("/api/users/me")).role;
      }
      if (session.role === "Passenger") await checkPassenger();
      else if (session.role === "Driver") await checkDriver();
    } catch (error) {
      console.warn("Live update failed:", error);
      if (error.status === 401) { session = { token: null, role: null }; previous = null; }
    } finally {
      busy = false;
    }
  }

  setInterval(tick, INTERVAL_MS);
  setTimeout(tick, 1000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
})();
