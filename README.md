# ⚡ TradeTrigger

TradeTrigger scans the Nifty 500 and F&O stocks with your rules every market day. The filtered stocks appear in the web app, and no alerts are sent.

**App:** https://shantanubhoumik66-afk.github.io/TradeTrigger/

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

## Past matches (back-test)
The **Past matches** section lists every past trading day with the stocks that matched all rules, and how much each one has moved since then. Click a date to open that day.

To build or extend the history, go to **Actions → TradeTrigger back-test → Run workflow** and enter the number of days (120 = about 6 months, 250 = about 1 year). Days that already have a real daily scan are kept as they are.

How the back-test handles each rule:
- **RSI rules:** exact. They use only the prices known on that day, with the week and month still running, just like the live scan.
- **Market cap and P/E:** adjusted to that day's price.
- **Sales growth, profit growth and debt/equity:** the latest reported figures, because Yahoo has no history of these. A stock that recently changed on these could show a slightly different result than a scan on that day would have.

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
- A stock with missing figures on Yahoo is not shown, because it cannot be confirmed against every rule.
- Banks and NBFCs usually fail **D/E < 1**, because deposits and borrowings count as debt. To skip the debt rule for them, set
  `"skip_debt_check_for_sectors": ["Financial Services"]` in `config.json`.

*Screening tool only. This is not investment advice.*
