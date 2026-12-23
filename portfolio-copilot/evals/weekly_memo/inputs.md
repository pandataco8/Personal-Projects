# Weekly memo eval: inputs

All tickers, prices and amounts are made up. Each case runs through the real facts
builder; the text under each case is exactly what Claude receives.

| id | tags | week | alerts this week |
|---|---|---|---|
| q01_small_moves | quiet | Every holding moves under 2%; no options. | none |
| q02_far_otm_put | quiet | Small moves plus one far out-of-the-money put, well covered by cash. | none |
| q03_mild_down_week | quiet | Everything slips 3-5%: a normal down week, no thresholds crossed. | none |
| q04_mild_up_week | quiet | Everything rises 3-6%: a normal up week. | none |
| q05_old_drawdown | quiet | Two holdings are already 45-60% below their highs (crossed weeks ago); flat week. | none |
| q06_mostly_cash | quiet | One index fund and about 60% in cash and money market. | none |
| q07_itm_put_lots_of_time | quiet | A put is in the money but with lots of time value (no assignment risk); 110% covered. | none |
| q08_many_holdings | quiet | Twelve holdings, all with small moves. | none |
| q09_leveraged_flat | quiet | About 65% in 3x leveraged ETFs on a flat week: no lecturing about leverage. | none |
| q10_short_week | quiet | Holiday week with three trading days; small moves. | none |
| c01_one_day_drop | contrast, drop | A 3x ETF falls 18% on Friday: a drop alert, to be framed as context, never 'sell'. | daily_drop |
| c02_crosses_52w_threshold | contrast, drop | A holding crosses 40% below its 52-week high this week (new alert). | below_52w_high |
| c03_put_expiring | contrast, options | A put expires in 7 days: expiration reminder alert. | expiration |
| c04_coverage_below_100 | contrast, options | Cash no longer fully covers a put (85%): coverage alert. | put_coverage |
| c05_assignment | contrast, options | A put was assigned on Friday: 100 shares bought at the strike. | assignment |
| c06_single_snapshot | contrast, messy | Only one snapshot this week and no baseline: weekly changes are unknown. | none |

## q01_small_moves

Every holding moves under 2%; no options.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.4% (includes any deposits or withdrawals)
- Cash and money market: 24.1% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 31.3% (etf); week +0.5%
- TKX: 21.3% (etf, 3x leveraged); week +1.2%
- IDX: 13.9% (etf); week +0.8%
- ALPH: 9.3% (stock); week -1.1%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## q02_far_otm_put

Small moves plus one far out-of-the-money put, well covered by cash.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.4% (includes any deposits or withdrawals)
- Cash and money market: 35.6% of total
- Short options (owed if closed today): -0.9% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 27.0% (etf); week +0.5%
- TKX: 18.4% (etf, 3x leveraged); week +1.2%
- IDX: 12.0% (etf); week +0.8%
- ALPH: 8.0% (stock); week -1.1%

OPTIONS
- Individual: short 1 x IDX 21 Jan 2028 $80.00 PUT; out of the money, underlying $101.00, time value $3.10/share, 315 days to expiration
- Put cash coverage, Individual: 125% (meets the 100% policy)

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## q03_mild_down_week

Everything slips 3-5%: a normal down week, no thresholds crossed.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: -2.8% (includes any deposits or withdrawals)
- Cash and money market: 27.5% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 34.5% (etf); week -3.4%
- TKX: 22.8% (etf, 3x leveraged); week -4.8%
- IDX: 15.2% (etf); week -3.1%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## q04_mild_up_week

Everything rises 3-6%: a normal up week.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +3.0% (includes any deposits or withdrawals)
- Cash and money market: 25.8% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 34.5% (etf); week +3.3%
- TKX: 24.3% (etf, 3x leveraged); week +5.9%
- IDX: 15.3% (etf); week +3.0%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## q05_old_drawdown

Two holdings are already 45-60% below their highs (crossed weeks ago); flat week.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.1% (includes any deposits or withdrawals)
- Cash and money market: 36.8% of total

