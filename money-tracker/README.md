# Money Tracker

A small web app for tracking side-job income and everyday spending, built around one question: **am I making more than I'm spending?**

![Money Tracker showing $7.79 behind this month, with $345.50 still on its way](docs/screenshot.png)

## What it does

- **Answers the question first.** The top of the page shows how far ahead or behind you are this month, counting only income that has actually been paid, and what it would be if everything still on its way comes in.
- **Tracks income through a pipeline.** Each job moves through four statuses (Scheduled → Pending confirmation → Awaiting payment → Paid), with one tap to move it along. Unpaid income from earlier months is called out so it doesn't get forgotten.
- **Logs spending in plain words.** Type what you spent it on and the amount.
- **Breaks income down by source.** Paid and still-coming amounts are shown side by side.
- Month-by-month and all-time views, editing, delete with undo, and a layout that works on a phone.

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
| `config.js` | The income sources shown as quick-pick chips. |
| `index.html`, `styles.css` | Markup and styles. |

Design choices:

- **Amounts are stored as whole cents.** Adding dollars as floating-point numbers drifts (`0.1 + 0.2 = 0.30000000000000004`); integers never do. A test covers this.
- **Only paid income counts as earned.** Money that's scheduled or awaiting payment is shown separately as "still coming", so the headline number is never optimistic.
- **The math is separate from the UI.** Keeping it in pure functions is what makes it easy to test.
- **Storage is swappable.** When the app runs as a Claude artifact on claude.ai, entries are saved to the artifact's database, private to the signed-in user. Anywhere else, they're saved in the browser's `localStorage`. The rest of the app doesn't know which one it's using.

## Privacy

This repository contains only code. Entries are stored in the browser (or in a private claude.ai database), never in the repo.

## Built with

Plain HTML, CSS and JavaScript. Built with [Claude](https://claude.ai) as a design and coding partner.
