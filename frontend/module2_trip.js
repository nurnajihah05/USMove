function module2Money(value) {
    return `RM ${Number(value || 0).toFixed(2)}`;
}

let module2GoogleMapsPromise;
let module2TripMapState;

async function module2Request(url, options = {}) {
    const headers = options.headers || {};
    if (authToken) headers.Authorization = `Bearer ${authToken}`;
    const response = await fetch(url, { ...options, headers });
    const text = await response.text();
    const data = text ? JSON.parse(text) : {};
    if (!response.ok) throw new Error(Array.isArray(data.detail) ? data.detail[0].msg : data.detail || "Request failed");
    return data;
}

window.initModule2Passenger = async function () {
    const root = document.getElementById("module2-passenger-root");
    root.innerHTML = `
        <div class="bg-white border border-slate-200/80 rounded-3xl p-6 sm:p-7 shadow-sm space-y-4">
            <h3 class="text-base sm:text-lg font-extrabold text-slate-900">Find a Campus Ride</h3>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <select id="m2Pickup" data-combobox aria-label="Pickup point" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm"></select>
                <select id="m2Destination" data-combobox aria-label="Destination" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm"></select>
                <input id="m2Date" type="date" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm" />
                <input id="m2Time" type="time" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm" />
                <div class="sm:col-span-2 flex flex-col sm:flex-row gap-2">
                    <button type="button" id="m2SearchBtn" class="flex-1 bg-purple-900 hover:bg-purple-800 text-white font-bold rounded-xl py-3 text-sm">Search Trips</button>
                    <button type="button" id="m2RecommendBtn" class="flex-1 bg-amber-500 hover:bg-amber-600 text-purple-950 font-bold rounded-xl py-3 text-sm">Find Recommended Trips</button>
                </div>
            </div>
            <div id="m2Results" class="grid grid-cols-1 md:grid-cols-2 gap-3"></div>
        </div>`;

    try {
        const locations = await module2Request("/api/trips/locations");
        const options = locations.locations.map(location => `<option value="${module2Escape(location)}">${module2Escape(location)}</option>`).join("");
        document.getElementById("m2Pickup").innerHTML = `<option value="">Any pickup point</option>${options}`;
        document.getElementById("m2Destination").innerHTML = `<option value="">Any destination</option>${options}`;
        document.getElementById("m2SearchBtn").addEventListener("click", searchModule2Trips);
        document.getElementById("m2RecommendBtn").addEventListener("click", recommendModule2Trips);
        await searchModule2Trips();
    } catch (error) {
        showAlert(error.message, true);
        document.getElementById("m2Results").innerHTML =
            `<p class="col-span-full text-sm text-rose-700">${module2Escape(error.message)}</p>`;
    }
};

let module2LastSearch = "search"; // "search" or "recommend": re-run the same one after a request

// Used by live_updates.js: refresh the results the passenger is looking at
window.refreshModule2Results = function () {
    if (!document.querySelector("#m2Results article")) return;
    return module2LastSearch === "recommend" ? recommendModule2Trips() : searchModule2Trips();
};

// trip_id -> booking status, for the passenger's own Pending/Confirmed requests
async function module2MyActiveRequests() {
    try {
        const bookings = await module2Request("/api/bookings/my");
        return new Map(bookings
            .filter(booking => ["Pending", "Confirmed"].includes(booking.status))
            .map(booking => [Number(booking.trip_id), booking.status]));
    } catch (error) {
        return new Map();
    }
}

function module2MatchInfo(trip) {
    if (!trip.match_label) return "";
    const tone = trip.match_label === "Great match"
        ? "bg-emerald-50 text-emerald-800 border-emerald-200"
        : trip.match_label === "Good match"
            ? "bg-sky-50 text-sky-800 border-sky-200"
            : "bg-slate-50 text-slate-700 border-slate-200";
    const hasScore = trip.match_score !== undefined && trip.match_score !== null;
    const score = Math.max(0, Math.min(100, Math.round(Number(trip.match_score) || 0)));
    return `
        <div class="rounded-xl border ${tone} px-3 py-2 text-xs">
            <p class="font-extrabold">${module2Escape(trip.match_label)}${hasScore ? ` · ${score}% matched` : ""}</p>
            ${hasScore ? `<div class="mt-1 h-1.5 w-full rounded-full bg-white/70"><div class="h-1.5 rounded-full bg-current" style="width: ${score}%"></div></div>` : ""}
            <ul class="mt-1 space-y-0.5">
                ${(trip.match_reasons || []).map(reason => `<li>• ${module2Escape(reason)}</li>`).join("")}
            </ul>
        </div>`;
}

