function module3Money(value) {
    return `RM ${Number(value || 0).toFixed(2)}`;
}

function module3FareSummary(booking) {
    const isFinal = booking.finalized_fare != null;
    const fare = isFinal ? booking.finalized_fare : booking.estimated_fare;
    return `${isFinal ? "Final" : "Estimated"} fare: ${module3Money(fare)}`;
}

function module3Escape(value) {
    return String(value ?? "").replace(/[&<>"']/g, character =>
        ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[character])
    );
}

const MODULE3_STATUS_RANK = { Pending: 0, Confirmed: 1, Completed: 2, Rejected: 3, Cancelled: 3 };

function module3SortByStatus(items, statusKey) {
    return [...items].sort((a, b) =>
        (MODULE3_STATUS_RANK[a[statusKey]] ?? 0) - (MODULE3_STATUS_RANK[b[statusKey]] ?? 0)
    );
}

let module3GoogleMapsPromise;
let module3ActiveMap = null;
let module3StripeCheckoutEnabled = false;
const module3LocationWatchers = new Map();
let module3PassengerView = "bookings";

window.setModule3PassengerView = function (view) {
    module3PassengerView = view === "reviews" ? "reviews" : "bookings";
    document.getElementById("module3PassengerBookingSection")
        ?.classList.toggle("hidden", module3PassengerView !== "bookings");
    document.getElementById("module3PassengerReviewSection")
        ?.classList.toggle("hidden", module3PassengerView !== "reviews");
};

function module3GetCurrentLocation() {
    if (!window.isSecureContext || !navigator.geolocation) {
        return Promise.reject(
            new Error("Location is required for active trips. Open USMove using its HTTPS link.")
        );
    }

    const ask = options => new Promise((resolve, reject) => {
        navigator.geolocation.getCurrentPosition(
            position => resolve({
                latitude: position.coords.latitude,
                longitude: position.coords.longitude,
                accuracy_m: position.coords.accuracy,
            }),
            reject,
            options
        );
    });
    const explain = error => new Error(error && error.code === 1
        ? "Location is blocked. Click the icon on the left of the address bar, set Location to Allow, then try again."
        : "Could not get your location. Turn on Location (Windows Settings → Privacy → Location) and try again.");

    // Precise location first; laptops without GPS often time out, so fall back to Wi-Fi location.
    return ask({ enableHighAccuracy: true, maximumAge: 30000, timeout: 8000 })
        .catch(error => {
            if (error && error.code === 1) throw error;
            return ask({ enableHighAccuracy: false, maximumAge: 300000, timeout: 10000 });
        })
        .catch(error => { throw explain(error); });
}

window.usmoveGetCurrentLocation = module3GetCurrentLocation;

async function module3Request(url, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (authToken) headers.Authorization = `Bearer ${authToken}`;
    const response = await fetch(url, { ...options, headers });
    const text = await response.text();
    const data = text ? JSON.parse(text) : {};
    if (!response.ok) {
        const error = new Error(Array.isArray(data.detail) ? data.detail[0].msg : data.detail || "Request failed");
        error.status = response.status;
        throw error;
    }
    return data;
}

