"""Macro regime and sector tilts from fixed, written rules.

Growth pulse (PMI is licensed, so free substitutes):
- US: Philadelphia Fed Manufacturing Business Outlook, current general activity,
  seasonally adjusted diffusion index (FRED `GACDFSA066MSFRBPHI`), neutral 0.
- Europe: Eurostat Economic Sentiment Indicator, EU27, seasonally adjusted
  (`ei_bssi_m_r2`, `BS-ESI-I`), neutral 100.

Each region gets its own regime from two things: the direction of its policy rate
over three months and whether the 3-month average growth pulse is below neutral.
"""

import io

import pandas as pd
import requests

from monitor import db

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
ECB = "https://data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.DFR.LEV?format=csvdata"
ESI = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/ei_bssi_m_r2"
       "?format=JSON&indic=BS-ESI-I&geo=EU27_2020&s_adj=SA")

# series: (publication lag in days after the observation date, max age before stale)
# ponytail: latest vintage, so revisions of CPI / growth leak into the past; use ALFRED if it matters.
SERIES = {
    "DFEDTARU": (1, 10),
    "ECB_DFR": (0, 10),
    "GACDFSA066MSFRBPHI": (21, 80),  # released third Thursday of the same month
    "ESI": (40, 80),                 # released end of month, early January for December
    "CPIAUCSL": (45, 80),            # released mid following month
    "T10Y2Y": (1, 10),
    "VIXCLS": (1, 10),
}

# region: (policy series, growth series, neutral level)
REGIONS = {"US": ("DFEDTARU", "GACDFSA066MSFRBPHI", 0), "EU": ("ECB_DFR", "ESI", 100)}

# (policy rate over 3 months, growth pulse) -> regime name; order = tilt columns below
REGIMES = {
    ("falling", "weak"): "Late cycle, policy easing",
    ("falling", "strong"): "Recovery, policy easing",
    ("flat", "weak"): "Slowdown, policy on hold",
    ("flat", "strong"): "Expansion, policy on hold",
    ("rising", "weak"): "Slowdown, policy tightening",
    ("rising", "strong"): "Expansion, policy tightening",
}

# The rules. Columns follow REGIMES; -2 gates the sector out.
#                           fall  fall  flat  flat  rise  rise
#                           weak  strg  weak  strg  weak  strg
TILTS = {
    "Energy":                 ((-1,   0,   -1,    1,    0,    2), "follows oil demand and inflation"),
    "Materials":              ((-1,   1,   -1,    1,   -1,    1), "cyclical, needs industrial demand"),
    "Industrials":            ((-1,   1,   -1,    1,   -1,    1), "cyclical, needs orders and capital spending"),
    "Defence":                (( 1,   0,    1,    0,    1,    0), "government budgets, little tied to the cycle"),
    "Consumer discretionary": ((-1,   2,   -1,    1,   -2,   -1), "optional spending, sensitive to growth and rates"),
    "Autos":                  ((-2,   1,   -1,    0,   -2,   -1), "big financed purchases, very cyclical"),
    "Consumer staples":       (( 2,  -1,    1,   -1,    1,    0), "steady demand, favoured when growth is weak"),
    "Health care":            (( 2,   0,    1,    0,    1,    0), "steady demand, favoured when growth is weak"),
    "Financials":             ((-1,   0,   -1,    1,    0,    2), "earns more with higher rates and healthy credit"),
    "Information technology": (( 0,   2,    0,    1,   -1,    0), "long-duration growth, helped by falling rates"),
    "Communication services": (( 0,   1,    0,    0,    0,    0), "mix of steady telecom and growth media"),
    "Utilities":              (( 2,   0,    1,   -1,   -1,   -1), "steady and debt-heavy, likes falling rates"),
    "Real estate":            (( 1,   1,    0,    0,   -2,   -1), "debt-financed, very sensitive to rates"),
}


def _get(url):
    r = requests.get(url, timeout=60)  # default UA: FRED stalls unknown agent strings
    r.raise_for_status()
    return r


def fetch(sid):
    """{iso date: float} for one series, full history."""
    if sid == "ESI":
        j = _get(ESI).json()
        times = j["dimension"]["time"]["category"]["index"]  # other dimensions have size 1
        return {f"{t}-01": j["value"][str(i)] for t, i in times.items() if str(i) in j["value"]}
    if sid == "ECB_DFR":
        df = pd.read_csv(io.StringIO(_get(ECB).text), usecols=["TIME_PERIOD", "OBS_VALUE"])
    else:
        df = pd.read_csv(io.StringIO(_get(FRED + sid).text))
    s = pd.to_numeric(df.iloc[:, 1], errors="coerce")
    return {d: float(v) for d, v in zip(df.iloc[:, 0], s) if pd.notna(v)}


