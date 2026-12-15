# Money Tracker

A small web app for tracking side-job income and everyday spending, built around one question: **am I making more than I'm spending?**

![Money Tracker showing $7.79 behind this month, with $345.50 still on its way](docs/screenshot.png)

## What it does

- **Answers the question first.** The top of the page shows how far ahead or behind you are this month, counting only income that has actually been paid, and what it would be if everything still on its way comes in.
- **Tracks income through a pipeline.** Each job moves through four statuses (Pending confirmation → Scheduled → Awaiting payment → Paid), with one tap to move it along. Unpaid income from earlier months is called out so it doesn't get forgotten.
- **Logs spending in plain words.** Type what you spent it on and the amount.
- **Breaks income down by source.** Paid and still-coming amounts are shown side by side.
- Month-by-month and all-time views, editing, delete with undo, and a layout that works on a phone.
- **Imports card charges from chosen stores (optional).** A small script on your Mac fetches recent credit-card charges through SimpleFIN, keeps only the stores you list, and saves them to a file; one click in the app adds them as money out, skipping any already imported.

## Try it

No build step and no dependencies.

```bash
npm start          # serves the folder at http://localhost:8000
```

Or just open `index.html` in a browser. On an empty tracker, click **Load sample data** to see it filled in.

## Run the tests

```bash
npm test           # Node's built-in test runner, no installs needed
```

## How it's built

| File | Role |
|---|---|
| `money.js` | All the money math as pure functions: totals, ahead/behind, projected, carry-over, by-source. No DOM, no storage. |
| `tests/money.test.js` | Unit tests for the money math. |
| `store.js` | Storage behind a four-method interface (`subscribe`, `put`, `remove`, `kind`). |
| `app.js` | The UI: rendering, the entry form, status changes. |
| `config.js` | The default income sources shown as quick-pick chips. |
| `config.local.js` | Optional, git-ignored. Your own sources: set `window.TRACKER_CONFIG` here and it replaces the defaults without ever being committed. Use `categories` to group sources under headings, and `allowOther: false` to hide the "Other…" chip. |
| `index.html`, `styles.css` | Markup and styles. |
| `bank-import/` | Optional bank import: `lib.js` (pure, tested), `claim.js` (one-time SimpleFIN setup), `fetch.js` (saves matching charges to a file), `install-mac.sh` (runs it at login and every 12 hours). |

Design choices:

- **Amounts are stored as whole cents.** Adding dollars as floating-point numbers drifts (`0.1 + 0.2 = 0.30000000000000004`); integers never do. A test covers this.
- **Only paid income counts as earned.** Money that's scheduled or awaiting payment is shown separately as "still coming", so the headline number is never optimistic.
- **The math is separate from the UI.** Keeping it in pure functions is what makes it easy to test.
- **Storage is swappable.** When the app runs as a Claude artifact on claude.ai, entries are saved to the artifact's database, private to the signed-in user. Anywhere else, they're saved in the browser's `localStorage`. The rest of the app doesn't know which one it's using.

## Bank import (optional)

Adds credit-card charges from stores you choose, without typing them. It uses
[SimpleFIN Bridge](https://bridge.simplefin.org) (read-only, about $15 a year),
because most banks have no API an individual can use. Requires Node 18+ on a Mac.

1. Sign up at SimpleFIN Bridge, link your card, and create a **Setup Token**.
2. Claim it once (it asks for the token, so it never lands in your shell history):
   ```bash
   node bank-import/claim.js
   ```
3. List your stores: copy `bank-import/config.example.json` to
   `bank-import/config.local.json` and edit it. A store is a name (`"Uniqlo"`), or a
   name plus other spellings to look for (`{ "name": "Old Navy", "match": ["OLDNAVY"] }`).
   Names match whole words in the bank's description, ignoring case and punctuation,
   so `H&M` matches `H&M 0456` but not `H MART`.
4. Try it, then schedule it:
   ```bash
   node bank-import/fetch.js --force
   ./bank-import/install-mac.sh     # at login and every 12 hours; --uninstall to remove
   ```
5. In the app, click **Import bank charges** and pick
   `~/Downloads/money-tracker-bank-charges.json`.

Only posted charges are imported (pending ones can still change), refunds and
other accounts are ignored, and each charge is added once however often you
import the file. Fetches are limited to a few a day, as SimpleFIN asks. If
SimpleFIN reports a problem, such as the bank needing you to sign in again, you
get a Mac notification.

The SimpleFIN Access URL is a credential: it's stored owner-only in
`bank-import/.env`, which is git-ignored, and never printed. Your store list,
the charges file and logs stay on your Mac.

## Privacy

This repository contains only code. Entries are stored in the browser (or in a private claude.ai database), never in the repo.

## Built with

Plain HTML, CSS and JavaScript. Built with [Claude](https://claude.ai) as a design and coding partner.