async function module3LoadGoogleMaps() {
    if (module3GoogleMapsPromise) return module3GoogleMapsPromise;

    module3GoogleMapsPromise = (async () => {
        if (!window.google?.maps) {
            const config = await module3Request("/api/config/maps");
            if (!config.google_maps_api_key) {
                throw new Error(
                    "Google Maps is not configured. Set GOOGLE_MAPS_API_KEY after enabling Maps JavaScript API and Routes API."
                );
            }

            await new Promise((resolve, reject) => {
                window.usmoveMapsReady = resolve;
                const script = document.createElement("script");
                script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(config.google_maps_api_key)}&v=weekly&callback=usmoveMapsReady`;
                script.async = true;
                script.onerror = () => reject(new Error("Google Maps could not load. Check the API key and enabled APIs."));
                document.head.appendChild(script);
            });
        }

        const [mapsLibrary, routesLibrary] = await Promise.all([
            google.maps.importLibrary("maps"),
            google.maps.importLibrary("routes"),
        ]);
        return { Map: mapsLibrary.Map, Route: routesLibrary.Route };
    })().catch(error => {
        module3GoogleMapsPromise = null;
        throw error;
    });

    return module3GoogleMapsPromise;
}

function module3CloseMap() {
    if (module3ActiveMap?.pollId) window.clearInterval(module3ActiveMap.pollId);
    document.getElementById("module3-map-modal")?.remove();
    module3ActiveMap = null;
}

async function module3RefreshMapLocation() {
    const activeMap = module3ActiveMap;
    if (!activeMap || activeMap.loadingLocation) return;
    activeMap.loadingLocation = true;
    const status = document.getElementById("module3-map-location-status");
    try {
        const location = await module3Request(`/api/trips/${activeMap.tripId}/location`);
        if (module3ActiveMap !== activeMap) return;
        const position = { lat: location.latitude, lng: location.longitude };
        if (!activeMap.driverMarker) {
            activeMap.driverMarker = new google.maps.Marker({
                map: activeMap.map,
                position,
                title: "Driver location",
                label: "D",
            });
        } else {
            activeMap.driverMarker.setPosition(position);
        }
        activeMap.map.panTo(position);
        status.textContent = `Live driver location · updated ${new Date(location.updated_at).toLocaleTimeString()}`;
        status.className = "px-4 py-2 text-xs font-semibold text-emerald-800 bg-emerald-50";
    } catch (error) {
        if (module3ActiveMap !== activeMap) return;
        if (error.status === 404 && activeMap.driverMarker) {
            activeMap.driverMarker.setMap(null);
            activeMap.driverMarker = null;
        }
        status.textContent = error.status === 404
            ? "Driver location is not being shared right now."
            : error.message;
        status.className = "px-4 py-2 text-xs font-semibold text-slate-600 bg-slate-50";
    } finally {
        activeMap.loadingLocation = false;
    }
}

async function module3OpenTripMap(tripId) {
    module3CloseMap();
    const trip = await module3Request(`/api/trips/${tripId}`);
    const overlay = document.createElement("div");
    overlay.id = "module3-map-modal";
    overlay.className = "fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-3 sm:p-6";
    overlay.innerHTML = `
        <section role="dialog" aria-modal="true" aria-labelledby="module3-map-title"
            class="w-full max-w-3xl overflow-hidden rounded-3xl bg-white shadow-2xl">
            <header class="flex items-start justify-between gap-3 border-b border-slate-100 p-4 sm:p-5">
                <div>
                    <h3 id="module3-map-title" class="font-extrabold text-slate-900">Ride route & driver</h3>
                    <p class="mt-1 text-xs text-slate-500">${module3Escape(trip.origin)} → ${module3Escape(trip.destination)}</p>
                </div>
                <button type="button" id="module3-map-close" aria-label="Close map"
                    class="rounded-xl px-3 py-2 text-sm font-bold text-slate-600 hover:bg-slate-100">Close</button>
            </header>
            <p id="module3-map-location-status" role="status" class="px-4 py-2 text-xs text-slate-600 bg-slate-50">Loading map…</p>
            <div id="module3-google-map" class="h-[55vh] min-h-72 w-full bg-slate-100"></div>
        </section>`;
    document.body.appendChild(overlay);
    overlay.querySelector("#module3-map-close").addEventListener("click", module3CloseMap);
    overlay.addEventListener("click", event => {
        if (event.target === overlay) module3CloseMap();
    });

    module3ActiveMap = { tripId, map: null, driverMarker: null, loadingLocation: false };
    try {
        const { Map, Route } = await module3LoadGoogleMaps();
        if (!module3ActiveMap || module3ActiveMap.tripId !== tripId) return;
        const activeMap = module3ActiveMap;
        activeMap.map = new Map(document.getElementById("module3-google-map"), {
            center: { lat: trip.origin_lat || 5.3535, lng: trip.origin_lng || 100.3012 },
            zoom: 14,
            mapTypeControl: false,
            streetViewControl: false,
            fullscreenControl: true,
        });
        const origin = trip.origin_lat != null && trip.origin_lng != null
            ? { lat: trip.origin_lat, lng: trip.origin_lng }
            : `${trip.origin}, Penang, Malaysia`;
        const destination = trip.destination_lat != null && trip.destination_lng != null
            ? { lat: trip.destination_lat, lng: trip.destination_lng }
            : `${trip.destination}, Malaysia`;
        const { routes } = await Route.computeRoutes({
            origin,
            destination,
            travelMode: "DRIVING",
            fields: ["path"],
        });
        if (!routes?.length) throw new Error("Google Maps could not find a driving route for this trip.");
        if (module3ActiveMap !== activeMap) return;
        activeMap.routePolylines = routes[0].createPolylines();
        activeMap.routePolylines.forEach(polyline => polyline.setMap(activeMap.map));
        if (routes[0].path?.length) {
            const bounds = new google.maps.LatLngBounds();
            routes[0].path.forEach(point => bounds.extend(point));
            activeMap.map.fitBounds(bounds);
        }
        await module3RefreshMapLocation();
        activeMap.pollId = window.setInterval(module3RefreshMapLocation, 10000);
    } catch (error) {
        const status = document.getElementById("module3-map-location-status");
        if (status) {
            status.textContent = error.message;
            status.className = "px-4 py-2 text-xs font-semibold text-amber-900 bg-amber-50";
        }
    }
}

function module3StopLocationWatch(tripId) {
    const watcher = module3LocationWatchers.get(Number(tripId));
    if (!watcher) return;
    navigator.geolocation.clearWatch(watcher.watchId);
    window.clearInterval(watcher.heartbeatId);
    module3LocationWatchers.delete(Number(tripId));
}

function module3ParticipantLocationEndpoint(tripId, role) {
    return role === "passenger"
        ? `/api/trips/${tripId}/participant-location`
        : `/api/trips/${tripId}/location`;
}

async function module3StartLocationSharing(tripId, role = "driver") {
    if (!window.isSecureContext || !navigator.geolocation) {
        throw new Error("Location is required for active trips. Open USMove using its HTTPS link.");
    }
    if (module3LocationWatchers.has(Number(tripId))) return;

    const watcher = { watchId: null, lastSentAt: 0, sending: false, role };
    module3LocationWatchers.set(Number(tripId), watcher);
    try {
        const location = await module3GetCurrentLocation();
        watcher.lastLocation = location;
        await module3Request(module3ParticipantLocationEndpoint(tripId, role), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(location),
        });
        if (module3LocationWatchers.get(Number(tripId)) !== watcher) {
            await module3Request(
                module3ParticipantLocationEndpoint(tripId, role),
                { method: "DELETE" }
            );
            return;
        }
        watcher.lastSentAt = Date.now();
    } catch (error) {
        module3LocationWatchers.delete(Number(tripId));
        throw error;
    }

    const sendPosition = async position => {
        const location = position.coords
            ? {
                latitude: position.coords.latitude,
                longitude: position.coords.longitude,
                accuracy_m: position.coords.accuracy,
            }
            : position;
        watcher.lastLocation = location;
        if (watcher.sending || Date.now() - watcher.lastSentAt < 5000) return;
        watcher.sending = true;
        watcher.lastSentAt = Date.now();
        try {
            await module3Request(module3ParticipantLocationEndpoint(tripId, role), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(location),
            });
        } catch (error) {
            // 400 = the trip has finished or was cancelled: stop sharing quietly
            if (error.status !== 400) showAlert(error.message, true);
            if (error.status === 400 || error.status === 403 || error.status === 404) {
                module3StopLocationWatch(tripId);
                try {
                    await module3Request(
                        module3ParticipantLocationEndpoint(tripId, role),
                        { method: "DELETE" }
                    );
                } catch (stopError) {
                    if (stopError.status !== 400) showAlert(stopError.message, true);
                }
            }
        } finally {
            watcher.sending = false;
        }
    };

    // Browsers only report a new position when it changes, and laptops rarely do.
    // Send one every 15 s anyway so the server always has a fresh location
    // (Start/Complete trip and automatic arrival depend on it).
    watcher.heartbeatId = window.setInterval(() => {
        if (Date.now() - watcher.lastSentAt < 15000 || !watcher.lastLocation) return;
        sendPosition(watcher.lastLocation);
    }, 5000);

    watcher.watchId = navigator.geolocation.watchPosition(sendPosition, error => {
        // A timeout only means "no new position yet" (e.g. not moving, or a laptop without GPS):
        // keep watching. Stop only if the user blocked location.
        if (error.code !== 1) return;
        module3StopLocationWatch(tripId);
        showAlert("Location sharing stopped because location is blocked. Allow location for this site to keep your trip updated.", true);
        module3Request(module3ParticipantLocationEndpoint(tripId, role), { method: "DELETE" })
            .catch(stopError => { if (stopError.status !== 400) showAlert(stopError.message, true); });
    }, { enableHighAccuracy: true, maximumAge: 10000, timeout: 30000 });
}

async function module3StopLocationSharing(tripId) {
    const watcher = module3LocationWatchers.get(Number(tripId));
    const role = watcher?.role || "driver";
    module3StopLocationWatch(tripId);
    await module3Request(
        module3ParticipantLocationEndpoint(tripId, role),
        { method: "DELETE" }
    );
}

window.stopModule3LocationSharingForTrip = module3StopLocationWatch;
// Used by live_updates.js: keep the driver's GPS going for trips with confirmed passengers
window.module3EnsureLocationSharing = function (tripId, role = "driver") {
    if (module3LocationWatchers.has(Number(tripId))) return Promise.resolve();
    return module3StartLocationSharing(tripId, role).catch(error => {
        if (error.status !== 400) showAlert(error.message, true);
    });
};
window.stopAllModule3LocationSharing = async function () {
    const tripIds = [...module3LocationWatchers.keys()];
    const endpoints = tripIds.map(tripId => {
        const role = module3LocationWatchers.get(tripId)?.role || "driver";
        return module3ParticipantLocationEndpoint(tripId, role);
    });
    tripIds.forEach(module3StopLocationWatch);
    await Promise.all(endpoints.map(endpoint =>
        module3Request(endpoint, { method: "DELETE" })
    ));
};

async function module3TripsById(bookings) {
    const tripIds = [...new Set(bookings.map(booking => booking.trip_id))];
    const trips = await Promise.all(
        tripIds.map(async tripId => [tripId, await module3Request(`/api/trips/${tripId}`)])
    );
    return new Map(trips);
}

// Requested -> Accepted -> Driver arrived -> On the way -> Completed
function module3RideProgress(booking, trip) {
    const status = booking.booking_status;
    if (status === "Rejected") return `<p class="rounded-xl bg-rose-50 px-3 py-2 text-xs font-bold text-rose-700">Declined by the driver. Try another ride.</p>`;
    if (status === "Cancelled") return `<p class="rounded-xl bg-slate-100 px-3 py-2 text-xs font-bold text-slate-600">Cancelled</p>`;
    const arrived = Boolean(booking.driver_arrived_at || trip?.arrived_at);
    const tripStatus = booking.trip_status || trip?.status;
    const steps = ["Requested", "Accepted", "Driver arrived", "On the way", "Completed"];
    let reached = 0;
    if (status === "Confirmed") reached = 1;
    if (status === "Confirmed" && arrived) reached = 2;
    if (status === "Confirmed" && tripStatus === "Ongoing") reached = 3;
    if (status === "Completed") reached = 4;
    const now = [
        "Waiting for the driver to accept your request…",
        "Accepted. The driver is heading to the pickup point.",
        "Your driver has arrived at the pickup point.",
        "Trip in progress.",
        booking.payment_status === "Recorded" ? "Completed and paid. Thank you!"
            : booking.payment_status === "Pending" ? "Payment submitted. Waiting for the driver to confirm."
            : "Completed. Please pay for your ride.",
    ][reached];
    return `
        <div class="space-y-2 rounded-xl bg-violet-50/60 px-3 py-2.5">
            <ol class="flex items-center gap-1" aria-label="Ride progress">
                ${steps.map((step, index) => `
                    <li class="flex flex-1 flex-col items-center gap-1 text-center" ${index === reached ? 'aria-current="step"' : ""}>
                        <span class="h-1.5 w-full rounded-full ${index <= reached ? "bg-purple-700" : "bg-slate-200"}"></span>
                        <span class="text-[10px] leading-tight ${index === reached ? "font-extrabold text-purple-900" : index < reached ? "font-semibold text-slate-600" : "text-slate-400"}">${step}</span>
                    </li>`).join("")}
            </ol>
            <p class="text-xs font-bold text-purple-900" role="status">${now}</p>
        </div>`;
}

function module3BookingCard(booking, trip, actions) {
    const route = trip
        ? `${trip.origin} → ${trip.destination}`
        : `Trip #${booking.trip_id}`;
    const departure = trip ? new Date(trip.departure_datetime).toLocaleString() : "";
    return `
        <article class="border border-slate-200 rounded-2xl p-4 space-y-2">
            <div class="flex flex-wrap items-start justify-between gap-2">
                <h4 class="font-bold text-slate-900 text-sm">${module3Escape(route)}</h4>
                <span class="text-xs font-bold text-purple-800">${module3Escape(booking.status)}</span>
            </div>
            ${departure ? `<p class="text-xs text-slate-500">${module3Escape(departure)}</p>` : ""}
            <p class="text-xs text-slate-600">${booking.seats_booked} seat${booking.seats_booked === 1 ? "" : "s"} · ${module3FareSummary(booking)}</p>
            ${actions}
        </article>`;
}

async function module3FetchImageUrl(path) {
    const response = await fetch(path, {
        headers: { Authorization: `Bearer ${authToken}` },
    });
    if (!response.ok) {
        let message = "Could not load the QR.";
        try {
            const body = await response.json();
            if (typeof body.detail === "string") message = body.detail;
        } catch (error) {}
        throw new Error(message);
    }
    return URL.createObjectURL(await response.blob());
}

window.module3PayMethodChanged = async function (select) {
    const bookingId = select.dataset.payMethod;
    const isBank = select.value === "Bank Transfer";
    const isQr = select.value === "DuitNow QR";
    const wrapper = select.parentElement;
    const reference = wrapper.querySelector("[data-pay-reference]");
    const box = wrapper.querySelector("[data-pay-bank-details]");
    const qrBox = wrapper.querySelector("[data-pay-qr]");

    reference.classList.toggle("hidden", !isBank);
    box.classList.toggle("hidden", !isBank);
    qrBox.classList.toggle("hidden", !isQr);

    if (isQr && !qrBox.dataset.loaded) {
        try {
            const url = await module3FetchImageUrl(`/api/bookings/${bookingId}/duitnow-qr`);
            qrBox.innerHTML = `<p class="mb-2 font-bold">Scan with your banking app, then tap Continue to payment.</p><img src="${url}" alt="Driver DuitNow QR" class="mx-auto max-h-64 rounded-lg border border-slate-200 bg-white">`;
            qrBox.dataset.loaded = "yes";
        } catch (error) {
            qrBox.textContent = error.message;
        }
    }

    if (!isBank || box.dataset.loaded) return;

    try {
        const details = await module3Request(`/api/bookings/${bookingId}/bank-details`);
        box.innerHTML = `Transfer to: <strong>${module3Escape(details.bank_name)}</strong> · ${module3Escape(details.bank_account_number)} · ${module3Escape(details.bank_account_holder)}`;
        box.dataset.loaded = "yes";
    } catch (error) {
        box.textContent = error.message;
    }
};

async function loadModule3PassengerBookings() {
    const root = document.getElementById("module3-passenger-root");
    const bookings = module3SortByStatus(
        await module3Request("/api/dashboard/passenger/bookings"),
        "booking_status"
    );

    if (!bookings.length) {
        root.innerHTML = `
            <div class="space-y-5">
                <section id="module3PassengerBookingSection" class="rounded-3xl border border-slate-200/80 bg-white p-6 shadow-sm">
                    <h3 class="font-extrabold text-slate-900">My Booking Requests</h3>
                    <p class="mt-3 text-sm text-slate-500">You have no bookings yet.</p>
                </section>
                <section id="module3PassengerReviewSection" class="rounded-3xl border border-violet-100 bg-white p-6 shadow-sm">
                    <p class="text-xs font-bold uppercase tracking-[0.14em] text-violet-600">Your feedback</p>
                    <h3 class="mt-1 text-lg font-extrabold text-slate-900">Reviews & ratings</h3>
                    <p class="mt-3 text-sm text-slate-500">Reviews will appear here after you complete a trip.</p>
                </section>
            </div>`;
        window.setModule3PassengerView(module3PassengerView);
        return;
    }

    const trips = await module3TripsById(bookings);
    const reviews = await module3Request("/api/reviews/my");
    const reviewByBooking = new Map(reviews.map(review => [Number(review.booking_id), review]));
    const completedBookings = bookings.filter(
        booking => booking.booking_status === "Completed"
    );
    const reviewCards = completedBookings.length
        ? completedBookings.map(booking => {
            const review = reviewByBooking.get(Number(booking.booking_id));
            const route = `${booking.origin} → ${booking.destination}`;
            return review
                ? `<article class="rounded-2xl border border-slate-200 bg-slate-50/70 p-4">
                        <div class="flex flex-wrap items-center justify-between gap-2">
                            <h4 class="text-sm font-bold text-slate-900">${module3Escape(route)}</h4>
                            <span class="text-xs font-bold text-amber-700">${"★".repeat(review.rating)}${"☆".repeat(5 - review.rating)}</span>
                        </div>
                        <p class="mt-1 text-xs text-slate-500">${module3Escape(new Date(booking.departure_datetime).toLocaleDateString())}</p>
                        ${review.comment ? `<p class="mt-3 whitespace-pre-wrap text-sm text-slate-600">${module3Escape(review.comment)}</p>` : ""}
                    </article>`
                : `<article class="rounded-2xl border border-violet-100 bg-violet-50/50 p-4">
                        <div class="mb-3 flex flex-wrap items-start justify-between gap-2">
                            <div>
                                <h4 class="text-sm font-bold text-slate-900">${module3Escape(route)}</h4>
                                <p class="mt-1 text-xs text-slate-500">${module3Escape(new Date(booking.departure_datetime).toLocaleDateString())}</p>
                            </div>
                            <span class="rounded-full bg-white px-2.5 py-1 text-[11px] font-bold text-violet-700">Feedback due</span>
                        </div>
                        <form data-review-form="${booking.booking_id}" class="space-y-2">
                            <label class="block text-xs font-bold text-slate-700">Your rating
                                <select data-review-rating class="ml-2 rounded-lg border border-slate-300 px-2 py-1">
                                    <option value="5">★★★★★ (5)</option>
                                    <option value="4">★★★★☆ (4)</option>
                                    <option value="3">★★★☆☆ (3)</option>
                                    <option value="2">★★☆☆☆ (2)</option>
                                    <option value="1">★☆☆☆☆ (1)</option>
                                </select>
                            </label>
                            <textarea data-review-comment maxlength="1000" placeholder="Add a comment (optional)" class="w-full rounded-xl border border-slate-200 bg-white p-3 text-sm"></textarea>
                            <button type="button" data-booking-action="submit-review" data-booking-id="${booking.booking_id}" class="rounded-xl bg-purple-900 px-4 py-2.5 text-xs font-bold text-white">Submit review</button>
                        </form>
                    </article>`;
        }).join("")
        : `<p class="rounded-2xl bg-slate-50 p-4 text-sm text-slate-500">Reviews will appear here after you complete a trip.</p>`;

    root.innerHTML = `
        <div class="space-y-5">
        <section id="module3PassengerBookingSection" class="bg-white border border-slate-200/80 rounded-3xl p-6 shadow-sm space-y-4">
            <div class="flex items-center justify-between">
                <h3 class="font-extrabold text-slate-900">My Booking Requests</h3>
                <button type="button" data-booking-action="refresh-passenger" class="rounded-xl border border-purple-200 bg-purple-50 px-3 py-1.5 text-xs font-bold text-purple-700 hover:bg-purple-100">Refresh</button>
            </div>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
                ${bookings.map(booking => {
                    const canCancel = ["Pending", "Confirmed"].includes(booking.booking_status);
                    const tripIsActive = trips.get(booking.trip_id)?.status === "Active";
                    // pay after the ride, not before
                    const canPay = booking.booking_status === "Completed"
                        && ["Unpaid", "Failed"].includes(booking.payment_status);
                    const trip = trips.get(booking.trip_id);
                    const penaltyDue = booking.booking_status === "Confirmed" && Boolean(trip?.arrived_at);
                    const actions = [
                        canCancel
                        ? (tripIsActive
                            ? `<button type="button" data-booking-action="cancel-passenger" data-booking-id="${booking.booking_id}" data-penalty-due="${penaltyDue ? "yes" : "no"}" class="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-bold text-rose-700 transition hover:bg-rose-100">${penaltyDue ? "Cancel booking (25% fee)" : "Cancel booking"}</button>`
                            : `<button type="button" disabled title="Bookings cannot be cancelled once the trip has started" class="rounded-xl border border-slate-200 bg-slate-100 px-3 py-2 text-xs font-bold text-slate-400 cursor-not-allowed">Cancel booking</button>`)
                        : "",
                        canPay
                            ? `<select data-pay-method="${booking.booking_id}" onchange="module3PayMethodChanged(this)" class="rounded-lg border border-slate-300 px-2 py-1 text-xs">
                                        <option>Cash</option>
                                        <option>Bank Transfer</option>
                                        <option>DuitNow QR</option>
                                        ${module3StripeCheckoutEnabled ? `<option value="Stripe Checkout">Card / E-wallet</option>` : ""}
                                    </select>
                                    <input type="text" data-pay-reference="${booking.booking_id}" maxlength="100" placeholder="Transaction ID from your bank app" class="hidden rounded-lg border border-slate-300 px-2 py-1 text-xs" />
                                    <div data-pay-bank-details class="hidden w-full rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-700">Loading bank details…</div>
                                    <div data-pay-qr class="hidden w-full rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-700">Loading QR…</div>
                                    <button type="button" data-booking-action="pay" data-booking-id="${booking.booking_id}" class="rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700">Continue to payment</button>`
                            : "",
                            booking.booking_status === "Confirmed"
                                ? `<button type="button" data-booking-action="show-map" data-trip-id="${Number(booking.trip_id)}" class="rounded-xl border border-violet-200 bg-violet-50 px-3 py-2 text-xs font-bold text-violet-700 transition hover:bg-violet-100">View route & driver</button>`
                                : "",
                    ].filter(Boolean).join(" ");
                    return `
                        <article class="border border-slate-200 rounded-2xl p-4 space-y-2">
                            <div class="flex flex-wrap items-start justify-between gap-2">
                                <h4 class="font-bold text-slate-900 text-sm">${module3Escape(`${booking.origin} → ${booking.destination}`)}</h4>
                                <span class="text-xs font-bold text-purple-800">${module3Escape(booking.booking_status)}</span>
                            </div>
                            <p class="text-xs text-slate-500">${module3Escape(new Date(booking.departure_datetime).toLocaleString())}</p>
                            <p class="flex flex-wrap items-center gap-2 text-xs text-slate-600">Driver: ${module3Escape(trips.get(booking.trip_id)?.driver_name || "Unknown Driver")} ${window.driverRatingBadge ? window.driverRatingBadge(trips.get(booking.trip_id)?.driver_rating_average, trips.get(booking.trip_id)?.driver_review_count) : ""}</p>
                            <p class="text-xs text-slate-600">${booking.seats_booked} seat${booking.seats_booked === 1 ? "" : "s"} · ${module3FareSummary(booking)} · Payment: ${module3Escape(booking.payment_status)}</p>
                            ${module3RideProgress(booking, trip)}
                            <div class="flex flex-wrap items-center gap-2 pt-1">${actions}</div>
                        </article>`;
                }).join("")}
            </div>
        </section>
        <section id="module3PassengerReviewSection" class="space-y-4 rounded-3xl border border-violet-100 bg-white p-6 shadow-sm">
            <header class="flex flex-wrap items-end justify-between gap-2">
                <div>
                    <p class="text-xs font-bold uppercase tracking-[0.14em] text-violet-600">Your feedback</p>
                    <h3 class="mt-1 text-lg font-extrabold text-slate-900">Reviews & ratings</h3>
                </div>
                <p class="text-xs text-slate-500">Your feedback for completed rides</p>
            </header>
            <div class="grid grid-cols-1 gap-3 lg:grid-cols-2">${reviewCards}</div>
        </section>
        </div>`;
    window.setModule3PassengerView(module3PassengerView);

    // Paid + completed + not reviewed yet: ask the passenger to rate the driver
    window.maybePromptDriverReview?.(bookings, trips, reviewByBooking, loadModule3PassengerBookings);

    const activeTripIds = new Set(
        bookings
            .filter(booking => ["Pending", "Confirmed"].includes(booking.booking_status)
                && ["Active", "Ongoing"].includes(trips.get(booking.trip_id)?.status))
            .map(booking => Number(booking.trip_id))
    );
    await Promise.all([...activeTripIds].map(tripId =>
        module3StartLocationSharing(tripId, "passenger")
            .catch(error => { if (error.status !== 400) showAlert(error.message, true); })
    ));
}

function module3DateKey(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "unknown";
    return [date.getFullYear(), date.getMonth() + 1, date.getDate()]
        .map((part, index) => String(part).padStart(index === 0 ? 4 : 2, "0"))
        .join("-");
}

function module3DateLabel(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime())
        ? "Date unavailable"
        : date.toLocaleDateString("en-MY", {
            weekday: "long",
            day: "numeric",
            month: "long",
            year: "numeric",
        });
}

function module3DriverRequestCard(booking, trip, payment) {
    let actions = "";
    if (booking.status === "Pending") {
        actions = `
            <div class="flex flex-wrap gap-2">
                <button type="button" data-booking-action="accept" data-booking-id="${booking.booking_id}" class="rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700">Accept request</button>
                <button type="button" data-booking-action="reject" data-booking-id="${booking.booking_id}" class="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-bold text-rose-700 transition hover:bg-rose-100">Decline</button>
            </div>`;
    } else if (booking.status === "Confirmed") {
        const canCancelBooking = trip?.status === "Active";
        const arrivalControl = trip?.arrived_at
            ? `<span class="rounded-full bg-emerald-50 px-3 py-1.5 text-xs font-bold text-emerald-700">Driver arrived</span>`
            : trip?.status === "Active"
                ? `<button type="button" data-booking-action="mark-arrived" data-trip-id="${Number(booking.trip_id)}" class="rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700">Mark driver arrived</button>`
                : "";
        actions = `
            <div class="flex flex-wrap items-center gap-3">
                <span class="text-xs font-semibold text-blue-700">Live location required</span>
                ${arrivalControl}
                ${canCancelBooking
                    ? `<button type="button" data-booking-action="cancel-driver" data-booking-id="${booking.booking_id}" data-trip-id="${Number(booking.trip_id)}" class="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-bold text-rose-700 transition hover:bg-rose-100">Cancel booking</button>`
                    : `<span class="text-xs text-slate-400">Trip in progress</span>`}
            </div>`;
    }

    if (payment) {
        const isManualPayment = ["Cash", "Bank Transfer", "DuitNow QR", "E-Wallet"].includes(payment.method);
        const confirmButton = payment.status === "Pending" && isManualPayment
            ? `<button type="button" data-booking-action="confirm-payment" data-payment-id="${payment.payment_id}" class="rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700">Confirm payment</button>`
            : "";
        actions += `
            <div class="flex flex-wrap items-center gap-3 border-t border-slate-100 pt-3">
                <span class="text-xs text-slate-600">Payment: ${module3Escape(payment.method)} · ${module3Money(payment.amount)} · ${module3Escape(payment.status)}${payment.reference ? ` · Ref: ${module3Escape(payment.reference)}` : ""}</span>
                ${confirmButton}
            </div>`;
    }

    return `
        <div class="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md">
            <div class="mb-2 flex flex-wrap items-center justify-between gap-2">
                <p class="text-sm font-extrabold text-slate-900">${module3Escape(booking.passenger_name)}</p>
                <span class="rounded-full bg-violet-50 px-2.5 py-1 text-[11px] font-bold text-violet-700">${module3Escape(booking.status)}</span>
            </div>
            ${module3BookingCard(booking, trip, actions)}
        </div>`;
}

function module3RenderDriverRequests(root, bookings, trips, paymentByBooking) {
    const results = root.querySelector("[data-driver-request-results]");
    const selectedDate = root.querySelector("[data-driver-date-filter]").value;
    const search = root.querySelector("[data-driver-request-search]").value.trim().toLowerCase();
    const selectedStatus = root.querySelector("[data-driver-status-filter]").value;

    const filtered = bookings.filter(booking => {
        const trip = trips.get(booking.trip_id);
        const matchesDate = selectedDate === "all"
            || module3DateKey(trip?.departure_datetime) === selectedDate;
        const matchesStatus = selectedStatus === "all" || booking.status === selectedStatus;
        const searchText = `${booking.passenger_name} ${booking.origin} ${booking.destination}`.toLowerCase();
        return matchesDate && matchesStatus && searchText.includes(search);
    }).sort((a, b) => {
        const timeA = new Date(trips.get(a.trip_id)?.departure_datetime || 0).getTime();
        const timeB = new Date(trips.get(b.trip_id)?.departure_datetime || 0).getTime();
        return timeA - timeB
            || (MODULE3_STATUS_RANK[a.status] ?? 0) - (MODULE3_STATUS_RANK[b.status] ?? 0);
    });

    root.querySelector("[data-driver-request-count]").textContent =
        `${filtered.length} shown · ${bookings.length} total`;
    if (!filtered.length) {
        results.innerHTML = `<p class="rounded-2xl bg-slate-50 p-5 text-center text-sm text-slate-500">No booking requests match these filters.</p>`;
        return;
    }

    const groups = new Map();
    filtered.forEach(booking => {
        const trip = trips.get(booking.trip_id);
        const key = module3DateKey(trip?.departure_datetime);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(booking);
    });
    results.innerHTML = [...groups.entries()].map(([dateKey, dateBookings]) => {
        const trip = trips.get(dateBookings[0].trip_id);
        const dateLabel = trip
            ? module3DateLabel(trip.departure_datetime)
            : "Date unavailable";
        return `
            <section class="space-y-3">
                <div class="flex items-center justify-between border-b border-slate-100 pb-2">
                    <h5 class="text-sm font-extrabold text-slate-800">${module3Escape(dateLabel)}</h5>
                    <span class="text-xs font-semibold text-slate-500">${dateBookings.length} request${dateBookings.length === 1 ? "" : "s"}</span>
                </div>
                <div class="grid grid-cols-1 gap-3 xl:grid-cols-2">
                    ${dateBookings.map(booking => module3DriverRequestCard(
                        booking,
                        trips.get(booking.trip_id),
                        paymentByBooking.get(booking.booking_id)
                    )).join("")}
                </div>
            </section>`;
    }).join("");
}

async function module3SetupBankDetails(root) {
    const box = root.querySelector("[data-bank-details]");
    if (!box) return;

    let saved = {};
    try {
        saved = await module3Request("/api/drivers/me/bank-details");
    } catch (error) {
        showAlert(error.message, true);
    }

    box.innerHTML = `
        <form data-bank-form class="space-y-3 rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div>
                <h5 class="text-sm font-extrabold text-slate-900">My bank details</h5>
                <p class="text-xs text-slate-500">Passengers who pay by Bank Transfer will see these.</p>
            </div>
            <div class="grid grid-cols-1 gap-3 md:grid-cols-3">
                <input name="bank_name" required minlength="2" maxlength="60" placeholder="Bank name" value="${module3Escape(saved.bank_name)}" class="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm">
                <input name="bank_account_number" required minlength="6" maxlength="30" placeholder="Account number" value="${module3Escape(saved.bank_account_number)}" class="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm">
                <input name="bank_account_holder" required minlength="2" maxlength="120" placeholder="Account holder name" value="${module3Escape(saved.bank_account_holder)}" class="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm">
            </div>
            <button type="submit" class="rounded-xl bg-violet-700 px-4 py-2.5 text-xs font-bold text-white">Save bank details</button>
        </form>`;

    box.querySelector("[data-bank-form]").addEventListener("submit", async event => {
        event.preventDefault();
        const form = event.target;
        try {
            await module3Request("/api/drivers/me/bank-details", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    bank_name: form.bank_name.value,
                    bank_account_number: form.bank_account_number.value,
                    bank_account_holder: form.bank_account_holder.value,
                }),
            });
            showAlert("Bank details saved.");
        } catch (error) {
            showAlert(error.message, true);
        }
    });

    await module3SetupDuitnowQr(box);
}

