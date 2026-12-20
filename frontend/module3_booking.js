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
const module3LocationWatchers = new Map();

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
    module3LocationWatchers.delete(Number(tripId));
}

async function module3StartLocationSharing(tripId) {
    if (!window.isSecureContext || !navigator.geolocation) {
        throw new Error("Live location needs a secure HTTPS connection and location permission.");
    }
    if (module3LocationWatchers.has(Number(tripId))) return;

    const watcher = { watchId: null, lastSentAt: 0, sending: false };
    watcher.watchId = navigator.geolocation.watchPosition(async position => {
        if (watcher.sending || Date.now() - watcher.lastSentAt < 5000) return;
        watcher.sending = true;
        watcher.lastSentAt = Date.now();
        try {
            await module3Request(`/api/trips/${tripId}/location`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    latitude: position.coords.latitude,
                    longitude: position.coords.longitude,
                    accuracy_m: position.coords.accuracy,
                }),
            });
        } catch (error) {
            showAlert(error.message, true);
            if (error.status === 400 || error.status === 403 || error.status === 404) {
                module3StopLocationWatch(tripId);
                try {
                    await module3Request(`/api/trips/${tripId}/location`, { method: "DELETE" });
                } catch (stopError) {
                    showAlert(stopError.message, true);
                }
                await loadModule3DriverBookings();
            }
        } finally {
            watcher.sending = false;
        }
    }, error => {
        module3StopLocationWatch(tripId);
        showAlert(`Location sharing stopped: ${error.message}`, true);
        module3Request(`/api/trips/${tripId}/location`, { method: "DELETE" })
            .catch(stopError => showAlert(stopError.message, true));
        loadModule3DriverBookings();
    }, { enableHighAccuracy: true, maximumAge: 5000, timeout: 15000 });
    module3LocationWatchers.set(Number(tripId), watcher);
}

async function module3StopLocationSharing(tripId) {
    module3StopLocationWatch(tripId);
    await module3Request(`/api/trips/${tripId}/location`, { method: "DELETE" });
}

window.stopModule3LocationSharingForTrip = module3StopLocationWatch;
window.stopAllModule3LocationSharing = async function () {
    const tripIds = [...module3LocationWatchers.keys()];
    tripIds.forEach(module3StopLocationWatch);
    await Promise.all(tripIds.map(tripId =>
        module3Request(`/api/trips/${tripId}/location`, { method: "DELETE" })
    ));
};

