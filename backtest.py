"""
TradeTrigger back-test: replays the scan on past trading days.

For each past day it uses only prices up to that day, so the daily, weekly
(running week) and monthly (running month) RSI match what the live scan would
have shown that evening. Yahoo has no history of fundamentals, so:
  * Market cap and P/E are scaled by price (price that day / price today)
  * Sales growth, profit growth and debt/equity use the latest reported figures

Run:  python backtest.py --days 120      (number of past trading days)
Days that already have a real live scan are never overwritten.
"""
import argparse
import datetime as dt
import json
import os
import time

import numpy as np
import pandas as pd

import scanner as S


def running_rsi(close: pd.Series, freq: str, n: int) -> pd.Series:
    """RSI of weekly/monthly candles where the current candle is still running,
    evaluated on every day. Same maths as scanner.rsi() on resampled closes."""
    a = 1.0 / n
    per = close.index.to_period(freq)
    W = close.groupby(per).last()
    dW = W.diff()
    AG = dW.clip(lower=0).ewm(alpha=a, adjust=False).mean()
    AL = (-dW.clip(upper=0)).ewm(alpha=a, adjust=False).mean()
    pos = pd.Series(np.arange(len(W)), index=W.index)

    prev_close = W.shift(1).reindex(per).to_numpy()
    prev_ag = AG.shift(1).reindex(per).to_numpy()
    prev_al = AL.shift(1).reindex(per).to_numpy()
    k = pos.reindex(per).to_numpy()

    delta = close.to_numpy() - prev_close
    ag = (1 - a) * prev_ag + a * np.clip(delta, 0, None)
    al = (1 - a) * prev_al + a * np.clip(-delta, 0, None)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 100 - 100 / (1 + ag / al)
    out = np.where((al == 0) & (ag > 0), 100.0, out)
    out = np.where(k >= n, out, np.nan)          # same warm-up as min_periods=n
    # the very first period has no previous candle
    out = np.where(k >= 1, out, np.nan)
    return pd.Series(out, index=close.index)


def all_rsis(close: pd.Series, n: int) -> pd.DataFrame:
    close = close.dropna()
    close = close[~close.index.duplicated(keep="last")]
    return pd.DataFrame({
        "price": close,
        "change_pct": close.pct_change() * 100,
        "rsi_d": S.rsi(close, n),
        "rsi_w": running_rsi(close, "W-FRI", n),
        "rsi_m": running_rsi(close, "M", n),
    })