async function module3SetupDuitnowQr(box) {
    box.insertAdjacentHTML("beforeend", `
        <form data-qr-form class="mt-3 space-y-3 rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div>
                <h5 class="text-sm font-extrabold text-slate-900">My DuitNow QR</h5>
                <p class="text-xs text-slate-500">Passengers who pay by DuitNow QR will see this image. JPG, PNG or WEBP, up to 2 MB.</p>
            </div>
            <img data-qr-preview alt="Your DuitNow QR" class="hidden max-h-48 rounded-xl border border-slate-200 bg-white">
            <input type="file" name="qr" accept="image/png,image/jpeg,image/webp" required class="block w-full text-xs">
            <button type="submit" class="rounded-xl bg-violet-700 px-4 py-2.5 text-xs font-bold text-white">Upload QR</button>
        </form>`);

    const form = box.querySelector("[data-qr-form]");
    const preview = form.querySelector("[data-qr-preview]");

    async function showSaved() {
        try {
            preview.src = await module3FetchImageUrl("/api/drivers/me/duitnow-qr");
            preview.classList.remove("hidden");
        } catch (error) {
            // 404 just means nothing has been uploaded yet
        }
    }
    await showSaved();

    form.addEventListener("submit", async event => {
        event.preventDefault();
        const data = new FormData();
        data.append("qr_image", form.qr.files[0]);
        try {
            const response = await fetch("/api/drivers/me/duitnow-qr", {
                method: "PUT",
                headers: { Authorization: `Bearer ${authToken}` },
                body: data,
            });
            if (!response.ok) {
                let message = "Upload failed.";
                try {
                    const body = await response.json();
                    if (typeof body.detail === "string") message = body.detail;
                } catch (error) {}
                throw new Error(message);
            }
            await showSaved();
            form.reset();
            showAlert("DuitNow QR saved.");
        } catch (error) {
            showAlert(error.message, true);
        }
    });
}

