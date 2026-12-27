"""Index constituents: S&P 500 (Wikipedia) and STOXX 600 (Amundi ETF holdings).

The STOXX 600 list is the daily composition of the Amundi Core STOXX Europe 600
UCITS ETF, the JSON the fund's own web page loads. Amundi's legal notice allows
downloads for personal use only; do not republish the list. (iShares' CSV link
returned 404 and DWS's robots.txt disallows its export.)
"""

import io
import re
from datetime import date, timedelta

import pandas as pd
import requests

from monitor import db

SECTORS = [
    "Energy", "Materials", "Industrials", "Defence", "Consumer discretionary", "Autos",
    "Consumer staples", "Health care", "Financials", "Information technology",
    "Communication services", "Utilities", "Real estate",
]
INDEX = {"US": "^GSPC", "EU": "^STOXX"}
COLUMNS = ["ticker", "name", "region", "sector"]
UA = {"User-Agent": "Mozilla/5.0 (compatible; monitor/0.1)"}

SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
AMUNDI_URL = "https://www.amundietf.de/mapi/ProductAPI/getProductsData"
AMUNDI_ISIN = "LU0908500753"

# --- ticker mapping: Bloomberg "SYMBOL EXCHANGE" -> Yahoo symbol ---
SUFFIX = {
    "LN": ".L", "FP": ".PA", "GY": ".DE", "SE": ".SW", "SS": ".ST", "IM": ".MI", "NA": ".AS",
    "SM": ".MC", "DC": ".CO", "NO": ".OL", "FH": ".HE", "PW": ".WA", "BB": ".BR", "GA": ".AT",
    "AV": ".VI", "ID": ".IR", "PL": ".LS",
}
# Symbols that the generic rules get wrong. Nordic share classes are listed here because
# a trailing A/B/C is not reliably a class letter (ABB, SEB, RILBA ...).
OVERRIDE = {
    **{f"{s} SS": f"{s[:-1]}-{s[-1]}.ST" for s in
       "ADDTB ASSAB ATCOA BALDB BEIJB EPIA ERICB ESSITYB GETIB HEXAB HMB HOLMB INDUC INVEB LAGRB "
       "LATOB LIFCOB LUNDB NIBEB SAABB SAGAB SCAB SEBA SECTB SECUB SHBA SKAB SKFB SSABB SWECB SWEDA "
       "TEL2B TRELB VOLVB".split()},
    **{f"{s} DC": f"{s[:-1]}-{s[-1]}.CO" for s in
       "ALKB CARLB COLOB MAERSKB NOVOB NSISB ROCKB".split()},
    "OCTVSDB SS": "OCTV-SDB.ST",
    "NDA FH": "NDA-FI.HE",
    "AIBG ID": "A5G.IR", "KYGA ID": "KRZ.IR", "GLB ID": "GL9.IR",
}
# GICS has no sub-industry in the ETF file, so Defence and Autos are listed by name for Europe.
EU_DEFENCE = set("RHM.DE HAG.DE R3NK.DE TKMS.DE MTX.DE BA.L BAB.L QQ.L RR.L MRO.L LDO.MI HO.PA "
                 "AM.PA SAF.PA AIR.PA SAAB-B.ST KOG.OL".split())
EU_AUTOS = set("BMW.DE MBG.DE VOW3.DE P911.DE PAH3.DE CON.DE ML.PA RNO.PA FR.PA STLAM.MI RACE.MI "
               "PIRC.MI".split())
US_SUB = {"Aerospace & Defense": "Defence", "Automobile Manufacturers": "Autos",
          "Automotive Parts & Equipment": "Autos"}


def yahoo(bbg):
    """'RR/ LN' -> 'RR.L'. None for exchanges we do not know."""
    if bbg in OVERRIDE:
        return OVERRIDE[bbg]
    parts = bbg.split()
    if len(parts) != 2 or parts[1] not in SUFFIX:
        return None
    return parts[0].rstrip("/").replace("/", "-") + SUFFIX[parts[1]]


def sp500():
    r = requests.get(SP500_URL, headers=UA, timeout=60)
    r.raise_for_status()
    t = pd.read_html(io.StringIO(r.text))[0]
    return pd.DataFrame({
        "ticker": t["Symbol"].str.replace(".", "-", regex=False),
        "name": t["Security"],
        "region": "US",
        "sector": [US_SUB.get(sub, gics.capitalize())
                   for gics, sub in zip(t["GICS Sector"], t["GICS Sub-Industry"])],
    })


def stoxx600():
    body = {
        "context": {"countryCode": "DEU", "languageCode": "de", "userProfileName": "RETAIL"},
        "productIds": [AMUNDI_ISIN],
        "composition": {"compositionFields": ["type", "bbg", "name", "sector"]},
    }
    r = requests.post(AMUNDI_URL, json=body, headers=UA, timeout=60)
    r.raise_for_status()
    return parse_holdings(r.json()["products"][0]["composition"]["compositionData"])


def parse_holdings(data):
    rows = []
    for h in (x["compositionCharacteristics"] for x in data):
        name, bbg = h.get("name") or "", h.get("bbg") or ""
        # shares only; "prime de fidelite" lines are loyalty duplicates of the main listing
        if h.get("type") not in ("EQUITY_ORDINARY", "PREFERENCE_SHARES") or re.search(r"PRIME.*FIDELIT", name):
            continue
        ticker = yahoo(bbg)
        if not ticker or not h.get("sector"):
            print(f"universe: skipped holding {name!r} ({bbg!r}): no mapping or sector")
            continue
        sector = ("Defence" if ticker in EU_DEFENCE else "Autos" if ticker in EU_AUTOS
                  else h["sector"].capitalize())
        rows.append((ticker, name, "EU", sector))
    return pd.DataFrame(rows, columns=COLUMNS)


def load(con, stale):
    """Weekly refresh, cached per region so one failing source keeps its last list."""
    frames = []
    for region, fetch, minimum in (("US", sp500, 480), ("EU", stoxx600, 550)):
        last = db.get_last(con, "universe", region)
        if not last or last[0] <= str(date.today() - timedelta(days=7)):
            try:
                df = fetch()
                if len(df) < minimum:
                    raise ValueError(f"only {len(df)} rows")
                last = (str(date.today()), df.to_dict("records"))
                db.put(con, "universe", region, *last)
            except Exception as e:
                print(f"universe {region}: {e!r}")
                stale.append(f"universe {region}")
        if last:
            frames.append(pd.DataFrame(last[1], columns=COLUMNS))
    if not frames:
        return pd.DataFrame(columns=COLUMNS)
    return pd.concat(frames, ignore_index=True).drop_duplicates("ticker", ignore_index=True)