def load_fund_cache():
    p = os.path.join(S.DATA, "fund_cache.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def get_fundamentals(symbols, cache):
    today = dt.date.today()
    out = {}
    for i, sym in enumerate(sorted(symbols), 1):
        c = cache.get(sym)
        if c and (today - dt.date.fromisoformat(c["fetched"])).days < 7:
            out[sym] = c
            continue
        S.log(f"  fundamentals {i}/{len(symbols)}: {sym}")
        try:
            fd = S.fetch_fundamentals(sym)
        except Exception as e:  # noqa: BLE001
            fd = {"mcap_cr": None, "pe": None, "sales_g": None, "profit_g": None,
                  "de": None, "source_note": [f"error: {e}"]}
        fd["fetched"] = today.isoformat()
        out[sym] = cache[sym] = fd
        time.sleep(0.4)
    S.save_json(os.path.join(S.DATA, "fund_cache.json"), cache)
    return out


def run(days):
    cfg = S.load_config()
    n = int(cfg.get("rsi_period", 14))
    lo, hi = cfg["daily_rsi_low"], cfg["daily_rsi_high"]
    now = dt.datetime.now(S.IST)
    S.log(f"TradeTrigger back-test for the last {days} trading days")

    symbols, names, sectors, member = S.get_universe(cfg)
    closes = S.download_prices(symbols)
    S.log(f"Price data for {len(closes)} stocks")

    tables = {}
    for sym, c in closes.items():
        try:
            tables[sym] = all_rsis(c, n)
        except Exception as e:  # noqa: BLE001
            S.log(f"  skip {sym}: {e}")

    # trading calendar = days on which most stocks traded
    cnt = pd.Series(np.concatenate([t.index.to_numpy() for t in tables.values()])).value_counts()
    cal = sorted(cnt[cnt >= 0.5 * len(tables)].index)[-days:]
    cal = [pd.Timestamp(d) for d in cal]
    S.log(f"Back-test days: {cal[0].date()} to {cal[-1].date()}")

    # RSI pass per day
    per_day = {d: [] for d in cal}
    for sym, t in tables.items():
        sub = t.reindex(cal)
        ok = (sub["rsi_m"] > cfg["monthly_rsi_min"]) & (sub["rsi_w"] > cfg["weekly_rsi_min"]) \
            & (sub["rsi_d"] >= lo) & (sub["rsi_d"] <= hi)
        for d in sub.index[ok.fillna(False).to_numpy()]:
            per_day[d].append(sym)
    candidates = {s for v in per_day.values() for s in v}
    S.log(f"Stocks passing the RSI rules on at least one day: {len(candidates)}")

    funds = get_fundamentals(candidates, load_fund_cache())
    latest = {s: float(t["price"].iloc[-1]) for s, t in tables.items()}

    written = 0
    for d in cal:
        ds = d.date().isoformat()
        path = os.path.join(S.HISTORY, f"{ds}.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                if not json.load(f).get("backtest"):
                    continue           # keep the real live scan for this day
        matches = []
        for sym in per_day[d]:
            row_t = tables[sym].loc[d]
            fd = dict(funds.get(sym, {}))
            ratio = float(row_t["price"]) / latest[sym] if latest.get(sym) else None
            if ratio:
                if fd.get("mcap_cr"):
                    fd["mcap_cr"] = fd["mcap_cr"] * ratio
                if fd.get("pe"):
                    fd["pe"] = fd["pe"] * ratio
            for k in ("mcap_cr", "pe", "sales_g", "profit_g", "de"):
                fd.setdefault(k, None)
            sector = sectors.get(sym) or fd.get("sector_yf") or ""
            if S.fund_checks(fd, cfg, sector):
                continue
            matches.append({
                "symbol": sym, "name": names.get(sym) or fd.get("name_yf") or sym,
                "sector": sector, "groups": member.get(sym, []),
                "price": S.clean(row_t["price"]), "change_pct": S.clean(row_t["change_pct"]),
                "rsi_d": S.clean(row_t["rsi_d"], 1), "rsi_w": S.clean(row_t["rsi_w"], 1),
                "rsi_m": S.clean(row_t["rsi_m"], 1),
                "mcap_cr": S.clean(fd["mcap_cr"], 0), "pe": S.clean(fd["pe"], 1),
                "sales_g": S.clean(fd["sales_g"], 1), "profit_g": S.clean(fd["profit_g"], 1),
                "de": S.clean(fd["de"], 2),
                "notes": ["back-test: MCap & P/E scaled by price; growth & debt = latest figures"],
            })
        matches.sort(key=lambda r: -(r["rsi_m"] or 0))
        S.save_json(path, {
            "app": cfg["app_name"], "mode": "backtest", "backtest": True,
            "run_at": now.isoformat(timespec="seconds"), "data_date": ds,
            "universe": len(symbols), "scanned": len(tables),
            "rsi_pass": len(per_day[d]),
            "filters": {k: v for k, v in cfg.items() if k not in ("app_url", "app_name")},
            "matches": matches, "near_misses": [],
        })
        written += 1

    S.write_index_and_summary(latest)
    total = sum(1 for d in cal for _ in per_day[d])
    S.log(f"Done: wrote {written} back-test days ({total} RSI passes checked)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=120)
    run(ap.parse_args().days)
