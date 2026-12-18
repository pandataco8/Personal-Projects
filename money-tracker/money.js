// Money math for the tracker. Pure functions, no DOM and no storage, so they can be tested on their own.
// Amounts are whole cents (integers) everywhere, so totals never pick up floating-point rounding errors.
(function (root) {
  const STATUSES = [
    { key: "pending", label: "Pending confirmation" },
    { key: "scheduled", label: "Scheduled" },
    { key: "awaiting", label: "Awaiting payment" },
    { key: "paid", label: "Paid" },
  ];

  // "$1,234.50" or "12.3" -> 123450 / 1230. Returns null for anything that isn't a positive amount.
  function toCents(text) {
    const raw = String(text == null ? "" : text).replace(/[$,\s]/g, "");
    if (!/^\d*\.?\d{0,2}$/.test(raw) || raw === "" || raw === ".") return null;
    const cents = Math.round(parseFloat(raw) * 100);
    return cents > 0 ? cents : null;
  }

  // An entry is valid if it has a kind, a whole-cent amount and an ISO date.
  function isValid(e) {
    return !!e && (e.kind === "in" || e.kind === "out") &&
      Number.isInteger(e.amount) && e.amount > 0 &&
      typeof e.date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(e.date) &&
      (e.kind === "out" || STATUSES.some((s) => s.key === e.status));
  }

  // month is "YYYY-MM", or null for all time.
  const inPeriod = (e, month) => !month || e.date.startsWith(month);
  const total = (list) => list.reduce((sum, e) => sum + e.amount, 0);

  // The headline numbers: only paid income counts as earned; everything else is "coming".
  function summarize(entries, month) {
    const list = entries.filter((e) => inPeriod(e, month));
    const income = list.filter((e) => e.kind === "in");
    const paid = total(income.filter((e) => e.status === "paid"));
    const coming = total(income.filter((e) => e.status !== "paid"));
    const spent = total(list.filter((e) => e.kind === "out"));
    return { paid, coming, spent, net: paid - spent, projected: paid + coming - spent };
  }

  // Income that is still unpaid from before the given month, so it doesn't get forgotten.
  function unpaidBefore(entries, month) {
    if (!month) return [];
    return entries.filter((e) => e.kind === "in" && e.status !== "paid" && e.date < month + "-01");
  }

  // Income per source, split into paid and coming, largest first.
  function bySource(entries, month) {
    const rows = new Map();
    for (const e of entries) {
      if (e.kind !== "in" || !inPeriod(e, month)) continue;
      const r = rows.get(e.source) || { source: e.source, paid: 0, coming: 0 };
      if (e.status === "paid") r.paid += e.amount; else r.coming += e.amount;
      rows.set(e.source, r);
    }
    return [...rows.values()].sort((a, b) => (b.paid + b.coming) - (a.paid + a.coming) || a.source.localeCompare(b.source));
  }

  // The status after this one, or null once it's paid.
  function nextStatus(key) {
    const i = STATUSES.findIndex((s) => s.key === key);
    return i >= 0 && i < STATUSES.length - 1 ? STATUSES[i + 1].key : null;
  }

  // Scheduled income whose date has passed (before `today`, "YYYY-MM-DD"): it should now be awaiting payment.
  function overdueScheduled(entries, today) {
    return entries.filter((e) => e.kind === "in" && e.status === "scheduled" && e.date < today);
  }

  // A bank charges file (saved by bank-import/fetch.js) -> the money-out entries to add.
  // Skips charges already imported (same importId), so importing the same file twice is safe.
  function planBankImport(entries, file) {
    if (!file || file.format !== "money-tracker-bank-charges" || file.version !== 1 || !Array.isArray(file.charges)) {
      return { error: "That isn't a bank charges file from the bank import." };
    }
    const seen = new Set(entries.filter((e) => e.importId).map((e) => e.importId));
    const toAdd = [];
    let skipped = 0;
    let invalid = 0;
    for (const c of file.charges) {
      const entry = {
        kind: "out",
        desc: String((c && c.desc) || "").trim().slice(0, 120),
        amount: c && c.amount,
        date: c && c.date,
        importId: c && c.importId,
      };
      if (typeof entry.importId !== "string" || !entry.importId || !entry.desc || !isValid(entry)) { invalid += 1; continue; }
      if (seen.has(entry.importId)) { skipped += 1; continue; }
      seen.add(entry.importId);
      toAdd.push(entry);
    }
    return { toAdd, skipped, invalid };
  }

  const api = { STATUSES, toCents, isValid, inPeriod, summarize, unpaidBefore, bySource, nextStatus, overdueScheduled, planBankImport };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Money = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