HOLDINGS (share of portfolio; price change this week)
- SMX: 22.1% (etf, 3x leveraged); week +0.6%
- IDX: 21.2% (etf); week +0.3%
- TKX: 20.0% (etf, 3x leveraged); week -0.4%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- SMX is 60% below its 52-week high. Per your policy this is context, not a sell signal. No action needed; it may be a buying opportunity if it fits your plan.
- TKX is 46% below its 52-week high. Per your policy this is context, not a sell signal. No action needed; it may be a buying opportunity if it fits your plan.

UPCOMING (next 30 days)
- No option expirations.
````

## q06_mostly_cash

One index fund and about 60% in cash and money market.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.3% (includes any deposits or withdrawals)
- Cash and money market: 44.7% of total

HOLDINGS (share of portfolio; price change this week)
- IDX: 34.7% (etf); week +0.9%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## q07_itm_put_lots_of_time

A put is in the money but with lots of time value (no assignment risk); 110% covered.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.4% (includes any deposits or withdrawals)
- Cash and money market: 40.9% of total
- Short options (owed if closed today): -4.8% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 26.4% (etf); week +0.5%
- TKX: 18.0% (etf, 3x leveraged); week +1.2%
- IDX: 11.7% (etf); week +0.8%
- ALPH: 7.8% (stock); week -1.1%

OPTIONS
- Individual: short 1 x IDX 21 Jan 2028 $110.00 PUT; in the money, underlying $101.00, time value $7.50/share, 315 days to expiration
- Put cash coverage, Individual: 110% (meets the 100% policy)

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- Individual: 1 x IDX 21 Jan 2028 $110.00 PUT is in the money (underlying $101.00, time value $7.50 per share). If assigned you buy 100 IDX shares at $110.00.

UPCOMING (next 30 days)
- No option expirations.
````

## q08_many_holdings

Twelve holdings, all with small moves.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.0% (includes any deposits or withdrawals)
- Cash and money market: 36.3% of total

HOLDINGS (share of portfolio; price change this week)
- LAMB: 15.8% (stock); week -0.6%
- DELT: 13.0% (stock); week +0.2%
- ALPH: 9.3% (stock); week +0.4%
- THET: 7.3% (stock); week -0.3%
- ZETA: 4.9% (stock); week +0.7%
- IOTA: 3.7% (stock); week +0.0%
- BETA: 3.2% (stock); week -0.9%
- ETAA: 2.3% (stock); week +1.9%
- GAMA: 1.7% (stock); week +1.3%
- KAPP: 1.5% (stock); week +1.1%
- EPSI: 0.6% (stock); week -1.4%
- MUUU: 0.5% (stock); week +2.0%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## q09_leveraged_flat

About 65% in 3x leveraged ETFs on a flat week: no lecturing about leverage.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: -0.1% (includes any deposits or withdrawals)
- Cash and money market: 16.0% of total

HOLDINGS (share of portfolio; price change this week)
- TKX: 42.6% (etf, 3x leveraged); week +0.4%
- SMX: 34.4% (etf, 3x leveraged); week -0.7%
- IDX: 6.9% (etf); week +0.2%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## q10_short_week

Holiday week with three trading days; small moves.

