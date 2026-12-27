# Stock monitor: implementation instructions

Written 2026-12-27 as the handover from the design session. Read this file and
`mockup/Main.dc.html` before writing any code.

## 1. What we are building

A personal tool that runs once a day, scores about 1,100 US and European stocks
on five factors, and shows a ranked shortlist with reasons in a local web
dashboard. It produces ideas, not orders. The user decides and trades elsewhere.

The mockup is the specification for the dashboard:

- Live: https://claude.ai/artifact/LqNYSd54AtkJMb8vX4AgUL
- Source: `mockup/Main.dc.html` (plus `mockup/canvas.json`)

The source is a design-canvas component file. It does not open by itself in a
browser, because it needs the canvas runtime. Use it as the reference for
layout, colours, copy and, in its `<script>` block, for the exact scoring and
indicator logic. All data in it is sample or simulated.

## 2. Decisions already made (do not re-open)

| Topic | Decision |
|---|---|
| Universe | US and European single stocks: S&P 500 plus STOXX 600 |
| Horizon | Two books: long-term core (months to years) and short-term satellite (days to weeks), each with its own factor weights |
| Output | Ranked ideas with reasons. No alerts, no portfolio tracking, no broker orders |
| Personal data | None. Pure market screen, no holdings |
| Macro and politics | Hard data plus Claude reading news |
| Scoring | The regime tilts sectors, transparent weights rank stocks, Claude writes the thesis but never sets a number |
| Weights | User-tunable sliders, with presets. No weights learned from data |
| Interface | Web dashboard on the user's own machine |
| Data budget | Start on free sources, keep each source behind a small swappable function |
| Look | Ayu-light, calm, generous whitespace (see mockup) |

## 3. Out of scope

Intraday data, alerts, login, hosting, mobile app, order placement, tax
handling, portfolio accounting. Do not build hooks for them.

## 4. Architecture

Two parts, joined by JSON files. There is no application server.

```
daily job (Python)  ──writes──>  web/data/*.json  <──reads──  static dashboard (HTML + JS)
```

- **Pipeline:** a Python package run once a day by a systemd timer or cron. It
  fetches data, computes factor sub-scores, and writes JSON.
- **Dashboard:** one static page. It loads the JSON and does everything
  interactive in the browser: weighting, ranking, filtering, pinning, tabs,
  chart hover. Serve it with `python -m http.server` from `web/`.

This split is deliberate. The sliders must re-rank instantly, so the weighted
total is computed in the browser from precomputed sub-scores. The pipeline
never needs to know the weights.

### Suggested layout

```
monitor/            Python package
  universe.py       index constituents, sector and region mapping
  prices.py         daily closes and volume
  fundamentals.py   yield, payout, P/E, quality inputs
  macro.py          macro series, regime, sector tilts
  news.py           RSS fetch and Claude event scoring
  indicators.py     pure functions on price series
  factors.py        the five sub-scores per stock and book
  thesis.py         Claude-written thesis for the top names
  backtest.py       monthly history of sub-scores and forward returns
  run.py            `python -m monitor.run` orchestrates one daily run
tests/              one small test file per module with real logic
web/
  index.html        the dashboard
  app.js            plain modules, no build step
  data/             latest.json, backtest.json, one file per stock series
data/               SQLite cache and raw downloads (git-ignored)
mockup/             design reference
```

