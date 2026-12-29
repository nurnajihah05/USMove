// USMove "Test drive": fake the driver's GPS so the automatic
// arrived -> started -> completed flow can be shown without moving.
// Only appears when the app runs on localhost / 127.0.0.1, or with ?testdrive=1 in the address.
(function () {
  const enabled = ["localhost", "127.0.0.1"].includes(location.hostname)
    || new URLSearchParams(location.search).has("testdrive");
  if (!enabled || !navigator.geolocation) return;

  const geo = navigator.geolocation;
  const realGet = geo.getCurrentPosition.bind(geo);
  const realWatch = geo.watchPosition.bind(geo);
  const realClear = geo.clearWatch.bind(geo);

  let fake = null; // { latitude, longitude } while a test drive is running
  const watchers = new Map(); // our id -> { success, error, realId }
  let nextId = 1000;

  const asPosition = (p) => ({
    coords: { latitude: p.latitude, longitude: p.longitude, accuracy: 5, altitude: null, altitudeAccuracy: null, heading: null, speed: null },
    timestamp: Date.now(),
  });

  geo.getCurrentPosition = function (success, error, options) {
    if (fake) { setTimeout(() => success(asPosition(fake)), 50); return; }
    return realGet(success, error, options);
  };
  geo.watchPosition = function (success, error, options) {
    const id = nextId++;
    const entry = { success, error };
    entry.realId = realWatch(
      (pos) => { if (!fake) success(pos); },
      (err) => { if (!fake && error) error(err); },
      options
    );
    watchers.set(id, entry);
    if (fake) setTimeout(() => success(asPosition(fake)), 50);
    return id;
  };
  geo.clearWatch = function (id) {
    const entry = watchers.get(id);
    if (entry) { realClear(entry.realId); watchers.delete(id); } else realClear(id);
  };

  function moveTo(point) {
    fake = point;
    watchers.forEach((w) => w.success(asPosition(point)));
  }

  // ---- panel ----
  const METRES_PER_DEG_LAT = 111320;
  const metres = (a, b) => {
    const dy = (a.latitude - b.latitude) * METRES_PER_DEG_LAT;
    const dx = (a.longitude - b.longitude) * METRES_PER_DEG_LAT * Math.cos((a.latitude * Math.PI) / 180);
    return Math.hypot(dx, dy);
  };
  function driveOffPoint(pickup, destination) {
    // about 400 m from the pickup, towards the destination (or away from it on short trips)
    const total = metres(pickup, destination) || 1;
    const share = Math.min(400 / total, 1);
    let p = {
      latitude: pickup.latitude + (destination.latitude - pickup.latitude) * share,
      longitude: pickup.longitude + (destination.longitude - pickup.longitude) * share,
    };
    if (metres(p, destination) < 250) p = { latitude: pickup.latitude - 0.0036, longitude: pickup.longitude };
    return p;
  }

  const panel = document.createElement("div");
  panel.id = "testDrivePanel";
  panel.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:9999;width:280px;display:none;"
    + "background:#fff;border:2px dashed #7c3aed;border-radius:14px;padding:12px;font:13px system-ui,sans-serif;"
    + "box-shadow:0 10px 30px rgba(0,0,0,.18)";
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => document.body.appendChild(panel));
  else document.body.appendChild(panel);

  let trips = [];
  let open = sessionStorage.getItem("usmove_testdrive_open") !== "no";

  function render() {
    if (!trips.length) { panel.style.display = "none"; return; }
    panel.style.display = "block";
    if (!open) {
      panel.innerHTML = `<button data-td="open" style="width:100%;font-weight:700;color:#6d28d9">🧪 Test drive (fake GPS)</button>`;
      return;
    }
    const options = trips.map((t) => `<option value="${t.trip_id}">${t.origin} → ${t.destination} (${t.status})</option>`).join("");
    const btn = "display:block;width:100%;margin-top:6px;padding:7px;border-radius:9px;font-weight:700;";
    panel.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center">
        <b style="color:#6d28d9">🧪 Test drive (fake GPS)</b>
        <button data-td="close" title="Hide" style="font-size:16px">×</button>
      </div>
      <div style="color:#64748b;margin:4px 0 6px">For demos only. Moves your location so the trip updates by itself.</div>
      <select id="tdTrip" style="width:100%;border:1px solid #cbd5e1;border-radius:8px;padding:5px">${options}</select>
      <button data-td="pickup" style="${btn}background:#ede9fe;color:#5b21b6">1. 📍 Drive to pickup</button>
      <button data-td="off" style="${btn}background:#ede9fe;color:#5b21b6">2. 🚗 Drive off with passengers</button>
      <button data-td="dest" style="${btn}background:#ede9fe;color:#5b21b6">3. 🏁 Arrive at destination</button>
      <button data-td="real" style="${btn}background:#f1f5f9;color:#334155">Use my real GPS again</button>
      <div id="tdStatus" style="margin-top:6px;color:#334155">${fake ? "Fake location ON" : "Using real GPS"}</div>`;
    const saved = sessionStorage.getItem("usmove_testdrive_trip");
    if (saved && trips.some((t) => String(t.trip_id) === saved)) panel.querySelector("#tdTrip").value = saved;
  }

  panel.addEventListener("click", (event) => {
    const action = event.target.closest("[data-td]")?.dataset.td;
    if (!action) return;
    if (action === "open" || action === "close") {
      open = action === "open";
      sessionStorage.setItem("usmove_testdrive_open", open ? "yes" : "no");
      return render();
    }
    const select = panel.querySelector("#tdTrip");
    sessionStorage.setItem("usmove_testdrive_trip", select.value);
    const trip = trips.find((t) => String(t.trip_id) === select.value);
    if (!trip) return;
    const pickup = { latitude: trip.origin_lat, longitude: trip.origin_lng };
    const destination = { latitude: trip.destination_lat, longitude: trip.destination_lng };
    const say = (text) => { const s = panel.querySelector("#tdStatus"); if (s) s.textContent = text; };
    if (action === "pickup") { moveTo(pickup); say("Now at the pickup. \"Driver arrived\" shows in a few seconds."); }
    if (action === "off") { moveTo(driveOffPoint(pickup, destination)); say("Driving off… the trip starts in a few seconds."); }
    if (action === "dest") { moveTo(destination); say("At the destination. The trip completes in a few seconds."); }
    if (action === "real") { fake = null; say("Using real GPS"); }
    window.module3EnsureLocationSharing?.(trip.trip_id, "driver");
  });

  const roleFor = { token: null, role: null };
  let skipUntil = 0; // passengers get 403 from /api/trips/my: check less often
  async function refreshTrips() {
    if (Date.now() < skipUntil) return;
    const token = sessionStorage.getItem("usmove_token");
    if (!token) { trips = []; return render(); }
    try {
      if (roleFor.token !== token) {
        const me = await fetch("/api/users/me", { headers: { Authorization: `Bearer ${token}` } });
        roleFor.token = token;
        roleFor.role = me.ok ? (await me.json()).role : null;
      }
      if (roleFor.role !== "Driver") { trips = []; return render(); }
      const res = await fetch("/api/trips/my", { headers: { Authorization: `Bearer ${token}` } });
      if (!res.ok) { if (res.status === 403) skipUntil = Date.now() + 60000; trips = []; return render(); }
      const list = await res.json();
      const next = (Array.isArray(list) ? list : []).filter((t) =>
        ["Active", "Ongoing"].includes(t.status)
        && t.origin_lat != null && t.destination_lat != null);
      const changed = JSON.stringify(next.map((t) => [t.trip_id, t.status])) !== JSON.stringify(trips.map((t) => [t.trip_id, t.status]));
      trips = next;
      if (changed) render();
    } catch (e) { /* offline: keep the panel as it is */ }
  }
  refreshTrips();
  setInterval(refreshTrips, 8000);
})();
