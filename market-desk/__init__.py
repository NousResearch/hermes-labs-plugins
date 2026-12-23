"""Market Desk: prices, SEC filings and your own files on one desk, researched by your normal Hermes chat."""

from __future__ import annotations

import json

from . import desk

TOOLSET = "market_desk"


def _tool(name: str, description: str, properties: dict, required: list) -> dict:
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required}}


_TEXT = {"type": "string"}
_LIST = {"type": "array", "items": {"type": "string"}}

DATA = _tool(
    "market_data",
    "Look up public companies: a year of prices, SEC financials, filings list, insider trades, news, or a fund's 13F "
    "holdings. Returns a summary; full rows land in tables that market_sql can query.",
    {"symbols": {**_LIST, "description": "Tickers, e.g. NVDA. For holdings use the manager's own ticker, e.g. BRK-A."},
     "include": {"type": "array", "items": {"type": "string", "enum": ["prices", "financials", "filings", "insiders", "news",
                                                                         "holdings"]}}},
    ["symbols", "include"])
SEARCH = _tool(
    "market_search",
    "Search inside SEC filings or files added with market_add_file. Returns passages, each with a ref for market_cite. "
    "By default it reads the company's newest annual and quarterly reports.",
    {"query": {**_TEXT, "description": "Words likely to appear in the text; ranking is by keyword."},
     "symbol": _TEXT,
     "forms": {**_LIST, "description": "Limit to forms such as 8-K, 10-Q, 10-K, 20-F."},
     "doc": {**_TEXT, "description": "One document: an accession number, or the id market_add_file returned."},
     "limit": {"type": "integer", "default": 6}},
    ["query"])
SQL = _tool(
    "market_sql",
    "Run one read-only DuckDB query over the desk's tables: prices(symbol,date,open,high,low,close,volume), "
    "financials(symbol,period,line,value,currency), filings(symbol,form,filed,accession,url), "
    "insiders(symbol,date,name,type,shares,price), holdings(manager,filed,issuer,ticker,shares,value,url), "
    "news(symbol,published,title,source,url), currencies(symbol,currency) for prices, and file_* tables. Never add or "
    "compare amounts in different currencies. Load data with market_data first. Returns a ref for "
    "market_cite.",
    {"sql": _TEXT}, ["sql"])
ADD = _tool(
    "market_add_file",
    "Add the user's file to the desk. CSV and Parquet become a table; PDF, Word, Excel, PowerPoint and text become "
    "searchable passages.",
    {"path": _TEXT}, ["path"])
CITE = _tool(
    "market_cite",
    "Save the sources behind a market answer. Call it once, before the final answer. Quotes are checked word for word "
    "and refused if they differ. Returns how to show the numbered sources.",
    {"question": {**_TEXT, "description": "The user's question, short."},
     "sources": {"type": "array", "items": {"type": "object", "properties": {
         "ref": {**_TEXT, "description": "From market_search or market_sql."},
         "quote": {**_TEXT, "description": "For a passage: the exact sentence relied on."},
         "title": {**_TEXT, "description": "For a query: what it shows."}}, "required": ["ref"]}},
     "unsettled": {**_LIST, "description": "What these sources do not answer."}},
    ["question", "sources"])


def _data(args, cwd):
    return desk.call("data", symbols=args.get("symbols") or [], include=args.get("include") or ["prices"])


def _search(args, cwd):
    return desk.call("search", **{k: args[k] for k in ("query", "symbol", "forms", "doc", "limit") if args.get(k)})


def _sql(args, cwd):
    got = desk.call("sql", sql=args.get("sql") or "")
    return {**got, "rows": got["rows"][:100], "truncated": got["truncated"] or len(got["rows"]) > 100}


def _add(args, cwd):
    return desk.add_file(args.get("path") or "", cwd)


def _cite(args, cwd, surface=""):
    board = desk.call("cite", question=args.get("question") or "", sources=args.get("sources") or [],
                      unsettled=args.get("unsettled") or [])
    listed = [f"[{i}] {s['title']}" + (f", {s['section']}" if s.get("section") else "") + (f", {s['url']}" if s.get("url") else "")
              for i, s in enumerate(board["sources"], 1)]
    if surface == "desktop":
        links = " ".join(f"[{i}](#/market-desk?s={board['id']}-{i})" for i in range(1, len(listed) + 1))
        show = (f"Put the matching link right after each claim, copied exactly: {links}  Then end with this line alone in "
                f'its own paragraph: ::market-desk{{board="{board["id"]}"}}  It lists what is unsettled and opens the '
                "sources, so do not repeat them.")
    else:
        show = "Mark claims [1], [2]… in this order, then list these sources with their links and say what is unsettled."
    return {"board": board["id"], "sources": listed, "show": show}


def register(ctx) -> None:
    def call_of(name):
        try:
            return getattr(ctx, name)() or ""
        except Exception:
            return ""

    def bind(handler):
        def run(args, **_):
            try:
                extra = {"surface": call_of("session_surface")} if handler is _cite else {}
                return json.dumps(handler(args or {}, call_of("session_cwd"), **extra), ensure_ascii=False)
            except desk.DeskError as exc:
                return json.dumps({"error": str(exc)}, ensure_ascii=False)
        return run

    for schema, handler, emoji in ((DATA, _data, "📈"), (SEARCH, _search, "🔎"), (SQL, _sql, "🧮"), (ADD, _add, "📎"),
                                   (CITE, _cite, "🔗")):
        ctx.register_tool(name=schema["name"], toolset=TOOLSET, schema=schema, handler=bind(handler), emoji=emoji)
    ctx.register_cli_command("market-desk", "Set up and check Market Desk", _cli_args, _cli)


def _cli_args(parser) -> None:
    actions = parser.add_subparsers(dest="market_desk_action")
    setup = actions.add_parser("setup", help="Install the data tools (about 1.1 GB, kept apart from Hermes)")
    setup.add_argument("--email", help="Contact address the SEC asks for. Sent only to sec.gov.")
    actions.add_parser("status", help="Show whether it is ready")


def _cli(args) -> int:
    try:
        if getattr(args, "market_desk_action", None) == "setup":
            if args.email:
                desk.save_settings(email=args.email)
            print("Installing the data tools. This can take a few minutes.")
            desk.install()
        now = desk.status()
    except desk.DeskError as exc:
        print(exc)
        return 1
    print(f"Data tools: {'installed' if now['ready'] else 'not installed (hermes market-desk setup)'}")
    print(f"SEC contact email: {now['email'] or 'not set (hermes market-desk setup --email you@example.com)'}")
    return 0


__all__ = ["register"]
