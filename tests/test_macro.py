import pytest
import requests

from monitor import db, macro

# Rounded real history around three known episodes, keyed by observation date.
HISTORY = {
    # 2019: Fed and ECB cutting. 2022: fast hiking into weak growth. 2024: cutting.
    "DFEDTARU": {"2019-07-01": 2.5, "2019-08-01": 2.25, "2019-09-19": 2.0,
                 "2022-07-01": 1.75, "2022-07-28": 2.5, "2022-09-22": 3.25,
                 "2024-09-01": 5.5, "2024-09-19": 5.0, "2024-11-08": 4.75},
    "ECB_DFR": {"2019-07-01": -0.4, "2019-09-18": -0.5,
                "2022-07-01": -0.5, "2022-07-27": 0.0, "2022-09-14": 0.75,
                "2024-09-01": 3.75, "2024-09-18": 3.5, "2024-10-23": 3.25},
    "GACDFSA066MSFRBPHI": {"2019-07-01": 21.8, "2019-08-01": 16.8, "2019-09-01": 12.0,
                           "2022-07-01": -12.3, "2022-08-01": 6.2, "2022-09-01": -9.9,
                           "2022-10-01": 500.0},  # released 20 Oct: must not be seen on the 15th
    "ESI": {"2019-07-01": 102.7, "2019-08-01": 103.1, "2019-09-01": 101.7,
            "2022-07-01": 98.9, "2022-08-01": 97.3, "2022-09-01": 93.7,
            "2024-08-01": 96.9, "2024-09-01": 96.3, "2024-10-01": 95.7},
}


@pytest.fixture
def con(tmp_path):
    con = db.connect(tmp_path / "c.db")
    for sid, data in HISTORY.items():
        db.put(con, "macro", sid, "history", data)
    return con


@pytest.mark.parametrize("date,region,policy,growth", [
    ("2019-10-15", "US", "falling", "strong"),
    ("2019-10-15", "EU", "falling", "strong"),
    ("2022-10-15", "US", "rising", "weak"),
    ("2022-10-15", "EU", "rising", "weak"),
    ("2024-12-15", "EU", "falling", "weak"),
])
def test_known_dates(con, date, region, policy, growth):
    state = macro._state(macro._load(con), region, macro.pd.Timestamp(date))
    assert state[:2] == (policy, growth)


def test_tilts_at(con):
    t = macro.tilts_at(con, "2022-10-15")
    assert t["US"]["Real estate"] == -2 and t["EU"]["Autos"] == -2  # gated in 2022
    assert t["EU"]["Consumer staples"] == 1
    assert set(macro.tilts_at(con, "1990-01-01")["US"].values()) == {0}  # nothing known yet


def test_table():
    universe = pytest.importorskip("monitor.universe")
    assert set(macro.TILTS) == set(universe.SECTORS)
    for row, _ in macro.TILTS.values():
        assert len(row) == len(macro.REGIMES) and all(-2 <= t <= 2 for t in row)


def test_failed_download_keeps_cache(con, monkeypatch):
    def fail(sid):
        raise requests.ConnectionError

    monkeypatch.setattr(macro, "fetch", fail)
    stale = []
    out = macro.run(con, stale, today="2022-10-15")
    assert len(stale) == len(macro.SERIES)
    assert out["regime"]["name"] == "Slowdown, policy tightening"
    assert out["tilts"]["US"]["Autos"]["tilt"] == -2
