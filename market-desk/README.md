# Market Desk

Prices, SEC filings and your own files on one desk beside your chat. Your normal Hermes chat is the analyst: ask it
something, and every small number in the answer opens the exact paragraph or query it came from.

A Hermes Labs plugin: built by Nous Research, not supported.

## Install

```bash
hermes plugins install NousResearch/hermes-labs-plugins#market-desk --enable
hermes market-desk setup --email you@example.com
```

In Hermes Desktop, press Ctrl/Cmd+K, choose **Open Market Desk**, and press Install there instead.

Setup installs data tools into their own Python environment (about 1.1 GB on disk), shared by all your agents. No API key is
needed. The SEC asks everyone who reads filings by program for a contact email; it is sent only to sec.gov.

## What you can do

- **Board**: your own desk of live panels. Drag a panel by its title, resize it by its corner, fill the desk with it, or lock
  it to one company. Click a company in the watchlist and the other panels follow. Make as many boards as you like (up to
  20). Panels: market map (every company of the S&P 500, Nasdaq 100, FTSE 100, DAX, CAC 40 or Hang Seng, or your watchlist, as a block
  by sector: size is market value, colour is the move today or over a year; click a sector to zoom in), price chart (1-minute, 5-minute or daily candles with volume, a moving average and VWAP), watchlist, where the
  money went, month by month since 1999 for eight indexes or any company on your list, headlines, Treasury yields, filing page, filing search with scores, compare companies,
  a query as bars or a table, the last sourced answer, and Hermes' own work: how long each step took, its tool calls and its code.
- **Ask for a panel**: "Add a panel comparing AMD and NVIDIA gross margins". Hermes adds it, and can list and remove panels.
- **Markets**: your list on one chart. Click any day to compare everything from that day. Treasury yields and headlines.
- **Company**: price with filings and insider sales marked on it, revenue, the filings list, insider trades.
- **Filings**: read and search reports, or drop in a PDF, Word, Excel, CSV or Parquet file. Select text to ask about it.
- **Evidence**: while Hermes works, its searches and queries branch out from your question and their finds land as cards.
  When it answers, only the sources it cites stay. Click one to open it.
- **Data**: SQL over everything the desk has loaded.
- **The command line** at the top takes a ticker, a date such as `nov 18`, SQL, words to find in filings, or a question for
  Hermes. After a click on the desk, 1 to 6 switch pages and typing goes to the command line.
- **Room**: in a small window the desk folds the Chats list away and brings it back when you close the desk.
- **In chat, anywhere Hermes runs**: "Compare NVIDIA and AMD margins", "What does Berkshire own?", "Tell me when Apple
  files something new" (Hermes schedules that one itself). Outside Desktop, sources are listed with their links.

## How it is built

| Part | Used for |
|---|---|
| [OpenBB](https://github.com/OpenBB-finance/OpenBB) | Prices, quotes and headlines, through its Yahoo Finance provider |
| [edgartools](https://github.com/dgunning/edgartools) | SEC filings, statements as filed, financials, insider trades, 13F holdings |
| [DuckDB](https://github.com/duckdb/duckdb) | One local file holding everything, and the SQL |
| [Haystack](https://github.com/deepset-ai/haystack) | Ranked keyword search inside documents (its telemetry is off) |
| [Wikipedia](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies) | Which companies are in an index, and their sectors (CC BY-SA), read once a week |
| [US Treasury](https://home.treasury.gov/) | The daily yield curve (Yahoo if it does not answer) |
| Hermes | The model, the agent, scheduling, and reading PDF and Office files |

The four libraries run in a separate process (`runtime/worker.py`) in the environment locked by `runtime/uv.lock`. That
process gets no API keys and its own home folder.

- **Quotes are checked.** `market_cite` refuses a quote that is not word for word in the passage it names. It checks the
  quote, not the reasoning built on it.
- **SQL is read-only** and cannot reach other files or the network.
- **Your data stays put**: `<hermes home>/plugin-data/market-desk/`, one per agent.

## Limits

- Prices come from Yahoo Finance and may be delayed or wrong. Yahoo's terms are for personal use. Not investment advice.
- `openbb-yfinance` is licensed AGPL-3.0. Setup downloads it from PyPI; it is not part of this repository.
- "Where the money went" needs a profitable company that reports revenue, a cost of sales and operating income to the SEC. Banks,
  insurers and most foreign companies do not, and the panel says so.
- The map has no Dow Jones: Wikipedia has no table of its members. A company with two share classes gets one block.
- Compare shows each company's own fiscal quarters, so the months behind them can differ.
- Yahoo sometimes reports a minute with many times the usual volume. VWAP skips such a minute, and its tooltip says so.
- The panels about Hermes' work show the last answer that used this desk, timed on this computer.
- Banks often have no comparable quarterly revenue line, and foreign companies file yearly, so some charts are yearly or empty.
- Scanned PDFs need OCR first.

## Tests

```bash
HERMES_AGENT_REPO=../../hermes-agent PYTHONPATH=../../hermes-agent python -m pytest -q
bash evals/ci.sh   # the worker with its real libraries, offline
```
