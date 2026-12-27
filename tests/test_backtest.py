"""Backtest on fake data in a temp DB."""

import numpy as np
import pandas as pd
import pytest

from monitor import backtest, db, universe
from test_run import fake_prices

MEMBERS = pd.DataFrame([("AAA", "Alpha", "US", "Energy")], columns=universe.COLUMNS)


def build(path, cut=None):
    con = db.connect(path)
    for i, ticker in enumerate(["AAA", "^GSPC", "^STOXX"]):
        df = fake_prices(600, 0.001, i)
        db.put_prices(con, ticker, df[:cut])
    return con


def test_months_returns_and_no_look_ahead(tmp_path):
    con = build(tmp_path / "a.db")
    out = backtest.run(con, MEMBERS)
    months, s = out["months"], out["stocks"][0]
    # 600 bars from 2024-09: warm-up ends late 2025, the running month and the one before have no fwd
    assert months[-1] == "2026-10" and len(months) >= 12
    arrays = [s["chart"]["core"], s["chart"]["sat"], s["macro"], s["fund"], s["inc"], s["fwd"],
              out["benchmark"]["US"], out["benchmark"]["EU"]]
    assert all(len(a) == len(months) for a in arrays)
    assert s["chart"]["core"][0] is not None and s["fund"][0] is None and s["macro"][0] == 50

    close = db.get_prices(con, "AAA")["close"]
    assert s["fwd"][-1] == pytest.approx(close[:"2026-11"].iloc[-1] / close[:"2026-10"].iloc[-1] - 1, abs=1e-5)

    # knowing nothing after mid-2026 gives the same scores for the months before (fresh cache)
    cut = backtest.run(build(tmp_path / "b.db", cut=-130), MEMBERS)
    n = len(cut["months"])
    assert 0 < n < len(months) and cut["months"] == months[:n]
    assert cut["stocks"][0]["chart"]["core"] == s["chart"]["core"][:n]
    assert cut["stocks"][0]["chart"]["sat"] == s["chart"]["sat"][:n]

    # second run comes from the cache and agrees
    assert backtest.run(con, MEMBERS) == out


def test_empty_db(tmp_path):
    assert backtest.run(db.connect(tmp_path / "e.db"), MEMBERS)["months"] == []


def test_window_matches_full_history():
    from monitor import indicators
    df, idx = fake_prices(1500, 0.0003, 7), fake_prices(1500, 0.0003, 8)["close"]
    full, part = indicators.compute(df, idx), indicators.compute(df.iloc[-backtest.WINDOW:], idx)
    assert part["chart"] == full["chart"] and np.isclose(part["rsi"], full["rsi"])
