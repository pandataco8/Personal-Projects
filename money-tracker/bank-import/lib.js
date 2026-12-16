// Bank import logic for the money tracker: pure functions, no network or files, so they can be tested.
// The scripts in this folder (claim.js, fetch.js) use these to turn SimpleFIN data into a small file
// of charges that the app's "Import bank charges" button can read.

// The file format the app expects. Bump the version if the shape changes.
const FILE_FORMAT = "money-tracker-bank-charges";
const FILE_VERSION = 1;

// A SimpleFIN Setup Token is a base64-encoded claim URL.
function decodeSetupToken(token) {
  const url = Buffer.from(String(token).trim(), "base64").toString("utf8").trim();
  if (!/^https:\/\//.test(url)) throw new Error("That doesn't look like a SimpleFIN Setup Token.");
  return url;
}

// The Access URL carries basic-auth credentials (https://user:pass@host/path). fetch() refuses URLs
// with credentials, so split them into a plain base URL and an Authorization header.
function parseAccessUrl(accessUrl) {
  const url = new URL(String(accessUrl).trim());
  if (url.protocol !== "https:" || !url.username) throw new Error("Invalid SimpleFIN Access URL.");
  const user = decodeURIComponent(url.username);
  const pass = decodeURIComponent(url.password);
  url.username = "";
  url.password = "";
  const base = url.toString().replace(/\/$/, "");
  return { base, authorization: "Basic " + Buffer.from(`${user}:${pass}`).toString("base64") };
}

// SimpleFIN amounts are decimal strings, negative for money out. Parse without floating point.
// "-45.67" -> -4567, "12" -> 1200, "0.5" -> 50.
function amountToCents(text) {
  const m = /^\s*(-?)(\d+)(?:\.(\d{1,2}))?\d*\s*$/.exec(String(text));
  if (!m) return null;
  const cents = Number(m[2]) * 100 + Number((m[3] || "0").padEnd(2, "0"));
  return m[1] === "-" ? -cents : cents;
}

// Uppercase, punctuation to spaces, single spaces: "H&M Store #12" -> "H M STORE 12".
function normalize(text) {
  return String(text || "").toUpperCase().replace(/[^A-Z0-9]+/g, " ").trim();
}

// A store is either a name ("Uniqlo") or a name plus other spellings to look for:
// { "name": "Old Navy", "match": ["OLDNAVY"] }. The name is also matched, and is what entries show.
function storePatterns(store) {
  if (typeof store === "string") return { name: store.trim(), patterns: [store] };
  const name = String((store && store.name) || "").trim();
  return { name, patterns: [name, ...((store && store.match) || [])] };
}

// The name of the first store whose words appear as whole words in the description, or null.
// "H&M" matches "H&M 0123 ANN ARBOR" but not "H MART".
function matchStore(description, stores) {
  const haystack = ` ${normalize(description)} `;
  for (const store of stores) {
    const { name, patterns } = storePatterns(store);
    if (!name) continue;
    for (const p of patterns) {
      const needle = normalize(p);
      if (needle && haystack.includes(` ${needle} `)) return name;
    }
  }
  return null;
}

// Local calendar date (YYYY-MM-DD) of a unix timestamp in seconds.
function localDate(unixSeconds) {
  const d = new Date(unixSeconds * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function accountMatches(account, accountMatch) {
  const name = normalize(`${(account.org && account.org.name) || ""} ${account.name || ""}`);
  return ` ${name} `.includes(` ${normalize(accountMatch)} `);
}

// From a SimpleFIN /accounts response, the posted charges (money out) from the account named in
// config.account (matched against the bank and account name) whose
// description matches a store on the list. Pending transactions are skipped: they can still change.
function selectCharges(response, config) {
  const stores = config.stores || [];
  const charges = [];
  for (const account of response.accounts || []) {
    if (!config.account || !accountMatches(account, config.account)) continue;
    for (const t of account.transactions || []) {
      if (t.pending) continue;
      const cents = amountToCents(t.amount);
      if (cents === null || cents >= 0) continue; // only money out
      const store = matchStore(t.description, stores);
      if (!store) continue;
      charges.push({
        importId: `simplefin:${account.id}:${t.id}`,
        desc: store,
        amount: -cents,
        date: localDate(Number(t.posted)),
      });
    }
  }
  return charges;
}

// Merge new charges into the previous file's charges: dedupe by importId (newer wins), drop charges
// older than keepDays, newest first. Returns the merged list and how many were new.
function mergeCharges(previous, incoming, today, keepDays = 60) {
  const cutoff = new Date(today.getTime() - keepDays * 86400000);
  const cutoffDate = localDate(cutoff.getTime() / 1000);
  const byId = new Map((previous || []).map((c) => [c.importId, c]));
  let added = 0;
  for (const c of incoming) {
    if (!byId.has(c.importId)) added += 1;
    byId.set(c.importId, c);
  }
  const charges = [...byId.values()]
    .filter((c) => c.date >= cutoffDate)
    .sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  return { charges, added };
}

function buildFile(charges, generatedAt) {
  return { format: FILE_FORMAT, version: FILE_VERSION, generatedAt: generatedAt.toISOString(), charges };
}

// SimpleFIN errors[] are meant for the user (e.g. a bank needs re-authentication). Normalize to strings.
function errorMessages(response) {
  return (response.errors || []).map((e) => (typeof e === "string" ? e : e.msg || JSON.stringify(e)));
}

module.exports = {
  FILE_FORMAT,
  FILE_VERSION,
  decodeSetupToken,
  parseAccessUrl,
  amountToCents,
  normalize,
  matchStore,
  localDate,
  selectCharges,
  mergeCharges,
  buildFile,
  errorMessages,
};
