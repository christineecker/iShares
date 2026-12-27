"""One daily run on fake data in a temp DB; no network."""

import json
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from monitor import claude, db, fundamentals, macro, news, prices, run, universe

MEMBERS = pd.DataFrame([("AAA", "Alpha", "US", "Energy"), ("BBB.DE", "Beta", "EU", "Autos"),
                        ("NEW", "Too new", "US", "Energy")], columns=universe.COLUMNS)


def fake_prices(n, drift, seed=1, end="2026-12-24"):
    close = 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(drift, 0.01, n)))
    return pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
                         "volume": 1e6}, index=pd.bdate_range(end=end, periods=n))


@pytest.fixture
def con(tmp_path, monkeypatch):
    con = db.connect(tmp_path / "cache.db")
    for i, (ticker, n) in enumerate([("AAA", 600), ("BBB.DE", 600), ("NEW", 50), ("^GSPC", 600),
                                     ("^STOXX", 600)]):
        db.put_prices(con, ticker, fake_prices(n, 0.001, i))
    monkeypatch.setattr(universe, "load", lambda con, stale: MEMBERS)
    monkeypatch.setattr(prices, "update", lambda con, tickers, stale: [])
    monkeypatch.setattr(fundamentals, "update", lambda con, members, stale: [])
    monkeypatch.setattr(macro, "update", lambda con, stale, today=None: stale.append("macro:VIXCLS"))

    def no_claude(*a, **k):
        raise FileNotFoundError("claude")

    monkeypatch.setattr(claude, "ask", no_claude)
    monkeypatch.setattr(news, "fetch", lambda stale, today: [])
    return con


def go(con, tmp_path):
    code = run.run(con, web=tmp_path / "web", history=tmp_path / "history")
    text = (tmp_path / "web" / "latest.json").read_text()
    assert "NaN" not in text and "Infinity" not in text
    return code, json.loads(text)


def test_run_writes_files_and_changes(con, tmp_path, monkeypatch):
    code, out = go(con, tmp_path)
    assert code == 0
    assert [s["ticker"] for s in out["stocks"]] == ["AAA", "BBB.DE"]  # NEW has too little history
    assert out["stocks"][0]["fund"] == 50 and out["stocks"][0]["category"] == "Quality"
    assert out["sample"] == ["macro", "politics", "fundamentals"]
    assert {"macro:VIXCLS", "news", "thesis"} <= set(out["stale"])
    assert out["changes"] == [] and out["as_of"] == "2026-12-24"
    assert (tmp_path / "web" / "series" / "BBB.DE.json").exists()
    assert json.loads((tmp_path / "web" / "backtest.json").read_text())["months"]
    assert len(list((tmp_path / "history").glob("*.json"))) == 1

    # second run: a crash in one module reuses the previous value, and changes are listed
    prev = json.loads((tmp_path / "web" / "latest.json").read_text())
    prev["stocks"][0]["v200"] = -1
    prev["tilts"]["politics"] = {"US": {"Energy": {"tilt": 2, "reason": "x"}}}
    prev["events"] = [{"title": "Old", "keys": ["US|Energy"], "direction": 2, "confidence": "low",
                       "sources": ["https://a"]}]
    (tmp_path / "web" / "latest.json").write_text(json.dumps(prev))

    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(macro, "run", boom)
    monkeypatch.setattr(news, "run", lambda con, stale: {"events": [
        {"title": "Tariffs", "keys": ["US|Energy"], "direction": -1, "confidence": "high",
         "sources": ["https://b"]}], "tilts": news.tilts([])})
    code, out = go(con, tmp_path)
    assert code == 1 and "macro" in out["stale"]
    assert out["regime"] == prev["regime"]
    text = "\n".join(out["changes"])
    assert "US Energy: politics tilt fell from +2 to 0." in text
    assert "New event (headwind): Tariffs" in text
    assert "Alpha (AAA) rose back above its 200-day average." in text


def test_nothing_written_without_prices(tmp_path, con):
    con.execute("DELETE FROM prices")
    assert run.run(con, web=tmp_path / "web", history=tmp_path / "history") == 1
    assert not (tmp_path / "web" / "latest.json").exists()


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_verdict_matches_app_js():
    rng = np.random.default_rng(0)
    cases = []
    for _ in range(3000):
        v = [int(x) for x in rng.integers(0, 101, 3)]
        tilt = [int(x) for x in rng.integers(-2, 3, 2)]
        stock = {"region": "US", "sector": "Energy", "chart": {"core": v[0], "sat": v[0]},
                 "fund": v[1], "inc": None if v[2] < 10 else v[2]}
        tilts = {k: {"US": {"Energy": {"tilt": t}}} for k, t in zip(("macro", "politics"), tilt)}
        cases.append((stock, ["core", "sat"][v[1] % 2], tilts))
    js = """const {scoreStock, shares} = require(process.argv[1]);
    const W = {core: [25, 25, 15, 25, 10], sat: [50, 20, 15, 10, 5]};
    const cases = JSON.parse(require('fs').readFileSync(0));
    console.log(JSON.stringify(cases.map(([s, b, t]) => { const x = scoreStock(s, b, shares(W[b]), t); return [x.score, x.verdict[1]]; })));"""
    out = subprocess.run(["node", "-e", js, str(db.ROOT / "web" / "app.js")], input=json.dumps(cases),
                         capture_output=True, text=True, check=True).stdout
    assert [list(run.verdict(*c)) for c in cases] == json.loads(out)