function renderModule2Trips(trips, showMatchScore = false, requested = new Map()) {
    const results = document.getElementById("m2Results");
    if (!trips.length) {
        results.innerHTML = `<p class="col-span-full text-sm text-slate-500 text-center py-8">No matching trips found.</p>`;
        return;
    }
    results.innerHTML = trips.map(trip => {
        const availableSeats = Math.max(0, Math.min(Number(trip.available_seats) || 0, 7));
        const seatOptions = Array.from({ length: availableSeats }, (_, index) =>
            `<option value="${index + 1}">${index + 1}</option>`
        ).join("");
        const unavailableOption = availableSeats
            ? ""
            : `<option value="0">No seats available</option>`;
        const requestLabel = availableSeats ? "Request 1 seat" : "No seats available";
        return `
            <article class="border border-slate-200 rounded-2xl p-4 space-y-2">
                <div class="flex justify-between gap-3">
                    <h4 class="font-bold text-slate-900 text-sm">${module2Escape(trip.origin)} → ${module2Escape(trip.destination)}</h4>
                    <span class="text-xs font-bold text-emerald-700">${trip.available_seats} seats</span>
                </div>
                <p class="text-xs text-slate-500">${module2Escape(new Date(trip.departure_datetime).toLocaleString())}</p>
                <p class="text-xs text-slate-600">Driver: ${module2Escape(trip.driver_name)} • ${module2Escape(trip.vehicle_model || "Vehicle")}</p>
                <div class="flex flex-wrap items-center gap-2">
                    ${window.driverRatingBadge ? window.driverRatingBadge(trip.driver_rating_average, trip.driver_review_count) : ""}
                    ${trip.driver_review_count ? `<button type="button" data-review-driver-id="${Number(trip.driver_id)}" class="text-xs font-bold text-purple-700 underline">Read driver reviews</button>` : ""}
                </div>
                ${trip.driver_review_count ? `<div data-driver-reviews="${Number(trip.driver_id)}" class="hidden space-y-2"></div>` : ""}
                <p class="text-sm font-bold text-purple-900">Estimated ${module2Money(trip.estimated_fare_per_passenger)} per passenger</p>
                <p class="text-[11px] text-slate-500">Shared fare estimate; changes as riders are confirmed.</p>
                ${showMatchScore ? module2MatchInfo(trip) : ""}
                ${requested.has(Number(trip.trip_id)) ? `
                <div class="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-xs text-emerald-800">
                    <p class="font-extrabold">✓ You requested this ride (${module2Escape(requested.get(Number(trip.trip_id)))})</p>
                    <button type="button" data-open-bookings class="mt-1 font-bold underline">See it in My bookings</button>
                </div>` : `
                <label class="flex items-center gap-2 text-xs font-semibold text-slate-700">
                    Seats to request
                    <select data-seat-count aria-label="Seats to request"
                        class="flex-1 rounded-xl border border-slate-200 px-3 py-2 text-sm" ${availableSeats ? "" : "disabled"}>
                        ${unavailableOption}${seatOptions}
                    </select>
                </label>
                <button type="button" data-trip-id="${Number(trip.trip_id)}"
                    class="w-full bg-purple-900 hover:bg-purple-800 text-white font-bold rounded-xl px-4 py-2.5 text-xs"
                    ${availableSeats ? "" : "disabled"}>
                    ${requestLabel}
                </button>`}
            </article>`;
    }).join("");
    results.onclick = event => {
        const reviewsButton = event.target.closest("[data-review-driver-id]");
        if (reviewsButton) {
            const driverId = Number(reviewsButton.dataset.reviewDriverId);
            // look inside this card: the same driver can have several trips listed
            const container = reviewsButton.closest("article").querySelector(`[data-driver-reviews="${driverId}"]`);
            if (!container.classList.contains("hidden")) {
                container.classList.add("hidden");
                return;
            }
            module2Request(`/api/reviews/driver/${driverId}`)
                .then(reviews => {
                    container.innerHTML = reviews.length
                        ? reviews.map(review => `
                            <article class="rounded-lg bg-slate-50 p-2 text-xs">
                                <p class="font-bold text-amber-700">${"★".repeat(review.rating)}${"☆".repeat(5 - review.rating)}</p>
                                ${review.comment ? `<p class="mt-1 text-slate-600">${module2Escape(review.comment)}</p>` : ""}
                            </article>`).join("")
                        : `<p class="text-xs text-slate-500">No public reviews yet.</p>`;
                    container.classList.remove("hidden");
                })
                .catch(error => showAlert(error.message, true));
            return;
        }
        if (event.target.closest("[data-open-bookings]")) {
            window.switchPassengerRideView?.("bookings");
            return;
        }
        const button = event.target.closest("[data-trip-id]");
        if (button) {
            const seats = Number(button.closest("article").querySelector("[data-seat-count]").value);
            requestModule2Booking(Number(button.dataset.tripId), seats);
        }
    };
    results.onchange = event => {
        const select = event.target.closest("[data-seat-count]");
        if (!select) return;
        const button = select.closest("article").querySelector("[data-trip-id]");
        const seats = Number(select.value);
        button.textContent = `Request ${seats} seat${seats === 1 ? "" : "s"}`;
    };
}

