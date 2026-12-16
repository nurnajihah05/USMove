function module2Money(value) {
    return `RM ${Number(value || 0).toFixed(2)}`;
}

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
                <select id="m2Pickup" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm"></select>
                <select id="m2Destination" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm"></select>
                <input id="m2Date" type="date" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm" />
                <input id="m2Time" type="time" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm" />
                <input id="m2Seats" type="number" min="1" max="7" value="1" class="px-3 py-2.5 border border-slate-200 rounded-xl text-sm" />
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

function renderModule2Trips(trips, seats, showMatchScore = false) {
    const results = document.getElementById("m2Results");
    if (!trips.length) {
        results.innerHTML = `<p class="col-span-full text-sm text-slate-500 text-center py-8">No matching trips found.</p>`;
        return;
    }
    results.innerHTML = trips.map(trip => `
        <article class="border border-slate-200 rounded-2xl p-4 space-y-2">
            <div class="flex justify-between gap-3">
                <h4 class="font-bold text-slate-900 text-sm">${module2Escape(trip.origin)} → ${module2Escape(trip.destination)}</h4>
                <span class="text-xs font-bold text-emerald-700">${trip.available_seats} seats</span>
            </div>
            <p class="text-xs text-slate-500">${module2Escape(new Date(trip.departure_datetime).toLocaleString())}</p>
            <p class="text-xs text-slate-600">Driver: ${module2Escape(trip.driver_name)} • ${module2Escape(trip.vehicle_model || "Vehicle")}</p>
            <p class="text-sm font-bold text-purple-900">${module2Money(trip.estimated_fare_per_passenger)} per passenger</p>
            ${showMatchScore && trip.match_score != null ? `<p class="text-xs font-semibold text-amber-700">${Number(trip.match_score).toFixed(2)}% match</p>` : ""}
            <button type="button" data-trip-id="${Number(trip.trip_id)}"
                class="w-full bg-purple-900 hover:bg-purple-800 text-white font-bold rounded-xl px-4 py-2.5 text-xs">
                Request ${Number(seats)} seat${Number(seats) === 1 ? "" : "s"}
            </button>
        </article>`).join("");
    results.onclick = event => {
        const button = event.target.closest("[data-trip-id]");
        if (button) requestModule2Booking(Number(button.dataset.tripId));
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
    const seats = document.getElementById("m2Seats").value;
    if (time && !date) {
        showAlert("Choose a date when filtering by preferred time.", true);
        return;
    }
    if (pickup) params.set("pickup", pickup);
    if (destination) params.set("destination", destination);
    if (date) params.set("date", date);
    if (time) params.set("preferred_time", time);
    params.set("seats_needed", seats);

    try {
        const trips = await module2Request(`/api/trips?${params}`);
        renderModule2Trips(trips, seats);
    } catch (error) {
        showAlert(error.message, true);
    }
}

async function recommendModule2Trips() {
    const pickup = document.getElementById("m2Pickup").value;
    const destination = document.getElementById("m2Destination").value;
    const date = document.getElementById("m2Date").value;
    const time = document.getElementById("m2Time").value;
    const seats = document.getElementById("m2Seats").value;
    if (!pickup || !destination || !date || !time) {
        showAlert("Choose a pickup point, destination, date, and time for recommendations.", true);
        return;
    }

    const params = new URLSearchParams({
        pickup,
        destination,
        departure_datetime: `${date}T${time}`,
        seats_needed: seats,
    });
    try {
        const trips = await module2Request(`/api/trips/recommendations?${params}`);
        renderModule2Trips(trips, seats, true);
    } catch (error) {
        showAlert(error.message, true);
    }
}

async function requestModule2Booking(tripId) {
    const seats = Number(document.getElementById("m2Seats").value);
    if (!Number.isInteger(seats) || seats < 1 || seats > 7) {
        showAlert("Choose a valid number of seats (1-7) before requesting a ride.", true);
        return;
    }

    try {
        const booking = await module2Request("/api/bookings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ trip_id: tripId, seats_booked: seats }),
        });
        showAlert(`Seat request submitted. Booking status: ${booking.status}.`);
        await searchModule2Trips();
        await window.initModule3Passenger?.();
    } catch (error) {
        showAlert(error.message, true);
    }
}

window.initModule2Driver = async function () {
    const root = document.getElementById("module2-driver-root");
    root.innerHTML = `
        <div class="bg-white border border-slate-200/80 rounded-2xl p-4 space-y-3">
            <h4 class="text-sm font-extrabold text-slate-900">Publish a Trip</h4>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <select id="m2TripOrigin" class="px-3 py-2 border border-slate-200 rounded-xl text-sm"></select>
                <select id="m2TripDestination" class="px-3 py-2 border border-slate-200 rounded-xl text-sm"></select>
                <input id="m2TripDatetime" type="datetime-local" class="px-3 py-2 border border-slate-200 rounded-xl text-sm" />
                <input id="m2TripSeats" type="number" min="1" max="7" value="1" class="px-3 py-2 border border-slate-200 rounded-xl text-sm" />
                <input id="m2TripFare" type="number" min="0" step="0.01" value="10.00" class="px-3 py-2 border border-slate-200 rounded-xl text-sm" />
                <button type="button" id="m2PublishBtn" class="bg-emerald-700 hover:bg-emerald-800 text-white font-bold rounded-xl text-sm">Publish Trip</button>
            </div>
            <div id="m2DriverTrips" class="space-y-2"></div>
        </div>`;

    try {
        const locations = await module2Request("/api/trips/locations");
        const options = locations.locations.map(location => `<option value="${module2Escape(location)}">${module2Escape(location)}</option>`).join("");
        document.getElementById("m2TripOrigin").innerHTML = options;
        document.getElementById("m2TripDestination").innerHTML = options;
        if (locations.locations.length > 1) {
            document.getElementById("m2TripDestination").selectedIndex = 1;
        }
        document.getElementById("m2PublishBtn").addEventListener("click", publishModule2Trip);
        await loadModule2DriverTrips();
    } catch (error) {
        showAlert(error.message, true);
        document.getElementById("m2DriverTrips").innerHTML =
            `<p class="text-sm text-rose-700">${module2Escape(error.message)}</p>`;
    }
};

async function publishModule2Trip() {
    try {
        await module2Request("/api/trips", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                origin: document.getElementById("m2TripOrigin").value,
                destination: document.getElementById("m2TripDestination").value,
                departure_datetime: document.getElementById("m2TripDatetime").value,
                available_seats: Number(document.getElementById("m2TripSeats").value),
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
            <div class = "flex gap-3">
                ${trip.status === "Active" ? `
                    <button type="button" data-start-trip-id="${Number(trip.trip_id)}" class="text-xs text-emerald-700 font-bold underline">Start trip</button>` : ""}
                ${trip.status === "Ongoing" ? `
                    <button type="button" data-complete-trip-id="${Number(trip.trip_id)}" class="text-xs text-emerald-700 font-bold underline">Complete trip</button>` : ""}
                ${["Active", "Ongoing"].includes(trip.status) ? `
                    <button type="button" data-cancel-trip-id="${Number(trip.trip_id)}" class="text-xs text-rose-700 font-bold underline">Cancel trip</button>` : ""}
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
        await module2Request(`/api/trips/${tripId}/status`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status }),
        });

        if(status === "Completed") {
            window.stopModule3LocationSharingForTrip?.(tripId);
        }

        showAlert(message);
        await loadModule2DriverTrips();
        await window.initModule3Driver?.();
    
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
        await window.initModule3Driver?.();
    } catch (error) {
        showAlert(error.message, true);
    }
}