window.module3SetupBankDetails = module3SetupBankDetails;

async function loadModule3DriverBookings() {
    const root = document.getElementById("module3-driver-root");
    const bookings = module3SortByStatus(
        await module3Request("/api/bookings/driver"),
        "status"
    );

    if (!bookings.length) {
        root.innerHTML = `
            <section class="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
                <h4 class="text-lg font-extrabold text-slate-900">Booking requests</h4>
                <p class="mt-2 text-sm text-slate-500">No passenger requests yet. New requests will appear here.</p>
            </section>`;
        return;
    }

    const trips = await module3TripsById(bookings);
    const payments = await module3Request("/api/payments/driver");
    const paymentByBooking = new Map();
    payments.forEach(payment => {
        if (!paymentByBooking.has(payment.booking_id)) {
            paymentByBooking.set(payment.booking_id, payment);
        }
    });

    const availableDates = [...new Set(bookings.map(booking =>
        module3DateKey(trips.get(booking.trip_id)?.departure_datetime)
    ))].sort();
    const dateOptions = availableDates.map(dateKey => {
        const booking = bookings.find(item =>
            module3DateKey(trips.get(item.trip_id)?.departure_datetime) === dateKey
        );
        const trip = trips.get(booking.trip_id);
        return `<option value="${dateKey}">${module3Escape(module3DateLabel(trip?.departure_datetime))}</option>`;
    }).join("");

    root.innerHTML = `
        <section class="space-y-5 rounded-3xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-6">
            <header class="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <p class="text-xs font-bold uppercase tracking-[0.14em] text-violet-600">Driver inbox</p>
                    <h4 class="mt-1 text-lg font-extrabold text-slate-900">Booking requests</h4>
                    <p data-driver-request-count class="mt-1 text-xs text-slate-500"></p>
                </div>
                <button type="button" data-booking-action="refresh-driver" class="rounded-xl border border-violet-200 bg-violet-50 px-4 py-2.5 text-xs font-bold text-violet-700 transition hover:bg-violet-100">Refresh requests</button>
            </header>
            <div class="grid grid-cols-1 gap-3 md:grid-cols-3">
                <label class="text-xs font-bold text-slate-600">Trip date
                    <select data-driver-date-filter class="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm">
                        <option value="all">All dates</option>${dateOptions}
                    </select>
                </label>
                <label class="text-xs font-bold text-slate-600">Request status
                    <select data-driver-status-filter class="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm">
                        <option value="all">All statuses</option>
                        ${["Pending", "Confirmed", "Completed", "Rejected", "Cancelled"].map(value =>
                            `<option value="${value}">${value}</option>`
                        ).join("")}
                    </select>
                </label>
                <label class="text-xs font-bold text-slate-600 md:col-span-1">Search requests
                    <input type="search" data-driver-request-search placeholder="Passenger or route" class="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm">
                </label>
            </div>
            <div data-driver-request-results class="space-y-5"></div>
        </section>`;

    const render = () => module3RenderDriverRequests(root, bookings, trips, paymentByBooking);
    root.querySelector("[data-driver-date-filter]").addEventListener("change", render);
    root.querySelector("[data-driver-status-filter]").addEventListener("change", render);
    root.querySelector("[data-driver-request-search]").addEventListener("input", render);
    render();

    const activeTripIds = new Set(
        bookings
            .filter(booking => booking.status === "Confirmed"
                && ["Active", "Ongoing"].includes(trips.get(booking.trip_id)?.status))
            .map(booking => Number(booking.trip_id))
    );
    await Promise.all([...activeTripIds].map(tripId =>
        module3StartLocationSharing(tripId, "driver")
            .catch(error => { if (error.status !== 400) showAlert(error.message, true); })
    ));
}

