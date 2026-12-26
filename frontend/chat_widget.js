function chatAddMessage(text, who) {
    const list = document.getElementById("chatMessages");
    const bubble = document.createElement("div");
    bubble.className = who === "user"
        ? "ml-auto max-w-[80%] rounded-2xl bg-indigo-900 px-3 py-2 text-sm text-white"
        : "mr-auto max-w-[80%] rounded-2xl bg-slate-100 px-3 py-2 text-sm text-slate-800";
    bubble.textContent = text;
    list.appendChild(bubble);
    list.scrollTop = list.scrollHeight;
    return bubble;
}

function chatBuildWidget() {
    const box = document.createElement("div");
    box.id = "chatWidget";
    box.className = "hidden fixed bottom-4 right-4 z-50";
    box.innerHTML = `
        <div id="chatPanel" class="hidden mb-3 flex h-96 w-80 flex-col rounded-2xl border border-slate-200 bg-white shadow-xl">
            <div class="rounded-t-2xl bg-indigo-900 px-4 py-3 text-sm font-bold text-white">USMove Help</div>
            <div id="chatMessages" class="flex flex-1 flex-col gap-2 overflow-y-auto p-3"></div>
            <form id="chatForm" class="flex gap-2 border-t border-slate-200 p-2">
                <input id="chatInput" maxlength="500" autocomplete="off" placeholder="Ask a question..." class="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm">
                <button class="rounded-xl bg-indigo-900 px-3 py-2 text-sm font-bold text-white">Send</button>
            </form>
        </div>
        <button id="chatToggle" type="button" class="ml-auto block rounded-full bg-lime-300 px-5 py-3 text-sm font-extrabold text-indigo-900 shadow-lg">Help</button>`;
    document.body.appendChild(box);

    document.getElementById("chatToggle").addEventListener("click", () => {
        const panel = document.getElementById("chatPanel");
        panel.classList.toggle("hidden");
        const empty = !document.getElementById("chatMessages").children.length;
        if (!panel.classList.contains("hidden") && empty) {
            chatAddMessage("Hi! Ask me how to book, pay or cancel a ride.", "bot");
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

chatBuildWidget();
setInterval(() => {
    const loggedIn = Boolean(authToken);
    document.getElementById("chatWidget").classList.toggle("hidden", !loggedIn);
    if (!loggedIn) {
        document.getElementById("chatMessages").innerHTML = "";
        document.getElementById("chatPanel").classList.add("hidden");
    }
}, 1000);