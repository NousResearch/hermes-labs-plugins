"""Offline checks of the worker with its real libraries: the SQL guard, quote checking and search."""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from worker import Desk, Refused, company_name  # noqa: E402


def refused(call, *args, **kwargs):
    try:
        call(*args, **kwargs)
    except Refused as exc:
        return str(exc)
    raise AssertionError(f"not refused: {args} {kwargs}")


with tempfile.TemporaryDirectory() as folder:
    desk = Desk(Path(folder))
    outside = Path(folder) / "secret.csv"
    outside.write_text("a,b\n1,2\n", encoding="utf-8")
    long = " It is written out at length here so that it stands as a paragraph of its own in the document."
    text = f"Hopper revenue to China was $2.4\u00a0billion, NVIDIA\u2019s filing says.{long}\n\nGaming grew on new laptops.{long}\n\nCash was flat.{long}"
    doc = desk.op_add_text(name="note.pdf", text=text, digest="ab" * 32)["doc"]

    hits = desk.op_search(query="China revenue")["passages"]
    assert hits[0]["ref"] == f"{doc}#1", hits
    assert desk.op_search(query="laptop")["passages"][0]["ref"] == f"{doc}#2"  # the text says "laptops"

    assert desk.op_sql(sql="select 1 as one;")["rows"] == [[1]]
    for sql in (f"select * from read_csv('{outside.as_posix()}')", f"select * from '{outside.as_posix()}'",
                f"copy docs to '{(Path(folder) / 'out.csv').as_posix()}'", "create table t(a int)", "delete from docs",
                "select 1; select 2", "set enable_external_access = true", "attach 'x.db'", "install httpfs"):
        refused(desk.op_sql, sql=sql)
    assert not (Path(folder) / "out.csv").exists()

    query = desk.op_sql(sql="select count(*) as n from docs")["ref"]
    good = {"ref": f"{doc}#1", "quote": "revenue to China was $2.4 billion, NVIDIA's filing"}  # plain spaces and quotes still match
    board = desk.op_cite(question="China?", sources=[good, {"ref": query, "title": "Documents"}], unsettled=["the rest"])
    assert desk.op_board(id=board["id"]) == board and board["sources"][1]["rows"] == [[1]]
    assert "word for word" in refused(desk.op_cite, question="q", sources=[good, {"ref": f"{doc}#1", "quote": "China was $9.4 billion"}])
    assert "no passage" in refused(desk.op_cite, question="q", sources=[{"ref": f"{doc}#99", "quote": "x" * 20}])
    assert len(desk.op_library()["boards"]) == 1

    assert desk.op_add_table(name="My Trades.csv", path=str(outside), digest="1")["columns"] == ["a", "b"]
    assert desk.op_sql(sql="select b from file_my_trades")["rows"] == [[2]]
    outside.write_text("c\n9\n", encoding="utf-8")  # another file with the same name gets its own table
    assert desk.op_add_table(name="my_trades.csv", path=str(outside), digest="2")["name"] == "file_my_trades_2"
    assert desk.op_sql(sql="select b from file_my_trades")["rows"] == [[2]]

    # A year of 20 symbols must not hold the file long enough to lock out another Hermes window.
    year = [{"symbol": f"S{i}", "date": f"2026-{m:02}-{d:02}", "open": None, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 5}
            for i in range(20) for m in range(1, 13) for d in range(1, 26)]
    desk.openbb = lambda model, **_: year if model == "EquityHistorical" else [{"symbol": "S1", "currency": "JPY", "last_price": 1}]
    began = time.monotonic()
    desk.load_prices([f"S{i}" for i in range(20)])
    assert time.monotonic() - began < 10 and desk.op_sql(sql="select count(*) from prices")["rows"] == [[6000]]
    assert company_name("Advanced Micro Devices, Inc.") == "Advanced Micro Devices" and company_name("JP Morgan Chase & Co.") == "JP Morgan Chase"
    assert desk.currency("S1") == "JPY" and desk.currency("S2") is None

    # A foreign company can tag its own currency and a dollar translation: each figure keeps the one it was tagged with.
    import pandas as pd

    class Fact:
        def __init__(self, value, unit):
            self.numeric_value, self.unit = value, unit

    class Company:
        def get_facts(self):
            return [Fact(88.0, "USD"), Fact(2894.0, "TWD"), Fact(7.0, "USD"), Fact(7.0, "TWD")]

        def income_statement(self, period="annual", **_):
            return None if period == "quarterly" else pd.DataFrame(
                {"label": ["Total Revenue", "Gross profit", "Other"], "FY 2024": [88.0, 2894.0, 7.0]})

    desk.company = lambda symbol: Company()
    assert {r["line"]: r["currency"] for r in desk.financials("TSM")} == {"Total Revenue": "USD", "Gross profit": "TWD", "Other": None}
print("worker checks passed")
