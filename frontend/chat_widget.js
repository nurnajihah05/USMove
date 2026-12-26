function chatLogo(size, bubble, ink) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 40 40" aria-hidden="true">
        <path d="M6 8 h28 a4 4 0 0 1 4 4 v14 a4 4 0 0 1 -4 4 h-16 l-8 7 v-7 h-4 a4 4 0 0 1 -4 -4 v-14 a4 4 0 0 1 4 -4 z" fill="${bubble}"/>
        <path d="M11 24 v-3 l3 -5 h12 l3 5 v3 z" fill="${ink}"/>
        <rect x="15" y="17.5" width="4.5" height="3.2" fill="${bubble}"/>
        <rect x="21" y="17.5" width="4.5" height="3.2" fill="${bubble}"/>
        <circle cx="15" cy="25" r="2.4" fill="${ink}" stroke="${bubble}" stroke-width="1.5"/>
        <circle cx="25" cy="25" r="2.4" fill="${ink}" stroke="${bubble}" stroke-width="1.5"/>
    </svg>`;
}

function chatAddMessage(text, who) {
    const list = document.getElementById("chatMessages");
    const bubble = document.createElement("div");
    bubble.className = who === "user"
        ? "ml-auto max-w-[80%] rounded-2xl rounded-br-md bg-lime-200 px-3 py-2 text-sm text-indigo-900"
        : "mr-auto max-w-[80%] rounded-2xl rounded-bl-md border border-indigo-100 bg-white px-3 py-2 text-sm text-slate-700";
    bubble.textContent = text;
    list.appendChild(bubble);
    list.scrollTop = list.scrollHeight;
    return bubble;
}

function chatBuildWidget() {
    const box = document.createElement("div");
    box.id = "chatWidget";
    box.className = "hidden fixed right-4 z-50";
    box.innerHTML = `
        <div id="chatPanel" class="hidden mb-3 flex h-96 w-80 flex-col rounded-2xl border border-slate-200 bg-white shadow-xl">
            <div class="flex items-center gap-2 rounded-t-2xl bg-indigo-900 px-4 py-3 text-white">
                ${chatLogo(30, "#bef264", "#312e81")}
                <div>
                    <p class="text-sm font-bold leading-tight">U-Moby</p>
                    <p class="text-xs leading-tight text-lime-200">Here to move U!</p>
                </div>
            </div>
            <div id="chatMessages" class="flex flex-1 flex-col gap-2 overflow-y-auto bg-indigo-50 p-3"></div>
            <form id="chatForm" class="flex gap-2 rounded-b-2xl border-t border-indigo-100 bg-white p-2">
                <input id="chatInput" maxlength="500" autocomplete="off" placeholder="Ask a question..." class="flex-1 rounded-xl border border-indigo-100 bg-indigo-50 px-3 py-2 text-sm text-slate-700">
                <button class="rounded-xl bg-lime-300 px-3 py-2 text-sm font-bold text-indigo-900 hover:bg-lime-200">Send</button>
            </form>
        </div>
        <button id="chatToggle" type="button" aria-label="Open U-Moby help chat" class="ml-auto flex items-center gap-2 rounded-full bg-lime-300 py-2 pl-2 pr-4 text-sm font-extrabold text-indigo-900 shadow-lg">${chatLogo(32, "#312e81", "#bef264")}U-Moby</button>`;
    document.body.appendChild(box);

    document.getElementById("chatToggle").addEventListener("click", () => {
        const panel = document.getElementById("chatPanel");
        panel.classList.toggle("hidden");
        const empty = !document.getElementById("chatMessages").children.length;
        if (!panel.classList.contains("hidden") && empty) {
            chatAddMessage("Hi, I'm U-Moby, here to move U! How can I assist you with USMove today?", "bot");
        }
    });
    document.getElementById("chatForm").addEventListener("submit", chatSend);
}

async function chatSend(event) {
    event.preventDefault();
    const input = document.getElementById("chatInput");
    const message = input.value.trim();
    if (!message) return;
    input.value = "";
    chatAddMessage(message, "user");
    const waiting = chatAddMessage("...", "bot");
    try {
        const data = await module3Request("/api/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message }),
        });
        waiting.textContent = data.reply;
    } catch (error) {
        waiting.textContent = error.message || "Sorry, something went wrong.";
    }
}

function chatPlace() {
    const box = document.getElementById("chatWidget");
    const drive = document.getElementById("testDrivePanel");
    let bottom = 16;
    const nav = document.getElementById("studentNav");
    if (nav && window.getComputedStyle(nav).position === "fixed") {
        const rect = nav.getBoundingClientRect();
        bottom = Math.max(bottom, window.innerHeight - rect.top + 12);
    }
    if (drive && drive.style.display !== "none") {
        const rect = drive.getBoundingClientRect();
        bottom = Math.max(bottom, window.innerHeight - rect.top + 12);
    }
    box.style.bottom = bottom + "px";
}

chatBuildWidget();
chatPlace();
setInterval(() => {
    const loggedIn = Boolean(authToken);
    document.getElementById("chatWidget").classList.toggle("hidden", !loggedIn);
    if (!loggedIn) {
        document.getElementById("chatMessages").innerHTML = "";
        document.getElementById("chatPanel").classList.add("hidden");
    }
    chatPlace();
}, 300);