async function module3TripsById(bookings) {
    const tripIds = [...new Set(bookings.map(booking => booking.trip_id))];
    const trips = await Promise.all(
        tripIds.map(async tripId => [tripId, await module3Request(`/api/trips/${tripId}`)])
    );
    return new Map(trips);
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

async function loadModule3PassengerBookings() {
    const root = document.getElementById("module3-passenger-root");
    const bookings = module3SortByStatus(
        await module3Request("/api/dashboard/passenger/bookings"),
        "booking_status"
    );

    if (!bookings.length) {
        root.innerHTML = `<section class="bg-white border border-slate-200/80 rounded-3xl p-6 shadow-sm"><h3 class="font-extrabold text-slate-900">My Booking Requests</h3><p class="text-sm text-slate-500 mt-3">You have no bookings yet.</p></section>`;
        return;
    }

    const trips = await module3TripsById(bookings);

    root.innerHTML = `
        <section class="bg-white border border-slate-200/80 rounded-3xl p-6 shadow-sm space-y-4">
            <div class="flex items-center justify-between">
                <h3 class="font-extrabold text-slate-900">My Booking Requests</h3>
                <button type="button" data-booking-action="refresh-passenger" class="rounded-xl border border-purple-200 bg-purple-50 px-3 py-1.5 text-xs font-bold text-purple-700 hover:bg-purple-100"">Refresh</button>
            </div>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
                ${bookings.map(booking => {
                    const canCancel = ["Pending", "Confirmed"].includes(booking.booking_status);
                    const tripIsActive = trips.get(booking.trip_id)?.status === "Active";
                    const canPay = ["Confirmed", "Completed"].includes(booking.booking_status) && booking.payment_status === "Unpaid";
                    const actions = [
                        canCancel
                        ? (tripIsActive
                            ? `<button type="button" data-booking-action="cancel-passenger" data-booking-id="${booking.booking_id}" class="text-xs font-bold text-rose-700 underline">Cancel booking</button>`
                            : `<button type="button" disabled title="Bookings cannot be cancelled once the trip has started" class="text-xs font-bold text-slate-400 underline cursor-not-allowed">Cancel booking</button>`)
                        : "",
                        canPay
                            ? `<select data-pay-method="${booking.booking_id}" class="rounded-lg border border-slate-300 px-2 py-1 text-xs">
                                    <option>Cash</option>
                                    <option>Bank Transfer</option>
                                    <option>DuitNow QR</option>
                                    <option>E-Wallet</option>
                                </select>
                                <button type="button" data-booking-action="pay" data-booking-id="${booking.booking_id}" class="text-xs font-bold text-emerald-700 underline">Pay</button>`
                            : "",
                            booking.booking_status === "Confirmed"
                                ? `<button type="button" data-booking-action="show-map" data-trip-id="${Number(booking.trip_id)}" class="text-xs font-bold text-purple-700 underline">View route & driver</button>`
                                : "",
                    ].filter(Boolean).join(" <span class=\"text-slate-300\">·</span> ");
                    return `
                        <article class="border border-slate-200 rounded-2xl p-4 space-y-2">
                            <div class="flex flex-wrap items-start justify-between gap-2">
                                <h4 class="font-bold text-slate-900 text-sm">${module3Escape(`${booking.origin} → ${booking.destination}`)}</h4>
                                <span class="text-xs font-bold text-purple-800">${module3Escape(booking.booking_status)}</span>
                            </div>
                            <p class="text-xs text-slate-500">${module3Escape(new Date(booking.departure_datetime).toLocaleString())}</p>
                            <p class="text-xs text-slate-600">Driver: ${module3Escape(trips.get(booking.trip_id)?.driver_name || "Unknown Driver")}</p>
                            <p class="text-xs text-slate-600">${booking.seats_booked} seat${booking.seats_booked === 1 ? "" : "s"} · ${module3FareSummary(booking)} · Payment: ${module3Escape(booking.payment_status)}</p>
                            ${actions ? `<div class="flex flex-wrap gap-2 pt-1">${actions}</div>` : ""}
                        </article>`;
                }).join("")}
            </div>
        </section>`;
}

async function loadModule3DriverBookings() {
    const root = document.getElementById("module3-driver-root");
    const bookings = module3SortByStatus(
        await module3Request("/api/bookings/driver"),
        "status"
    );
    
    if (!bookings.length) {
        root.innerHTML = `<section class="bg-white border border-slate-200/80 rounded-2xl p-4"><h4 class="text-sm font-extrabold text-slate-900">Booking Requests</h4><p class="text-xs text-slate-500 mt-2">No passenger requests yet.</p></section>`;
        return;
    }

    const trips = await module3TripsById(bookings);

    const payments = await module3Request("/api/payments/driver");
    const paymentByBooking = new Map();
    payments.forEach(payment => {
        if (!paymentByBooking.has(payment.booking_id))
            paymentByBooking.set(payment.booking_id, payment);
    });

    const tripsWithLocationControl = new Set();
    root.innerHTML = `
        <section class="bg-white border border-slate-200/80 rounded-2xl p-4 space-y-3">
            <div class="flex items-center justify-between">
                <h4 class="text-sm font-extrabold text-slate-900">Booking Requests</h4>
                <button type="button" data-booking-action="refresh-driver" class="rounded-xl border border-purple-200 bg-purple-50 px-3 py-1.5 text-xs font-bold text-purple-700 hover:bg-purple-100">Refresh</button>
            </div>
            <div class="space-y-2">
                ${bookings.map(booking => {
                    let actions = "";
                    if (booking.status === "Pending") {
                        actions = `
                            <div class="flex gap-2">
                                <button type="button" data-booking-action="accept" data-booking-id="${booking.booking_id}" class="flex-1 rounded-xl bg-emerald-700 px-3 py-2 text-xs font-bold text-white">Accept</button>
                                <button type="button" data-booking-action="reject" data-booking-id="${booking.booking_id}" class="flex-1 rounded-xl bg-rose-700 px-3 py-2 text-xs font-bold text-white">Reject</button>
                            </div>`;
                    } else if (booking.status === "Confirmed") {
                        const sharing = module3LocationWatchers.has(Number(booking.trip_id));
                        const shareControl = tripsWithLocationControl.has(booking.trip_id)
                            ? ""
                            : `<button type="button" data-booking-action="toggle-location" data-trip-id="${Number(booking.trip_id)}" data-location-sharing="${sharing ? "yes" : "no"}" class="text-xs font-bold text-blue-700 underline">${sharing ? "Stop sharing location" : "Share live location"}</button>`;
                        tripsWithLocationControl.add(booking.trip_id);
                        const canCancelBooking = trips.get(booking.trip_id)?.status === "Active";
                        actions = `
                            <div class="flex flex-wrap gap-3">
                                ${shareControl}
                                ${canCancelBooking
                                    ? `<button type="button" data-booking-action="cancel-driver" data-booking-id="${booking.booking_id}" data-trip-id="${Number(booking.trip_id)}" class="text-xs font-bold text-rose-700 underline">Cancel booking</button>`
                                    : `<button type="button" disabled title="Bookings cannot be cancelled once the trip has started" class="text-xs font-bold text-slate-400 underline cursor-not-allowed">Cancel booking</button>`}
                            </div>`;
                    }

                    const payment = paymentByBooking.get(booking.booking_id);
                    if (payment) {
                        const confirmButton = payment.status === "Pending"
                            ? `<button type="button" data-booking-action="confirm-payment" data-payment-id="${payment.payment_id}" class="rounded-xl bg-emerald-700 px-3 py-2 text-xs font-bold text-white">Confirm payment received</button>`
                            : "";
                        actions += `
                            <div class="flex flex-wrap items-center gap-3 pt-1">
                                <span class="text-xs text-slate-600">Payment: ${module3Escape(payment.method)} · ${module3Money(payment.amount)} · ${module3Escape(payment.status)}</span>
                                ${confirmButton}
                            </div>`;
                    }

                    return `
                        <div class="space-y-2">
                            <p class="text-xs font-semibold text-slate-600">Passenger: ${module3Escape(booking.passenger_name)}</p>
                            ${module3BookingCard(booking, trips.get(booking.trip_id), actions)}
                        </div>`;
                }).join("")}
            </div>
        </section>`;
}

async function handleModule3BookingAction(action, bookingId, tripId, paymentId) {
    try {
        if (action === "show-map") {
            await module3OpenTripMap(Number(tripId));
        } else if (action === "toggle-location") {
            if (module3LocationWatchers.has(Number(tripId))) {
                await module3StopLocationSharing(tripId);
                showAlert("Live location sharing stopped.");
            } else {
                await module3StartLocationSharing(tripId);
                showAlert("Location permission requested. Sharing starts when your current location is available.");
            }
            await loadModule3DriverBookings();
        } else if (action === "pay") {
            const method = document.querySelector(`[data-pay-method="${bookingId}"]`).value;
            await module3Request(`/api/bookings/${bookingId}/payments/manual`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ method }),
            });
            await loadModule3PassengerBookings();
            showAlert("Payment submitted. Waiting for the driver to confirm.");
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
            await module3Request(`/api/bookings/${bookingId}/decision`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ action }),
            });
            await loadModule3DriverBookings();
            await loadModule2DriverTrips();
            showAlert(`Booking ${action}ed.`);
        } else {
            const reason = action === "cancel-driver" ? "Cancelled by driver" : "Cancelled by passenger";
            await module3Request(`/api/bookings/${bookingId}/cancel`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ reason }),
            });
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

window.initModule3Passenger = async function () {
    const root = document.getElementById("module3-passenger-root");
    root.onclick = event => {
        const button = event.target.closest("[data-booking-action]");
        if (button) handleModule3BookingAction(
            button.dataset.bookingAction,
            button.dataset.bookingId,
            button.dataset.tripId
        );
    };
    root.innerHTML = `<section class="bg-white border border-slate-200/80 rounded-3xl p-6 shadow-sm"><h3 class="font-extrabold text-slate-900">My Booking Requests</h3><p class="text-sm text-slate-500 mt-3">Loading bookings...</p></section>`;
    try {
        await loadModule3PassengerBookings();
    } catch (error) {
        showAlert(error.message, true);
        root.innerHTML = `<p class="text-sm text-rose-700">${module3Escape(error.message)}</p>`;
    }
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