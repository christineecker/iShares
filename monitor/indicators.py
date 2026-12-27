"""The eleven chart indicators (IMPLEMENTATION.md 6.1). Pure functions, past data only."""

import pandas as pd

MIN_BARS = 253  # 12-month momentum needs 252 sessions back
YEAR, HALF_YEAR = 252, 126
MACD_RISE_LOOKBACK = 5


def sma(s, n):
    return s.rolling(n).mean()


def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def wilder(s, n):
    """Wilder smoothing: mean of the first n values, then (prev * (n - 1) + x) / n."""
    v = s.dropna()
    if len(v) < n:
        return pd.Series(float("nan"), index=s.index)
    x = v.iloc[n - 1:].astype(float)
    x.iloc[0] = v.iloc[:n].mean()
    return x.ewm(alpha=1 / n, adjust=False).mean().reindex(s.index)


def rsi(close, n=14):
    d = close.diff()
    up, down = wilder(d.clip(lower=0), n), wilder(-d.clip(upper=0), n)
    return (100 * up / (up + down)).mask(up + down == 0, 50.0)


def macd_hist(close, fast=12, slow=26, signal=9):
    line = ema(close, fast) - ema(close, slow)
    return line - ema(line, signal)


def bollinger(close, n=20, k=2):
    """(upper, lower), population standard deviation."""
    mid, sd = sma(close, n), close.rolling(n).std(ddof=0)
    return mid + k * sd, mid - k * sd


def stochastic(high, low, close, n=14):
    lo, hi = low.rolling(n).min(), high.rolling(n).max()
    return (100 * (close - lo) / (hi - lo)).mask(hi == lo, 50.0)


def atr(high, low, close, n=14):
    prev = close.shift()
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    return wilder(tr.iloc[1:], n).reindex(close.index)


def signed(v, decimals):
    return ("+" if v >= 0 else "\u2212") + f"{abs(v):.{decimals}f}"


def _pct(a, b):
    return float((a / b - 1) * 100)


# All thresholds live here: key, name, group, bullish, bearish, display text.
TABLE = [
    ("v200", "Price vs 200-day average", "L",
     lambda x: x > 2, lambda x: x < -2, lambda x: signed(x, 1) + " %"),
    ("cross", "50-day vs 200-day average", "L",
     lambda x: x > 0, lambda x: x < 0, lambda x: "Golden cross" if x > 0 else "Death cross"),
    ("mom", "12-month momentum", "L",
     lambda x: x > 10, lambda x: x < 0, lambda x: signed(x, 0) + " %"),
    ("pos52", "Position in 52-week range", "L",
     lambda x: x > 65, lambda x: x < 30, lambda x: f"{x:.0f} %"),
    ("rs", "Relative strength vs index, 6 mo", "LS",
     lambda x: x > 3, lambda x: x < -3, lambda x: signed(x, 1) + " pp"),
    ("v20", "Price vs 20-day average", "S",
     lambda x: x > 0.5, lambda x: x < -0.5, lambda x: signed(x, 1) + " %"),
    ("rsi", "RSI, 14 days", "S",
     lambda x: 50 <= round(x) <= 70, lambda x: round(x) < 42 or round(x) > 76, lambda x: f"{x:.0f}"),
    ("macd", "MACD histogram", "S",  # x = (histogram, change over the lookback)
     lambda x: x[0] > 0 and x[1] > 0, lambda x: x[0] < 0 and x[1] <= 0,
     lambda x: ("Above" if x[0] >= 0 else "Below") + " zero, " + ("rising" if x[1] > 0 else "falling")),
    ("pctb", "Bollinger %B", "S",
     lambda x: 55 < x < 100, lambda x: x < 25, lambda x: f"{x:.0f} %"),
    ("stoch", "Stochastic %K, 14 days", "S",
     lambda x: 55 < x < 90, lambda x: x < 25, lambda x: f"{x:.0f}"),
    ("atr", "Volatility, ATR as % of price", "LS",
     lambda x: x < 1.6, lambda x: x > 2.8, lambda x: f"{x:.1f} %"),
]
POINTS = {"Bullish": 100, "Neutral": 50, "Bearish": 0}


def clean(df):
    return df.dropna(subset=["high", "low", "close"])


def compute(df, index_close):
    """Readings, chart scores and raw values as of the last row of df; None if too little history.

    The index is only read on or before each stock date, so a truncated df gives as-of values.
    """
    df = clean(df)
    if len(df) < MIN_BARS:
        return None
    high, low, c = df["high"], df["low"], df["close"]
    last = c.iloc[-1]
    s20, s50, s200 = (c.iloc[-n:].mean() for n in (20, 50, 200))
    year = c.iloc[-YEAR:]
    lo52, hi52 = year.min(), year.max()
    up, lower = (s.iloc[-1] for s in bollinger(c))
    hist = macd_hist(c)
    idx = index_close.dropna().reindex(df.index, method="ffill")
    rs = (last / c.iloc[-1 - HALF_YEAR] - idx.iloc[-1] / idx.iloc[-1 - HALF_YEAR]) * 100

    x = {
        "v200": _pct(last, s200),
        "cross": float(s50 - s200),
        "mom": _pct(last, c.iloc[-1 - YEAR]),
        "pos52": float((last - lo52) / (hi52 - lo52) * 100) if hi52 > lo52 else 50.0,
        "rs": float(rs),
        "v20": _pct(last, s20),
        "rsi": float(rsi(c).iloc[-1]),
        "macd": (float(hist.iloc[-1]), float(hist.iloc[-1] - hist.iloc[-1 - MACD_RISE_LOOKBACK])),
        "pctb": float((last - lower) / (up - lower) * 100) if up > lower else 50.0,
        "stoch": float(stochastic(high, low, c).iloc[-1]),
        "atr": float(atr(high, low, c).iloc[-1] / last * 100),
    }

    indicators = []
    for key, name, group, bull, bear, text in TABLE:
        v = x[key]
        if key != "macd" and pd.isna(v):  # e.g. index history too short
            indicators.append({"name": name, "value": "n/a", "reading": "Neutral", "group": group})
            continue
        reading = "Bullish" if bull(v) else "Bearish" if bear(v) else "Neutral"
        indicators.append({"name": name, "value": text(v), "reading": reading, "group": group})

    def mean(group):
        pts = [POINTS[i["reading"]] for i in indicators if group in i["group"]]
        return sum(pts) / len(pts)

    # "" is in every group string, so mean("") is all eleven
    chart = {book: int(0.7 * mean(g) + 0.3 * mean("") + 0.5) for book, g in (("core", "L"), ("sat", "S"))}
    return {
        "chart": chart,
        "indicators": indicators,
        "close": float(last),
        "v20": x["v20"], "v50": _pct(last, s50), "v200": x["v200"], "mom": x["mom"],
        "rsi": int(x["rsi"] + 0.5), "atr": x["atr"],
        "hi52gap": _pct(hi52, last),
    }