async function handleModule3BookingAction(action, bookingId, tripId, paymentId, penaltyDue) {
    try {
        if (action === "submit-review") {
            const form = document.querySelector(`[data-review-form="${bookingId}"]`);
            const review = await module3Request(`/api/bookings/${bookingId}/review`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    rating: Number(form.querySelector("[data-review-rating]").value),
                    comment: form.querySelector("[data-review-comment]").value,
                }),
            });
            await loadModule3PassengerBookings();
            showAlert(review.rating <= 2
                ? "Review submitted. The driver received a warning."
                : "Review submitted. Thank you.");
        } else if (action === "show-map") {
            await module3OpenTripMap(Number(tripId));
        } else if (action === "mark-arrived") {
            await module3Request(`/api/trips/${tripId}/arrived`, {
                method: "POST",
            });
            await loadModule3DriverBookings();
            await loadModule2DriverTrips();
            showAlert("Your arrival at the pickup point is confirmed.");
        } else if (action === "toggle-location") {
            if (module3LocationWatchers.has(Number(tripId))) {
                await module3StopLocationSharing(tripId);
                showAlert("Location sharing stopped. Active-trip actions now require location again.");
            } else {
                await module3StartLocationSharing(tripId, "driver");
                showAlert("Location permission requested. Sharing starts when your current location is available.");
            }
            await loadModule3DriverBookings();
        } else if (action === "pay") {
            const method = document.querySelector(`[data-pay-method="${bookingId}"]`).value;
            if (method === "Stripe Checkout") {
                const checkout = await module3Request(`/api/bookings/${bookingId}/payments/checkout`, {
                    method: "POST",
                });
                window.location.assign(checkout.checkout_url);
                return;
            }
            let reference = null;
            if (method === "Bank Transfer") {
                reference = document.querySelector(`[data-pay-reference="${bookingId}"]`).value.trim();
                if (!reference) {
                    showAlert("Please enter your bank transfer reference.", true);
                    return;
                }
            }

            if (method === "DuitNow QR") {
                const payBox = document.querySelector(`[data-pay-method="${bookingId}"]`).parentElement;
                const qrBox = payBox.querySelector("[data-pay-qr]");
                if (!qrBox || !qrBox.dataset.loaded) {
                    showAlert("This driver hasn't uploaded a DuitNow QR yet. Please choose another payment method.", true);
                    return;
                }
            }
            
            await module3Request(`/api/bookings/${bookingId}/payments/manual`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ method, reference }),
            });
            await loadModule3PassengerBookings();
            showAlert(document.getElementById("reviewPopup")
                ? "Payment submitted. Please rate your driver."
                : "Payment submitted. Waiting for the driver to confirm. You can rate your driver after the trip is completed.");
        } else if (action === "confirm-payment") {
            await module3Request(`/api/payments/${paymentId}/confirm`, { method: "PATCH" });
            await loadModule3DriverBookings();
            showAlert("Payment confirmed.");
        } else if (action === "refresh-passenger") {
            await loadModule3PassengerBookings();
            showAlert("Refreshed.");
        } else if (action === "refresh-driver") {
            await loadModule3DriverBookings();
            await loadModule2DriverTrips();
            showAlert("Refreshed.");
        } else if (action === "accept" || action === "reject") {
            const decision = { action };
            if (action === "accept") {
                const button = document.querySelector(`[data-booking-action="accept"][data-booking-id="${bookingId}"]`);
                button?.classList.add("is-busy");
                showAlert("Getting your location to accept the request…");
                try {
                    Object.assign(decision, await module3GetCurrentLocation());
                } finally {
                    button?.classList.remove("is-busy");
                }
            }
            await module3Request(`/api/bookings/${bookingId}/decision`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(decision),
            });
            await loadModule3DriverBookings();
            await loadModule2DriverTrips();
            showAlert(`Booking ${action}ed.`);
        } else {
            if (action === "cancel-passenger" && penaltyDue === "yes"
                && !window.confirm("The driver has arrived. Cancelling requires a Stripe penalty payment of 25% of your booking fare. Continue?")) {
                return;
            }
            const reason = action === "cancel-driver" ? "Cancelled by driver" : "Cancelled by passenger";
            const result = await module3Request(`/api/bookings/${bookingId}/cancel`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ reason }),
            });
            if (result.checkout_url) {
                window.location.assign(result.checkout_url);
                return;
            }
            if (action === "cancel-driver") {
                const remainingBookings = await module3Request("/api/bookings/driver");
                if (!remainingBookings.some(booking =>
                    booking.trip_id === Number(tripId) && booking.status === "Confirmed"
                )) {
                    module3StopLocationWatch(tripId);
                }
                await loadModule3DriverBookings();
                await loadModule2DriverTrips();
            } else {
                await loadModule3PassengerBookings();
                await searchModule2Trips();
            }
            showAlert("Booking cancelled.");
        }
    } catch (error) {
        showAlert(error.message, true);
    }
}

