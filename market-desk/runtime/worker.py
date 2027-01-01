"""Market Desk data worker: OpenBB, edgartools, DuckDB and Haystack in their own process and environment.

Runs as ``python -I worker.py <data dir>`` and speaks JSON lines: ``{id, op, args}`` in, ``{id, ok, result|error}``
out. Everything it learns goes into one DuckDB file, so the page, the agent and the user's SQL see the same rows.
It imports nothing from Hermes and never sees the user's keys (the parent passes a minimal environment).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

REPORTS = ("10-K", "10-Q", "20-F", "40-F")
EVENTS = ("8-K", "6-K")
# Used only when treasury.gov does not answer.
YIELDS = {"^IRX": "3m", "^FVX": "5y", "^TNX": "10y", "^TYX": "30y"}
# Index membership as Wikipedia lists it: the page, and how its tickers read at Yahoo.
INDEXES = {"^GSPC": ("List_of_S%26P_500_companies", ""), "^NDX": ("List_of_NASDAQ-100_companies", ""), "^FTSE": ("FTSE_100_Index", ".L"),
           "^GDAXI": ("DAX", ""), "^FCHI": ("CAC_40", ""), "^HSI": ("Hang_Seng_Index", ".HK")}
CURVE = ("1 Mo", "3 Mo", "6 Mo", "1 Yr", "2 Yr", "3 Yr", "5 Yr", "7 Yr", "10 Yr", "20 Yr", "30 Yr")
SCHEMA = """
create table if not exists prices(symbol text, date date, open double, high double, low double, close double,
  volume double, primary key(symbol, date));
create table if not exists financials(symbol text, period text, line text, value double, currency text,
  position int);
create table if not exists filings(symbol text, form text, filed date, accession text, url text);
create table if not exists insiders(symbol text, date date, name text, type text, shares double, price double,
  accession text);
create table if not exists holdings(manager text, filed date, issuer text, ticker text, shares double, value double,
  accession text, url text);
create table if not exists news(symbol text, published timestamp, title text, source text, url text);
create table if not exists docs(doc text primary key, kind text, symbol text, form text, title text, filed text,
  url text);
create table if not exists passages(doc text, n int, section text, body text);
create table if not exists queries(ref text primary key, sql text);
create table if not exists boards(id text primary key, created text, question text, payload text);
create table if not exists currencies(symbol text primary key, currency text);
create table if not exists names(symbol text primary key, name text);
create table if not exists index_members(index_symbol text, symbol text, name text, sector text, industry text, position int);
create table if not exists yields(date text, term text, rate double, position int);
create table if not exists files(tbl text primary key, name text, digest text);
create table if not exists fetched(key text primary key, loaded double);
"""


INTERNAL = ("fetched", "boards", "queries", "docs", "passages", "files", "names", "yields")


class Refused(Exception):
    """A message meant for the user or the agent, not a crash."""


def clean(value):
    """JSON-safe: NaN and infinity become null, dates become ISO text."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return clean(value.item()) if hasattr(value, "item") else str(value)


def symbol_of(text) -> str:
    symbol = str(text or "").strip().upper()
    if not re.fullmatch(r"\^?[A-Z0-9][A-Z0-9.=\-]{0,14}", symbol):
        raise Refused(f"{text!r} is not a ticker symbol")
    return symbol


def company_name(text: str) -> str:
    """"NVIDIA Corporation" is NVIDIA on a page that shows it as a heading."""
    short = re.sub(r"[,\s]+(?:&\s+)?(?:Incorporated|Inc|Corporation|Corp|Company|Co|Limited|Ltd|plc|N\.?V|S\.?A|SE|AG)\b\.?", "",
                   str(text), flags=re.I).strip(" ,&.")
    return short or str(text)


def flat(text: str) -> str:
    """One spelling for quote checks: filings use non-breaking spaces, curly quotes and long dashes."""
    text = text.translate(str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                                         "\u2013": "-", "\u2014": "-", "\u2011": "-"}))
    return re.sub(r"\s+", " ", text).strip().lower()


def write(con, table: str, rows: list[tuple], verb: str = "insert") -> None:
    """Insert every row in one statement: one at a time holds the file for minutes on a long watchlist."""
    if rows:
        con.execute(f"{verb} into {table} select {', '.join(['unnest(?)'] * len(rows[0]))}",
                    [list(column) for column in zip(*rows)])