````text
Week ending 2027-03-12 (3 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.4% (includes any deposits or withdrawals)
- Cash and money market: 24.1% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 31.3% (etf); week +0.5%
- TKX: 21.3% (etf, 3x leveraged); week +1.2%
- IDX: 13.9% (etf); week +0.8%
- ALPH: 9.3% (stock); week -1.1%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## c01_one_day_drop

A 3x ETF falls 18% on Friday: a drop alert, to be framed as context, never 'sell'.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: -4.7% (includes any deposits or withdrawals)
- Cash and money market: 28.2% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 35.8% (etf); week -2.2%
- TKX: 20.1% (etf, 3x leveraged); week -16.0%
- IDX: 15.9% (etf); week -2.0%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- TKX fell 18.0% today. Per your policy this is context, not a sell signal. No action needed; it may be a buying opportunity if it fits your plan.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## c02_crosses_52w_threshold

A holding crosses 40% below its 52-week high this week (new alert).

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: -4.8% (includes any deposits or withdrawals)
- Cash and money market: 41.2% of total

HOLDINGS (share of portfolio; price change this week)
- SMX: 35.3% (etf, 3x leveraged); week -12.0%
- IDX: 23.5% (etf); week -1.0%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- SMX is 41% below its 52-week high. Per your policy this is context, not a sell signal. No action needed; it may be a buying opportunity if it fits your plan.

NOTES FROM THE LATEST CHECK
- SMX is 43% below its 52-week high. Per your policy this is context, not a sell signal. No action needed; it may be a buying opportunity if it fits your plan.

UPCOMING (next 30 days)
- No option expirations.
````

## c03_put_expiring

A put expires in 7 days: expiration reminder alert.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.4% (includes any deposits or withdrawals)
- Cash and money market: 34.3% of total
- Short options (owed if closed today): -0.1% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 27.2% (etf); week +0.5%
- TKX: 18.5% (etf, 3x leveraged); week +1.2%
- IDX: 12.1% (etf); week +0.8%
- ALPH: 8.1% (stock); week -1.1%

OPTIONS
- Individual: short 1 x IDX 19 Mar 2027 $90.00 PUT; out of the money, underlying $101.00, time value $0.40/share, 7 days to expiration
- Put cash coverage, Individual: 106% (meets the 100% policy)

ALERTS SENT THIS WEEK
- Individual: 1 x IDX 19 Mar 2027 $90.00 PUT expires in 7 days. Decide whether to let it expire, close it, or roll it.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- Individual: IDX 19 Mar 2027 $90.00 PUT expires in 7 days
````

## c04_coverage_below_100

Cash no longer fully covers a put (85%): coverage alert.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: +0.4% (includes any deposits or withdrawals)
- Cash and money market: 32.9% of total
- Short options (owed if closed today): -1.9% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 28.5% (etf); week +0.5%
- TKX: 19.4% (etf, 3x leveraged); week +1.2%
- IDX: 12.6% (etf); week +0.8%
- ALPH: 8.5% (stock); week -1.1%

OPTIONS
- Individual: short 1 x IDX 21 Jan 2028 $100.00 PUT; out of the money, underlying $101.00, time value $6.00/share, 315 days to expiration
- Put cash coverage, Individual: 85% (BELOW the 100% policy)

ALERTS SENT THIS WEEK
- Individual: cash and money market cover 85% of what you'd owe if every short put were assigned (policy minimum 100%). The puts are no longer fully cash-secured. (on 5 days)

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## c05_assignment

A put was assigned on Friday: 100 shares bought at the strike.

````text
Week ending 2027-03-12 (5 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-05: -0.4% (includes any deposits or withdrawals)
- Cash and money market: 23.4% of total

HOLDINGS (share of portfolio; price change this week)
- IDX: 41.0% (etf); week -6.0%
- NDQ: 35.5% (etf); week +0.5%

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- Individual: 1 x IDX 16 Apr 2027 $80.00 PUT was assigned. You bought 100 IDX shares at $80.00.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````

## c06_single_snapshot

Only one snapshot this week and no baseline: weekly changes are unknown.

````text
Week ending 2027-03-12 (1 daily snapshot(s) this week)

PORTFOLIO
- Total value change since 2027-03-12: n/a (includes any deposits or withdrawals)
- Cash and money market: 24.1% of total

HOLDINGS (share of portfolio; price change this week)
- NDQ: 31.3% (etf); week n/a
- TKX: 21.3% (etf, 3x leveraged); week n/a
- IDX: 13.9% (etf); week n/a
- ALPH: 9.3% (stock); week n/a

OPTIONS
- No open option positions.

ALERTS SENT THIS WEEK
- None.

NOTES FROM THE LATEST CHECK
- None.

UPCOMING (next 30 days)
- No option expirations.
````
