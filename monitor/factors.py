"""Chart-related parts of latest.json and the per-stock series file (see CONTRACTS.md)."""

import pandas as pd

from monitor import indicators as ind

SERIES_DAYS = 180
SPARK_DAYS = 60


def stock(df, index_close):
    """Chart fields of one stocks[] entry as of df's last row, or None if too little history."""
    out = ind.compute(df, index_close)
    if out is None:
        return None
    flags = []
    if out["v200"] < 0:
        flags.append("Below 200-day average")
    if out["rsi"] > 72:
        flags.append(f"Overbought, RSI {out['rsi']}")
    if out["atr"] > 2.8:
        flags.append("High volatility")

    def away(v):  # distance from last close to the average, given close-vs-average in %
        return ind.signed((100 / (100 + v) - 1) * 100, 1) + " % from last close"

    out["flags"] = flags
    out["levels"] = [
        {"k": "50-day average", "v": away(out["v50"])},
        {"k": "200-day average", "v": away(out["v200"])},
        {"k": "Stop idea, 2 \u00d7 ATR", "v": f"\u2212{out['atr'] * 2:.1f} %"},
        {"k": "52-week high", "v": f"+{out['hi52gap']:.1f} % from last close"},
    ]
    for k in ("v20", "v50", "v200", "mom", "atr", "hi52gap"):
        out[k] = round(out[k], 2)
    out["close"] = round(out["close"], 4)
    out["spark"] = _values(ind.clean(df)["close"].iloc[-SPARK_DAYS:])
    return out


def _values(s):
    return [None if pd.isna(v) else round(float(v), 4) for v in s]


def series(df):
    """Last 180 sessions for web/data/series/<ticker>.json; null where undefined."""
    df = ind.clean(df)
    c = df["close"]
    up, lo = ind.bollinger(c)
    cols = {"close": c, "sma50": ind.sma(c, 50), "sma200": ind.sma(c, 200), "bbUp": up, "bbLo": lo,
            "rsi": ind.rsi(c), "macdHist": ind.macd_hist(c)}
    return {"dates": [d.strftime("%Y-%m-%d") for d in df.index[-SERIES_DAYS:]],
            **{k: _values(s.iloc[-SERIES_DAYS:]) for k, s in cols.items()}}