def index_rows(html: str, suffix: str) -> list[tuple[str, str, str, str]]:
    """``(symbol, name, sector, industry)`` from the first long table with a ticker column. A second share class is dropped."""
    from bs4 import BeautifulSoup

    for table in BeautifulSoup(html, "lxml").find_all("table"):
        lines = [[re.sub(r"\s*\[[^]]*\]", "", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]
        head = lines[0] if len(lines) > 25 else []
        ticker = next((i for i, c in enumerate(head) if re.search("ticker|symbol", c, re.I)), None)
        groups = [i for i, c in enumerate(head) if re.search("sector|industry|sub-index", c, re.I)]
        named = next((i for i, c in enumerate(head) if re.search("company|security|name", c, re.I)), None)
        if ticker is None or named is None or not groups:
            continue
        found: dict[str, tuple] = {}
        for cells in lines[1:]:
            if len(cells) < len(head):
                continue
            code = cells[ticker].split(":")[-1].strip().rstrip(".")
            code = code.zfill(4) if suffix == ".HK" else code if "." in code and code.rsplit(".", 1)[1] in ("DE", "PA", "AS") else code.replace(".", "-")
            name = re.sub(r"\s*\(Class \w\)", "", cells[named])
            found.setdefault(name, (code + suffix, name, cells[groups[0]], cells[groups[1]] if len(groups) > 1 else ""))
        return list(found.values())
    return []


def revenue_parts(rows: list[dict], concept: str, total: float) -> list[tuple[str, float]]:
    """The fewest reported parts that add up exactly to total revenue, products first and regions last.

    A filing tags the same revenue by product, segment and region at several depths, and never says which set is whole.
    """
    order = ("ProductOrService", "BusinessSegments", "ConsolidationItems", "Geographical")
    for axis in order:
        parts: dict[str, float] = {}
        for r in rows:
            if r["concept"] == concept and axis in str(r["axis"]) and r["value"] and r["value"] != total:
                name = re.sub(r"\s*\(\d+\)$", "", re.sub(r"^operating segments? - ", "", str(r["label"]), flags=re.I))
                parts.setdefault(name, r["value"])
        for size in range(2, min(len(parts), 6) + 1):
            for chosen in combinations(list(parts.items())[:14], size):
                if min(v for _, v in chosen) > 0 and abs(sum(v for _, v in chosen) - total) < 1:
                    return sorted(chosen, key=lambda p: -p[1])
    return [("All revenue", total)]


def paragraphs(text: str) -> list[str]:
    """Paragraphs of a readable size. Short ones (headings, table captions) join the next."""
    out, held = [], ""
    text = re.sub(r"\\([\\`*_{}\[\]()#+\-.!$&~|<>])", r"\1", text or "")  # markdown escapes are not in the original
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        if not block:
            continue
        held = f"{held}\n{block}" if held else block
        if len(held) >= 120:
            out += [held[i:i + 4000] for i in range(0, len(held), 4000)]
            held = ""
    return out + ([held] if held else [])


class Desk:
    def __init__(self, folder: Path):
        self.folder = folder
        self.path = folder / "desk.duckdb"
        self.db_lock = threading.RLock()
        self.edgar_lock = threading.RLock()  # edgartools keeps shared caches; SEC allows 10 requests a second
        self.yahoo_lock = threading.Lock()  # yfinance collects a download in module globals, so two at once mix
        self.key_locks: dict[str, threading.Lock] = {}
        self.index: dict[tuple, object] = {}
        self.live: dict[tuple, tuple] = {}
        self.email = ""
        with self.db() as con:
            con.execute(SCHEMA)

    # ---- storage -----------------------------------------------------------------------------------------------

    @contextlib.contextmanager
    def db(self, read_only: bool = False):
        """One short connection at a time. Another Hermes process may hold the file for a moment, so wait for it."""
        import duckdb

        with self.db_lock:
            deadline = time.monotonic() + 20
            while True:
                try:
                    con = duckdb.connect(str(self.path), read_only=read_only)
                    break
                except duckdb.IOException as exc:
                    if "lock" not in str(exc).lower() and "being used" not in str(exc).lower():
                        raise
                    if time.monotonic() > deadline:
                        raise Refused("Market Desk's data file is busy in another Hermes window. Try again.") from None
                    time.sleep(0.15)
            try:
                yield con
            finally:
                con.close()

    def rows(self, sql: str, args=()) -> list[dict]:
        with self.db() as con:
            cur = con.execute(sql, args)
            names = [c[0] for c in cur.description]
            return [dict(zip(names, clean(r))) for r in cur.fetchall()]

    def replace(self, table: str, where: str, args, rows: list[tuple]) -> None:
        with self.db() as con:
            con.execute("begin")
            con.execute(f"delete from {table} where {where}", args)
            write(con, table, rows)
            con.execute("commit")

    def refresh(self, key: str, max_age: float, load) -> None:
        """Run ``load`` when ``key`` is older than ``max_age`` seconds. Callers for the same key share one download."""
        with self.db_lock:
            lock = self.key_locks.setdefault(key, threading.Lock())
        with lock:
            seen = self.rows("select loaded from fetched where key = ?", [key])
            if seen and time.time() - seen[0]["loaded"] < max_age:
                return
            load()
            with self.db() as con:
                con.execute("insert or replace into fetched values (?, ?)", [key, time.time()])

    # ---- OpenBB ------------------------------------------------------------------------------------------------

    def openbb(self, model: str, **query) -> list[dict]:
        """Call the provider's fetcher directly: importing the whole ``obb`` app takes about 30 seconds."""
        from openbb_yfinance import yfinance_provider

        try:
            with self.yahoo_lock if model == "EquityHistorical" else contextlib.nullcontext():
                got = asyncio.run(yfinance_provider.fetcher_dict[model].fetch_data(query, {}))
        except Exception as exc:
            if type(exc).__name__ == "EmptyDataError":
                return []
            raise Refused(f"Yahoo Finance did not answer: {str(exc)[:200]}") from exc
        got = getattr(got, "result", got)
        return [clean(r.model_dump()) for r in (got if isinstance(got, list) else [got])]

    def load_prices(self, symbols: list[str]) -> None:
        start = (date.today() - timedelta(days=372)).isoformat()
        rows = self.openbb("EquityHistorical", symbol=",".join(symbols), start_date=start)
        # Yahoo leaves the newest close blank for a while after the bell: take it from the live quote instead.
        quotes = self.quotes(symbols)
        last = {name: q.get("regularMarketPrice") for name, q in quotes.items()}
        newest: dict[str, str] = {}
        for r in rows:
            name = r.get("symbol") or symbols[0]
            newest[name] = max(newest.get(name, ""), r["date"][:10])
        out = []
        for r in rows:
            name, day = r.get("symbol") or symbols[0], r["date"][:10]
            close = r["close"] if r["close"] is not None else (last.get(name) if day == newest[name] else None)
            if close is not None:
                out.append((name, day, r["open"], r["high"], r["low"], close, r["volume"]))
        # Yahoo's daily list can lack a whole session for a day or two. Its 5-minute bars still have it.
        have = {(r[0], r[1]) for r in out}
        for name, bars in self.bars(symbols, "5m").items():
            for day in {b[0][:10] for b in bars}:
                if (name, day) not in have and day < newest.get(name, ""):
                    s = [b for b in bars if b[0][:10] == day]
                    out.append((name, day, s[0][1], max(b[2] for b in s), min(b[3] for b in s), s[-1][4], sum(b[5] for b in s)))
        with self.db() as con:
            write(con, "prices", out, "insert or replace")
            for name, q in quotes.items():
                con.execute("insert or replace into currencies values (?, ?)", [name, q.get("currency")])
                con.execute("insert or replace into names values (?, ?)", [name, company_name(q.get("longName") or q.get("shortName") or name)])

    def quotes(self, symbols: list[str]) -> dict[str, dict]:
        """Yahoo's live quote for many symbols in one request: price, last close, change, market value, currency."""
        def load():
            from yfinance.data import YfData

            out = {}
            try:
                for at in range(0, len(symbols), 250):
                    got = YfData().get("https://query1.finance.yahoo.com/v7/finance/quote", params={
                        "symbols": ",".join(symbols[at:at + 250]),
                        "fields": "marketCap,regularMarketChangePercent,regularMarketPrice,regularMarketPreviousClose,"
                                  "regularMarketTime,fiftyTwoWeekChangePercent,shortName,longName,currency"})
                    out.update({q["symbol"]: clean(q) for q in got.json()["quoteResponse"]["result"]})
            except Exception as exc:
                raise Refused(f"Yahoo Finance did not answer: {str(exc)[:200]}") from exc
            return out
        return self.fresh(("quotes", *symbols), 45, load)

    def to_now(self, symbol: str, rows: list) -> tuple[list, float | None]:
        """The candles brought up to the live price, and the close before their last session.

        No close when Yahoo's quote is about another session: guessing one from the candles could flip the sign.
        """
        q = self.quotes([symbol]).get(symbol) or {}
        at, price = q.get("regularMarketTime"), q.get("regularMarketPrice")
        own = at and datetime.fromtimestamp(at + q.get("gmtOffSetMilliseconds", 0) / 1000, timezone.utc).date().isoformat()
        if not own or not price or own != rows[-1][0][:10]:
            return rows, None
        when, first, high, low, _, volume = rows[-1]
        return [*rows[:-1], [when, first, max(high, price), min(low, price), price, volume]], q.get("regularMarketPreviousClose")

    def members(self, index: str) -> list[dict]:
        """An index's companies with their sectors. A list read before stands in when Wikipedia cannot be read."""
        page, suffix = INDEXES[index]

        def load():
            import httpx

            got = httpx.get(f"https://en.wikipedia.org/wiki/{page}", timeout=20, follow_redirects=True,
                            headers={"User-Agent": "HermesMarketDesk/1.1 (https://github.com/NousResearch/hermes-labs-plugins)"})
            got.raise_for_status()
            rows = index_rows(got.text, suffix)
            if len(rows) < 25:
                raise ValueError("the page has no list of members")
            self.replace("index_members", "index_symbol = ?", [index], [(index, *r, i) for i, r in enumerate(rows)])
        failed = None
        try:
            self.refresh(f"members:{index}", 7 * 86400, load)
        except Exception as exc:
            failed = exc
        rows = self.rows("select symbol, name, sector, industry from index_members where index_symbol = ? order by position", [index])
        if not rows:
            raise Refused(f"The index's members could not be read from Wikipedia: {str(failed)[:160]}")
        return rows

    def prices(self, symbols: list[str]) -> None:
        self.refresh("prices:" + ",".join(sorted(symbols)), 600, lambda: self.load_prices(symbols))

    def fresh(self, key: tuple, max_age: float, load):
        """Keep a live answer in memory for a moment, so several panels asking the same thing share one download."""
        with self.db_lock:
            lock = self.key_locks.setdefault(repr(key), threading.Lock())
        with lock:
            at, value = self.live.get(key, (0.0, None))
            if time.monotonic() - at > max_age or not value:  # an empty answer is asked again
                value = load()
                self.live[key] = (time.monotonic(), value)
            return value

    def bars(self, symbols: list[str], interval: str) -> dict[str, list]:
        """The last sessions as ``[time, open, high, low, close, volume]``, in each exchange's own time."""
        def load():
            got: dict[str, list] = {}
            for r in self.openbb("EquityHistorical", symbol=",".join(symbols), interval=interval,
                                 start_date=(date.today() - timedelta(days=6)).isoformat(),
                                 end_date=(date.today() + timedelta(days=1)).isoformat()):
                if None not in (r["open"], r["high"], r["low"], r["close"]):
                    got.setdefault(r.get("symbol") or symbols[0], []).append(
                        [r["date"][:16], r["open"], r["high"], r["low"], r["close"], r["volume"] or 0])
            return got
        return self.fresh(("bars", interval, *symbols), 45, load)

    def curve(self) -> list[dict]:
        """The Treasury's own daily curve. Early January has no rows for the new year yet, so last year is asked too."""
        def load():
            import csv
            import httpx

            for year in (date.today().year, date.today().year - 1):
                got = httpx.get("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                                f"daily-treasury-rates.csv/{year}/all", timeout=15, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"},
                                params={"type": "daily_treasury_yield_curve", "field_tdr_date_value": year, "_format": "csv"})
                got.raise_for_status()
                newest = next(csv.DictReader(got.text.splitlines()), None)
                if newest:
                    day = datetime.strptime(newest["Date"], "%m/%d/%Y").date().isoformat()
                    self.replace("yields", "true", [], [(day, t.replace(" Mo", "m").replace(" Yr", "y"), float(newest[t]), i)
                                                        for i, t in enumerate(CURVE) if newest.get(t)])
                    return
        try:
            self.refresh("yields", 3600, load)
        except Exception as exc:  # the page has Yahoo's four points to fall back on
            print(f"treasury.gov: {type(exc).__name__}: {str(exc)[:160]}", file=sys.stderr)
        return self.rows("select date, term, rate from yields order by position")

    def currency(self, symbol: str) -> str | None:
        found = self.rows("select currency from currencies where symbol = ?", [symbol])
        return found[0]["currency"] if found else None

    def news(self, symbol: str) -> list[dict]:
        def load():
            rows = self.openbb("CompanyNews", symbol=symbol, limit=15)
            self.replace("news", "symbol = ?", [symbol],
                         [(symbol, r["date"][:19], r["title"], r.get("source") or "", r.get("url") or "") for r in rows])
        self.refresh(f"news:{symbol}", 900, load)
        return self.rows("select published, title, source, url from news where symbol = ? order by published desc", [symbol])

    # ---- SEC EDGAR ---------------------------------------------------------------------------------------------

    def company(self, symbol: str):
        if not self.email:
            raise Refused("SEC filings need a contact email first. Open Market Desk's Setup, or run "
                          "`hermes market-desk setup --email you@example.com`.")
        import edgar

        edgar.set_identity(f"Hermes Market Desk {self.email}")
        try:
            return edgar.Company(symbol)
        except Exception as exc:
            if type(exc).__name__ == "CompanyNotFoundError":
                raise Refused(f"The SEC has no company filing under {symbol}.") from None
            if "403" in str(exc):
                raise Refused(f"The SEC refused the contact email {self.email!r}. Use a real address that is not a "
                              "no-reply one.") from None
            raise

    def filings(self, symbol: str) -> list[dict]:
        def load():
            with self.edgar_lock:
                found = self.company(symbol).get_filings(form=[*REPORTS, *EVENTS]).head(40)
                rows = [(symbol, f.form, str(f.filing_date), f.accession_no, f.homepage_url) for f in found]
            self.replace("filings", "symbol = ?", [symbol], rows)
        self.refresh(f"filings:{symbol}", 1800, load)
        return self.rows("select form, filed, accession, url from filings where symbol = ? order by filed desc, form", [symbol])

    def financials(self, symbol: str) -> list[dict]:
        def load():
            rows, units, spans = [], {}, {}
            with self.edgar_lock:
                company = self.company(symbol)
                # Some foreign companies tag both their own currency and a dollar translation, and one statement can
                # mix the two, so each figure takes the currency the filing tagged that exact figure with.
                for fact in company.get_facts() or ():
                    if fact.numeric_value is not None and re.fullmatch(r"[A-Z]{3}", str(fact.unit)):
                        units.setdefault(float(fact.numeric_value), set()).add(fact.unit)
                        if getattr(fact, "period_start", None) and getattr(fact, "period_end", None):
                            days = (date.fromisoformat(str(fact.period_end)[:10]) - date.fromisoformat(str(fact.period_start)[:10])).days
                            spans.setdefault(float(fact.numeric_value), set()).add(days)
                every = set().union(*units.values())
                for options in ({"period": "quarterly", "periods": 8}, {"periods": 5}):
                    frame = company.income_statement(as_dataframe=True, **options)
                    if frame is None or "label" not in getattr(frame, "columns", ()):
                        continue
                    periods = [c for c in frame.columns if re.fullmatch(r"(Q\d|FY) \d{4}", str(c))]
                    records = frame.to_dict("records")
                    if "quarterly" in options.values():  # a half year filed on a 6-K can come back labelled as a quarter
                        def spanned(p):
                            seen = [spans[float(r[p])] for r in records if isinstance(r[p], (int, float)) and abs(r[p]) > 1e6 and float(r[p]) in spans]
                            return not seen or any(80 <= days <= 100 for s in seen for days in s)
                        periods = [p for p in periods if spanned(p)]
                    for at, row in enumerate(records):
                        for p in periods:
                            if isinstance(row[p], (int, float)) and math.isfinite(row[p]):
                                tagged = every if len(every) == 1 else units.get(float(row[p]), ())
                                rows.append((symbol, p, row["label"], float(row[p]),
                                             next(iter(tagged)) if len(tagged) == 1 else None, at))
            self.replace("financials", "symbol = ?", [symbol], rows)
        self.refresh(f"financials:{symbol}", 21600, load)
        return self.rows("select period, line, value, currency from financials where symbol = ? order by right(period, 4) desc, "
                         "period desc, position", [symbol])

    def insiders(self, symbol: str) -> list[dict]:
        def load():
            rows = []
            with self.edgar_lock:
                for filing in list(self.company(symbol).get_filings(form="4").head(12)):
                    for r in filing.obj().to_dataframe().to_dict("records"):
                        if not r.get("Transaction Type"):
                            continue  # a first-ownership or holdings-only form has no trade in it
                        numbers = [float(r[k]) if isinstance(r.get(k), (int, float)) and math.isfinite(r[k]) else None
                                   for k in ("Shares", "Price")]
                        rows.append((symbol, str(r["Date"])[:10], str(r["Insider"]), str(r["Transaction Type"]),
                                     *numbers, filing.accession_no))
            self.replace("insiders", "symbol = ?", [symbol], rows)
        self.refresh(f"insiders:{symbol}", 3600, load)
        return self.rows("select date, name, type, shares, price, accession from insiders where symbol = ? "
                         "order by date desc", [symbol])

    def holdings(self, manager: str) -> list[dict]:
        def load():
            with self.edgar_lock:
                found = self.company(manager).get_filings(form="13F-HR")
                if not len(found):
                    raise Refused(f"{manager} files no 13F fund holdings with the SEC.")
                filing = found.latest()
                rows = [(manager, str(filing.filing_date), str(r["Issuer"]), str(r.get("Ticker") or ""),
                         float(r["SharesPrnAmount"]), float(r["Value"]), filing.accession_no, filing.homepage_url)
                        for r in filing.obj().holdings.to_dict("records")]
            self.replace("holdings", "manager = ?", [manager], rows)
        self.refresh(f"holdings:{manager}", 21600, load)
        return self.rows("select issuer, ticker, shares, value, filed, url from holdings where manager = ? "
                         "order by value desc", [manager])

    def newest_report(self, symbol: str):
        found = self.company(symbol).get_filings(form=["10-Q", "10-K"])
        if not len(found):
            raise Refused(f"{symbol} files no 10-Q or 10-K, so its statement cannot be read this way.")
        return found.latest()

    def flow(self, symbol: str) -> dict:
        """The newest reported period from revenue to net income, for a company that reports a cost of revenue."""
        def load():
            with self.edgar_lock:
                filing = self.newest_report(symbol)
                statement = filing.xbrl().statements.income_statement()
                frame = statement.to_dataframe() if statement is not None else None
            if frame is None:
                raise Refused(f"{symbol}'s newest report has no income statement data.")
            dated = [c for c in frame.columns if re.match(r"\d{4}-\d\d-\d\d", str(c))]
            column = next((c for c in dated if "YTD" not in str(c)), dated[0])
            rows = [{"concept": str(r["concept"]).split("_", 1)[-1], "label": r["label"], "axis": r.get("dimension_axis"),
                     "whole": not r.get("dimension"), "value": clean(r[column])} for r in frame.to_dict("records")]

            def pick(*names):
                return next(((r["concept"], r["value"]) for n in names for r in rows
                             if r["whole"] and r["concept"] == n and r["value"] is not None), (None, None))

            concept, revenue = pick("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet")
            cost = pick("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold")[1]
            gross = pick("GrossProfit")[1]
            operating, net = pick("OperatingIncomeLoss")[1], pick("NetIncomeLoss", "ProfitLoss")[1]
            if gross is None and None not in (revenue, cost):
                gross = revenue - cost
            if None in (revenue, gross, operating, net):
                raise Refused(f"{symbol} does not report revenue, cost and operating income the way this picture needs. "
                              "Banks and insurers usually do not.")
            if min(gross, operating, net) <= 0 or net > operating * 1.5:
                raise Refused(f"{symbol} lost money, or earned most of it outside its business, in this period. "
                              "A flow would mislead, so it is not drawn.")
            research = pick("ResearchAndDevelopmentExpense",
                            "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost")[1]
            rest = gross - operating - (research or 0)
            spent = ([["Research", research]] if research else []) + ([["Overhead" if research else "Operating costs", rest]]
                                                                      if rest > 0 else [])
            return {"form": filing.form, "end": str(column)[:10], "filed": str(filing.filing_date),
                    "accession": filing.accession_no, "revenue": revenue, "parts": revenue_parts(rows, concept, revenue),
                    "gross": gross, "cost": revenue - gross, "operating": operating, "net": net, "spent": spent}
        return self.fresh(("flow", symbol), 3600, load)

    def page(self, symbol: str) -> dict:
        """The income statement as filed, and the passage Hermes reads for it."""
        def load():
            import warnings

            from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

            warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)  # inline XBRL is XHTML, and reads fine
            with self.edgar_lock:
                filing = self.newest_report(symbol)
                html = filing.html() or ""
            best: list = []
            for table in BeautifulSoup(html, "lxml").find_all("table"):
                text = table.get_text(" ", strip=True).lower()
                if not all(re.search(p, text) for p in ("per share", "diluted", r"net (income|loss|earnings)", "revenue|sales|interest income")) \
                        or "selected" in text:
                    continue
                rows = []
                for line in table.find_all("tr"):
                    cells = [c.get_text(" ", strip=True) for c in line.find_all(["td", "th"])]
                    cells = [c for c in cells if c not in ("", "$", ")", "%")]
                    if cells:
                        rows.append([cells[0], *[c + ")" if c.startswith("(") and ")" not in c else c for c in cells[1:5]]])
                if sum(len(r) > 1 for r in rows) >= 8:
                    best = rows[:40]
                    break
            if not best:
                raise Refused(f"No income statement table was found in {symbol}'s newest {filing.form}.")
            doc = self.read_filing(symbol, filing.accession_no)
            names = [flat(r[0]) for r in best if len(r) > 1 and len(r[0]) > 5]
            held = max(self.rows("select n, body from passages where doc = ? order by n", [doc]),
                       key=lambda p: sum(n in flat(p["body"]) for n in names))
            return {"title": f"{symbol} {filing.form}", "filed": str(filing.filing_date), "doc": doc, "rows": best,
                    "n": held["n"], "text": held["body"][:4000]}
        return self.fresh(("page", symbol), 3600, load)

    # ---- documents and search ----------------------------------------------------------------------------------

    def store_doc(self, doc: tuple, passages: list[tuple]) -> None:
        with self.db() as con:
            con.execute("begin")
            con.execute("delete from passages where doc = ?", [doc[0]])
            write(con, "passages", [(doc[0], n, s, b) for n, (s, b) in enumerate(passages, 1)])
            con.execute("insert or replace into docs values (?,?,?,?,?,?,?)", doc)
            con.execute("commit")
        self.index.clear()

    def read_filing(self, symbol: str, accession: str) -> str:
        """Split one filing into numbered passages, once."""
        if self.rows("select 1 from docs where doc = ?", [accession]):
            return accession
        known = next((f for f in self.filings(symbol) if f["accession"] == accession), None)
        if known is None:
            raise Refused(f"{accession} is not among {symbol}'s recent reports.")
        with self.edgar_lock:
            if self.rows("select 1 from docs where doc = ?", [accession]):
                return accession
            filing = next(f for f in self.company(symbol).get_filings(form=known["form"]).head(40)
                          if f.accession_no == accession)
            passages = []
            if known["form"] in REPORTS:
                report = filing.obj()
                for item in getattr(report, "items", None) or []:
                    with contextlib.suppress(Exception):  # an item the parser cannot cut out: the others still read
                        passages += [(item, p) for p in paragraphs(str(report[item] or ""))]
            if not passages:
                passages = [("", p) for p in paragraphs(filing.markdown() or "")]
            if known["form"] in EVENTS:  # the news in an 8-K is usually its attached press release
                for exhibit in filing.exhibits:
                    if str(exhibit.document_type).upper().startswith("EX-99"):
                        with contextlib.suppress(Exception):
                            passages += [(str(exhibit.document_type), p) for p in paragraphs(exhibit.markdown() or "")]
        if not passages:
            raise Refused(f"No readable text in {known['form']} {accession}.")
        self.store_doc((accession, "filing", symbol, known["form"], f"{symbol} {known['form']}", known["filed"],
                        known["url"]), passages)
        return accession

    def default_docs(self, symbol: str, forms: list[str] | None) -> list[str]:
        """The newest annual report and the newest quarterly one, or the newest two of each form asked for."""
        filings, picked = self.filings(symbol), []
        for form in forms or REPORTS:
            picked += [f["accession"] for f in filings if f["form"] == form][:2 if forms else 1]
        if not picked:
            raise Refused(f"{symbol} has no {' or '.join(forms or REPORTS)} among its recent filings.")
        return [self.read_filing(symbol, a) for a in picked]

    # ---- operations --------------------------------------------------------------------------------------------

    def op_ping(self, **_):
        return {"ok": True}

    def op_markets(self, symbols, **_):
        symbols = [symbol_of(s) for s in symbols][:20]
        self.prices(symbols + list(YIELDS))
        rows = self.rows("select symbol, date, close from prices where symbol in (select unnest(?)) "
                         "and date >= current_date - 372 order by date", [symbols + list(YIELDS)])
        series: dict[str, dict] = {}
        for r in rows:
            series.setdefault(r["symbol"], {})[r["date"]] = r["close"]
        days = sorted({r["date"] for r in rows if r["symbol"] in symbols})
        out = {}
        for s in symbols:
            if s not in series:
                continue
            held, line = None, []
            for d in days:  # exchanges close on different days: carry the last close across a gap
                held = series[s].get(d, held)
                line.append(held)
            out[s] = line
        return {"dates": days, "series": out, "currency": {s: self.currency(s) for s in out}, "missing": [s for s in symbols if s not in out],
                "names": {r["symbol"]: r["name"] for r in self.rows("select * from names where symbol in (select unnest(?))", [symbols])},
                "yields": self.curve() or [{"term": name, "rate": list(series[s].values())[-1], "date": list(series[s])[-1]}
                           for s, name in YIELDS.items() if series.get(s)]}

    def op_news(self, symbol, **_):
        return self.news(symbol_of(symbol))

    def op_candles(self, symbol, interval="1m", **_):
        symbol = symbol_of(symbol)
        if interval == "1d":
            self.prices([symbol])
            rows = [[r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"] or 0] for r in self.rows(
                "select date, coalesce(open, close) as open, coalesce(high, close) as high, coalesce(low, close) as low, close, "
                "volume from prices where symbol = ? and date >= current_date - 372 order by date", [symbol])]
        elif interval in ("1m", "5m"):
            rows = self.bars([symbol], interval).get(symbol, [])
            rows = rows[-780:]
        else:
            raise Refused("Candles come in 1m, 5m or 1d.")
        if not rows:
            raise Refused(f"No {'daily' if interval == '1d' else 'minute'} prices for {symbol}.")
        if self.currency(symbol) is None:
            self.prices([symbol])
        rows, before = self.to_now(symbol, rows)
        return {"symbol": symbol, "rows": rows, "before": before, "currency": self.currency(symbol)}

    def op_minis(self, symbols, **_):
        """The newest session of every symbol, small enough to draw beside its name."""
        symbols = [symbol_of(s) for s in symbols][:20]
        self.prices(symbols)  # carries the names
        with contextlib.suppress(Refused):  # one request for all, instead of one each below
            for name, q in self.quotes(symbols).items():
                self.live[("quotes", name)] = (time.monotonic(), {name: q})
        out = {}
        for name, rows in sorted(self.bars(symbols, "5m").items(), key=lambda kv: symbols.index(kv[0])):
            rows, before = self.to_now(name, rows)
            today = rows[-1][0][:10]
            out[name] = {"day": today, "at": rows[-1][0], "last": rows[-1][4], "rows": [r for r in rows if r[0][:10] == today],
                         "before": before}
        if not out:
            raise Refused("Yahoo returned no prices for the watchlist just now.")
        return {"symbols": out, "names": {r["symbol"]: r["name"] for r in self.rows("select * from names")}}

    def op_map(self, index="^GSPC", symbols=(), **_):
        """Every company of an index, or of ``symbols``, with its size and move. Sizes are in one currency."""
        if symbols:
            symbols = [s for s in map(symbol_of, symbols[:20]) if not s.startswith("^")]
            known = {r["symbol"]: r for r in self.rows("select distinct on (symbol) symbol, name, sector, industry from index_members "
                                                       "order by symbol, index_symbol != '^GSPC'")}
            held = [known.get(s) or {"symbol": s, "name": "", "sector": "Other", "industry": ""} for s in symbols]
        elif index in INDEXES:
            held = self.members(index)
        else:
            raise Refused("The map knows " + ", ".join(INDEXES) + ", and the watchlist.")
        quotes = self.quotes([m["symbol"] for m in held])
        money = {q.get("currency") for q in quotes.values()} - {None}
        rate = {"USD": 1.0}
        if len(money) > 1:
            pairs = {c: f"{c.upper()}USD=X" for c in money if c != "USD"}  # Yahoo gives market value in pounds even for prices in pence
            fx = self.quotes(sorted(pairs.values()))
            rate.update({c: (fx.get(p) or {}).get("regularMarketPrice") for c, p in pairs.items()})
        out = []
        for m in held:
            q = quotes.get(m["symbol"]) or {}
            size = q.get("marketCap") and (q["marketCap"] * (rate.get(q.get("currency")) or 0) if len(money) > 1 else q["marketCap"])
            if size and q.get("regularMarketChangePercent") is not None:
                out.append([m["symbol"], m["name"] or company_name(q.get("longName") or m["symbol"]), m["sector"], m["industry"], size,
                            q["regularMarketPrice"], q["regularMarketChangePercent"], q.get("fiftyTwoWeekChangePercent"), q.get("currency")])
        if not out:
            raise Refused("Yahoo returned no market values just now.")
        most = quotes[max(out, key=lambda r: r[4])[0]]  # the time where the biggest one trades
        at = (most.get("regularMarketTime") or 0) + most.get("gmtOffSetMilliseconds", 0) / 1000
        return {"rows": out, "missing": len(held) - len(out), "currency": "USD" if len(money) > 1 else next(iter(money), None),
                "at": datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M")}

    def op_months(self, symbol="^GSPC", **_):
        """Every month's change since 1999, or since the symbol began trading."""
        symbol = symbol_of(symbol)
        rows = self.fresh(("months", symbol), 3600, lambda: self.openbb(
            "EquityHistorical", symbol=symbol, interval="1M", start_date="1998-11-01"))
        rows = [r for r in rows if r["close"]]
        return {"symbol": symbol, "months": [[int(b["date"][:4]), int(b["date"][5:7]), round(100 * (b["close"] / a["close"] - 1), 2)]
                                             for a, b in zip(rows, rows[1:]) if b["date"] >= "1999"]}

    def op_flow(self, symbol, **_):
        return self.flow(symbol_of(symbol))

    def op_page(self, symbol, **_):
        return self.page(symbol_of(symbol))

    def op_company(self, symbol, parts=("filings", "financials", "insiders"), **_):
        """Each part stands alone: a fund has no insiders, a foreign filer no quarters, and the rest still shows."""
        symbol, out = symbol_of(symbol), {"symbol": "", "errors": {}}
        out["symbol"] = symbol
        for part in parts:
            try:
                out[part] = getattr(self, part)(symbol)
            except Refused as exc:
                out["errors"][part] = str(exc)
            except Exception as exc:
                out["errors"][part] = f"Could not read this from the SEC ({type(exc).__name__}: {str(exc)[:160]})"
        return out

    def op_data(self, symbols, include, **_):
        """What the agent's lookup tool returns: a short summary, with the full rows left in the tables."""
        out: dict = {}
        symbols = [symbol_of(s) for s in symbols][:20]
        if "prices" in include:
            self.prices(symbols)
            out["prices"] = self.rows(
                "select symbol, max(date) as last_date, round(max_by(close, date), 2) as last_close, "
                "round(100 * (max_by(close, date) / arg_max(close, date) filter (date < (select max(date) from prices q "
                "where q.symbol = p.symbol)) - 1), 2) as day_pct, "
                "round(100 * (max_by(close, date) / min_by(close, date) filter (date >= current_date - 31) - 1), 1) as month_pct, "
                "round(100 * (max_by(close, date) / min_by(close, date) - 1), 1) as year_pct, round(min(close), 2) as year_low, "
                "round(max(close), 2) as year_high, (select currency from currencies c where c.symbol = p.symbol) as currency "
                "from prices p where symbol in (select unnest(?)) "
                "and date >= current_date - 366 group by symbol order by symbol", [symbols])
        for symbol in symbols:
            wanted = [p for p in ("filings", "financials", "insiders") if p in include]
            got = self.op_company(symbol, wanted) if wanted else {"errors": {}}
            if "financials" in got:
                keep = [p for p in dict.fromkeys(r["period"] for r in got["financials"])]
                keep = [p for p in keep if p[0] == "Q"][:4] + [p for p in keep if p[0] == "F"][:2]
                table: dict = {}
                for r in got["financials"]:
                    if r["period"] in keep:
                        row = table.setdefault(r["line"], {"currency": r["currency"]})
                        row[r["period"]] = r["value"]
                        if row["currency"] != r["currency"]:
                            row["currency"] = "mixed or unknown: see the currency column in financials"
                got["financials"] = dict(list(table.items())[:16])
            for part, cap in (("filings", 12), ("insiders", 15)):
                if part in got:
                    got[part] = got[part][:cap]
            if "news" in include:
                got["news"] = self.news(symbol)[:8]
            if "holdings" in include:
                try:
                    rows = self.holdings(symbol)
                    got["holdings"] = {"positions": len(rows), "filed": rows[0]["filed"], "url": rows[0]["url"], "largest": [
                        {k: r[k] for k in ("issuer", "ticker", "shares", "value")} for r in rows[:15]]} if rows else {}
                except Refused as exc:
                    got["errors"]["holdings"] = str(exc)
            got.pop("symbol", None)
            if not got["errors"]:
                got.pop("errors")
            if got:
                out[symbol] = got
        return out

    def op_search(self, query, symbol="", doc="", forms=None, limit=6, **_):
        if doc:
            docs = [doc]
            if not self.rows("select 1 from docs where doc = ?", [doc]):
                if not symbol:
                    raise Refused(f"No document {doc!r} here yet.")
                docs = [self.read_filing(symbol_of(symbol), doc)]
        elif symbol:
            docs = self.default_docs(symbol_of(symbol), forms)
        else:
            docs = [r["doc"] for r in self.rows("select doc from docs order by doc")]
            if not docs:
                raise Refused("Nothing to search yet. Name a company, or add a file first.")
        key = tuple(sorted(docs))
        store = self.index.get(key)
        if store is None:
            from haystack import Document
            from haystack.document_stores.in_memory import InMemoryDocumentStore

            store = InMemoryDocumentStore()
            store.write_documents([
                Document(id=f"{r['doc']}#{r['n']}", content=r["body"], meta=r) for r in self.rows(
                    "select p.doc, p.n, p.section, p.body, d.title, d.form, d.filed, d.url, d.kind from passages p "
                    "join docs d using (doc) where p.doc in (select unnest(?))", [list(key)])])
            while len(self.index) >= 4:
                self.index.pop(next(iter(self.index)))
            self.index[key] = store
        from haystack.components.retrievers.in_memory import InMemoryBM25Retriever

        limit = max(1, min(int(limit), 20))
        # The ranking matches whole words, so ask for the singular and the plural of each.
        query = " ".join([str(query), *(w[:-1] if w.endswith("s") else w + "s" for w in re.findall(r"[A-Za-z]{4,}", str(query)))])
        found = InMemoryBM25Retriever(store).run(query=query, top_k=limit * 3)["documents"]
        best: dict[str, object] = {}
        for f in found:  # reports repeat whole paragraphs from one to the next: keep the newest copy
            if (f.score or 0) > 0:
                same = flat(f.content)
                if same not in best or f.meta["filed"] > best[same].meta["filed"]:
                    best[same] = f
        return {"searched": docs, "passages": [
            {"ref": f.id, "score": round(f.score, 2), **{k: f.meta[k] for k in ("title", "section", "filed", "url")}, "text": f.content}
            for f in list(best.values())[:limit]]}

    def op_document(self, doc, symbol="", **_):
        if symbol and not self.rows("select 1 from docs where doc = ?", [doc]):
            self.read_filing(symbol_of(symbol), doc)
        head = self.rows("select * from docs where doc = ?", [doc])
        if not head:
            raise Refused("That document is not in Market Desk any more.")
        return {**head[0], "passages": self.rows("select n, section, body from passages where doc = ? order by n", [doc])}

    def op_library(self, **_):
        return {"docs": self.rows("select d.*, count(p.n) as passages from docs d left join passages p using (doc) "
                                  "group by all order by d.kind, d.filed desc"),
                "tables": self.tables(),
                "boards": self.rows("select id, created, question from boards order by created desc limit 50")}

    def tables(self) -> list[dict]:
        out = []
        with self.db() as con:
            names = [r[0] for r in con.execute("select table_name from duckdb_tables() where not internal order by 1").fetchall()]
            for name in names:
                if name in INTERNAL:
                    continue
                columns = [r[0] for r in con.execute("select column_name from duckdb_columns() where table_name = ? "
                                                     "order by column_index", [name]).fetchall()]
                quoted = '"' + name.replace('"', '""') + '"'
                out.append({"name": name, "rows": con.execute(f"select count(*) from {quoted}").fetchone()[0],
                            "columns": columns})
        return out

    def op_add_text(self, name, text, digest, **_):
        doc = "file-" + str(digest)[:12]
        passages = [("", p) for p in paragraphs(text)]
        if not passages:
            raise Refused(f"No readable text in {name}. A scanned document needs OCR first.")
        self.store_doc((doc, "file", "", "", str(name), date.today().isoformat(), ""), passages)
        return {"doc": doc, "title": name, "passages": len(passages)}

    def op_add_table(self, name, path, digest, **_):
        """A CSV or Parquet file becomes a table. Another file never replaces it, even one with the same name."""
        stem = "file_" + (re.sub(r"[^a-z0-9]+", "_", Path(name).stem.lower()).strip("_") or "data")[:40]
        reader = "read_parquet" if str(path).lower().endswith(".parquet") else "read_csv_auto"
        import duckdb

        with self.db() as con:
            taken = dict(con.execute("select tbl, digest from files").fetchall())
            table = next((t for t, d in taken.items() if d == digest), None) or next(
                t for t in (stem, *(f"{stem}_{n}" for n in range(2, 10000))) if t not in taken)
            try:
                con.execute(f'create or replace table "{table}" as select * from {reader}(?)', [str(path)])
            except duckdb.Error as exc:
                raise Refused(f"DuckDB could not read {name}: {str(exc)[:200]}") from None
            con.execute("insert or replace into files values (?, ?, ?)", [table, str(name), str(digest)])
        return next(t for t in self.tables() if t["name"] == table)

    def select(self, sql: str) -> dict:
        """Run one read-only query with no reach outside the desk's own file."""
        import duckdb

        with self.db(read_only=True) as con:
            con.execute("set enable_external_access = false; set memory_limit = '1GB'; set threads = 4; "
                        "set lock_configuration = true")
            stop = threading.Timer(30, con.interrupt)
            stop.start()
            try:
                if len(con.extract_statements(sql)) != 1:
                    raise Refused("Send one query at a time.")
                cur = con.execute(sql)
                columns = [c[0] for c in cur.description or []]
                rows = cur.fetchmany(501)
            except duckdb.InterruptException:
                raise Refused("The query ran for 30 seconds and was stopped.") from None
            except duckdb.Error as exc:
                raise Refused(str(exc)[:500]) from None
            finally:
                stop.cancel()
        return {"columns": columns, "rows": clean(rows[:500]), "truncated": len(rows) > 500}

    def op_sql(self, sql, **_):
        sql = str(sql).strip().rstrip(";")
        got = self.select(sql)
        ref = "sql-" + hashlib.sha256(sql.encode()).hexdigest()[:10]
        with self.db() as con:
            con.execute("insert or replace into queries values (?, ?)", [ref, sql])
        return {"ref": ref, "sql": sql, **got}

    def op_cite(self, question, sources, unsettled=(), **_):
        """Check every quote against the passage it names, then keep the whole set as one evidence board."""
        kept, wrong = [], []
        for at, source in enumerate(sources, 1):
            ref, quote = str(source.get("ref", "")), str(source.get("quote", "")).strip()
            if ref.startswith("sql-"):
                found = self.rows("select sql from queries where ref = ?", [ref])
                if not found:
                    wrong.append(f"source {at}: no query {ref}; run it with market_sql first")
                    continue
                got = self.select(found[0]["sql"])
                kept.append({"kind": "query", "ref": ref, "title": str(source.get("title") or "Query"), "sql": found[0]["sql"],
                             "columns": got["columns"], "rows": got["rows"][:12]})
                continue
            doc, _, n = ref.rpartition("#")
            found = self.rows("select p.n, p.section, p.body, d.* from passages p join docs d using (doc) "
                              "where p.doc = ? and p.n = ?", [doc, int(n)]) if n.isdigit() else []
            if not found:
                wrong.append(f"source {at}: no passage {ref!r}")
            elif len(quote) < 12 or flat(quote) not in flat(found[0]["body"]):
                wrong.append(f"source {at}: the quote is not in passage {ref}. Copy it word for word")
            else:
                f = found[0]
                kept.append({"kind": "passage", "ref": ref, "doc": doc, "n": f["n"], "title": f["title"], "filed": f["filed"],
                             "section": f["section"], "quote": quote, "url": f["url"]})
        if wrong or not kept:
            raise Refused("Nothing was saved. " + ("; ".join(wrong) or "Give at least one source") + ".")
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        board = {"id": hashlib.sha256((now + question).encode()).hexdigest()[:10], "created": now, "question": question,
                 "sources": kept, "unsettled": [str(u) for u in unsettled or ()][:8]}
        with self.db() as con:
            con.execute("insert into boards values (?,?,?,?)", [board["id"], now, question, json.dumps(board)])
        return board

    def op_answer(self, id, text, **_):
        """Keep the finished answer with its sources, so a panel can show it again."""
        board = {**self.op_board(id), "answer": str(text)[:20000]}
        with self.db() as con:
            con.execute("update boards set payload = ? where id = ?", [json.dumps(board), id])
        return {"ok": True}

    def op_board(self, id, **_):
        found = self.rows("select payload from boards where id = ?", [id])
        if not found:
            raise Refused("Those sources are not in Market Desk any more.")
        try:
            board = json.loads(found[0]["payload"])
        except ValueError:
            raise Refused("Those sources are unreadable in Market Desk.")
        if not isinstance(board, dict):
            raise Refused("Those sources are unreadable in Market Desk.")
        return board


def main() -> None:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["HAYSTACK_TELEMETRY_ENABLED"] = "False"
    os.environ["EDGAR_LOCAL_DATA_DIR"] = str(folder / "edgar")
    # Libraries print; the protocol owns the real stdout.
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    with contextlib.suppress(Exception):
        import yfinance

        yfinance.set_tz_cache_location(str(folder / "yahoo"))
    desk, write_lock, busy = Desk(folder), threading.Lock(), [0, time.monotonic()]

    def answer(request: dict) -> None:
        try:
            desk.email = request.get("email") or ""
            op = getattr(desk, "op_" + str(request.get("op")), None)
            if op is None:
                raise Refused(f"unknown operation {request.get('op')!r}")
            reply = {"id": request["id"], "ok": True, "result": clean(op(**request.get("args") or {}))}
        except Refused as exc:
            reply = {"id": request["id"], "ok": False, "error": str(exc)}
        except Exception as exc:
            import traceback

            traceback.print_exc()
            reply = {"id": request["id"], "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        with write_lock:
            out.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out.flush()
            busy[0] -= 1
            busy[1] = time.monotonic()

    def idle() -> None:
        while True:
            time.sleep(30)
            with write_lock:
                if not busy[0] and time.monotonic() - busy[1] > 900:
                    os._exit(0)

    threading.Thread(target=idle, daemon=True).start()
    with ThreadPoolExecutor(6) as pool:
        for line in sys.stdin:
            if line.strip():
                with write_lock:
                    busy[0] += 1
                pool.submit(answer, json.loads(line))
    os._exit(0)


if __name__ == "__main__":
    main()
