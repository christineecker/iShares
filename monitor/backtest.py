"""Monthly history of sub-scores and next-month returns (IMPLEMENTATION.md phase 6).

Month m holds what was known at its last trading day; fwd is the return from that
close to the next month-end. Returns are fractions (0.012 = 1.2 %).
"""

import hashlib
from pathlib import Path

import pandas as pd

from monitor import db, fundamentals, indicators, macro, universe as uni

# enough for the 253-bar warm-up; EMA/Wilder smoothing has fully converged by then
WINDOW = 400

NOTES = [
    "Survivorship bias: the universe is today's index members, which flatters past results.",
    "Look-ahead: fundamentals and income use today's values for every month, so they look better than they should.",
    "Politics has no history, so it is left out of the backtest.",
    "Stock returns include dividends, the index returns (price indices) do not, which flatters the strategy.",
    "Returns are in local currency, without trading costs or taxes. Macro series are the latest revisions, "
    "delayed by their usual publication lag.",
]


def _monthly(close):
    """Last close per calendar month."""
    return close.groupby(close.index.to_period("M")).last()


def _num(v):
    return None if pd.isna(v) else int(v + 0.5)


def chart_history(con, ticker, df, index_close, ends, version):
    """{month: [core, sat]} as of each month-end. Cached: past readings never change
    (all indicators are unaffected by the rescaling of adjusted prices)."""
    source = f"backtest:{version}"
    last = db.get_last(con, source, ticker)
    cache = last[1] if last else {}
    new = False
    for month, end in ends.items():
        key = str(month)
        if key in cache:
            continue
        n = df.index.searchsorted(end, side="right")
        # a stock without a bar in that month has no reading for it
        if n < indicators.MIN_BARS or df.index[n - 1].to_period("M") != month:
            continue
        out = indicators.compute(df.iloc[max(0, n - WINDOW):n], index_close)
        if out:
            cache[key] = [out["chart"]["core"], out["chart"]["sat"]]
            new = True
    if new:
        db.put(con, source, ticker, "all", cache)
    return cache


def run(con, universe):
    index = {r: db.get_prices(con, t)["close"].dropna() for r, t in uni.INDEX.items()}
    dates = [s.index for s in index.values() if len(s)]
    if not dates:
        return {"months": [], "benchmark": {}, "stocks": [], "notes": NOTES}
    days = dates[0].append(dates[1:]).sort_values()
    by_month = pd.Series(days, index=days.to_period("M")).groupby(level=0).max()
    # the newest month is still running, so neither it nor the fwd return into it counts
    complete = by_month.index[:-1]
    ends = by_month[complete[:-1]] if len(complete) else by_month.iloc[:0]
    months = ends.index
    following = months + 1

    bench = {}
    for region, close in index.items():
        m = _monthly(close) if len(close) else pd.Series(dtype=float, index=pd.PeriodIndex([], freq="M"))
        bench[region] = m.reindex(following).to_numpy() / m.reindex(months).to_numpy() - 1

    fund = fundamentals.load(con, universe)
    tilts = [macro.tilts_at(con, end) for end in ends]
    version = hashlib.sha256(Path(indicators.__file__).read_bytes()).hexdigest()[:8]

    stocks, scored = [], set()
    for row in universe.itertuples(index=False):
        df = indicators.clean(db.get_prices(con, row.ticker))
        if len(df) < indicators.MIN_BARS:
            continue
        chart = chart_history(con, row.ticker, df, index[row.region], ends, version)
        chart = [chart.get(str(m), [None, None]) for m in months]
        have = [i for i, c in enumerate(chart) if c[0] is not None]
        if not have:
            continue
        scored.update(have)
        m = _monthly(df["close"])
        fwd = m.reindex(following).to_numpy() / m.reindex(months).to_numpy() - 1
        f, i = _num(fund.at[row.ticker, "fund"]), _num(fund.at[row.ticker, "inc"])
        stocks.append({
            "ticker": row.ticker, "region": row.region, "sector": row.sector,
            "chart": {"core": [c[0] for c in chart], "sat": [c[1] for c in chart]},
            "macro": [50 + 20 * t[row.region][row.sector] for t in tilts],
            "fund": [f] * len(months), "inc": [i] * len(months),
            "fwd": [None if pd.isna(v) else round(float(v), 5) for v in fwd],
        })

    # drop the warm-up months at the start, where no stock has a chart score
    k = min(scored, default=len(months))
    for s in stocks:
        for key in ("macro", "fund", "inc", "fwd"):
            s[key] = s[key][k:]
        s["chart"] = {book: v[k:] for book, v in s["chart"].items()}
    return {
        "months": [str(m) for m in months[k:]],
        "benchmark": {r: [None if pd.isna(v) else round(float(v), 5) for v in a[k:]] for r, a in bench.items()},
        "stocks": stocks,
        "notes": NOTES,
    }
