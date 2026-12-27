import json

import numpy as np
import pandas as pd
import pytest

from monitor import factors, indicators as ind


def test_rsi_wilder_hand_computed():
    # changes +1 +1 -1 +1 +1; seed (n=3): gain 2/3, loss 1/3, then Wilder
    r = ind.rsi(pd.Series([10, 11, 12, 11, 12, 13]), n=3)
    assert r[:3].isna().all()
    assert r[3:].tolist() == pytest.approx([100 * 2 / 3, 100 * 7 / 9, 100 * 23 / 27])


def test_macd_hist_hand_computed():
    # EMA2: 1, 5/3, 23/9, 95/27; EMA3: 1, 3/2, 9/4, 25/8; signal EMA2 of the difference
    h = ind.macd_hist(pd.Series([1.0, 2, 3, 4]), fast=2, slow=3, signal=2)
    assert h.tolist() == pytest.approx([0, 1 / 18, 7 / 108, 33 / 648])


def test_bollinger_hand_computed():
    # window 2,3,5: mean 10/3, population variance 14/9
    up, lo = ind.bollinger(pd.Series([1.0, 2, 3, 5]), n=3)
    sd = 14**0.5 / 3
    assert up.iloc[-1] == pytest.approx(10 / 3 + 2 * sd)
    assert lo.iloc[-1] == pytest.approx(10 / 3 - 2 * sd)


def test_true_atr_uses_gaps():
    # true ranges: 4 (gap up from 10 to high 14), 2
    a = ind.atr(pd.Series([11.0, 14, 14]), pd.Series([9.0, 13, 12]), pd.Series([10.0, 13, 13]), n=2)
    assert a.iloc[-1] == pytest.approx(3)


def frame(close):
    i = pd.bdate_range("2023-01-02", periods=len(close))
    c = pd.Series(close, index=i, dtype=float)
    return pd.DataFrame({"open": c, "high": c * 1.005, "low": c * 0.995, "close": c, "volume": 1.0})


def walk(n=420, seed=1):
    return frame(100 * np.cumprod(1 + np.random.default_rng(seed).normal(0.0005, 0.015, n)))


def test_uptrend_scores_and_short_history():
    df = frame(100 * 1.002 ** np.arange(300))
    out = factors.stock(df, pd.Series(100.0, index=df.index))
    by_name = {i["name"]: i["reading"] for i in out["indicators"]}
    assert len(by_name) == 11
    assert by_name["Price vs 200-day average"] == "Bullish"
    assert by_name["RSI, 14 days"] == "Bearish"  # only gains: overbought
    assert out["chart"]["core"] > out["chart"]["sat"]
    assert "Overbought, RSI 100" in out["flags"]
    assert factors.stock(df.iloc[:ind.MIN_BARS - 1], df["close"]) is None


def test_no_look_ahead():
    df, index = walk(), walk(seed=2)["close"]
    cut = df.index[320]
    changed = df.copy()
    changed.loc[changed.index > cut] *= 3
    index2 = index.copy()
    index2[index2.index > cut] *= 0.2
    assert factors.stock(df.loc[:cut], index) == factors.stock(changed.loc[:cut], index2)


def test_series_and_stock_are_json_without_nan():
    df = walk(230)
    s = factors.series(df)
    assert {len(v) for v in s.values()} == {180}
    assert s["sma200"][0] is None and s["sma200"][-1] is not None
    json.dumps(s, allow_nan=False)
    df = walk()
    df.iloc[100, df.columns.get_loc("close")] = np.nan  # gap in the download
    json.dumps(factors.stock(df, df["close"].iloc[-50:]), allow_nan=False)  # index too short for RS
