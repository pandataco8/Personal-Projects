// Bank import: SimpleFIN parsing, store matching, the charges file, and the app's import plan.
// All data here is made up.
const test = require("node:test");
const assert = require("node:assert/strict");
const lib = require("../bank-import/lib");
const M = require("../money");

// A made-up SimpleFIN /accounts response: a credit card and a checking account.
const at = (y, m, d) => Math.floor(new Date(y, m - 1, d, 12).getTime() / 1000);
const RESPONSE = {
  errors: [],
  accounts: [
    {
      id: "ACT-card",
      name: "Quicksilver",
      org: { name: "Example Bank" },
      transactions: [
        { id: "t1", posted: at(2027, 3, 2), amount: "-45.67", description: "UNIQLO USA 123 ANN ARBOR MI" },
        { id: "t2", posted: at(2027, 3, 3), amount: "-12.00", description: "H MART ANN ARBOR" }, // groceries
        { id: "t3", posted: at(2027, 3, 4), amount: "-30.10", description: "H&M 0456 TWELVE OAKS" },
        { id: "t4", posted: at(2027, 3, 5), amount: "-80", description: "OLDNAVY.COM ONLINE" },
        { id: "t5", posted: at(2027, 3, 6), amount: "-20.00", description: "UNIQLO ONLINE", pending: true },
        { id: "t6", posted: at(2027, 3, 7), amount: "15.00", description: "UNIQLO RETURN CREDIT" },
        { id: "t7", posted: at(2027, 3, 8), amount: "-9.99", description: "STREAMING SERVICE" },
      ],
    },
    {
      id: "ACT-checking",
      name: "Checking",
      org: { name: "Example Credit Union" },
      transactions: [{ id: "c1", posted: at(2027, 3, 2), amount: "-50.00", description: "UNIQLO" }],
    },
  ],
};
const CONFIG = {
  account: "Example Bank",
  stores: ["Uniqlo", "H&M", { name: "Old Navy", match: ["OLDNAVY"] }],
};

test("Setup Tokens decode to a claim URL, and bad ones are rejected", () => {
  const token = Buffer.from("https://bridge.example.org/simplefin/claim/abc").toString("base64");
  assert.equal(lib.decodeSetupToken(token), "https://bridge.example.org/simplefin/claim/abc");
  assert.throws(() => lib.decodeSetupToken("not a token"), /Setup Token/);
});

test("Access URL credentials become an Authorization header, never part of the URL", () => {
  const { base, authorization } = lib.parseAccessUrl("https://user123:pa%24s@bridge.example.org/simplefin/");
  assert.equal(base, "https://bridge.example.org/simplefin");
  assert.equal(authorization, "Basic " + Buffer.from("user123:pa$s").toString("base64"));
  assert.ok(!base.includes("user123"));
  assert.throws(() => lib.parseAccessUrl("http://user:pass@bridge.example.org/"), /Invalid/);
});

test("amounts parse to whole cents without floating point", () => {
  assert.equal(lib.amountToCents("-45.67"), -4567);
  assert.equal(lib.amountToCents("12"), 1200);
  assert.equal(lib.amountToCents("0.5"), 50);
  assert.equal(lib.amountToCents("-0.10"), -10);
  assert.equal(lib.amountToCents("abc"), null);
});

test("store names match whole words, ignoring case and punctuation", () => {
  const stores = CONFIG.stores;
  assert.equal(lib.matchStore("H&M 0456 TWELVE OAKS", stores), "H&M");
  assert.equal(lib.matchStore("h & m store", stores), "H&M");
  assert.equal(lib.matchStore("H MART ANN ARBOR", stores), null);
  assert.equal(lib.matchStore("OLDNAVY.COM ONLINE", stores), "Old Navy");
  assert.equal(lib.matchStore("OLD NAVY 0012", stores), "Old Navy");
  assert.equal(lib.matchStore("UNIQLOVE CAFE", stores), null);
});

