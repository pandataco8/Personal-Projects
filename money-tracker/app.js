// UI for the tracker. Money math lives in money.js, storage in store.js, your sources in config.js.
{
  const M = window.Money;
  const CFG = window.TRACKER_CONFIG || {};
  // Sources can be grouped into categories, shown as headed groups of buttons:
  //   categories: [{ name: "Work", sources: ["Bonus", "Overtime"] }, ...]
  // A flat `sources` list still works and shows one group without a heading.
  const CATEGORIES = Array.isArray(CFG.categories) && CFG.categories.length
    ? CFG.categories.map((c) => ({ name: String((c && c.name) || ""), sources: ((c && c.sources) || []).map(String) }))
    : [{ name: "", sources: (CFG.sources || []).map(String) }];
  const SOURCES = CATEGORIES.flatMap((c) => c.sources);
  const STATUSES = M.STATUSES;
  const LABEL = Object.fromEntries(STATUSES.map((s) => [s.key, s.label]));
  const OTHER = "__other";
  // Set allowOther: false in your config to hide the "Other…" chip and use only your listed sources.
  const ALLOW_OTHER = !(window.TRACKER_CONFIG && window.TRACKER_CONFIG.allowOther === false);
  const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
  const fmt = (c) => usd.format((c || 0) / 100);
  const $ = (s) => document.querySelector(s);
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : String(v));
    }
    for (const k of kids.flat()) if (k != null && k !== false) n.append(k.nodeType ? k : String(k));
    return n;
  };
  const pad = (n) => String(n).padStart(2, "0");
  const isoDay = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const ymOf = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
  const monthName = (ym) => { const [y, m] = ym.split("-").map(Number); return new Date(y, m - 1, 1).toLocaleDateString("en-US", { month: "long", year: "numeric" }); };
  const shortDate = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" }); };
  const shiftMonth = (ym, n) => { const [y, m] = ym.split("-").map(Number); return ymOf(new Date(y, m - 1 + n, 1)); };
  const strip = (e) => { const { id, ...rest } = e; return rest; };

  let store = null;
  let entries = [];
  let mode = "connecting"; // connecting | live | error
  let month = ymOf(new Date());
  let allTime = false;
  let kind = "in";
  let source = SOURCES[0] || OTHER;
  let status = "scheduled";
  let editing = null;
  let editSource = null; // the source of the money-in entry being edited, if any
  let query = "";
  const period = () => (allTime ? null : month);

  async function put(id, data) { if (!store) throw new Error("Still loading."); await store.put(id, data); }
  async function remove(id) { if (!store) throw new Error("Still loading."); await store.remove(id); }

  let toastTimer;
  function toast(msg, undo) {
    $("#toast-t").textContent = msg;
    const b = $("#undo");
    b.hidden = !undo;
    b.onclick = undo ? () => { $("#toast").hidden = true; undo(); } : null;
    $("#toast").hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => ($("#toast").hidden = true), undo ? 6000 : 2800);
  }

  // ---- sample data (for demos; only offered outside claude.ai) -----------
  function sampleEntries() {
    const d = new Date();
    const day = (n) => isoDay(new Date(d.getFullYear(), d.getMonth(), n));
    const prev = (n) => isoDay(new Date(d.getFullYear(), d.getMonth() - 1, n));
    const now = new Date().toISOString();
    const S = (i) => SOURCES[i % Math.max(SOURCES.length, 1)] || "Side gig";
    return [
      { kind: "in", source: S(0), status: "paid", amount: 12000, date: day(2), note: "Saturday clinic, 2 hours" },
      { kind: "in", source: S(1), status: "paid", amount: 6000, date: day(4), note: "" },
      { kind: "in", source: S(1), status: "awaiting", amount: 8500, date: day(9), note: "Friday night" },
      { kind: "in", source: S(3), status: "pending", amount: 21050, date: day(12), note: "6 hours" },
      { kind: "in", source: S(4), status: "scheduled", amount: 5000, date: day(20), note: "" },
      { kind: "in", source: S(2), status: "paid", amount: 4000, date: day(6), note: "Birthday" },
      { kind: "in", source: S(0), status: "awaiting", amount: 9000, date: prev(24), note: "League night" },
      { kind: "out", desc: "Groceries", amount: 6420, date: day(3) },
      { kind: "out", desc: "New running shoes", amount: 8999, date: day(5) },
      { kind: "out", desc: "Dinner with friends", amount: 3150, date: day(7) },
      { kind: "out", desc: "Gas", amount: 4210, date: day(8) },
    ].map((e) => ({ ...e, sample: true, createdAt: now, updatedAt: now }));
  }
  async function loadSamples() {
    try { for (const e of sampleEntries()) await put(null, e); allTime = false; month = ymOf(new Date()); toast("Sample data loaded."); }
    catch { toast("Couldn't load the sample data."); }
  }
  async function clearSamples() {
    try { for (const e of entries.filter((x) => x.sample)) await remove(e.id); toast("Sample data cleared."); }
    catch { toast("Couldn't clear the sample data."); }
  }

  // ---- form -------------------------------------------------------------
  function knownSources() {
    // Without "Other…", only your listed sources, plus the source of an older entry while you edit it.
    if (!ALLOW_OTHER) return editSource && !SOURCES.includes(editSource) ? [...SOURCES, editSource] : SOURCES;
    const extra = [...new Set(entries.filter((e) => e.kind === "in" && e.source && !SOURCES.includes(e.source)).map((e) => e.source))].sort();
    return [...SOURCES, ...extra];
  }
  function renderForm() {
    $("#form").classList.toggle("out", kind === "out");
    for (const b of document.querySelectorAll(".seg-ctl button")) {
      b.setAttribute("aria-pressed", String(b.dataset.kind === kind));
      b.disabled = !!editing && b.dataset.kind !== kind;
    }
    $("#in-fields").hidden = kind !== "in";
    $("#status-wrap").hidden = kind !== "in";
    $("#note-wrap").hidden = kind !== "in";
    $("#out-fields").hidden = kind !== "out";
    const chip = (s) => el("button", { type: "button", "aria-pressed": String(source === s), onclick: () => { source = s; renderForm(); } }, s);
    const groups = CATEGORIES.filter((c) => c.sources.length).map((c) =>
      el("div", { class: "chip-group", role: "group", "aria-label": c.name || "Sources" },
        c.name ? el("span", { class: "chip-cat" }, c.name) : null,
        el("div", { class: "chips" }, ...c.sources.map(chip))));
    // Sources not in your config (typed with "Other…", or an older entry being edited) go last.
    const tail = knownSources().filter((s) => !SOURCES.includes(s)).map(chip);
    if (ALLOW_OTHER) tail.push(el("button", { type: "button", "aria-pressed": String(source === OTHER), onclick: () => { source = OTHER; renderForm(); $("#other").focus(); } }, "Other…"));
    if (tail.length) groups.push(el("div", { class: "chip-group" }, el("div", { class: "chips" }, ...tail)));
    $("#chips").replaceChildren(...groups);
    $("#other").hidden = source !== OTHER;
    $("#statuses").replaceChildren(...STATUSES.map((s) => el("button", { type: "button", class: "s-" + s.key, "aria-pressed": String(status === s.key), onclick: () => { status = s.key; renderForm(); } },
      el("span", { class: "dot", "aria-hidden": "true" }), el("span", { class: "t" }, s.label))));
    $("#form-title").textContent = editing ? "Edit entry" : "Add an entry";
    $("#save").textContent = editing ? "Save changes" : kind === "in" ? "Add money in" : "Add money out";
    $("#cancel").hidden = !editing;
    $("#del").hidden = !editing;
  }
  function resetForm() {
    editing = null;
    editSource = null;
    if (!knownSources().includes(source) && !(ALLOW_OTHER && source === OTHER)) source = SOURCES[0] || OTHER;
    $("#amount").value = ""; $("#desc").value = ""; $("#note").value = ""; $("#other").value = "";
    $("#date").value = isoDay(new Date());
    $("#err").hidden = true;
    renderForm();
  }
  function startEdit(e) {
    editing = e.id;
    kind = e.kind;
    $("#amount").value = (e.amount / 100).toFixed(2);
    $("#date").value = e.date;
    $("#err").hidden = true;
    if (e.kind === "in") {
      editSource = e.source || null;
      if (knownSources().includes(e.source)) { source = e.source; $("#other").value = ""; }
      else if (ALLOW_OTHER) { source = OTHER; $("#other").value = e.source || ""; }
      else { source = SOURCES[0] || OTHER; $("#other").value = ""; }
      status = LABEL[e.status] ? e.status : "scheduled";
      $("#note").value = e.note || "";
    } else {
      $("#desc").value = e.desc || "";
    }
    renderForm();
    $("#form").scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    $("#amount").focus({ preventScroll: true });
  }
  function fail(msg, field) { const e = $("#err"); e.textContent = msg; e.hidden = false; if (field) field.focus(); }

  $("#form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const amount = M.toCents($("#amount").value);
    if (amount == null) return fail("Enter an amount greater than $0, like 45 or 45.50.", $("#amount"));
    const date = $("#date").value || isoDay(new Date());
    const now = new Date().toISOString();
    const old = editing ? entries.find((x) => x.id === editing) : null;
    const createdAt = old ? old.createdAt || now : now;
    let data;
    if (kind === "in") {
      const src = source === OTHER ? $("#other").value.trim() : source;
      if (!src) return fail("Name where this money is from.", $("#other"));
      data = { kind, source: src, status, amount, date, note: $("#note").value.trim(), createdAt, updatedAt: now };
    } else {
      const desc = $("#desc").value.trim();
      if (!desc) return fail("Say what you spent it on.", $("#desc"));
      data = { kind, desc, amount, date, createdAt, updatedAt: now };
    }
    const wasEditing = editing;
    try {
      await put(wasEditing, data);
      if (!allTime && !date.startsWith(month)) month = date.slice(0, 7);
      toast(wasEditing ? "Saved." : kind === "in" ? `Added ${fmt(amount)} from ${data.source}.` : `Added ${fmt(amount)} spent.`);
      resetForm();
      render();
    } catch (e) {
      fail(e && e.code === "quota_exceeded" ? "Storage is full, so this wasn't saved." : "Couldn't save that. Check your connection and try again.");
    }
  });
  for (const b of document.querySelectorAll(".seg-ctl button")) b.addEventListener("click", () => { if (editing) return; kind = b.dataset.kind; $("#err").hidden = true; renderForm(); });
  $("#cancel").addEventListener("click", resetForm);
  $("#del").addEventListener("click", async () => {
    const e = entries.find((x) => x.id === editing);
    if (!e) return resetForm();
    try {
      await remove(e.id);
      resetForm();
      toast("Entry deleted.", () => put(e.id, strip(e)).catch(() => toast("Couldn't bring it back.")));
    } catch { fail("Couldn't delete it. Try again."); }
  });

  async function advance(e) {
    const next = M.nextStatus(e.status);
    if (!next) return;
    const prev = e.status;
    try {
      await put(e.id, { ...strip(e), status: next, updatedAt: new Date().toISOString() });
      toast(`${e.source}: ${LABEL[next]}.`, () => put(e.id, { ...strip(e), status: prev }).catch(() => {}));
    } catch { toast("Couldn't update it. Try again."); }
  }

  // Scheduled income whose date has passed moves to "Awaiting payment" on its own.
  // Runs when entries load, and again when you come back to the page (for a tab left open overnight).
  const moving = new Set(); // ids being saved right now, so a store update mid-save doesn't move them twice
  async function autoAdvance() {
    if (mode !== "live") return;
    const due = M.overdueScheduled(entries, isoDay(new Date())).filter((e) => !moving.has(e.id));
    if (!due.length) return;
    for (const e of due) moving.add(e.id);
    let moved = 0;
    for (const e of due) {
      try { await put(e.id, { ...strip(e), status: "awaiting", updatedAt: new Date().toISOString() }); moved += 1; }
      catch { /* leave it scheduled; it's tried again next time */ }
      finally { moving.delete(e.id); }
    }
    if (moved) toast(`Moved ${moved} scheduled ${moved === 1 ? "entry" : "entries"} past ${moved === 1 ? "its" : "their"} date to ${LABEL.awaiting}.`);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) autoAdvance(); });

  // ---- render -----------------------------------------------------------
  function renderHero(ins, outs) {
    const { paid, coming, spent, net, projected } = M.summarize(entries, period());
    const word = (n) => (n >= 0 ? `${fmt(n)} ahead` : `${fmt(-n)} behind`);
    $("#cur").textContent = monthName(month);
    $("#cur").setAttribute("aria-pressed", String(!allTime));
    $("#all").setAttribute("aria-pressed", String(allTime));
    $("#lede").textContent = `Paid income minus spending, ${allTime ? "all time" : monthName(month)}`;
    const v = $("#verdict");
    v.textContent = word(net);
    v.classList.toggle("behind", net < 0);
    const sub = $("#sub");
    if (!ins.length && !outs.length) {
      sub.replaceChildren("Nothing logged for this period yet. Add money in or money out to see where you stand.");
      if (store && store.kind === "local" && !entries.length) sub.append(" ", el("button", { type: "button", class: "linkish", onclick: loadSamples }, "Load sample data"));
    } else {
      sub.textContent = coming > 0
        ? `${fmt(coming)} is still on its way. If it all comes in, you'll be ${word(projected)}.`
        : net >= 0 ? "Everything you've earned here is paid." : "You've spent more than you've been paid here. Nothing else is on its way yet.";
    }
    const max = Math.max(paid + coming, spent, 1);
    $("#b-paid").style.width = (100 * paid / max) + "%";
    $("#b-coming").style.width = (100 * coming / max) + "%";
    $("#b-spent").style.width = (100 * spent / max) + "%";
    $("#v-earned").replaceChildren(fmt(paid), coming ? el("small", {}, `+${fmt(coming)} coming`) : "");
    $("#v-spent").textContent = fmt(spent);
    $("#f-paid").textContent = fmt(paid);
    $("#f-coming").textContent = fmt(coming);
    $("#f-spent").textContent = fmt(spent);
    $("#f-proj").textContent = (projected < 0 ? "−" : "") + fmt(Math.abs(projected));
  }

  function renderPipe(ins) {
    $("#pipe").replaceChildren(...STATUSES.map((s) => {
      // Newest first; same-day entries show the one added most recently on top.
      const list = ins.filter((e) => e.status === s.key).sort((a, b) => b.date.localeCompare(a.date) || String(b.createdAt).localeCompare(String(a.createdAt)));
      const next = M.nextStatus(s.key);
      return el("div", { class: "col" },
        el("div", { class: "col-h" }, el("span", { class: "dot s-" + s.key, "aria-hidden": "true" }), el("span", {}, s.label),
          el("span", { class: "n" }, fmt(list.reduce((a, e) => a + e.amount, 0)), " ", el("span", { class: "c" }, `· ${list.length}`))),
        list.length ? list.map((e) => el("div", { class: "item" },
          el("div", { class: "l1" }, el("span", { class: "src" }, e.source || "Income"), el("span", { class: "amt-v" }, fmt(e.amount))),
          el("div", { class: "meta" }, shortDate(e.date) + (e.note ? " · " + e.note : "")),
          el("div", { class: "acts" },
            next ? el("button", { type: "button", class: "next", onclick: () => advance(e) }, next === "paid" ? "Mark paid" : "→ " + LABEL[next]) : null,
            el("button", { type: "button", onclick: () => startEdit(e) }, "Edit"))))
          : el("p", { class: "empty" }, "Nothing here."));
    }));
    const carry = $("#carry");
    const earlier = M.unpaidBefore(entries, period());
    if (earlier.length) {
      const amt = earlier.reduce((a, e) => a + e.amount, 0);
      carry.replaceChildren(`${fmt(amt)} from ${earlier.length} earlier ${earlier.length === 1 ? "entry is" : "entries are"} still unpaid. `,
        el("button", { type: "button", class: "linkish", onclick: () => { allTime = true; render(); } }, "See all time"));
      carry.hidden = false;
    } else carry.hidden = true;
  }

  function renderSources() {
    const rows = M.bySource(entries, period());
    const max = Math.max(1, ...rows.map((r) => r.paid + r.coming));
    $("#sources").replaceChildren(...(rows.length ? rows.map((r) => el("div", { class: "src-row" },
      el("span", {}, r.source),
      el("div", { class: "track", "aria-hidden": "true" }, el("div", { class: "seg paid", style: `width:${100 * r.paid / max}%` }), el("div", { class: "seg coming", style: `width:${100 * r.coming / max}%` })),
      el("span", { class: "v", title: `${fmt(r.paid)} paid, ${fmt(r.coming)} still coming` }, fmt(r.paid + r.coming))))
      : [el("p", { class: "empty" }, "No income logged for this period.")]));
  }

  function renderSpend(outs) {
    const q = query.trim().toLowerCase();
    const list = outs.filter((e) => !q || (e.desc || "").toLowerCase().includes(q)).sort((a, b) => b.date.localeCompare(a.date) || String(b.createdAt).localeCompare(String(a.createdAt)));
    const spent = outs.reduce((a, e) => a + e.amount, 0);
    $("#sp-total").textContent = outs.length ? `${fmt(spent)} across ${outs.length} ${outs.length === 1 ? "purchase" : "purchases"}` : "";
    $("#search").hidden = outs.length < 6 && !q;
    $("#spend").replaceChildren(...(list.length ? list.map((e) => el("li", {},
      el("span", { class: "d" }, shortDate(e.date)),
      el("span", { class: "w" }, e.desc || "Spending"),
      el("span", { class: "a" }, "−" + fmt(e.amount)),
      el("button", { type: "button", onclick: () => startEdit(e), "aria-label": "Edit " + (e.desc || "entry") }, "Edit")))
      : [el("li", { style: "display:block" }, el("p", { class: "empty" }, q ? `Nothing matches “${query.trim()}”.` : "No spending logged for this period."))]));
  }

  function render() {
    const view = entries.filter((e) => M.inPeriod(e, period()));
    const ins = view.filter((e) => e.kind === "in");
    const outs = view.filter((e) => e.kind === "out");
    renderHero(ins, outs);
    renderPipe(ins);
    renderSources();
    renderSpend(outs);
    if (!editing) renderForm();
    const notes = [];
    if (mode === "connecting") notes.push("Loading your entries…");
    if (mode === "error") notes.push("Can't reach your saved entries right now. What you see may be out of date.");
    if (mode === "unavailable") notes.push("Can't reach your saved entries, so nothing can be added or changed right now. Check your connection and that you're signed in to claude.ai, then reload the page.");
    if (store && store.kind === "local") notes.push("Entries are saved in this browser only.");
    const n = $("#notice");
    n.replaceChildren(...(notes.length ? [el("p", { class: "notice" }, notes.join(" "),
      entries.some((e) => e.sample) ? el("span", {}, " ", el("button", { type: "button", class: "linkish", onclick: clearSamples }, "Clear sample data")) : null)] : []));
  }

  $("#prev").addEventListener("click", () => { allTime = false; month = shiftMonth(month, -1); render(); });
  $("#next").addEventListener("click", () => { allTime = false; month = shiftMonth(month, 1); render(); });
  $("#cur").addEventListener("click", () => { allTime = false; render(); });
  $("#all").addEventListener("click", () => { allTime = !allTime; render(); });
  $("#search").addEventListener("input", (e) => { query = e.target.value; render(); });

  // ---- bank import: charges saved by bank-import/fetch.js on your Mac ----------
  async function importBankFile(file) {
    if (mode !== "live") { toast("Your entries are still loading. Try again in a moment."); return; }
    let data;
    try { data = JSON.parse(await file.text()); } catch { toast("That file isn't a bank charges file."); return; }
    const plan = M.planBankImport(entries, data);
    if (plan.error) { toast(plan.error); return; }
    const now = new Date().toISOString();
    let added = 0;
    try {
      for (const e of plan.toAdd) { await put(null, { ...e, createdAt: now, updatedAt: now }); added += 1; }
    } catch {
      toast(`Added ${added}, then couldn't save the rest. Import the file again; nothing will be added twice.`);
      return;
    }
    const parts = [added ? `Added ${added} bank charge${added === 1 ? "" : "s"}` : "No new bank charges"];
    if (plan.skipped) parts.push(`${plan.skipped} already imported`);
    if (plan.invalid) parts.push(`${plan.invalid} couldn't be read`);
    toast(parts.join(", ") + ".");
  }
  $("#import-bank").addEventListener("click", () => $("#import-file").click());
  $("#import-file").addEventListener("change", (ev) => {
    const f = ev.target.files && ev.target.files[0];
    ev.target.value = ""; // allow picking the same file again later
    if (f) importBankFile(f);
  });

  resetForm();
  render();

  window.createStore().then((s) => {
    store = s;
    store.subscribe((list) => { entries = list.filter(M.isValid); mode = "live"; render(); autoAdvance(); },
      () => { mode = "error"; render(); });
  }).catch(() => { mode = "unavailable"; render(); });
}