async function handleModule3StripeCheckoutReturn() {
    const url = new URL(window.location.href);
    const result = url.searchParams.get("stripe_checkout");
    if (!result) return;

    try {
        if (result === "cancelled") {
            const paymentId = Number(url.searchParams.get("payment_id"));
            if (Number.isInteger(paymentId) && paymentId > 0) {
                await module3Request(`/api/payments/stripe/${paymentId}/cancel`, { method: "POST" });
            }
            showAlert("Stripe checkout was cancelled. You can try again.");
        } else if (result === "success") {
            showAlert("Checkout completed. Confirming your payment with Stripe…");
            await module3Request("/api/payments/stripe/sync", { method: "POST" }).catch(() => null);
            await loadModule3PassengerBookings();
        } else if (result === "penalty_paid") {
            showAlert("Penalty payment submitted. Stripe will confirm it and then cancel the booking.");
            await loadModule3PassengerBookings();
        }
    } catch (error) {
        showAlert(error.message, true);
    } finally {
        url.searchParams.delete("stripe_checkout");
        url.searchParams.delete("payment_id");
        window.history.replaceState({}, "", url);
    }
}

window.initModule3Passenger = async function () {
    const root = document.getElementById("module3-passenger-root");
    root.onclick = event => {
        const button = event.target.closest("[data-booking-action]");
        if (button) handleModule3BookingAction(
            button.dataset.bookingAction,
            button.dataset.bookingId,
            button.dataset.tripId,
            button.dataset.paymentId,
            button.dataset.penaltyDue
        );
    };
    root.innerHTML = `<section class="bg-white border border-slate-200/80 rounded-3xl p-6 shadow-sm"><h3 class="font-extrabold text-slate-900">My Booking Requests</h3><p class="text-sm text-slate-500 mt-3">Loading bookings...</p></section>`;
    try {
        const stripeConfig = await module3Request("/api/payments/stripe/config");
        module3StripeCheckoutEnabled = stripeConfig.enabled;
        await handleModule3StripeCheckoutReturn();
        await loadModule3PassengerBookings();
    } catch (error) {
        showAlert(error.message, true);
        root.innerHTML = `<p class="text-sm text-rose-700">${module3Escape(error.message)}</p>`;
    }
};

