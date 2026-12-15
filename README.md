# ⚡ TradeTrigger

TradeTrigger scans the Nifty 500 and F&O stocks with your rules every market day. The filtered stocks appear in the web app, and no alerts are sent.

**App:** https://shantanubhoumik66-afk.github.io/tradetrigger/

## Rules (a stock must pass all of them)
| Rule | Value |
|---|---|
| Market cap | > ₹10,000 Cr |
| Monthly RSI (14) | > 60 |
| Weekly RSI (14) | > 60 |
| Daily RSI (14) | near 40 (35–45) |
| P/E | < 35 |
| Sales growth (annual YoY) | > 10% |
| Profit growth (annual YoY) | > 10% |
| Debt / Equity | < 1 |

To change a rule, open `config.json` on GitHub, click the ✏️ pencil, edit the number and click **Commit changes**. The next scan will use the new value.

## Schedule
- **Automatic:** 4:15 PM IST, Monday to Friday, after market close. On NSE holidays the app keeps the last scan.
- **Run now:** go to the **Actions** tab, open **TradeTrigger scan** and click **Run workflow**.
- The app also shows **Repeat signals**: how many days each stock passed in the last 7 days. Use the date menu to see past scans.

GitHub can start scheduled runs 5–20 minutes late when it is busy.

## One-time setup

### 1. Upload the files
Create a public repo named **TradeTrigger** and upload every file and folder from this pack. Keep the `.github/workflows/scan.yml` path exactly as it is.

### 2. Turn on the web app
Go to **Settings → Pages → Build and deployment → Deploy from a branch → main / (root) → Save**.

### 3. First run
Go to **Actions**, open **TradeTrigger scan** and click **Run workflow**. The first run takes about 10–20 minutes. Then open the app to see the filtered stocks.

## How it works
1. It downloads the Nifty 500 list and the F&O list from NSE. If NSE blocks the download, it uses the copy saved from the last run.
2. It downloads 5 years of daily prices from Yahoo Finance and works out daily, weekly and monthly RSI using Wilder's method, the same as TradingView. The current week and month count as running candles.
3. It checks fundamentals only for stocks that pass the RSI rules, which keeps the scan fast.
4. It saves results to `results/` (`latest.json` plus a daily history).

## Notes on data
- Fundamentals come from Yahoo Finance. Sales and profit growth use the latest full financial year against the year before. If that is missing, the scan uses the latest quarter's YoY figure.
- Some Indian stocks have missing or old figures on Yahoo. These stocks appear under **Near misses** marked "n/a", so you can check them on Screener.
- Banks and NBFCs usually fail **D/E < 1**, because deposits and borrowings count as debt. To skip the debt rule for them, set
  `"skip_debt_check_for_sectors": ["Financial Services"]` in `config.json`.

*Screening tool only. This is not investment advice.*