function module2Escape(value) {
    return String(value ?? "").replace(/[&<>"']/g, character =>
        ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[character])
    );
}

async function searchModule2Trips() {
    const params = new URLSearchParams();
    const pickup = document.getElementById("m2Pickup").value;
    const destination = document.getElementById("m2Destination").value;
    const date = document.getElementById("m2Date").value;
    const time = document.getElementById("m2Time").value;
    if (time && !date) {
        showAlert("Choose a date when filtering by preferred time.", true);
        return;
    }
    if (pickup) params.set("pickup", pickup);
    if (destination) params.set("destination", destination);
    if (date) params.set("date", date);
    if (time) params.set("preferred_time", time);

    try {
        module2LastSearch = "search";
        const [trips, requested] = await Promise.all([
            module2Request(`/api/trips?${params}`),
            module2MyActiveRequests(),
        ]);
        renderModule2Trips(trips, false, requested);
    } catch (error) {
        showAlert(error.message, true);
    }
}

async function recommendModule2Trips() {
    const pickup = document.getElementById("m2Pickup").value;
    const destination = document.getElementById("m2Destination").value;
    if (!pickup || !destination) {
        showAlert("Choose where you are (pickup) and where you want to go (destination) to get suggestions.", true);
        return;
    }
    const now = new Date();
    const pad = value => String(value).padStart(2, "0");
    const date = document.getElementById("m2Date").value
        || `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    const time = document.getElementById("m2Time").value || `${pad(now.getHours())}:${pad(now.getMinutes())}`;

    const params = new URLSearchParams({
        pickup,
        destination,
        departure_datetime: `${date}T${time}`,
        seats_needed: "1",
    });
    try {
        module2LastSearch = "recommend";
        const [trips, requested] = await Promise.all([
            module2Request(`/api/trips/recommendations?${params}`),
            module2MyActiveRequests(),
        ]);
        if (!trips.length) {
            document.getElementById("m2Results").innerHTML =
                `<p class="col-span-full text-sm text-slate-500 text-center py-8">No rides near your pickup and destination around that time. Try another time or use Search Trips.</p>`;
            return;
        }
        renderModule2Trips(trips, true, requested);
    } catch (error) {
        showAlert(error.message, true);
    }
}

async function requestModule2Booking(tripId, seats) {
    if (!Number.isInteger(seats) || seats < 1 || seats > 7) {
        showAlert("Choose a valid number of seats (1-7) for this trip.", true);
        return;
    }

    try {
        showAlert("Getting your location to send the request…");
        const location = await window.usmoveGetCurrentLocation();
        const booking = await module2Request("/api/bookings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                trip_id: tripId,
                seats_booked: seats,
                ...location,
            }),
        });
        showAlert(`Seat request sent to the driver (${booking.status}). You can follow it in My bookings.`);
        if (module2LastSearch === "recommend") await recommendModule2Trips();
        else await searchModule2Trips();
        await window.initModule3Passenger?.();
    } catch (error) {
        showAlert(error.message, true);
    }
}

window.initModule2Driver = async function () {
    const root = document.getElementById("module2-driver-root");
    module2TripMapState = null;
    root.innerHTML = `
        <div class="bg-white border border-slate-200/80 rounded-2xl p-4 space-y-3">
            <h4 class="text-sm font-extrabold text-slate-900">Publish a Trip</h4>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div class="sm:col-span-2 space-y-2">
                    <p class="text-xs text-slate-600">Choose a USM or nearby place from the dropdown, or click/search the map to set your pickup and destination. You can also select locations outside USM.</p>
                    <div id="m2TripMapStatus" class="text-xs text-slate-500">Loading Google Maps…</div>
                    <div id="m2TripMapControls" class="space-y-2">
                        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                            <select id="m2TripPickupPreset" data-combobox data-combobox-free aria-label="Choose a USM pickup place"
                                class="px-3 py-2 border border-slate-200 rounded-xl text-sm">
                                <option value="">Choose a USM pickup place</option>
                            </select>
                            <select id="m2TripDestinationPreset" data-combobox data-combobox-free aria-label="Choose a USM destination"
                                class="px-3 py-2 border border-slate-200 rounded-xl text-sm">
                                <option value="">Choose a USM destination</option>
                            </select>
                        </div>
                        <div class="flex flex-wrap gap-2">
                            <button type="button" id="m2ChoosePickup" class="rounded-xl bg-purple-900 px-3 py-2 text-xs font-bold text-white">Choose pickup</button>
                            <button type="button" id="m2ChooseDestination" class="rounded-xl bg-slate-100 px-3 py-2 text-xs font-bold text-slate-700">Choose destination</button>
                        </div>
                        <div class="flex gap-2">
                            <input id="m2TripLocationSearch" type="search" placeholder="Search for a place or address"
                                class="min-w-0 flex-1 rounded-xl border border-slate-200 px-3 py-2 text-sm" />
                            <button type="button" id="m2TripLocationSearchBtn" class="rounded-xl bg-slate-800 px-3 py-2 text-xs font-bold text-white">Find on map</button>
                        </div>
                        <div id="m2TripMap" class="h-72 w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-100"></div>
                        <p class="text-xs text-slate-700"><span class="font-bold">Pickup:</span> <span id="m2PickupLabel">Not selected</span></p>
                        <p class="text-xs text-slate-700"><span class="font-bold">Destination:</span> <span id="m2DestinationLabel">Not selected</span></p>
                    </div>
                </div>
                <div id="m2TripLegacyLocations" class="hidden sm:col-span-2 grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <select id="m2TripOrigin" data-combobox aria-label="Pickup location" class="px-3 py-2 border border-slate-200 rounded-xl text-sm"></select>
                    <select id="m2TripDestination" data-combobox aria-label="Destination" class="px-3 py-2 border border-slate-200 rounded-xl text-sm"></select>
                </div>
                <input id="m2TripDatetime" type="datetime-local" class="px-3 py-2 border border-slate-200 rounded-xl text-sm" />
                <label class="text-xs font-semibold text-slate-600">Seats offered <span id="m2TripSeatsHint" class="font-normal text-slate-500"></span>
                    <input id="m2TripSeats" type="number" min="1" max="7" value="1" inputmode="numeric" class="mt-1 w-full px-3 py-2 border border-slate-200 rounded-xl text-sm" />
                </label>
                <label class="text-xs font-semibold text-slate-600">Total fare (RM)
                    <input id="m2TripFare" type="number" min="0" step="0.01" value="10.00" class="mt-1 w-full px-3 py-2 border border-slate-200 rounded-xl text-sm" />
                </label>
                <button type="button" id="m2PublishBtn" class="bg-emerald-700 hover:bg-emerald-800 text-white font-bold rounded-xl text-sm">Publish Trip</button>
            </div>
            <div id="m2DriverTrips" class="space-y-2"></div>
        </div>`;

    document.getElementById("m2PublishBtn").addEventListener("click", publishModule2Trip);
    module2LimitSeatsToVehicle();
    document.getElementById("m2ChoosePickup").addEventListener("click", () => setModule2ActiveTripLocation("pickup"));
    document.getElementById("m2ChooseDestination").addEventListener("click", () => setModule2ActiveTripLocation("destination"));
    document.getElementById("m2TripLocationSearchBtn").addEventListener("click", searchModule2TripLocation);
    document.getElementById("m2TripLocationSearch").addEventListener("keydown", event => {
        if (event.key === "Enter") {
            event.preventDefault();
            searchModule2TripLocation();
        }
    });
    document.getElementById("m2TripPickupPreset").addEventListener("change", event => {
        if (event.target.value) selectModule2TripPreset("pickup", event.target.value);
    });
    document.getElementById("m2TripDestinationPreset").addEventListener("change", event => {
        if (event.target.value) selectModule2TripPreset("destination", event.target.value);
    });
    // Typeable pickup/destination: a place not in the list is searched on the map
    [["pickup", "m2TripPickupPreset"], ["destination", "m2TripDestinationPreset"]].forEach(([location, id]) => {
        const preset = document.getElementById(id);
        preset.addEventListener("combobox:free", event => {
            if (!module2TripMapState) return;
            setModule2ActiveTripLocation(location);
            document.getElementById("m2TripLocationSearch").value = event.detail.text;
            searchModule2TripLocation();
        });
        preset.parentElement.addEventListener("focusin", () => {
            if (module2TripMapState && module2TripMapState.activeLocation !== location) {
                setModule2ActiveTripLocation(location);
            }
        });
    });

    let locations;
    try {
        locations = await module2Request("/api/trips/locations");
        const options = locations.locations.map(location =>
            `<option value="${module2Escape(location)}">${module2Escape(location)}</option>`
        ).join("");
        document.getElementById("m2TripPickupPreset").innerHTML =
            `<option value="">Choose a USM pickup place</option>${options}`;
        document.getElementById("m2TripDestinationPreset").innerHTML =
            `<option value="">Choose a USM destination</option>${options}`;
        document.getElementById("m2TripOrigin").innerHTML = options;
        document.getElementById("m2TripDestination").innerHTML = options;
    } catch (error) {
        showAlert(error.message, true);
    }

    try {
        await initializeModule2TripMap();
    } catch (error) {
        if (locations) {
            if (locations.locations.length > 1) {
                document.getElementById("m2TripDestination").selectedIndex = 1;
            }
            document.getElementById("m2TripMapControls").classList.add("hidden");
            document.getElementById("m2TripLegacyLocations").classList.remove("hidden");
            document.getElementById("m2TripMapStatus").textContent =
                `Map unavailable; choose from the campus locations below. ${error.message}`;
        } else {
            document.getElementById("m2TripMapStatus").textContent = error.message;
        }
        showAlert(error.message, true);
    }

    try {
        await loadModule2DriverTrips();
    } catch (error) {
        showAlert(error.message, true);
        document.getElementById("m2DriverTrips").innerHTML =
            `<p class="text-sm text-rose-700">${module2Escape(error.message)}</p>`;
    }
};

async function loadModule2GoogleMaps() {
    if (window.google?.maps) return window.google.maps;
    if (module2GoogleMapsPromise) return module2GoogleMapsPromise;

    module2GoogleMapsPromise = (async () => {
        const config = await module2Request("/api/config/maps");
        if (!config.google_maps_api_key) {
            throw new Error("Google Maps is not configured. Set GOOGLE_MAPS_API_KEY and enable Maps JavaScript API, Places API (New), and Geocoding API.");
        }

        await new Promise((resolve, reject) => {
            window.usmoveTripMapReady = resolve;
            const script = document.createElement("script");
            script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(config.google_maps_api_key)}&v=weekly&callback=usmoveTripMapReady`;
            script.async = true;
            script.onerror = () => reject(new Error("Google Maps could not load. Check the API key and enabled APIs."));
            document.head.appendChild(script);
        });

        await window.google.maps.importLibrary("maps");
        return window.google.maps;
    })().catch(error => {
        module2GoogleMapsPromise = null;
        throw error;
    });

    return module2GoogleMapsPromise;
}

