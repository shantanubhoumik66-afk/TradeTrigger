"""
TradeTrigger - Nifty 500 + F&O stock scanner. Results are shown in the web app (no alerts).

Filters (all must pass; values live in config.json):
  Monthly RSI > 60, Weekly RSI > 60, Daily RSI near 40 (35-45 by default)
  Market cap > 10,000 Cr, P/E < 35, Sales growth > 10%, Profit growth > 10%,
  Debt-to-equity < 1

Run:  python scanner.py            (add --force to run even on a market holiday)
"""
import argparse
import datetime as dt
import io
import json
import math
import os
import re
import sys
import time

import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(ROOT, "results")
HISTORY = os.path.join(RESULTS, "history")
DATA = os.path.join(ROOT, "data")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept": "text/csv,*/*"}

NIFTY500_URLS = [
    "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
    "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
]
FNO_URLS = [
    "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv",
    "https://archives.nseindia.com/content/fo/fo_mktlots.csv",
]
INDEX_NAMES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SYMBOL"}


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- config / io
def load_config():
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, default=_json_default)


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if math.isnan(o) else float(o)
    return str(o)


def clean(x, nd=2):
    """Round a number for output; None for missing."""
    try:
        if x is None:
            return None
        x = float(x)
        if math.isnan(x) or math.isinf(x):
            return None
        return round(x, nd)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- universe
def _get_csv(urls):
    s = requests.Session()
    s.headers.update(UA)
    for url in urls:
        try:
            r = s.get(url, timeout=30)
            if r.ok and len(r.text) > 200:
                return pd.read_csv(io.StringIO(r.text))
            log(f"  {url} -> HTTP {r.status_code}")
        except Exception as e:  # noqa: BLE001
            log(f"  {url} -> {e}")
    return None


def get_universe(cfg):
    cache_path = os.path.join(DATA, "universe_cache.json")
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)

    names = dict(cache.get("names", {}))
    sectors = dict(cache.get("sectors", {}))
    groups = {}

    if "NIFTY500" in cfg["universe"]:
        df = _get_csv(NIFTY500_URLS)
        if df is not None and "Symbol" in df.columns:
            df.columns = [c.strip() for c in df.columns]
            syms = [str(s).strip() for s in df["Symbol"]]
            groups["NIFTY500"] = syms
            for _, row in df.iterrows():
                sym = str(row["Symbol"]).strip()
                names[sym] = str(row.get("Company Name", sym)).strip()
                sectors[sym] = str(row.get("Industry", "")).strip()
            log(f"Nifty 500 list: {len(syms)} stocks (live from NSE)")
        elif cache.get("NIFTY500"):
            groups["NIFTY500"] = cache["NIFTY500"]
            log(f"Nifty 500 list: {len(groups['NIFTY500'])} stocks (saved copy; NSE unreachable)")

    if "FNO" in cfg["universe"]:
        df = _get_csv(FNO_URLS)
        syms = []
        if df is not None:
            df.columns = [str(c).strip().upper() for c in df.columns]
            col = "SYMBOL" if "SYMBOL" in df.columns else df.columns[1]
            for s in df[col].astype(str):
                s = s.strip().upper()
                if s and s not in INDEX_NAMES and not s.startswith("NIFTY") and re.fullmatch(r"[A-Z0-9&\-]+", s):
                    syms.append(s)
        if syms:
            groups["FNO"] = sorted(set(syms))
            log(f"F&O list: {len(groups['FNO'])} stocks (live from NSE)")
        elif cache.get("FNO"):
            groups["FNO"] = cache["FNO"]
            log(f"F&O list: {len(groups['FNO'])} stocks (saved copy; NSE unreachable)")

    if not groups:
        raise RuntimeError("Could not load the stock list from NSE and no saved copy exists.")

    # keep a saved copy for days when NSE blocks the download
    newcache = dict(cache)
    newcache.update(groups)
    newcache["names"], newcache["sectors"] = names, sectors
    newcache["updated"] = dt.datetime.now(IST).isoformat(timespec="seconds")
    save_json(cache_path, newcache)

    allsyms = sorted(set(s for g in groups.values() for s in g))
    member = {s: [g for g, lst in groups.items() if s in lst] for s in allsyms}
    return allsyms, names, sectors, member


# ---------------------------------------------------------------- technicals
def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder's RSI (same method as TradingView / most Indian platforms)."""
    close = close.dropna()
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    avg_loss = loss.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = avg_gain / avg_loss
    out = 100 - 100 / (1 + rs)
    out[(avg_loss == 0) & (avg_gain > 0)] = 100.0
    return out


def _last(series):
    series = series.dropna()
    return float(series.iloc[-1]) if len(series) else float("nan")


def technicals_from_close(close: pd.Series, n: int):
    """Daily / weekly / monthly RSI from daily closes. Current week & month
    count as the running candle, as on a live chart."""
    close = close.dropna()
    close = close[~close.index.duplicated(keep="last")]
    weekly = close.resample("W-FRI").last().dropna()
    try:
        monthly = close.resample("ME").last().dropna()
    except ValueError:  # older pandas
        monthly = close.resample("M").last().dropna()
    prev = float(close.iloc[-2]) if len(close) > 1 else float("nan")
    price = float(close.iloc[-1])
    return {
        "price": price,
        "change_pct": (price / prev - 1) * 100 if prev else float("nan"),
        "rsi_d": _last(rsi(close, n)),
        "rsi_w": _last(rsi(weekly, n)),
        "rsi_m": _last(rsi(monthly, n)),
        "date": close.index[-1].date().isoformat(),
    }


def tech_checks(t, cfg):
    fails = []
    if not (t["rsi_m"] > cfg["monthly_rsi_min"]):
        fails.append(f"Monthly RSI {clean(t['rsi_m'],1)}")
    if not (t["rsi_w"] > cfg["weekly_rsi_min"]):
        fails.append(f"Weekly RSI {clean(t['rsi_w'],1)}")
    if not (cfg["daily_rsi_low"] <= t["rsi_d"] <= cfg["daily_rsi_high"]):
        fails.append(f"Daily RSI {clean(t['rsi_d'],1)}")
    return fails


def download_prices(symbols, chunk=80):
    import yfinance as yf
    closes = {}
    tickers = [f"{s}.NS" for s in symbols]
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
        log(f"  prices {i + 1}-{i + len(part)} of {len(tickers)}")
        for attempt in range(3):
            try:
                df = yf.download(part, period="5y", interval="1d", group_by="ticker",
                                 auto_adjust=True, threads=True, progress=False)
                break
            except Exception as e:  # noqa: BLE001
                log(f"    retry ({e})")
                time.sleep(5 * (attempt + 1))
        else:
            continue
        for tk in part:
            try:
                if isinstance(df.columns, pd.MultiIndex):
                    c = df[tk]["Close"]
                else:
                    c = df["Close"]
                c = c.dropna()
                if len(c) > 60:
                    closes[tk[:-3]] = c
            except Exception:  # noqa: BLE001
                pass
        time.sleep(1)
    return closes


# ---------------------------------------------------------------- fundamentals
def _row(df, names):
    if df is None or getattr(df, "empty", True):
        return None
    for n in names:
        if n in df.index:
            return df.loc[n]
    return None


def _yoy(row):
    if row is None:
        return None
    vals = row.dropna()
    vals = vals.sort_index(ascending=False)
    if len(vals) < 2:
        return None
    cur, prev = float(vals.iloc[0]), float(vals.iloc[1])
    if prev <= 0:
        return None
    return (cur / prev - 1) * 100


def fetch_fundamentals(symbol):
    import yfinance as yf
    tk = yf.Ticker(f"{symbol}.NS")
    info = {}
    for attempt in range(3):
        try:
            info = tk.info or {}
            break
        except Exception:  # noqa: BLE001
            time.sleep(3 * (attempt + 1))

    f = {"source_note": []}
    mcap = info.get("marketCap")
    f["mcap_cr"] = mcap / 1e7 if mcap else None
    f["pe"] = info.get("trailingPE")
    f["sector_yf"] = info.get("sector")
    f["name_yf"] = info.get("longName") or info.get("shortName")

    # Annual YoY sales & profit growth (latest financial year vs previous)
    sales_g = profit_g = None
    try:
        inc = tk.income_stmt
        sales_g = _yoy(_row(inc, ["Total Revenue", "Operating Revenue"]))
        profit_g = _yoy(_row(inc, ["Net Income", "Net Income Common Stockholders",
                                   "Net Income From Continuing Operation Net Minority Interest"]))
    except Exception:  # noqa: BLE001
        pass
    if sales_g is None and info.get("revenueGrowth") is not None:
        sales_g = info["revenueGrowth"] * 100
        f["source_note"].append("sales growth = latest quarter YoY")
    if profit_g is None and info.get("earningsGrowth") is not None:
        profit_g = info["earningsGrowth"] * 100
        f["source_note"].append("profit growth = latest quarter YoY")
    f["sales_g"], f["profit_g"] = sales_g, profit_g

    # Debt to equity (Yahoo gives it as a percent, e.g. 45 = 0.45)
    de = info.get("debtToEquity")
    de = de / 100 if de is not None else None
    if de is None:
        try:
            bs = tk.balance_sheet
            debt = _row(bs, ["Total Debt"])
            eq = _row(bs, ["Stockholders Equity", "Common Stock Equity"])
            if debt is not None and eq is not None:
                d = float(debt.dropna().sort_index(ascending=False).iloc[0])
                e = float(eq.dropna().sort_index(ascending=False).iloc[0])
                de = d / e if e > 0 else None
        except Exception:  # noqa: BLE001
            pass
    f["de"] = de
    return f


def fund_checks(fd, cfg, sector):
    fails = []

    def chk(val, ok, label, fmt):
        if val is None:
            fails.append(f"{label} n/a")
        elif not ok(val):
            fails.append(f"{label} {fmt(val)}")

    chk(fd["mcap_cr"], lambda v: v > cfg["market_cap_cr_min"], "MCap",
        lambda v: f"{v:,.0f} Cr")
    chk(fd["pe"], lambda v: 0 < v < cfg["pe_max"], "PE", lambda v: f"{v:.1f}")
    chk(fd["sales_g"], lambda v: v > cfg["sales_growth_min"], "Sales gr", lambda v: f"{v:.1f}%")
    chk(fd["profit_g"], lambda v: v > cfg["profit_growth_min"], "Profit gr", lambda v: f"{v:.1f}%")
    skip = [s.lower() for s in cfg.get("skip_debt_check_for_sectors", [])]
    if not (sector and any(s in sector.lower() for s in skip)):
        chk(fd["de"], lambda v: v < cfg["debt_to_equity_max"], "D/E", lambda v: f"{v:.2f}")
    return fails


# ---------------------------------------------------------------- main
def run(mode, force=False):
    cfg = load_config()
    now = dt.datetime.now(IST)
    log(f"TradeTrigger {mode} scan at {now:%Y-%m-%d %H:%M} IST")

    symbols, names, sectors, member = get_universe(cfg)
    log(f"Universe: {len(symbols)} unique stocks")

    closes = download_prices(symbols)
    log(f"Price data for {len(closes)} stocks")
    if not closes:
        raise RuntimeError("No price data downloaded.")

    n = int(cfg.get("rsi_period", 14))
    techs, errors = {}, 0
    for sym, c in closes.items():
        try:
            techs[sym] = technicals_from_close(c, n)
        except Exception:  # noqa: BLE001
            errors += 1

    dates = pd.Series([t["date"] for t in techs.values()])
    data_date = dates.mode().iloc[0]
    if mode == "daily" and not force and data_date != now.date().isoformat():
        log(f"Latest market data is {data_date}, not today - market holiday? No alert sent.")
        return None

    # Step 1: chart (RSI) filters for every stock - cheap
    tech_pass = {s: t for s, t in techs.items() if not tech_checks(t, cfg)}
    log(f"Passed RSI filters: {len(tech_pass)}")

    # How many stocks pass each RSI rule (shown in the app as a funnel)
    lo, hi = cfg["daily_rsi_low"], cfg["daily_rsi_high"]
    m_ok = {s for s, t in techs.items() if t["rsi_m"] > cfg["monthly_rsi_min"]}
    w_ok = {s for s, t in techs.items() if t["rsi_w"] > cfg["weekly_rsi_min"]}
    d_ok = {s for s, t in techs.items() if lo <= t["rsi_d"] <= hi}
    funnel = {"monthly": len(m_ok), "weekly": len(w_ok), "daily": len(d_ok),
              "monthly_weekly": len(m_ok & w_ok), "all_rsi": len(tech_pass)}
    log(f"Funnel: {funnel}")

    # "Almost there": monthly & weekly OK, daily RSI closest to the band
    def gap(v):
        return 0 if lo <= v <= hi else (lo - v if v < lo else v - hi)
    almost = []
    for s in sorted(m_ok & w_ok - set(tech_pass), key=lambda s: gap(techs[s]["rsi_d"]))[:20]:
        t = techs[s]
        almost.append({"symbol": s, "name": names.get(s, s), "groups": member.get(s, []),
                       "price": clean(t["price"]), "change_pct": clean(t["change_pct"]),
                       "rsi_d": clean(t["rsi_d"], 1), "rsi_w": clean(t["rsi_w"], 1),
                       "rsi_m": clean(t["rsi_m"], 1), "gap": clean(gap(t["rsi_d"]), 1)})

    # Step 2: fundamentals only for stocks that passed the chart filters
    matches, near = [], []
    for i, (sym, t) in enumerate(sorted(tech_pass.items()), 1):
        log(f"  fundamentals {i}/{len(tech_pass)}: {sym}")
        try:
            fd = fetch_fundamentals(sym)
        except Exception as e:  # noqa: BLE001
            fd = {"mcap_cr": None, "pe": None, "sales_g": None, "profit_g": None, "de": None,
                  "source_note": [f"error: {e}"]}
        sector = sectors.get(sym) or fd.get("sector_yf") or ""
        fails = fund_checks(fd, cfg, sector)
        row = {
            "symbol": sym, "name": names.get(sym) or fd.get("name_yf") or sym,
            "sector": sector, "groups": member.get(sym, []),
            "price": clean(t["price"]), "change_pct": clean(t["change_pct"]),
            "rsi_d": clean(t["rsi_d"], 1), "rsi_w": clean(t["rsi_w"], 1),
            "rsi_m": clean(t["rsi_m"], 1),
            "mcap_cr": clean(fd.get("mcap_cr"), 0), "pe": clean(fd.get("pe"), 1),
            "sales_g": clean(fd.get("sales_g"), 1), "profit_g": clean(fd.get("profit_g"), 1),
            "de": clean(fd.get("de"), 2), "notes": fd.get("source_note", []),
        }
        if fails:
            if len(fails) == 5 and all(f.endswith("n/a") for f in fails):
                fails = ["no fundamental data on Yahoo"]
            row["failed"] = fails
            near.append(row)
        else:
            matches.append(row)
        time.sleep(0.4)

    matches.sort(key=lambda r: -(r["rsi_m"] or 0))
    near.sort(key=lambda r: ("no fundamental" in r["failed"][0], len(r["failed"]), -(r["rsi_m"] or 0)))

    res = {
        "app": cfg["app_name"], "mode": mode,
        "run_at": now.isoformat(timespec="seconds"), "data_date": data_date,
        "universe": len(symbols), "scanned": len(techs), "errors": errors,
        "rsi_pass": len(tech_pass), "filters": {k: v for k, v in cfg.items()
                                                 if k not in ("app_url", "app_name")},
        "matches": matches, "near_misses": near,
        "funnel": funnel, "almost": almost,
    }
    # how many days each stock passed during the last 7 days (shown in the app)
    save_json(os.path.join(HISTORY, f"{data_date}.json"), res)
    res["week_counts"] = week_counts(data_date)

    # save
    save_json(os.path.join(RESULTS, "latest.json"), res)
    save_json(os.path.join(HISTORY, f"{data_date}.json"), res)
    write_index_and_summary({sym: t["price"] for sym, t in techs.items()})

    log(f"Done: {len(matches)} matches, {len(near)} near misses")
    return res


def write_index_and_summary(latest_prices):
    """index.json (dates for the menu) + summary.json (every past day's matches,
    with the % move from the match-day close to the latest close)."""
    days = []
    for fn in sorted((f for f in os.listdir(HISTORY) if f.endswith(".json")), reverse=True):
        with open(os.path.join(HISTORY, fn), encoding="utf-8") as f:
            d = json.load(f)
        rows = []
        for m in d.get("matches", []):
            lp = latest_prices.get(m["symbol"])
            since = (lp / m["price"] - 1) * 100 if lp and m.get("price") else None
            rows.append({"symbol": m["symbol"], "price": m.get("price"),
                         "fno": "FNO" in (m.get("groups") or []),
                         "latest": clean(lp), "since_pct": clean(since)})
        days.append({"date": d["data_date"], "backtest": bool(d.get("backtest")),
                     "matches": rows})
    save_json(os.path.join(RESULTS, "index.json"),
              {"dates": [x["date"] for x in days],
               "backtest": [x["date"] for x in days if x["backtest"]]})
    save_json(os.path.join(RESULTS, "summary.json"),
              {"updated": dt.datetime.now(IST).isoformat(timespec="seconds"), "days": days})


def week_counts(data_date):
    end = dt.date.fromisoformat(data_date)
    counts = {}
    for k in range(7):
        p = os.path.join(HISTORY, f"{(end - dt.timedelta(days=k)).isoformat()}.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                for s in json.load(f).get("matches", []):
                    counts[s["symbol"]] = counts.get(s["symbol"], 0) + 1
    return sorted(counts.items(), key=lambda x: (-x[1], x[0]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["daily"], default="daily")
    ap.add_argument("--force", action="store_true", help="run even if today has no market data")
    a = ap.parse_args()
    try:
        run(a.mode, a.force)
    except Exception as e:  # noqa: BLE001
        log("SCAN FAILED:", e)
        sys.exit(1)