Stack: Python 3.12 or newer, `uv` for the environment, `pandas`, `requests`,
`yfinance`, `feedparser`, the Claude Code CLI (`claude -p`, on the user's subscription), SQLite from the standard
library. Dashboard in plain HTML, CSS and JavaScript with inline SVG charts, as
in the mockup. No front-end framework, no chart library, no build step.

## 5. Data sources

Start free. Wrap each source in one function that returns a DataFrame, so a
paid source can replace it later without touching callers.

| Need | Free source to start with | Notes |
|---|---|---|
| S&P 500 members | Wikipedia table | Includes GICS sector |
| STOXX 600 members | Holdings file of a STOXX Europe 600 ETF | Verify the download URL and terms first |
| Daily prices and volume | `yfinance` | Unofficial. Expect gaps for European tickers; log and skip them |
| Fundamentals | `yfinance` ticker info | Slow for 1,100 names. Refresh weekly, not daily |
| US macro | FRED | Candidate series: `T10Y2Y`, `DFEDTARU`, `CPIAUCSL`, `VIXCLS`. Verify each id |
| Euro macro | ECB Data Portal | Deposit facility rate. Verify the series key |
| Growth pulse | To be chosen | PMI data is licensed. Pick a free substitute such as the EU economic sentiment indicator and record the choice here |
| News | RSS feeds | See open decision on sources and languages |

Cache every download in SQLite keyed by source, series and date. A failed
source must not stop the run: reuse the last good value and mark it stale in
the output so the dashboard can show it.

Chosen growth pulse (2026-12-27): EU economic sentiment indicator (Eurostat) for
Europe, Philadelphia Fed manufacturing survey for the US.

## 6. The five factors

Every factor is a sub-score from 0 to 100 per stock. Chart has one value per
book; the other four are the same for both books.

### 6.1 Chart (technical)

Compute eleven indicators from daily closes. Each gets a reading of bullish
(100), neutral (50) or bearish (0). The thresholds below are the ones in the
mockup; keep them in one table in `indicators.py` so they are easy to tune.

| Indicator | Bullish | Bearish | Group |
|---|---|---|---|
| Price vs 200-day average | more than +2 % | less than −2 % | Long |
| 50-day vs 200-day average | 50 above 200 | 50 below 200 | Long |
| 12-month momentum | above +10 % | below 0 % | Long |
| Position in 52-week range | above 65 % | below 30 % | Long |
| Relative strength vs index, 6 months | above +3 pp | below −3 pp | Both |
| Price vs 20-day average | above +0.5 % | below −0.5 % | Short |
| RSI, 14 days | 50 to 70 | below 42 or above 76 | Short |
| MACD histogram, 12/26/9 | above zero and rising | below zero and falling | Short |
| Bollinger %B, 20 days, 2 sd | 55 to 100 % | below 25 % | Short |
| Stochastic %K, 14 days | 55 to 90 | below 25 | Short |
| Volatility, ATR as % of price | below 1.6 % | above 2.8 % | Both |

Chart score = 0.7 × mean of the book's group + 0.3 × mean of all eleven.
The core book uses the Long group, the satellite book the Short group; "Both"
counts in each.

Changes from the mockup for the real build:

- Use true ATR from high, low and close. The mockup approximates it from closes.
- Use Wilder smoothing for RSI.
- Relative strength compares against the stock's own regional index.
- Add two volume indicators (on-balance volume trend, volume vs its 50-day
  average) once volume data is flowing. The mockup has none.

### 6.2 Macro

1. Turn the macro series into a regime with fixed, written rules (for example:
   policy rates falling over three months and growth pulse below neutral gives
   "late cycle, policy easing"). Keep the rules in one readable table.
2. Each regime maps to a tilt from −2 to +2 per sector and region.
3. Macro sub-score = 50 + 20 × tilt.
4. **Gate:** a stock whose sector tilt is −2 gets the verdict "Gated out" and
   sorts below all others, whatever its total.

Sectors in the mockup: Tech, Financials, Energy, Health care, Industrials,
Defence, Autos, Utilities, Staples. For the real universe use the 11 GICS
sectors, and keep Defence and Autos as separate groups because politics hits
them differently.

### 6.3 Politics

1. Fetch the day's articles from the RSS feeds and de-duplicate them.
2. Ask Claude to cluster them into events and return, for each event, a title,
   the affected sector and region pairs, a direction from −2 to +2, a
   confidence (low, medium, high) and the source URLs. Request structured JSON
   and validate it; reject anything outside the allowed sectors or range.
3. Political tilt per sector and region = sum of event directions, clamped to
   −2..+2. Sub-score = 50 + 20 × tilt.
4. Events expire after a fixed number of days unless new articles renew them.

Claude scores events, never individual stocks, and never outputs a stock score.
Read the current Claude API documentation before writing this module; do not
write the calls from memory. Use the most capable current model for scoring and
store the model id, prompt version and raw response with every event, so a
score can be traced.

### 6.4 Fundamentals

A quality score from 0 to 100. The mockup uses a placeholder number. Proposed
definition: the average of the stock's percentile rank within its sector on
return on equity, five-year revenue growth, net debt to EBITDA (inverted) and
earnings yield. Confirm with the user before building (open decision).

### 6.5 Income

From the mockup: 10 if there is no dividend; otherwise
`yield × 17 + 15`, minus 30 if the payout ratio is above 80 %, clamped to
0..100. Consider adding dividend growth and years without a cut later.

## 7. Total score and verdict

Computed in the browser:

```
total = sum(sub_score[i] × weight[i]) / sum(weights)
```

| Verdict | Rule |
|---|---|
| Gated out | macro tilt of the sector is −2 |
| Buy candidate | total of 72 or more |
| Candidate | 64 or more |
| Watch | 52 or more |
| Avoid | below 52 |

Default weights (chart, macro, politics, fundamentals, income): core
25/25/15/25/10, satellite 50/20/15/10/5. Presets: Balanced 20/20/20/20/20,
Trend follower 60/15/10/10/5, Macro first 20/40/25/10/5, Income 15/15/10/25/35.

Agreement = number of factors at 55 or above. Conviction: high if the total is
72 or more and at least four factors agree; medium if 64 or more and at least
three agree; otherwise low; none when gated.

These thresholds were set on sample data. Re-check them against the real score
distribution in phase 3; aim for roughly the top tenth as buy candidates.

## 8. Output files

`web/data/latest.json`, written atomically at the end of each run:

- `as_of`, `generated_at`, and a `stale` list of sources that fell back
- `regime`: name, one-paragraph description, the indicator tiles
- `events`: the scored events with sources
- `tilts`: macro and political tilt per sector and region, with the reason text
- `changes`: what moved since the previous run (tilt changes, new events,
  stocks crossing the 200-day average, verdict changes at default weights)
- `stocks`: per stock the identifiers, region, sector, size, category, yield,
  payout, P/E, the sub-scores (chart for both books), the eleven indicator
  values and readings, risk flags, key levels, next earnings and ex-dividend
  dates, a 60-point sparkline, and the thesis if one was written

`web/data/series/<ticker>.json`: 180 sessions of close, 50-day and 200-day
averages, Bollinger band, RSI and MACD histogram. Loaded when a stock is
selected, so the main file stays small.

`web/data/backtest.json`: see phase 6.

Keep every daily `latest.json` in `data/history/` by date. The change list and
any later analysis depend on it.

## 9. Dashboard

Port the mockup section by section. Keep its wording, colours and behaviour.

1. Header with the date, refresh time and the book switch.
2. Regime card, news events card, "changed since" card.
3. Sector tilt grid with the gating note.
4. Factor weight sliders with presets, per book.
5. Filters and the ranked table: search, region, sector, category, size, sort,
   minimum yield, above 200-day average, payout under 75 %, hide gated sectors.
   Twelve rows by default with a "show all" button. Score bar split by factor.
6. Detail panel with three tabs: Technicals (price, RSI and MACD charts with a
   hover readout, eleven indicators, consensus bar), Overview (score
   arithmetic, facts, risk flags, thesis), Decision (call, for and against,
   levels, what would change the call).
7. Compare table for up to five pinned stocks.
8. Backtest card.

Rules:

- Colours as CSS custom properties at the top of the stylesheet, taken from the
  mockup. Factor colours, in fixed order: `#399EE6`, `#FA8D3E`, `#A37ACC`,
  `#86B300`, `#F07171`. Tilt scale: `#F5A9A9`, `#FBDADA`, `#EEF0F2`, `#D3E8FA`,
  `#9CCBF2`.
- Never show meaning by colour alone: every chip carries a word.
- Save weights, filters, pins and the selected tab in `localStorage`.
- Category is derived as in the mockup: Dividend if yield is 3 % or more,
  Growth if P/E is 30 or more, Value if P/E is under 15, otherwise Quality.
- Show a visible notice when any source is stale, and the data date always.
- Remove the "sample data" notice only when every panel shows real data.

## 10. Build order

Each phase ends with something that runs and one check that proves it.

1. **Skeleton and prices.** Universe list, daily price download, SQLite cache.
   Check: closes for at least 95 % of the universe for the last 300 sessions.
2. **Indicators and chart score.** Pure functions with tests against
   hand-computed values for RSI, MACD and Bollinger on a short fixed series.
3. **Dashboard on real chart data.** Write `latest.json` with chart scores and
   neutral placeholders (50) for the other factors. Port the table, filters,
   sliders and Technicals tab. Check the score distribution and thresholds.
4. **Fundamentals and income.** Weekly refresh. Enables the dividend and
   category filters on real data.
5. **Macro regime and tilts.** Series download, regime rules, tilt table, gate.
   Test the regime rules against a few known past dates.
6. **Backtest.** Monthly history of chart, macro, fundamentals and income
   sub-scores and next-month returns per stock, written to `backtest.json`. The
   browser picks the top 10 for the current weights each month and draws the
   curve against the index. Politics has no history, so leave it out of the
   backtest and say so on the card. State survivorship bias on the card too if
   the universe is today's index members.
7. **News and politics.** RSS fetch, Claude event scoring, political tilts.
8. **Thesis and decision text.** Claude writes a short thesis for the top 30
   per book from the numbers already computed. The for-and-against lists and
   levels stay rule-based, as in the mockup.
9. **Scheduling.** A systemd user timer for the daily run at 07:00, with a log
   file and a non-zero exit on failure.

## 11. Open decisions for the user

Ask these at the start of the implementation session. Defaults in brackets.

1. Must a pick clear a minimum on every factor, or is a high total enough?
   [Total only, plus the macro gate.]
2. Definition of the fundamentals score. [Section 6.4.]
3. News sources and languages. [English only: a handful of major business and
   politics feeds; add German press later.]
4. Is "category" the right word for Dividend, Growth, Value, Quality, or did
   the user mean themes or industries? [As in the mockup.]
5. Which free growth-pulse series replaces PMI? [EU economic sentiment
   indicator for Europe, a regional Fed survey for the US.]

## 12. Things that will bite

- **Look-ahead in the backtest.** Use only data that was known on each date.
  Fundamentals from a free source are today's values, not point-in-time, so
  backtest results for that factor will look better than they should. Say so
  on the card.
- **Ticker mapping.** European tickers need exchange suffixes and several
  companies have more than one share class. Keep one mapping table.
- **Currencies.** Momentum and relative strength in local currency, against a
  local index.
- **Splits and dividends.** Use adjusted closes for indicators.
- **Unofficial data.** `yfinance` can change or rate-limit without notice.
  Throttle requests and keep the cache.
- **Claude access.** Through the logged-in Claude Code CLI, no API key. Add `.env` and `data/` to `.gitignore` in the first commit.
- **This is not investment advice.** Keep the wording "candidate" and "idea"
  throughout; the tool ranks, the user decides.