def update(con, stale, today=None):
    today = pd.Timestamp(today or pd.Timestamp.today()).normalize()
    for sid, (_, max_age) in SERIES.items():
        try:
            data = fetch(sid)
            if not data:
                raise ValueError("empty series")
            db.put(con, "macro", sid, "history", data)
        except (requests.RequestException, ValueError, KeyError, IndexError):
            stale.append(f"macro:{sid}")
            continue
        if (today - pd.Timestamp(max(data))).days > max_age:
            stale.append(f"macro:{sid}")


def _load(con):
    """{sid: Series indexed by the date each value became known}."""
    out = {}
    for sid, (lag, _) in SERIES.items():
        row = db.get_last(con, "macro", sid)
        s = pd.Series(row[1] if row else {}, dtype=float)
        s.index = pd.to_datetime(s.index) + pd.Timedelta(days=lag)
        out[sid] = s.sort_index()
    return out


def _state(data, region, date):
    """(policy, growth, rate, rate change, growth average) on date, or None without data."""
    policy_id, growth_id, neutral = REGIONS[region]
    rate, pulse = data[policy_id][:date], data[growth_id][:date]
    before = rate[:date - pd.Timedelta(days=91)]
    if before.empty or len(pulse) < 3:
        return None
    change = round(rate.iloc[-1] - before.iloc[-1], 2)
    avg = pulse.iloc[-3:].mean()
    policy = "falling" if change < 0 else "rising" if change > 0 else "flat"
    return policy, "weak" if avg < neutral else "strong", rate.iloc[-1], change, avg


def _tilts(state):
    """{sector: (tilt, reason)}"""
    if state is None:
        return {s: (0, "No macro data") for s in TILTS}
    key = state[:2]
    col = list(REGIMES).index(key)
    return {s: (row[col], f"{REGIMES[key]}: {why}") for s, (row, why) in TILTS.items()}


def tilts_at(con, date):
    data, date = _load(con), pd.Timestamp(date)
    return {r: {s: t for s, (t, _) in _tilts(_state(data, r, date)).items()} for r in REGIONS}


def _tiles(data, states, date):
    tiles = []
    for region, label in (("US", "Fed funds, upper"), ("EU", "ECB deposit rate")):
        if st := states[region]:
            tiles.append({"label": label, "value": f"{st[2]:.2f} %",
                          "note": f"{st[3]:+.2f} pp in 3 months"})
    for region, label, neutral in (("US", "Philly Fed activity", 0), ("EU", "EU economic sentiment", 100)):
        if st := states[region]:
            tiles.append({"label": label, "value": f"{st[4]:.1f}",
                          "note": f"3-month average, {st[1]} (neutral {neutral})"})
    cpi = data["CPIAUCSL"][:date]
    if len(cpi) > 12:
        lag = pd.Timedelta(days=SERIES["CPIAUCSL"][0])
        month = cpi.index[-1] - lag
        year_ago = cpi.asof(month - pd.DateOffset(years=1) + lag)
        tiles.append({"label": "US inflation", "value": f"{(cpi.iloc[-1] / year_ago - 1) * 100:.1f} %",
                      "note": f"CPI, year to {month:%b %Y}"})
    curve = data["T10Y2Y"][:date]
    if len(curve):
        tiles.append({"label": "US 10y minus 2y", "value": f"{curve.iloc[-1]:+.2f} pp",
                      "note": "Inverted curve" if curve.iloc[-1] < 0 else "Normal slope"})
    vix = data["VIXCLS"][:date]
    if len(vix):
        v = vix.iloc[-1]
        tiles.append({"label": "VIX", "value": f"{v:.1f}",
                      "note": "Calm" if v < 15 else "Stressed" if v > 25 else "Normal"})
    return tiles


def run(con, stale, today=None):
    today = pd.Timestamp(today or pd.Timestamp.today()).normalize()
    update(con, stale, today)
    data = _load(con)
    states = {r: _state(data, r, today) for r in REGIONS}
    names = {r: REGIMES[st[:2]] if st else "No data" for r, st in states.items()}
    words = []
    for r, label, rate, pulse in (("US", "US", "Fed", "Philly Fed index"),
                                  ("EU", "Europe", "ECB", "EU sentiment")):
        if st := states[r]:
            move = {"falling": "has been cutting", "rising": "has been raising", "flat": "has held"}[st[0]]
            side = "below" if st[1] == "weak" else "at or above"
            words.append(f"{label}: the {rate} {move} rates over three months and the {pulse} "
                         f"is {side} neutral ({names[r].lower()}).")
        else:
            words.append(f"{label}: not enough macro data.")
    name = names["US"] if names["US"] == names["EU"] else f"US: {names['US']} · Europe: {names['EU']}"
    return {
        "regime": {"name": name, "description": " ".join(words), "tiles": _tiles(data, states, today)},
        "tilts": {r: {s: {"tilt": t, "reason": why} for s, (t, why) in _tilts(st).items()}
                  for r, st in states.items()},
    }