test("only posted card charges from listed stores are selected", () => {
  const charges = lib.selectCharges(RESPONSE, CONFIG);
  assert.deepEqual(
    charges.map((c) => [c.importId, c.desc, c.amount, c.date]),
    [
      ["simplefin:ACT-card:t1", "Uniqlo", 4567, "2027-03-02"],
      ["simplefin:ACT-card:t3", "H&M", 3010, "2027-03-04"],
      ["simplefin:ACT-card:t4", "Old Navy", 8000, "2027-03-05"],
    ],
  ); // skipped: H Mart, pending, a refund, an unlisted merchant, and the checking account
});

test("nothing is selected until the config names an account", () => {
  assert.deepEqual(lib.selectCharges(RESPONSE, { stores: CONFIG.stores }), []);
});

test("merging dedupes by import id, keeps 60 days and puts newest first", () => {
  const today = new Date(2027, 2, 10, 12);
  const old = { importId: "x:old", desc: "Uniqlo", amount: 100, date: "2026-12-01" };
  const kept = { importId: "simplefin:ACT-card:t1", desc: "Uniqlo", amount: 4567, date: "2027-03-02" };
  const { charges, added } = lib.mergeCharges([old, kept], lib.selectCharges(RESPONSE, CONFIG), today);
  assert.equal(added, 2); // t3 and t4 are new; t1 was already there
  assert.deepEqual(charges.map((c) => c.date), ["2027-03-05", "2027-03-04", "2027-03-02"]);
});

test("SimpleFIN errors are surfaced as plain messages", () => {
  assert.deepEqual(lib.errorMessages({ errors: ["Example Bank needs you to sign in again."] }), [
    "Example Bank needs you to sign in again.",
  ]);
  assert.deepEqual(lib.errorMessages({ errors: [{ msg: "Rate limited" }] }), ["Rate limited"]);
  assert.deepEqual(lib.errorMessages({}), []);
});

test("the app adds new charges as money out and skips ones already imported", () => {
  const file = lib.buildFile(lib.selectCharges(RESPONSE, CONFIG), new Date(2027, 2, 10));
  const existing = [{ kind: "out", desc: "Uniqlo", amount: 4567, date: "2027-03-02", importId: "simplefin:ACT-card:t1" }];
  const plan = M.planBankImport(existing, file);
  assert.equal(plan.skipped, 1);
  assert.equal(plan.invalid, 0);
  assert.deepEqual(plan.toAdd.map((e) => [e.kind, e.desc, e.amount]), [["out", "H&M", 3010], ["out", "Old Navy", 8000]]);
  assert.ok(plan.toAdd.every(M.isValid));
  // importing the same file again after the first import adds nothing
  assert.equal(M.planBankImport([...existing, ...plan.toAdd], file).toAdd.length, 0);
});

test("the app rejects files that aren't bank charge files and skips malformed charges", () => {
  assert.match(M.planBankImport([], { charges: [] }).error, /isn't a bank charges file/);
  assert.match(M.planBankImport([], null).error, /isn't a bank charges file/);
  const file = {
    format: "money-tracker-bank-charges",
    version: 1,
    charges: [
      { importId: "a", desc: "Uniqlo", amount: 12.5, date: "2027-03-02" }, // not whole cents
      { importId: "b", desc: "", amount: 100, date: "2027-03-02" }, // no name
      { importId: "c", desc: "H&M", amount: 100, date: "March 2" }, // bad date
      { desc: "H&M", amount: 100, date: "2027-03-02" }, // no import id
      { importId: "d", desc: "H&M", amount: 100, date: "2027-03-02" }, // fine
      { importId: "d", desc: "H&M", amount: 100, date: "2027-03-02" }, // duplicate in the file
    ],
  };
  const plan = M.planBankImport([], file);
  assert.equal(plan.toAdd.length, 1);
  assert.equal(plan.invalid, 4);
  assert.equal(plan.skipped, 1);
});
