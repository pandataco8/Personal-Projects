// Run with: npm test   (uses Node's built-in test runner, no installs needed)
const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../money.js");

const inc = (amount, status, date = "2026-12-05", source = "Coaching") => ({ kind: "in", source, status, amount, date });
const out = (amount, date = "2026-12-06") => ({ kind: "out", desc: "Groceries", amount, date });

test("toCents parses dollars into whole cents", () => {
  assert.equal(M.toCents("120"), 12000);
  assert.equal(M.toCents("$1,234.50"), 123450);
  assert.equal(M.toCents("0.1"), 10);
  assert.equal(M.toCents("19.99"), 1999);
});

test("toCents rejects empty, zero, negative and malformed amounts", () => {
  for (const bad of ["", "0", "0.00", "-5", "abc", "1.234", ".", null]) assert.equal(M.toCents(bad), null, String(bad));
});

test("only paid income counts as earned", () => {
  const s = M.summarize([inc(12000, "paid"), inc(8500, "awaiting"), inc(5000, "scheduled")], null);
  assert.equal(s.paid, 12000);
  assert.equal(s.coming, 13500);
});

test("net is paid minus spent, and can be negative (behind)", () => {
  const s = M.summarize([inc(12000, "paid"), out(15419)], null);
  assert.equal(s.net, -3419);
});

test("projected counts everything still coming", () => {
  const s = M.summarize([inc(12000, "paid"), inc(34550, "pending"), out(15419)], null);
  assert.equal(s.projected, 31131);
});

test("cents avoid floating-point drift", () => {
  const s = M.summarize([inc(10, "paid"), inc(20, "paid")], null);
  assert.equal(s.paid, 30); // 0.1 + 0.2 in dollars would be 0.30000000000000004
});

test("a month only counts entries dated in that month", () => {
  const entries = [inc(5000, "paid", "2026-11-28"), inc(7000, "paid", "2026-12-02"), out(1000, "2026-11-30")];
  assert.deepEqual(M.summarize(entries, "2026-12"), { paid: 7000, coming: 0, spent: 0, net: 7000, projected: 7000 });
});

test("unpaid income from earlier months is surfaced", () => {
  const entries = [inc(5000, "awaiting", "2026-11-20"), inc(3000, "paid", "2026-11-21"), inc(2000, "scheduled", "2026-12-03")];
  const carried = M.unpaidBefore(entries, "2026-12");
  assert.equal(carried.length, 1);
  assert.equal(carried[0].amount, 5000);
  assert.deepEqual(M.unpaidBefore(entries, null), []);
});

test("bySource splits paid and coming, largest first", () => {
  const rows = M.bySource([inc(12000, "paid", "2026-12-01", "Coaching"), inc(21050, "pending", "2026-12-01", "Overtime"), inc(3000, "awaiting", "2026-12-02", "Coaching")], null);
  assert.deepEqual(rows.map((r) => r.source), ["Overtime", "Coaching"]);
  assert.deepEqual(rows[1], { source: "Coaching", paid: 12000, coming: 3000 });
});

test("statuses move forward one step and stop at paid", () => {
  assert.equal(M.nextStatus("pending"), "scheduled");
  assert.equal(M.nextStatus("scheduled"), "awaiting");
  assert.equal(M.nextStatus("awaiting"), "paid");
  assert.equal(M.nextStatus("paid"), null);
});

test("scheduled income past its date is due to move to awaiting payment", () => {
  const entries = [
    inc(100, "scheduled", "2026-12-16"), // yesterday: overdue
    inc(200, "scheduled", "2026-12-17"), // today: not yet
    inc(300, "scheduled", "2026-12-20"), // future
    inc(400, "pending", "2026-12-01"),   // other statuses are left alone
    inc(500, "awaiting", "2026-12-01"),
    out(600, "2026-12-01"),
  ];
  assert.deepEqual(M.overdueScheduled(entries, "2026-12-17").map((e) => e.amount), [100]);
});

test("isValid rejects bad entries", () => {
  assert.ok(M.isValid(inc(100, "paid")));
  assert.ok(M.isValid(out(100)));
  assert.ok(!M.isValid(inc(100, "maybe")));
  assert.ok(!M.isValid(inc(1.5, "paid")));
  assert.ok(!M.isValid({ kind: "out", amount: 100, date: "Dec 5" }));
});