async function initializeModule2TripMap() {
    const maps = await loadModule2GoogleMaps();
    const places = await maps.importLibrary("places");
    const map = new maps.Map(document.getElementById("m2TripMap"), {
        center: { lat: 5.355, lng: 100.302 },
        zoom: 13,
        mapTypeControl: false,
        streetViewControl: false,
    });
    const state = {
        map,
        Place: places.Place,
        markers: {},
        points: {},
        activeLocation: "pickup",
    };
    module2TripMapState = state;
    map.addListener("click", async event => {
        if (!event.latLng) return;
        const location = state.activeLocation;
        if (event.placeId) {
            event.stop();
            try {
                const place = new state.Place({ id: event.placeId });
                await place.fetchFields({ fields: ["displayName", "formattedAddress", "location"] });
                await setModule2TripLocation(
                    location,
                    place.location || event.latLng,
                    place.displayName || place.formattedAddress
                );
            } catch (error) {
                try {
                    await setModule2TripLocation(location, event.latLng);
                } catch (fallbackError) {
                    showAlert(`Could not load the place name: ${fallbackError.message}`, true);
                }
            }
            return;
        }
        await setModule2TripLocation(location, event.latLng);
    });
}

function setModule2ActiveTripLocation(location) {
    if (!module2TripMapState) {
        showAlert("The map is not ready. Check the Google Maps configuration and try again.", true);
        return;
    }
    module2TripMapState.activeLocation = location;
    const isPickup = location === "pickup";
    document.getElementById("m2ChoosePickup").className = isPickup
        ? "rounded-xl bg-purple-900 px-3 py-2 text-xs font-bold text-white"
        : "rounded-xl bg-slate-100 px-3 py-2 text-xs font-bold text-slate-700";
    document.getElementById("m2ChooseDestination").className = isPickup
        ? "rounded-xl bg-slate-100 px-3 py-2 text-xs font-bold text-slate-700"
        : "rounded-xl bg-purple-900 px-3 py-2 text-xs font-bold text-white";
    document.getElementById("m2TripMapStatus").textContent =
        `Click the map to choose the ${isPickup ? "pickup" : "destination"} point.`;
}

