"""One daily run: fetch, score, write web/data/*.json (`python -m monitor.run`).

A failing source or module never stops the run: the last good value is reused and
named in `stale`. Exit status 1 if nothing could be written or a module crashed.
"""

import json
import logging
import math
import os
import sys
from datetime import date, datetime

import pandas as pd

from monitor import backtest, db, factors, fundamentals, macro, news, prices, thesis, universe

log = logging.getLogger("monitor")

HISTORY = db.ROOT / "data" / "history"
BOOKS = (("core", "long-term"), ("sat", "short-term"))
VERDICTS = ["Gated out", "Avoid", "Watch", "Candidate", "Buy candidate"]  # worst to best
REGION = {"US": "US", "EU": "Europe"}
MAX_LINES = 10  # per kind of change
FUND_KEYS = ("yld", "payout", "pe", "size", "fund", "inc", "next_earnings", "ex_dividend")


# ---------- scoring, identical to scoreStock() in web/app.js ----------
def _num(v):
    return isinstance(v, (int, float)) and math.isfinite(v)


def _tilt(tilts, kind, region, sector):
    v = tilts.get(kind, {}).get(region, {}).get(sector, {}).get("tilt")
    return max(-2, min(2, math.floor(v + 0.5))) if _num(v) else 0


def verdict(stock, book, tilts):
    """(score, verdict) at the default weights."""
    mt = _tilt(tilts, "macro", stock["region"], stock["sector"])
    pt = _tilt(tilts, "politics", stock["region"], stock["sector"])
    vals = (stock["chart"].get(book), 50 + 20 * mt, 50 + 20 * pt, stock.get("fund"), stock.get("inc"))
    weights = thesis.WEIGHTS[book]
    total = 0.0
    for v, w in zip(vals, weights):  # plain addition as in JS; sum() rounds differently at .5
        total += (v if _num(v) else 50) * (w / sum(weights))
    score = math.floor(total + 0.5)
    if mt == -2:
        return score, "Gated out"
    return score, ("Buy candidate" if score >= 72 else "Candidate" if score >= 64
                   else "Watch" if score >= 52 else "Avoid")


def category(yld, pe):
    if _num(yld) and yld >= 3:
        return "Dividend"
    if _num(pe) and pe >= 30:
        return "Growth"
    if _num(pe) and pe < 15:
        return "Value"
    return "Quality"


# ---------- changes since the previous run ----------
def _signed(v):
    return f"+{v}" if v > 0 else f"\u2212{-v}" if v < 0 else "0"


def _cap(lines, what):
    return lines[:MAX_LINES] + ([f"\u2026and {len(lines) - MAX_LINES} more {what}."]
                                if len(lines) > MAX_LINES else [])


def changes(prev, latest):
    if not prev:
        return []
    out = []
    for kind in ("macro", "politics"):
        for region, label in REGION.items():
            for sector in universe.SECTORS:
                a, b = (_tilt(x.get("tilts", {}), kind, region, sector) for x in (prev, latest))
                if a != b:
                    gate = ", now gated" if kind == "macro" and b == -2 else ""
                    out.append(f"{label} {sector}: {kind} tilt {'rose' if b > a else 'fell'} "
                               f"from {_signed(a)} to {_signed(b)}{gate}.")

    old_events = prev.get("events", [])
    seen = {u for e in old_events for u in e["sources"]} | {e["title"] for e in old_events}
    out += _cap([f"New event ({'tailwind' if e['direction'] > 0 else 'headwind' if e['direction'] < 0 else 'neutral'}): "
                 f"{e['title']}" for e in latest["events"]
                 if e["title"] not in seen and not seen.intersection(e["sources"])], "new events")

    old = {s["ticker"]: s for s in prev.get("stocks", [])}
    pairs = [(old[s["ticker"]], s) for s in latest["stocks"] if s["ticker"] in old]
    # best names first, so the cap drops the least interesting ones
    pairs.sort(key=lambda p: -verdict(p[1], "core", latest["tilts"])[0])
    crossed = []
    for a, b in pairs:
        if _num(a.get("v200")) and _num(b.get("v200")) and (a["v200"] < 0) != (b["v200"] < 0):
            way = "fell below" if b["v200"] < 0 else "rose back above"
            crossed.append(f"{b['name']} ({b['ticker']}) {way} its 200-day average.")
    out += _cap(crossed, "200-day crossings")
    for book, label in BOOKS:
        moved = []
        for a, b in pairs:
            va, vb = verdict(a, book, prev.get("tilts", {}))[1], verdict(b, book, latest["tilts"])[1]
            if va != vb:
                way = "rose" if VERDICTS.index(vb) > VERDICTS.index(va) else "fell"
                moved.append((VERDICTS.index(vb), f"{b['name']} ({b['ticker']}) {way} from {va} "
                                                  f"to {vb}, {label} book."))
        moved.sort(key=lambda m: -m[0])
        out += _cap([text for _, text in moved], f"{label} verdict changes")
    return out


