"""Fundamentals from yfinance (weekly), quality score (plan 6.4) and income score (6.5).

Revenue growth: the plan says five years, but Yahoo's annual income statement
carries only about four fiscal years, so it is the yearly growth rate between the
oldest and newest year offered (normally 3 years).

These are today's values, not point-in-time.
"""

import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import yfinance as yf

from monitor import db

PAUSE = 0.5  # seconds between tickers
INFO_KEYS = ("currency", "returnOnEquity", "totalDebt", "totalCash", "ebitda", "trailingPE",
             "trailingEps", "currentPrice", "dividendYield", "payoutRatio", "marketCap",
             "exDividendDate", "earningsTimestampStart")


def fetch(ticker):
    """Raw inputs for one ticker. Raises if Yahoo has no usable answer."""
    t = yf.Ticker(ticker)
    info = t.info
    if not info.get("currency"):
        raise ValueError("no data")
    raw = {k: info.get(k) for k in INFO_KEYS}
    if not raw["marketCap"]:  # Yahoo leaves it out of info for some European names
        raw["marketCap"] = t.fast_info["marketCap"]
    stmt = t.income_stmt
    raw["revenue"] = []
    if stmt is not None and "Total Revenue" in stmt.index:
        rev = stmt.loc["Total Revenue"].dropna().sort_index()
        raw["revenue"] = [[d.strftime("%Y-%m-%d"), float(v)] for d, v in rev.items()]
    return raw


def fx_usd(currency):
    """USD per unit. London quotes in pence (GBp) but reports market cap in pounds."""
    currency = {"GBp": "GBP", "ZAc": "ZAR", "ILA": "ILS"}.get(currency, currency)
    if currency == "USD":
        return 1.0
    return float(yf.Ticker(f"{currency}USD=X").history(period="5d")["Close"].iloc[-1])


def update(con, universe, stale):
    """Refresh tickers older than a week. Safe to interrupt: each ticker is stored at once."""
    cutoff = str(date.today() - timedelta(days=7))
    fresh = {s for s, d in con.execute(
        "SELECT series, MAX(date) FROM kv WHERE source='fundamentals' GROUP BY series") if d > cutoff}
    todo = [t for t in universe["ticker"] if t not in fresh]
    fx, failed, streak = {}, [], 0
    for n, ticker in enumerate(todo, 1):
        try:
            raw = fetch(ticker)
            cur = raw["currency"]
            if cur not in fx:
                fx[cur] = fx_usd(cur)
            raw["fx"] = fx[cur]
            db.put(con, "fundamentals", ticker, date.today(), raw)
            streak = 0
        except Exception as e:
            print(f"fundamentals {ticker}: {e!r}")
            failed.append(ticker)
            streak += 1
            if "RateLimit" in type(e).__name__:
                time.sleep(60)
            if streak >= 20:
                print("fundamentals: 20 failures in a row, giving up")
                failed += todo[n:]
                break
        if n % 50 == 0:
            print(f"fundamentals: {n}/{len(todo)}, {len(failed)} failed", flush=True)
        time.sleep(PAUSE)
    if len(failed) > 0.02 * len(universe):
        stale.append("fundamentals")
    return failed


def inputs(raw):
    """One cached record -> the numbers we use. NaN where Yahoo has nothing."""
    num = lambda k: np.nan if raw.get(k) is None else float(raw[k])
    day = lambda ts: datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if ts else None

    pe, eps, price = num("trailingPE"), num("trailingEps"), num("currentPrice")
    if raw.get("currency") == "GBp":
        price /= 100  # EPS is in pounds
    pe = pe if pe > 0 and np.isfinite(pe) else np.nan
    # loss makers have no P/E but still need to rank below profitable names
    earnings_yield = 1 / pe if pe > 0 else (eps / price if eps < 0 and price > 0 else np.nan)

    ebitda, net_debt = num("ebitda"), num("totalDebt") - num("totalCash")
    leverage = np.inf if ebitda <= 0 else net_debt / ebitda

    growth = np.nan
    rev = raw.get("revenue") or []
    if len(rev) >= 2 and rev[0][1] > 0 and rev[-1][1] > 0:
        years = (date.fromisoformat(rev[-1][0]) - date.fromisoformat(rev[0][0])).days / 365.25
        if years >= 0.9:
            growth = (rev[-1][1] / rev[0][1]) ** (1 / years) - 1

    # Yahoo omits the yield for non-payers; dividendYield is already in percent
    yld = 0.0 if raw.get("dividendYield") is None else num("dividendYield")
    payout = num("payoutRatio") * 100
    if yld > 0 and payout == 0:
        payout = np.nan  # Yahoo's 0 for "cannot compute" (losses)

    earnings = day(raw.get("earningsTimestampStart"))
    return {
        "yld": yld, "payout": payout, "pe": pe,
        "mcap": num("marketCap") * num("fx"),  # USD
        "roe": num("returnOnEquity"), "growth": growth, "leverage": leverage,
        "earnings_yield": earnings_yield,
        "next_earnings": earnings if earnings and earnings >= date.today().isoformat() else None,
        "ex_dividend": day(raw.get("exDividendDate")),
    }


def income_score(yld, payout):
    if np.isnan(yld):
        return np.nan
    if yld == 0:
        return 10.0
    return float(np.clip(yld * 17 + 15 - (30 if payout > 80 else 0), 0, 100))


def quality(df):
    """Mean sector percentile (0..100) of the four inputs; needs at least two of them."""
    ranks = pd.DataFrame({
        col: df.groupby("sector")[col].rank(pct=True, ascending=col != "leverage")
        for col in ("roe", "growth", "leverage", "earnings_yield")
    })
    return (ranks.mean(axis=1) * 100).where(ranks.count(axis=1) >= 2)


def load(con, universe):
    rows = []
    for ticker in universe["ticker"]:
        last = db.get_last(con, "fundamentals", ticker)
        rows.append(inputs(last[1]) if last else {})
    cols = list(inputs({}))
    df = pd.DataFrame(rows, columns=cols, index=pd.Index(universe["ticker"], name="ticker"))
    df[cols[:-2]] = df[cols[:-2]].astype(float)
    # tickers without a cached record must stay NaN, not "no dividend"
    df["sector"] = universe["sector"].to_numpy()
    df["size"] = [None if np.isnan(m) else "Large" if m >= 10e9 else "Mid" if m >= 2e9 else "Small"
                  for m in df["mcap"]]
    df["fund"] = quality(df)
    df["inc"] = [income_score(y, p) for y, p in zip(df["yld"], df["payout"])]
    return df[["yld", "payout", "pe", "mcap", "size", "fund", "inc", "next_earnings", "ex_dividend"]]