async function selectModule2TripPreset(location, label) {
    const state = module2TripMapState;
    if (!state) {
        showAlert("The map is not ready. Check the Google Maps configuration and try again.", true);
        return;
    }

    setModule2ActiveTripLocation(location);
    document.getElementById("m2TripMapStatus").textContent = `Finding ${label} on the map…`;
    try {
        const match = await module2Request(
            `/api/trips/geocode?${new URLSearchParams({ address: `${label}, Penang, Malaysia` })}`
        );
        const presetId = location === "pickup" ? "m2TripPickupPreset" : "m2TripDestinationPreset";
        if (module2TripMapState !== state || document.getElementById(presetId).value !== label) return;

        const point = { lat: match.latitude, lng: match.longitude };
        state.map.panTo(point);
        state.map.setZoom(16);
        await setModule2TripLocation(location, point, label);
    } catch (error) {
        showAlert(`Could not find ${label} on the map: ${error.message}`, true);
        document.getElementById("m2TripMapStatus").textContent = `Could not find ${label}. Search for it or choose a point on the map.`;
    }
}

async function setModule2TripLocation(location, latLng, label) {
    const state = module2TripMapState;
    const latitude = typeof latLng.lat === "function" ? latLng.lat() : latLng.lat;
    const longitude = typeof latLng.lng === "function" ? latLng.lng() : latLng.lng;
    const point = {
        latitude,
        longitude,
        label: label || "",
    };
    state.points[location] = point;

    if (!state.markers[location]) {
        state.markers[location] = new google.maps.Marker({
            map: state.map,
            label: location === "pickup" ? "P" : "D",
            title: location === "pickup" ? "Pickup" : "Destination",
        });
    }
    state.markers[location].setPosition(latLng);
    document.getElementById(location === "pickup" ? "m2PickupLabel" : "m2DestinationLabel").textContent =
        point.label || "Finding place name…";

    try {
        if (!point.label) {
            const result = await module2Request(
                `/api/trips/geocode?${new URLSearchParams({ latitude, longitude })}`
            );
            if (state.points[location] !== point) return;
            point.label = result.label;
        }
        document.getElementById(location === "pickup" ? "m2PickupLabel" : "m2DestinationLabel").textContent = point.label;
        window.setComboboxText?.(location === "pickup" ? "m2TripPickupPreset" : "m2TripDestinationPreset", point.label);
        document.getElementById("m2TripMapStatus").textContent =
            `${location === "pickup" ? "Pickup" : "Destination"} selected. Choose the other point or publish your trip.`;
    } catch (error) {
        if (state.points[location] !== point) return;
        delete state.points[location];
        document.getElementById(location === "pickup" ? "m2PickupLabel" : "m2DestinationLabel").textContent =
            "Select a place with a name or search for an address";
        showAlert(`Could not find a place name: ${error.message}`, true);
    }
}

