"""Daily adjusted OHLCV from yfinance, cached incrementally.

Yahoo restates the whole adjusted history after a split or dividend. Each update
re-downloads a few already-cached days; if they no longer match, that ticker's
history is downloaded again in full.
"""

import time
from datetime import timedelta

import pandas as pd
import yfinance as yf

from monitor import db

PERIOD = "10y"   # long enough for the monthly backtest
BATCH = 100
PAUSE = 1.0      # seconds between batches


def fix_pence(df):
    """Yahoo sometimes quotes stretches of a London series in pounds instead of pence.
    Rescale to the unit of the latest close; a real one-day 50x move does not happen."""
    step = df.close / df.close.shift()
    level = ((step > 50).astype(int) - (step < 0.02).astype(int)).cumsum()
    if not level.any():
        return df
    df = df.copy()
    prices = ["open", "high", "low", "close"]
    df[prices] = df[prices].mul(100.0 ** (level.iloc[-1] - level), axis=0)
    return df


def download(tickers, **kw):
    """{ticker: DataFrame} for the tickers that returned data."""
    out = {}
    for i in range(0, len(tickers), BATCH):
        batch = tickers[i:i + BATCH]
        try:
            raw = yf.download(batch, auto_adjust=True, group_by="ticker", progress=False,
                              threads=4, multi_level_index=True, **kw)
            for t in batch:
                if t not in raw.columns.get_level_values(0):
                    continue
                df = raw[t].rename(columns=str.lower)[db.COLS].dropna(subset=["close"])
                if len(df):
                    out[t] = fix_pence(df) if t.endswith(".L") else df
        except Exception as e:
            print(f"prices: batch {batch[0]}.. failed: {e!r}")
        time.sleep(PAUSE)
    return out


def readjusted(cached, new, tol=1e-3):
    """True if the cached history no longer lines up with a fresh download."""
    # the newest cached bar is excluded: it may have been taken before the close
    overlap = cached.index[:-1].intersection(new.index)
    if overlap.empty:
        return True
    d = overlap[0]
    return abs(new.close[d] / cached.close[d] - 1) > tol


def _replace(con, ticker, df):
    with con:
        con.execute("DELETE FROM prices WHERE ticker=?", (ticker,))
    db.put_prices(con, ticker, df)


def update(con, tickers, stale):
    """Returns the tickers that could not be updated."""
    tickers = list(dict.fromkeys(tickers))
    last = dict(con.execute("SELECT ticker, MAX(date) FROM prices GROUP BY ticker"))
    full = [t for t in tickers if t not in last]
    done = set()

    # sorted by last date so one lagging ticker does not widen every batch's window
    old = sorted((t for t in tickers if t in last), key=last.get)
    for i in range(0, len(old), BATCH):
        batch = old[i:i + BATCH]
        start = pd.Timestamp(last[batch[0]]) - timedelta(days=10)
        for t, df in download(batch, start=start.strftime("%Y-%m-%d")).items():
            if readjusted(db.get_prices(con, t), df):
                full.append(t)
            else:
                db.put_prices(con, t, df)
                done.add(t)

    for t, df in download(full, period=PERIOD).items():
        _replace(con, t, df)
        done.add(t)
    # one retry for whatever is still missing (rate limits, transient errors)
    missing = [t for t in tickers if t not in done]
    if missing:
        time.sleep(10)
        for t, df in download(missing, period=PERIOD).items():
            _replace(con, t, df)
            done.add(t)

    failed = [t for t in tickers if t not in done]
    if failed:
        print(f"prices: {len(failed)} failed: {' '.join(failed)}")
    # a few delisted names fail every day; only flag the source when it matters
    if len(failed) > 0.02 * len(tickers) or any(t.startswith("^") for t in failed):
        stale.append("prices")
    return failed
