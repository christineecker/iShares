"""SQLite cache shared by all data sources."""

import json
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "cache.db"
WEB_DATA = ROOT / "web" / "data"
COLS = ["open", "high", "low", "close", "volume"]


def connect(path=None):
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.execute(
        "CREATE TABLE IF NOT EXISTS prices(ticker TEXT, date TEXT, open REAL, high REAL,"
        " low REAL, close REAL, volume REAL, PRIMARY KEY(ticker, date))"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS kv(source TEXT, series TEXT, date TEXT, value TEXT,"
        " PRIMARY KEY(source, series, date))"
    )
    return con


def put_prices(con, ticker, df):
    """df: DatetimeIndex, columns open/high/low/close/volume (adjusted)."""
    rows = [(ticker, d.strftime("%Y-%m-%d"), *map(float, v))
            for d, v in zip(df.index, df[COLS].itertuples(index=False))]
    with con:
        con.executemany("INSERT OR REPLACE INTO prices VALUES(?,?,?,?,?,?,?)", rows)


def get_prices(con, ticker):
    df = pd.read_sql("SELECT date,open,high,low,close,volume FROM prices WHERE ticker=? ORDER BY date",
                     con, params=(ticker,), parse_dates=["date"])
    return df.set_index("date")


def put(con, source, series, date, value):
    """value: anything JSON-serialisable."""
    with con:
        con.execute("INSERT OR REPLACE INTO kv VALUES(?,?,?,?)",
                    (source, series, str(date), json.dumps(value)))


def get_all(con, source, series):
    """[(date, value)] oldest first."""
    rows = con.execute("SELECT date,value FROM kv WHERE source=? AND series=? ORDER BY date",
                       (source, series))
    return [(d, json.loads(v)) for d, v in rows]


def get_last(con, source, series):
    """(date, value) of the newest entry, or None."""
    rows = get_all(con, source, series)
    return rows[-1] if rows else None