async function searchModule2TripLocation() {
    const state = module2TripMapState;
    const address = document.getElementById("m2TripLocationSearch").value.trim();
    if (!state) {
        showAlert("The map is not ready. Check the Google Maps configuration and try again.", true);
        return;
    }
    if (!address) {
        showAlert("Enter a place or address to search for.", true);
        return;
    }

    try {
        const match = await module2Request(
            `/api/trips/geocode?${new URLSearchParams({ address })}`
        );
        const location = { lat: match.latitude, lng: match.longitude };
        state.map.panTo(location);
        state.map.setZoom(16);
        await setModule2TripLocation(state.activeLocation, location, match.label);
    } catch (error) {
        showAlert(`Could not find that place: ${error.message}`, true);
    }
}

let module2VehicleSeats = 7;

async function module2LimitSeatsToVehicle() {
    const input = document.getElementById("m2TripSeats");
    const clamp = () => {
        const value = Math.round(Number(input.value));
        if (!input.value) return;
        input.value = String(Math.min(Math.max(value || 1, 1), module2VehicleSeats));
    };
    input.addEventListener("input", clamp);
    input.addEventListener("blur", () => { if (!input.value) input.value = "1"; clamp(); });
    try {
        const profile = await module2Request("/api/users/me");
        if (profile.vehicle?.max_seats) {
            module2VehicleSeats = Number(profile.vehicle.max_seats);
            input.max = String(module2VehicleSeats);
            document.getElementById("m2TripSeatsHint").textContent =
                `(max ${module2VehicleSeats} for ${profile.vehicle.car_model})`;
            clamp();
        }
    } catch (error) {
        // keep the default limit; the server still checks the vehicle capacity
    }
}

