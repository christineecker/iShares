import pandas as pd

from monitor import db, prices, universe


def test_yahoo_mapping():
    for bbg, want in [("RR/ LN", "RR.L"), ("BT/A LN", "BT-A.L"), ("VOLVB SS", "VOLV-B.ST"),
                      ("ABBN SE", "ABBN.SW"), ("RILBA DC", "RILBA.CO"), ("SXOH7", None)]:
        assert universe.yahoo(bbg) == want


def test_parse_holdings():
    def row(type_, bbg, name, sector="Industrials"):
        return {"compositionCharacteristics": {"type": type_, "bbg": bbg, "name": name, "sector": sector}}

    df = universe.parse_holdings([
        row("EQUITY_ORDINARY", "RHM GY", "RHEINMETALL"),
        row("PREFERENCE_SHARES", "VOW3 GY", "VW", "Consumer Discretionary"),
        row("EQUITY_ORDINARY", "AIRB FP", "AIR LIQUIDE PRIME FIDELITE", "Materials"),
        row("CASH", None, None, None),
    ])
    assert list(df.ticker) == ["RHM.DE", "VOW3.DE"]
    assert list(df.sector) == ["Defence", "Autos"]


def test_load_keeps_cache_when_a_source_fails(tmp_path, monkeypatch):
    con = db.connect(tmp_path / "c.db")
    db.put(con, "universe", "EU", "2000-01-01",
           [{"ticker": "SAP.DE", "name": "SAP", "region": "EU", "sector": "Information technology"}])

    def boom():
        raise OSError("down")

    monkeypatch.setattr(universe, "sp500", boom)
    monkeypatch.setattr(universe, "stoxx600", boom)
    stale = []
    assert list(universe.load(con, stale).ticker) == ["SAP.DE"]
    assert stale == ["universe US", "universe EU"]


def test_readjusted():
    idx = pd.date_range("2026-01-01", periods=4)
    cached = pd.DataFrame({"close": [10.0, 11, 12, 13]}, idx)
    assert not prices.readjusted(cached, pd.DataFrame({"close": [11.0, 12, 99]}, idx[1:]))
    assert prices.readjusted(cached, pd.DataFrame({"close": [5.5, 6, 6.5]}, idx[1:]))  # split
    assert prices.readjusted(cached, pd.DataFrame({"close": [13.0]}, idx[3:]))  # no settled overlap


def test_fix_pence():
    df = pd.DataFrame({c: [300.0, 3.0, 3.0, 303.0] for c in ["open", "high", "low", "close"]},
                      pd.date_range("2026-01-01", periods=4))
    assert list(prices.fix_pence(df).close) == [300, 300, 300, 303]
