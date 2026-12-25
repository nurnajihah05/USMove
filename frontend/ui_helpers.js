/* Small UI helpers shared by every page
 * 1. Button feedback: buttons get darker with an inner shadow while pressed, and show a
 *    spinner ("is-busy") while the request they started is still running.
 * 2. Typeable dropdowns: any <select data-combobox> becomes a text box with a filtered list.
 *    Typing "indah" lists "Indah Kembara (L05)", "Indah Kembara (L10)", ...
 *    The original <select> stays (hidden) and still holds the value, so existing code that
 *    reads select.value or listens for "change" keeps working.
 *    <select data-combobox data-combobox-free> also allows a place not in the list:
 *    pressing Enter fires a "combobox:free" event on the select with event.detail.text.
 * Exposes window.setComboboxText(select, text) to show a label chosen elsewhere (e.g. the map).
 */
(function () {
  "use strict";

  // ---------- styles ----------
  const style = document.createElement("style");
  style.textContent = `
    button:not(:disabled):active {
      transform: translateY(1px) scale(0.98);
      filter: brightness(0.88);
      box-shadow: inset 0 2px 6px rgba(15, 23, 42, 0.28) !important;
    }
    button { transition: transform 80ms ease, filter 120ms ease, box-shadow 120ms ease, background-color 150ms ease; }
    button.is-busy { cursor: progress; filter: brightness(0.85); pointer-events: none; }
    button.is-busy::after {
      content: ""; display: inline-block; width: 0.9em; height: 0.9em; margin-left: 0.45em;
      vertical-align: -0.15em; border: 2px solid currentColor; border-right-color: transparent;
      border-radius: 9999px; animation: usmove-spin 0.7s linear infinite;
    }
    @keyframes usmove-spin { to { transform: rotate(360deg); } }
    .combo-list mark { background: transparent; color: inherit; font-weight: 800; }
  `;
  document.head.appendChild(style);

  // ---------- 1. busy state for the button that started a request ----------
  let lastButton = null;
  let lastClickAt = 0;
  document.addEventListener("click", (event) => {
    const button = event.target.closest?.("button");
    if (button) { lastButton = button; lastClickAt = performance.now(); }
  }, true);

  const originalFetch = window.fetch.bind(window);
  window.fetch = function (...args) {
    const button = lastButton;
    const linked = button && document.contains(button)
      && ((button._busyCount || 0) > 0 || performance.now() - lastClickAt < 1500);
    const request = originalFetch(...args);
    if (linked) {
      button._busyCount = (button._busyCount || 0) + 1;
      button.classList.add("is-busy");
      button.setAttribute("aria-busy", "true");
      const done = () => {
        button._busyCount -= 1;
        if (button._busyCount <= 0) {
          button._busyCount = 0;
          button.classList.remove("is-busy");
          button.removeAttribute("aria-busy");
        }
      };
      request.then(done, done);
    }
    return request;
  };

  // ---------- 2. typeable dropdowns ----------
  const norm = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function highlight(text, query) {
    const words = norm(query).split(" ").filter(Boolean);
    if (!words.length) return esc(text);
    const re = new RegExp(`\\b(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
    return esc(text).replace(re, "<mark>$1</mark>");
  }

  function enhance(select) {
    if (select._combo) return;
    const allowFree = select.hasAttribute("data-combobox-free");
    const wrap = document.createElement("div");
    wrap.className = "relative min-w-0";
    const input = document.createElement("input");
    input.type = "text";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-label", select.getAttribute("aria-label") || "Choose a place");
    input.className = `${select.className} w-full bg-white pr-9`;
    const listId = `${select.id || "combo"}-list`;
    input.setAttribute("aria-controls", listId);
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.tabIndex = -1;
    toggle.setAttribute("aria-label", "Show all places");
    toggle.className = "absolute inset-y-0 right-0 flex w-9 items-center justify-center rounded-r-xl text-slate-500 hover:text-slate-800";
    toggle.innerHTML = `<svg viewBox="0 0 20 20" class="h-4 w-4" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M5.23 7.21a.75.75 0 011.06.02L10 11.17l3.71-3.94a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z" clip-rule="evenodd"/></svg>`;
    const list = document.createElement("ul");
    list.id = listId;
    list.setAttribute("role", "listbox");
    list.className = "combo-list absolute left-0 right-0 top-full z-40 mt-1 hidden max-h-64 overflow-auto rounded-xl border border-slate-200 bg-white py-1 text-sm shadow-lg";

    select.parentNode.insertBefore(wrap, select);
    wrap.append(input, toggle, list, select);
    select.classList.add("hidden");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");

    let items = [];
    let active = -1;

    const placeholderOption = () => [...select.options].find((o) => o.value === "");
    const realOptions = () => [...select.options].filter((o) => o.value !== "");
    function syncFromSelect() {
      const opt = select.selectedOptions[0];
      input.placeholder = placeholderOption()?.textContent || "Type to search";
      if (opt && opt.value) input.value = opt.textContent;
      else if (!input.dataset.freeText) input.value = "";
    }

    function render(query) {
      const q = norm(query);
      const words = q.split(" ").filter(Boolean);
      const matches = realOptions()
        .map((o) => ({ value: o.value, text: o.textContent, n: norm(o.textContent) }))
        .filter((o) => { const ws = o.n.split(" "); return words.every((w) => ws.some((x) => x.startsWith(w))); })
        .sort((a, b) => (b.n.startsWith(q) - a.n.startsWith(q)) || a.text.localeCompare(b.text));
      items = matches.map((m) => ({ kind: "option", ...m }));
      const empty = placeholderOption();
      if (empty && !q && !allowFree) items.unshift({ kind: "option", value: "", text: empty.textContent });
      if (allowFree && q) items.push({ kind: "free", text: query.trim() });
      active = items.length ? 0 : -1;
      list.innerHTML = items.length
        ? items.map((it, i) => `
            <li role="option" id="${listId}-${i}" data-index="${i}" aria-selected="${it.value === select.value}"
                class="cursor-pointer px-3 py-2 ${it.kind === "free" ? "border-t border-slate-100 text-purple-800 font-semibold" : "text-slate-700"}">
              ${it.kind === "free" ? `Search map for “${esc(it.text)}”` : highlight(it.text, query)}
            </li>`).join("")
        : `<li class="px-3 py-2 text-slate-400">No matching place</li>`;
      paintActive();
    }
    function paintActive() {
      [...list.querySelectorAll("[data-index]")].forEach((li) => {
        const on = Number(li.dataset.index) === active;
        li.classList.toggle("bg-purple-50", on);
        if (on) { li.scrollIntoView({ block: "nearest" }); input.setAttribute("aria-activedescendant", li.id); }
      });
    }
    function open(query) { render(query); list.classList.remove("hidden"); input.setAttribute("aria-expanded", "true"); }
    function close() { list.classList.add("hidden"); input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); }
    function choose(item) {
      close();
      if (item.kind === "free") {
        input.value = item.text;
        input.dataset.freeText = "1";
        if (select.value !== "") select.value = "";
        select.dispatchEvent(new CustomEvent("combobox:free", { detail: { text: item.text } }));
        return;
      }
      delete input.dataset.freeText;
      const changed = select.value !== item.value;
      select.value = item.value;
      input.value = item.value ? item.text : "";
      if (changed) select.dispatchEvent(new Event("change", { bubbles: true }));
    }
    function commitTyped() {
      const typed = input.value.trim();
      if (!typed) {
        if (select.value !== "") choose({ kind: "option", value: "", text: "" });
        delete input.dataset.freeText;
        input.value = "";
        return;
      }
      const exact = realOptions().find((o) => norm(o.textContent) === norm(typed));
      if (exact) { if (exact.value !== select.value || input.dataset.freeText) choose({ kind: "option", value: exact.value, text: exact.textContent }); else input.value = exact.textContent; return; }
      if (!input.dataset.freeText) syncFromSelect(); // not in the list: go back to the last valid choice
    }

    input.addEventListener("focus", () => { input.select(); open(""); });
    input.addEventListener("input", () => { delete input.dataset.freeText; open(input.value); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (list.classList.contains("hidden")) open(input.value);
        else if (items.length) { active = (active + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length; paintActive(); }
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (!list.classList.contains("hidden") && items[active]) choose(items[active]);
        else commitTyped();
      } else if (e.key === "Escape") {
        close(); syncFromSelect();
      } else if (e.key === "Tab") {
        close();
      }
    });
    input.addEventListener("blur", () => setTimeout(() => {
      if (wrap.contains(document.activeElement)) return;
      close(); commitTyped();
    }, 120));
    list.addEventListener("mousedown", (e) => e.preventDefault());
    list.addEventListener("click", (e) => {
      const li = e.target.closest("[data-index]");
      if (li) choose(items[Number(li.dataset.index)]);
    });
    toggle.addEventListener("mousedown", (e) => e.preventDefault());
    toggle.addEventListener("click", () => {
      if (list.classList.contains("hidden")) { input.focus(); open(""); } else close();
    });
    select.addEventListener("change", syncFromSelect);
    // options are often filled in after the page renders
    new MutationObserver(syncFromSelect).observe(select, { childList: true });

    select._combo = {
      setText(text) {
        const match = realOptions().find((o) => norm(o.textContent) === norm(text));
        select.value = match ? match.value : "";
        if (match) delete input.dataset.freeText; else input.dataset.freeText = "1";
        input.value = match ? match.textContent : (text || "");
      },
    };
    syncFromSelect();
  }

  window.setComboboxText = function (select, text) {
    if (typeof select === "string") select = document.getElementById(select);
    if (select?._combo) select._combo.setText(text);
  };

  function scan(root) {
    if (root.matches?.("select[data-combobox]")) enhance(root);
    root.querySelectorAll?.("select[data-combobox]").forEach(enhance);
  }
  new MutationObserver((records) => records.forEach((r) => r.addedNodes.forEach((n) => n.nodeType === 1 && scan(n))))
    .observe(document.documentElement, { childList: true, subtree: true });
  scan(document);
})();

// Scrolling the page with the mouse over a focused number box (fare, seats) silently
// changes its value, e.g. RM 3 becomes RM 4. Stop that: the wheel only scrolls the page.
document.addEventListener("wheel", (event) => {
  const el = event.target;
  if (el instanceof HTMLInputElement && el.type === "number" && document.activeElement === el) el.blur();
}, { passive: true });
