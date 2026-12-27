import numpy as np
import pandas as pd

from monitor import db, fundamentals


def test_income_score():
    assert fundamentals.income_score(0, np.nan) == 10
    assert fundamentals.income_score(3, 50) == 66
    assert fundamentals.income_score(3, 90) == 36
    assert fundamentals.income_score(9, 40) == 100
    assert np.isnan(fundamentals.income_score(np.nan, 40))


def test_load(tmp_path):
    con = db.connect(tmp_path / "c.db")
    uni = pd.DataFrame({"ticker": ["GOOD", "BAD", "NONE"], "sector": ["Energy"] * 3})
    base = {"currency": "USD", "fx": 1, "totalCash": 0, "ebitda": 10}
    db.put(con, "fundamentals", "GOOD", "2026-01-01", base | {
        "returnOnEquity": 0.3, "totalDebt": 10, "trailingPE": 10, "marketCap": 50e9,
        "revenue": [["2022-12-31", 100], ["2025-12-31", 200]]})
    db.put(con, "fundamentals", "BAD", "2026-01-01", base | {
        "returnOnEquity": -0.1, "totalDebt": 90, "trailingEps": -1, "currentPrice": 10,
        "marketCap": 1e9, "dividendYield": 5.0, "payoutRatio": 0,
        "revenue": [["2022-12-31", 200], ["2025-12-31", 100]]})
    df = fundamentals.load(con, uni)
    assert df.fund["GOOD"] == 100 and df.fund["BAD"] == 50
    assert df["size"]["GOOD"] == "Large" and df["size"]["BAD"] == "Small"
    assert df.inc["GOOD"] == 10 and df.inc["BAD"] == 100
    assert np.isnan(df.pe["BAD"]) and np.isnan(df.payout["BAD"])
    assert df.loc["NONE", ["yld", "fund", "inc", "mcap"]].isna().all()


def test_inputs_pence():
    x = fundamentals.inputs({"currency": "GBp", "trailingEps": -1, "currentPrice": 1000})
    assert x["earnings_yield"] == -0.1
