# Module contracts

Binding interfaces between modules. `monitor/db.py` is the only cache layer.
Python runs through `uv run`; tests through `uv run pytest`.

## Identifiers
- `ticker`: the Yahoo Finance symbol (`AAPL`, `RHM.DE`). Used as key everywhere.
- `region`: `US` or `EU` (dashboard shows EU as "Europe").
- `SECTORS` (defined in `universe.py`), 13 groups: `Energy`, `Materials`,
  `Industrials`, `Defence`, `Consumer discretionary`, `Autos`,
  `Consumer staples`, `Health care`, `Financials`, `Information technology`,
  `Communication services`, `Utilities`, `Real estate`.

## Functions
Every `update`/`run` function never raises on a failed download: it keeps the
cached value and appends a source name to the `stale` list passed in.

- `universe.load(con, stale) -> DataFrame[ticker, name, region, sector]`
  (weekly refresh, cached). `universe.INDEX = {"US": "^GSPC", "EU": "^STOXX"}`.
- `prices.update(con, tickers, stale)`: tickers include the two index symbols.
  Read back with `db.get_prices(con, ticker)`.
- `fundamentals.update(con, universe, stale)` (weekly);
  `fundamentals.load(con, universe) -> DataFrame` indexed by ticker with
  columns `yld` (percent), `payout` (percent), `pe`, `mcap`, `size`
  (`Large`/`Mid`/`Small`), `fund` (0..100), `inc` (0..100), `next_earnings`,
  `ex_dividend` (ISO date or None). Missing numbers are NaN/None, never invented.
- `indicators.compute(df, index_close) -> dict | None` (None if too little history);
  `factors.stock(df, index_close) -> dict | None` with the `stocks[]` chart
  fields below; `factors.series(df) -> dict` for the series file.
- `macro.run(con, stale) -> {"regime": {...}, "tilts": {region: {sector: {"tilt": int, "reason": str}}}}`;
  `macro.tilts_at(con, date) -> {region: {sector: int}}` using only data known on `date`.
- `claude.ask(system, prompt, schema, model, effort, timeout) -> (data, model,
  raw)`: the only way to call Claude (`claude -p`, no tools); raises on failure.
- `news.run(con, stale) -> {"events": [...], "tilts": same shape as macro}`.
- `thesis.write(con, stocks, latest, stale) -> {ticker: str}` for the top 30 per
  book by total at default weights (excluding gated).
- `backtest.run(con, universe) -> dict` (written to `web/data/backtest.json`).

## web/data/latest.json
No NaN anywhere; use null.

```
{
 "as_of": "YYYY-MM-DD", "generated_at": "ISO datetime", "stale": ["source"],
 "sample": [panel names still on placeholder data: "macro","politics","fundamentals"],
 "sectors": [...SECTORS],
 "regime": {"name": str, "description": str, "tiles": [{"label","value","note"}]},
 "events": [{"title": str, "keys": ["EU|Defence"], "direction": -2..2,
             "confidence": "low|medium|high", "sources": [url]}],
 "tilts": {"macro": {region: {sector: {"tilt","reason"}}}, "politics": {same}},
 "changes": [str],
 "stocks": [{
   "ticker","name","region","sector","size","category",
   "yld","payout","pe","next_earnings","ex_dividend",
   "fund": int, "inc": int, "chart": {"core": int, "sat": int},
   "indicators": [{"name": str, "value": str, "reading": "Bullish|Neutral|Bearish",
                   "group": "L|S|LS"}],
   "close": float, "v20": pct, "v50": pct, "v200": pct, "mom": pct, "rsi": int,
   "atr": pct, "hi52gap": pct,
   "flags": [str], "levels": [{"k","v"}],
   "spark": [60 closes], "thesis": str|null
 }]
}
```
`v20/v50/v200`: last close vs that average, percent. The browser computes the
macro and politics sub-scores (`50 + 20 * tilt`), total, verdict, rank.
Missing `fund`/`inc` are sent as 50 (neutral).

## web/data/series/<ticker>.json
`{"dates": [], "close": [], "sma50": [], "sma200": [], "bbUp": [], "bbLo": [], "rsi": [], "macdHist": []}`
(last 180 sessions, equal lengths, null where undefined).

## web/data/backtest.json
`{"months": ["YYYY-MM"], "benchmark": {region_or_"all": [monthly return]},
  "stocks": [{"ticker","region","sector","chart":{"core":[],"sat":[]},
              "macro":[], "fund":[], "inc":[], "fwd":[next-month return]}],
  "notes": [str]}`  Arrays align with `months`; null where unknown.