# ---------- files ----------
def clean(x):
    """Plain JSON types only; NaN and infinity become null."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if hasattr(x, "item"):  # numpy scalar
        x = x.item()
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(clean(obj), allow_nan=False, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    os.replace(tmp, path)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- the run ----------
def _stock(row, chart, fund):
    """One stocks[] entry. fund: a row of fundamentals.load as a dict."""
    fund = clean(fund)
    r = lambda k: None if fund.get(k) is None else round(fund[k], 2)
    score = lambda k: 50 if fund.get(k) is None else math.floor(fund[k] + 0.5)
    return {
        "ticker": row.ticker, "name": row.name, "region": row.region, "sector": row.sector,
        "size": fund.get("size"), "category": category(fund.get("yld"), fund.get("pe")),
        "yld": r("yld"), "payout": r("payout"), "pe": r("pe"),
        "next_earnings": fund.get("next_earnings"), "ex_dividend": fund.get("ex_dividend"),
        "fund": score("fund"), "inc": score("inc"), **chart, "thesis": None,
    }


def run(con, web=db.WEB_DATA, history=HISTORY, today=None):
    """Returns the process exit status."""
    today = today or date.today()
    stale, crashed = [], []
    prev = read_json(web / "latest.json") or {}

    def attempt(name, fn, fallback):
        try:
            return fn()
        except Exception:
            log.exception("%s failed", name)
            stale.append(name)
            crashed.append(name)
            return fallback

    members = attempt("universe", lambda: universe.load(con, stale), None)
    if members is None or members.empty:
        log.error("no universe: nothing written")
        return 1

    tickers = [*members["ticker"], *universe.INDEX.values()]
    attempt("prices", lambda: prices.update(con, tickers, stale), None)
    attempt("fundamentals", lambda: fundamentals.update(con, members, stale), None)
    fund = attempt("fundamentals", lambda: fundamentals.load(con, members).to_dict("index"), None)
    fund_sample = False
    if fund is None:  # reuse what the previous run showed
        fund = {s["ticker"]: {k: s.get(k) for k in FUND_KEYS} for s in prev.get("stocks", [])}
        fund_sample = not prev or "fundamentals" in prev.get("sample", [])

    index = {}
    for region, ticker in universe.INDEX.items():
        index[region] = attempt("prices", lambda: db.get_prices(con, ticker)["close"],
                                pd.Series(dtype=float, index=pd.DatetimeIndex([])))

    stocks, last_day, skipped, real = [], None, [], 0
    for row in members.itertuples(index=False):
        try:
            df = db.get_prices(con, row.ticker)
            chart = factors.stock(df, index[row.region])
            if chart is None or "/" in row.ticker:  # the ticker becomes a file name
                skipped.append(row.ticker)
                continue
            write_json(web / "series" / f"{row.ticker}.json", factors.series(df))
            stocks.append(_stock(row, chart, fund.get(row.ticker, {})))
            real += clean(fund.get(row.ticker, {})).get("fund") is not None
            last_day = max(df.index[-1], last_day or df.index[-1])
        except Exception:
            log.exception("%s skipped", row.ticker)
            skipped.append(row.ticker)
    if skipped:
        log.warning("%d of %d stocks without chart data: %s", len(skipped), len(members), " ".join(skipped))
    if not stocks:
        log.error("no stock has enough price history: nothing written")
        return 1
    fund_sample = fund_sample or real < len(stocks) / 2

    empty = {s: {} for s in universe.INDEX}
    mac = attempt("macro", lambda: macro.run(con, stale), None)
    macro_sample = False
    if mac is None:
        mac = {"regime": prev.get("regime") or {"name": "No data", "description": "", "tiles": []},
               "tilts": prev.get("tilts", {}).get("macro", empty)}
        macro_sample = not prev or "macro" in prev.get("sample", [])
    elif all(t.get("reason") == "No macro data" for r in mac["tilts"].values() for t in r.values()):
        macro_sample = True

    pol = attempt("news", lambda: news.run(con, stale), None)
    if pol is None:
        pol = {"events": prev.get("events", []), "tilts": prev.get("tilts", {}).get("politics", empty)}
        pol_sample = not prev or "politics" in prev.get("sample", [])
    else:
        pol_sample = db.get_last(con, "news", "events") is None  # never scored

    latest = {
        "as_of": last_day.strftime("%Y-%m-%d"),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "stale": stale,
        "sample": [name for name, on in (("macro", macro_sample), ("politics", pol_sample),
                                         ("fundamentals", fund_sample)) if on],
        "sectors": universe.SECTORS,
        "regime": mac["regime"],
        "events": pol["events"],
        "tilts": {"macro": mac["tilts"], "politics": pol["tilts"]},
        "changes": [],
        "stocks": stocks,
    }
    latest = clean(latest) | {"stale": stale}  # keep the same list so later failures show up

    texts = attempt("thesis", lambda: thesis.write(con, latest["stocks"], latest, stale), {})
    for s in latest["stocks"]:
        s["thesis"] = texts.get(s["ticker"])
    bt = attempt("backtest", lambda: backtest.run(con, members), None)
    if bt is not None:
        attempt("backtest", lambda: write_json(web / "backtest.json", bt), None)
    latest["changes"] = attempt("changes", lambda: changes(prev, latest), [])
    latest["stale"] = list(dict.fromkeys(stale))

    write_json(web / "latest.json", latest)
    write_json(history / f"{today}.json", latest)
    log.info("wrote %d stocks as of %s; stale: %s; sample: %s", len(stocks), latest["as_of"],
             latest["stale"] or "none", latest["sample"] or "none")
    return 1 if crashed else 0


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    con = db.connect()
    try:
        return run(con)
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
