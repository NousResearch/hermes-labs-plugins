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

- **Markets**: your list on one chart. Click any day to compare everything from that day. Treasury yields and headlines.
- **Company**: price with filings and insider sales marked on it, revenue, the filings list, insider trades.
- **Filings**: read and search reports, or drop in a PDF, Word, Excel, CSV or Parquet file. Select text to ask about it.
- **Evidence**: while Hermes works, its searches and queries branch out from your question and their finds land as cards.
  When it answers, only the sources it cites stay. Click one to open it.
- **Data**: SQL over everything the desk has loaded.
- **The command line** at the top takes a ticker, a date such as `nov 18`, SQL, words to find in filings, or a question for
  Hermes. After a click on the desk, 1 to 5 switch pages and typing goes to the command line.
- **Room**: in a small window the desk folds the Chats list away and brings it back when you close the desk.
- **In chat, anywhere Hermes runs**: "Compare NVIDIA and AMD margins", "What does Berkshire own?", "Tell me when Apple
  files something new" (Hermes schedules that one itself). Outside Desktop, sources are listed with their links.

## How it is built

| Part | Used for |
|---|---|
| [OpenBB](https://github.com/OpenBB-finance/OpenBB) | Prices, quotes and headlines, through its Yahoo Finance provider |
| [edgartools](https://github.com/dgunning/edgartools) | SEC filings, financials, insider trades, 13F holdings |
| [DuckDB](https://github.com/duckdb/duckdb) | One local file holding everything, and the SQL |
| [Haystack](https://github.com/deepset-ai/haystack) | Ranked keyword search inside documents (its telemetry is off) |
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
- Banks often have no comparable quarterly revenue line, and foreign companies file yearly, so some charts are yearly or empty.
- Scanned PDFs need OCR first.

## Tests

```bash
HERMES_AGENT_REPO=../../hermes-agent PYTHONPATH=../../hermes-agent python -m pytest -q
bash evals/ci.sh   # the worker with its real libraries, offline
```