async function publishModule2Trip() {
    let tripLocations;
    if (module2TripMapState) {
        const pickup = module2TripMapState.points.pickup;
        const destination = module2TripMapState.points.destination;
        if (!pickup || !destination) {
            showAlert("Choose both a pickup point and a destination on the map.", true);
            return;
        }
        tripLocations = {
            origin: pickup.label,
            destination: destination.label,
            origin_lat: pickup.latitude,
            origin_lng: pickup.longitude,
            destination_lat: destination.latitude,
            destination_lng: destination.longitude,
        };
    } else {
        tripLocations = {
            origin: document.getElementById("m2TripOrigin").value,
            destination: document.getElementById("m2TripDestination").value,
        };
    }

    try {
        await module2Request("/api/trips", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                ...tripLocations,
                departure_datetime: document.getElementById("m2TripDatetime").value,
                available_seats: Math.min(Number(document.getElementById("m2TripSeats").value), module2VehicleSeats),
                total_fare: Number(document.getElementById("m2TripFare").value),
            }),
        });
        showAlert("Trip published successfully.");
        await loadModule2DriverTrips();
    } catch (error) {
        showAlert(error.message, true);
    }
}

async function loadModule2DriverTrips() {
    const tripRank = { Ongoing: 0, Active: 1, Completed: 2, Cancelled: 3 };
    const trips = (await module2Request("/api/trips/my")).sort(
        (a, b) => (tripRank[a.status] ?? 0) - (tripRank[b.status] ?? 0)
    );
    const root = document.getElementById("m2DriverTrips");

    if (!trips.length) {
        root.innerHTML = `<p class="text-xs text-slate-500">No published trips.</p>`;
        return;
    }

    root.innerHTML = trips.map(trip => `
        <div class="border border-slate-200 rounded-xl p-3 flex flex-wrap items-center justify-between gap-2">
            <div>
                <p class="text-xs font-bold">${module2Escape(trip.origin)} → ${module2Escape(trip.destination)}</p>
                <p class="text-[11px] text-slate-500">${module2Escape(new Date(trip.departure_datetime).toLocaleString())} • ${module2Escape(trip.status)} • ${trip.available_seats}/${trip.total_seats} seats available</p>
            </div>
            <div class="flex flex-wrap items-center gap-2">
                ${trip.status === "Active" && trip.arrived_at ? `
                    <span class="text-xs text-slate-500">📍 At pickup. The trip starts by itself when you drive off.</span>
                    <button type="button" data-start-trip-id="${Number(trip.trip_id)}" class="rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700">Start now</button>` : ""}
                ${trip.status === "Active" && !trip.arrived_at ? `
                    <span class="text-xs text-slate-500">${trip.origin_lat != null
                        ? "Arrival is detected by GPS when you reach the pickup."
                        : "Mark yourself arrived in Booking requests when you reach the pickup."}</span>` : ""}
                ${trip.status === "Ongoing" ? `
                    <span class="text-xs text-slate-500">${trip.destination_lat != null
                        ? "🚗 On the way. Completes by itself at the destination."
                        : "🚗 On the way."}</span>
                    <button type="button" data-complete-trip-id="${Number(trip.trip_id)}" class="rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700">Complete now</button>` : ""}
                ${["Active", "Ongoing"].includes(trip.status) ? `
                    <button type="button" data-cancel-trip-id="${Number(trip.trip_id)}" class="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-bold text-rose-700 transition hover:bg-rose-100">Cancel trip</button>` : ""}
            </div>
        </div>`).join("");

    root.onclick = event => {
        const cancelButton = event.target.closest("[data-cancel-trip-id]");
        if (cancelButton) {
            cancelModule2Trip(Number(cancelButton.dataset.cancelTripId));
            return;
        }

        const startButton = event.target.closest("[data-start-trip-id]");
        if (startButton) {
            changeModule2TripStatus(
                Number(startButton.dataset.startTripId),
                "Ongoing",
                "Trip started. Passenger fares are now final."
            );
            return;
        }

        const completeButton = event.target.closest("[data-complete-trip-id]");
        if (completeButton) {
            changeModule2TripStatus(
                Number(completeButton.dataset.completeTripId),
                "Completed",
                "Trip completed."
            );
        }
    };
}

async function changeModule2TripStatus(tripId, status, message) {

    try {
        const body = { status };
        if (["Ongoing", "Completed"].includes(status) && window.usmoveGetCurrentLocation) {
            // starting/finishing a trip needs the driver's current position
            showAlert("Getting your location…");
            Object.assign(body, await window.usmoveGetCurrentLocation());
        }
        await module2Request(`/api/trips/${tripId}/status`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });

        if(status === "Completed") {
            window.stopModule3LocationSharingForTrip?.(tripId);
        }

        showAlert(message);
        await loadModule2DriverTrips();
        await window.refreshDriverBookingsIfVisible?.();
    
    } catch (error) {
        showAlert(error.message, true);
    }
}

async function cancelModule2Trip(tripId) {
    try {
        await module2Request(`/api/trips/${tripId}/status`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: "Cancelled" }),
        });
        window.stopModule3LocationSharingForTrip?.(tripId);
        showAlert("Trip cancelled.");
        await loadModule2DriverTrips();
        await window.refreshDriverBookingsIfVisible?.();
    } catch (error) {
        showAlert(error.message, true);
    }
}