// Reload the driver's booking list but keep the chosen date/status filters (used by live_updates.js).
window.module3ReloadDriverBookingsKeepingFilters = async function () {
    const root = document.getElementById("module3-driver-root");
    if (!root || !root.children.length) return;
    const dateFilter = root.querySelector("[data-driver-date-filter]")?.value;
    const statusFilter = root.querySelector("[data-driver-status-filter]")?.value;
    await loadModule3DriverBookings();
    [["[data-driver-date-filter]", dateFilter], ["[data-driver-status-filter]", statusFilter]].forEach(([selector, value]) => {
        const select = root.querySelector(selector);
        if (select && value && [...select.options].some(option => option.value === value)) {
            select.value = value;
            select.dispatchEvent(new Event("change"));
        }
    });
};

window.initModule3Driver = async function () {
    const root = document.getElementById("module3-driver-root");
    root.onclick = event => {
        const button = event.target.closest("[data-booking-action]");
        if (button) handleModule3BookingAction(
            button.dataset.bookingAction,
            button.dataset.bookingId,
            button.dataset.tripId,
            button.dataset.paymentId
        );
    };
    root.innerHTML = `<section class="bg-white border border-slate-200/80 rounded-2xl p-4"><h4 class="text-sm font-extrabold text-slate-900">Booking Requests</h4><p class="text-xs text-slate-500 mt-2">Loading requests...</p></section>`;
    try {
        await loadModule3DriverBookings();
    } catch (error) {
        showAlert(error.message, true);
        root.innerHTML = `<p class="text-sm text-rose-700">${module3Escape(error.message)}</p>`;
    }
};