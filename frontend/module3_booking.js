(function () {
    
    const esc = value =>
        String(value ?? "").replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
    const money = value => `RM ${Number(value || 0).toFixed(2)}`;
    const when = value => new Date(value).toLocaleString();

    async function m3Request(url, method = "GET", body = null) {
        const headers = {};
        if (authToken) headers.Authorization = `Bearer ${authToken}`;
        const options = { method, headers };
        if (body !== null) {
            headers["Content-Type"] = "application/json";
            options.body = JSON.stringify(body);
        }
        const response = await fetch(url, options);
        const text = await response.text();
        let data = {};

        try {
            data = text ? JSON.parse(text) : {};
        } catch (_) {
            throw new Error("Server returned an unexpected response. Make sure main.py is running.");
        }

        if (!response.ok) {
            const error = new Error(Array.isArray(data.detail) ? data.detail[0].msg : data.detail || "Request failed");
            error.status = response.status;
            throw error;
        }

        return data;
    }

    const BADGE = {
        Pending: "bg-amber-100 text-amber-800",
        Confirmed: "bg-emerald-100 text-emerald-800",
        Rejected: "bg-rose-100 text-rose-800",
        Cancelled: "bg-slate-200 text-slate-700",
        Canceled: "bg-slate-200 text-slate-700",
        Completed: "bg-purple-100 text-purple-900",
        Recorded: "bg-emerald-100 text-emerald-800",
        Failed: "bg-rose-100 text-rose-800",
        Refunded: "bg-sky-100 text-sky-800",
        Active: "bg-emerald-100 text-emerald-800",
        Ongoing: "bg-sky-100 text-sky-800",
    };

    const badge = status =>
        `<span class="text-[11px] font-bold px-2.5 py-0.5 rounded-full ${BADGE[status] || "bg-slate-100 text-slate-700"}">${esc(status)}</span>`;

    const btn = (action, id, label, style, extra = "") =>
        `<button type="button" data-m3="${action}" data-id="${id}" ${extra}
            class="text-xs font-bold px-3 py-1.5 rounded-xl transition ${style}">${label}</button>`;

    const BTN_PRIMARY = "bg-purple-900 hover:bg-purple-800 text-white";
    const BTN_GOOD = "bg-emerald-700 hover:bg-emerald-800 text-white";
    const BTN_DANGER = "border border-rose-300 text-rose-700 hover:bg-rose-50";

    /* panel container */
    function ensureRoot(rootId, afterId, title, listId, refreshAction) {
        let root = document.getElementById(rootId);
        if (!root) {
            const anchor = document.getElementById(afterId);
            if (!anchor) return null;
            root = document.createElement("div");
            root.id = rootId;
            anchor.insertAdjacentElement("afterend", root);
            root.innerHTML = `
                <div class="bg-white border border-slate-200/80 rounded-3xl p-6 sm:p-7 shadow-sm space-y-4 mt-4">
                    <div class="flex items-center justify-between gap-3">
                        <h3 class="text-base sm:text-lg font-extrabold text-slate-900">${title}</h3>
                        ${btn(refreshAction, 0, "Refresh", "border border-slate-300 text-slate-700 hover:bg-slate-50")}
                    </div>
                    <div id="${listId}" class="space-y-3"></div>
                </div>`;
            root.addEventListener("click", onClick);
        }

        return root;
    }

    /* first click handler */
    async function onClick(event) {
        const button = event.target.closest("[data-m3]");

        if (!button || button.disabled)
            return;

        const action = button.dataset.m3;
        const id = Number(button.dataset.id);

        if (action === "refresh-passenger")
            return loadPassengerBookings();

        if (action === "refresh-driver")
            return loadDriverPanel();

        if (action === "start-trip" && !confirm("Start this trip? Pending requests will be rejected and fares will be finalised."))
            return;

        if (action === "complete-trip" && !confirm("Mark this trip as completed?"))
            return;

        if (action === "cancel-trip" && !confirm("Cancel this trip? All bookings will be cancelled."))
            return;

        if (action === "cancel-booking" && !confirm("Cancel this booking?"))
            return;

        button.disabled = true;

        try {

            let message = "Done.";

            if (action === "accept" || action === "reject") {
                await m3Request(`/api/bookings/${id}/decision`, "PATCH", { action });
                message = action === "accept" ? "Booking accepted." : "Booking rejected.";
            }
            else if (action === "cancel-booking") {
                await m3Request(`/api/bookings/${id}/cancel`, "PATCH", {});
                message = "Booking cancelled.";
            }
            else if (action === "start-trip") {
                await m3Request(`/api/trips/${id}/status`, "PATCH", { status: "Ongoing" });
                message = "Trip started. Fares have been finalised.";
            }
            else if (action === "complete-trip") {
                await m3Request(`/api/trips/${id}/status`, "PATCH", { status: "Completed" });
                message = "Trip completed.";
            }
            else if (action === "cancel-trip") {
                await m3Request(`/api/trips/${id}/status`, "PATCH", { status: "Canceled" });
                message = "Trip cancelled.";
            }
            else if (action === "pay") {
                const method = document.getElementById(`m3-method-${id}`).value;
                await m3Request(`/api/bookings/${id}/payments/manual`, "POST", { method });
                message = "Payment submitted. The driver will confirm it.";
            }
            else if (action === "confirm-payment") {
                await m3Request(`/api/payments/${id}/confirm`, "PATCH");
                message = "Payment confirmed.";
            }
            
            showAlert(message);
        
        } catch (error) {
            showAlert(error.message, true);
        }
        
        await refreshAll();
    }

    /* load and show bookings */
    async function loadPassengerBookings() {
        const list = document.getElementById("m3-passenger-list");
        if (!list) return;

        try {
            const bookings = await m3Request("/api/bookings/my");
            if (!bookings.length) {
                list.innerHTML = `<p class="text-sm text-slate-500 text-center py-6">You have no bookings yet. Search for a ride above and request a seat.</p>`;
                return;
            }

            const trips = {};
            await Promise.all(
                [...new Set(bookings.map(b => b.trip_id))].map(async id => {
                    try {
                        trips[id] = await m3Request(`/api/trips/${id}`);
                    } catch (_) {
                        /* trip missing */
                    }
                })
            );

            const payments = {};
            await Promise.all(
                bookings
                    .filter(b => b.status === "Confirmed" || b.status === "Completed")
                    .map(async b => {
                        try {
                            payments[b.booking_id] = await m3Request(`/api/bookings/${b.booking_id}/payment`);
                        } catch (_) {
                            /* none yet */
                        }
                    })
            );

            list.innerHTML = bookings.map(b => passengerCard(b, trips[b.trip_id], payments[b.booking_id])).join("");
        
        } catch (error) {
            if (error.status === 403) {
                document.getElementById("m3-passenger-root")?.classList.add("hidden");
                return;
            }
            list.innerHTML = `<p class="text-sm text-rose-700">${esc(error.message)}</p>`;
        }
    }

    /* one booking card */
    function passengerCard(booking, trip, payment) {
        const tripActive = trip && trip.status === "Active";
        const finalised = booking.finalized_fare !== null && booking.finalized_fare !== undefined;
        const canCancel = (booking.status === "Pending" || booking.status === "Confirmed") && tripActive;

        const payable = booking.status === "Confirmed" || booking.status === "Completed";
        const needsPayment = payable && (!payment || payment.status === "Failed");

        let paymentHtml = "";

        if (payment && payment.status !== "Failed") {
            paymentHtml = `<p class="text-xs text-slate-600">Payment: ${esc(payment.method)} • ${money(payment.amount)} ${badge(payment.status)}
                ${payment.status === "Pending" ? `<span class="text-slate-500">— Waiting for driver to confirm...</span>` : ""}</p>`;
        }
        else if (needsPayment && finalised) {
            paymentHtml = `
                <div class="flex flex-wrap items-center gap-2 pt-1">
                    <select id="m3-method-${booking.booking_id}" class="px-3 py-1.5 border border-slate-200 rounded-xl text-xs">
                        <option value="Cash">Cash</option>
                        <option value="Bank Transfer">Bank Transfer</option>
                    </select>
                    ${btn("pay", booking.booking_id, `Pay ${money(booking.finalized_fare)}`, BTN_GOOD)}
                </div>`;
        }
        else if (needsPayment) {
            paymentHtml = `<p class="text-xs text-slate-500">You can pay once the driver starts the trip and the fare is finalised.</p>`;
        }

        return `
            <article class="border border-slate-200 rounded-2xl p-4 space-y-2">
                <div class="flex flex-wrap items-start justify-between gap-2">
                    <div>
                        <h4 class="font-bold text-slate-900 text-sm">${trip ? `${esc(trip.origin)} → ${esc(trip.destination)}` : `Trip #${booking.trip_id}`}</h4>
                        ${trip ? `<p class="text-xs text-slate-500">${when(trip.departure_datetime)} • Driver: ${esc(trip.driver_name)}${trip.vehicle_model ? ` • ${esc(trip.vehicle_model)}` : ""}</p>` : ""}
                    </div>
                    <div class="flex items-center gap-1.5">${trip ? badge(trip.status) : ""}${badge(booking.status)}</div>
                </div>
                <p class="text-xs text-slate-700">
                    ${booking.seats_booked} seat${booking.seats_booked === 1 ? "" : "s"} •
                    Estimated fare ${money(booking.estimated_fare)}
                    ${finalised ? ` • <span class="font-bold text-purple-900">Final fare ${money(booking.finalized_fare)}</span>` : ""}
                </p>
                ${paymentHtml}
                ${canCancel ? `<div class="pt-1">${btn("cancel-booking", booking.booking_id, "Cancel booking", BTN_DANGER)}</div>` : ""}
            </article>`;
    }

    /* connect to the page */
    window.initModule3Passenger = async function () {
        const root = ensureRoot("m3-passenger-root", "module2-passenger-root", "My Bookings", "m3-passenger-list", "refresh-passenger");
        if (root) root.classList.remove("hidden");
        await loadPassengerBookings();
    };

    const baseInitPassenger = window.initModule2Passenger;
    window.initModule2Passenger = async function () {
        if (baseInitPassenger)
            await baseInitPassenger();
        await window.initModule3Passenger();
    };

    /* refresh after "request seats" */
    const baseRequestBooking = window.requestModule2Booking;
    if (typeof baseRequestBooking === "function") {
        window.requestModule2Booking = async function (tripId) {
            await baseRequestBooking(tripId);
            await loadPassengerBookings();
        };
    }

    /* load driver's data */
    async function loadDriverPanel() {
        const list = document.getElementById("m3-driver-list");
        if (!list) return;

        try {
            const [trips, bookings, payments] = await Promise.all([
                m3Request("/api/trips/my"),
                m3Request("/api/bookings/driver"),
                m3Request("/api/payments/driver"),
            ]);

            const latestPayment = {};
            payments.forEach(p => {
                if (!latestPayment[p.booking_id])
                    latestPayment[p.booking_id] = p;
            });

            const byTrip = {};
            bookings.forEach(b => { (byTrip[b.trip_id] ||= []).push(b); });

            const relevant = trips.filter(t => {
                if (t.status === "Active" || t.status === "Ongoing")
                    return true;
                if (t.status === "Completed") {
                    return (byTrip[t.trip_id] || []).some(b => b.status === "Completed" && latestPayment[b.booking_id]?.status !== "Recorded");
                }
                return false;
            });

            if (!relevant.length) {
                list.innerHTML = `<p class="text-sm text-slate-500 text-center py-6">No active trips or pending requests. Publish a trip above to receive booking requests.</p>`;
                return;
            }

            list.innerHTML = relevant.map(t => driverTripCard(t, byTrip[t.trip_id] || [], latestPayment)).join("");

        } catch (error) {
            if (error.status === 403) {
                document.getElementById("m3-driver-root")?.classList.add("hidden");
                return;
            }

            list.innerHTML = `<p class="text-sm text-rose-700">${esc(error.message)}</p>`;

        }
    }

    /* one trip card */
    function driverTripCard(trip, bookings, latestPayment) {
        const actions =
            trip.status === "Active"
                ? btn("start-trip", trip.trip_id, "Start trip", BTN_PRIMARY) + btn("cancel-trip", trip.trip_id, "Cancel trip", BTN_DANGER)
                : trip.status === "Ongoing"
                    ? btn("complete-trip", trip.trip_id, "Complete trip", BTN_GOOD)
                    : "";
        
        const rows = bookings.length
            ? bookings.map(b => driverBookingRow(trip, b, latestPayment[b.booking_id])).join("")
            : `<p class="text-xs text-slate-500">No booking requests yet.</p>`;

        return `
            <article class="border border-slate-200 rounded-2xl p-4 space-y-3">
                <div class="flex flex-wrap items-start justify-between gap-2">
                    <div>
                        <h4 class="font-bold text-slate-900 text-sm">${esc(trip.origin)} → ${esc(trip.destination)}</h4>
                        <p class="text-xs text-slate-500">${when(trip.departure_datetime)} • ${trip.available_seats}/${trip.total_seats} seats free • Total fare ${money(trip.total_fare)}</p>
                    </div>
                    <div class="flex items-center gap-1.5">${badge(trip.status)}</div>
                </div>
                ${actions ? `<div class="flex flex-wrap gap-2">${actions}</div>` : ""}
                <div class="space-y-2 border-t border-slate-100 pt-3">${rows}</div>
            </article>`;
    }

    /* one booking row inside the card */
    function driverBookingRow(trip, booking, payment) {
        const finalised = booking.finalized_fare !== null && booking.finalized_fare !== undefined;
        const fare = finalised ? `Final ${money(booking.finalized_fare)}` : `Est. ${money(booking.estimated_fare)}`;
        const muted = booking.status === "Cancelled" || booking.status === "Rejected" ? "opacity-60" : "";

        let actions = "";

        if (booking.status === "Pending") {
            actions = btn("accept", booking.booking_id, "Accept", BTN_GOOD) + btn("reject", booking.booking_id, "Reject", BTN_DANGER);
        }
        else if (booking.status === "Confirmed" && trip.status === "Active") {
            actions = btn("cancel-booking", booking.booking_id, "Cancel booking", BTN_DANGER);
        }
        
        let paymentHtml = "";

        if (payment && payment.status !== "Failed") {
            paymentHtml = `<span class="text-xs text-slate-600">${esc(payment.method)} ${money(payment.amount)} ${badge(payment.status)}</span>`;
            if (payment.status === "Pending") {
                actions += btn("confirm-payment", payment.payment_id, "Confirm payment received", BTN_GOOD);
            }
        }

        return `
            <div class="flex flex-wrap items-center justify-between gap-2 ${muted}">
                <div>
                    <p class="text-xs font-bold text-slate-900">${esc(booking.passenger_name || `Passenger #${booking.passenger_id}`)}
                        <span class="font-normal text-slate-500">• ${booking.seats_booked} seat${booking.seats_booked === 1 ? "" : "s"} • ${fare}</span></p>
                    <div class="flex flex-wrap items-center gap-2 mt-0.5">${badge(booking.status)} ${paymentHtml}</div>
                </div>
                <div class="flex flex-wrap gap-2">${actions}</div>
            </div>`;
    }

    /* connect to the driver tab */
    window.initModule3Driver = async function () {
        const root = ensureRoot("m3-driver-root", "module2-driver-root", "Trips &amp; Booking Requests", "m3-driver-list", "refresh-driver");
        if (root) root.classList.remove("hidden");
        await loadDriverPanel();
    };

    const baseInitDriver = window.initModule2Driver;
    window.initModule2Driver = async function () {
        if (baseInitDriver)
            await baseInitDriver();
        await window.initModule3Driver();
    };

    async function refreshAll() {
        await Promise.all([loadPassengerBookings(), loadDriverPanel()]);
        if (document.getElementById("m2DriverTrips") && typeof loadModule2DriverTrips === "function") {
            try {
                await loadModule2DriverTrips();
            } catch (_) {
                /* ignore */
            }
        }
    }

    /* refresh after cancelling from m2's list */
    const baseCancelTrip = window.cancelModule2Trip;
    if (typeof baseCancelTrip === "function") {
        window.cancelModule2Trip = async function (tripId) {
            await baseCancelTrip(tripId);
            await loadDriverPanel();
        };
    }

})();