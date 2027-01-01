"""The assembled snapshot: section classification, rendering, JSON shape, and that building
it writes nothing to the home it reads."""

from __future__ import annotations

import json
import os
import time

from inbox_plugin import report
from inbox_seed import (
    DEAD_PID, add_delegations, add_kanban_tasks, add_loops, make_state_db, tree, write_cron,
    write_leases, write_processes,
)


def _seed_everything(home):
    now = time.time()
    write_processes(home, [
        {"session_id": "live", "command": "npm run dev", "pid": os.getpid(), "pid_scope": "host",
         "started_at": now},
        {"session_id": "dead", "command": "y", "pid": DEAD_PID, "pid_scope": "host", "started_at": now},
    ])
    add_delegations(home, [
        ("run", "running", now, None, "pending", 0, '{"goal": "scan the repo"}'),
        ("done", "completed", now - 60, now - 10, "pending", 0, "{}"),
    ])
    write_cron(home, [
        {"id": "j1", "name": "ok", "enabled": True, "last_status": "ok", "next_run_at": "soon"},
        {"id": "j2", "name": "bad", "enabled": True, "last_status": "error", "last_error": "boom"},
    ])
    write_leases(home, [{"lease_id": "l", "session_id": "s1", "surface": "cli", "pid": os.getpid(),
                         "started_at": now}])
    add_kanban_tasks([("t_blk", "Blocked card", "blocked"), ("t_run", "Running card", "running")])


def test_sections_classified(hermes_home):
    _seed_everything(hermes_home)
    data = report.build_inbox()

    assert data["home"] == str(hermes_home)
    assert {i["id"] for i in data["attention"]} == {"dead", "j2", "t_blk"}
    assert {i["id"] for i in data["in_progress"]} == {"live", "run", "t_run"}
    assert [i["id"] for i in data["finished_undelivered"]] == ["done"]
    assert [s["session_id"] for s in data["sessions"]] == ["s1"]
    assert set(data["sources"].values()) == {"read"}


def test_render_lists_every_section(hermes_home):
    _seed_everything(hermes_home)
    text = report.render_inbox(report.build_inbox())
    for needle in ("Needs attention (3)", "GONE (stale checkpoint)", "last run FAILED: boom",
                   "kanban t_blk  [blocked]", "In progress (3)", "npm run dev",
                   "Finished, result not yet delivered (1)", "(result awaiting delivery)",
                   "Scheduled (1 active job(s))", "ok  next: soon", "Open surfaces (1)"):
        assert needle in text, needle
    assert "Not read" not in text


def test_empty_home_all_clear_and_sources_named(hermes_home):
    data = report.build_inbox()
    assert data["attention"] == [] and data["in_progress"] == [] and data["finished_undelivered"] == []
    assert data["sources"] == {name: "absent" for name in report.SOURCE_LABELS}
    text = report.render_inbox(data)
    assert "nothing — all clear" in text and "nothing running in the background" in text
    assert "async delegations (state.db): absent" in text
    json.dumps(data)


def test_reading_writes_nothing(hermes_home):
    _seed_everything(hermes_home)
    before = tree(hermes_home)
    report.build_inbox()
    assert tree(hermes_home) == before


def test_empty_home_stays_empty(hermes_home):
    report.build_inbox()
    assert list(hermes_home.iterdir()) == []


def test_state_db_without_delegation_table_degrades(hermes_home):
    # A state.db from a build that predates async delegations: the section is skipped, the rest
    # of the inbox still renders.
    make_state_db(hermes_home).close()
    import sqlite3

    conn = sqlite3.connect(hermes_home / "state.db")
    conn.execute("DROP TABLE async_delegations")
    conn.commit()
    conn.close()
    data = report.build_inbox()
    assert data["sources"]["delegations"].startswith("unreadable")
    assert "Needs attention (0)" in report.render_inbox(data)


def test_loops_and_refused_fire_reach_attention(hermes_home):
    now = time.time()
    add_loops(hermes_home, [
        ("overdue", {"prompt": "watch the deploy", "status": "active",
                     "next_due_at": now - 3600, "ticks_fired": 7}),
        ("paused", {"prompt": "poll the DB", "status": "paused",
                    "paused_reason": "reached max_ticks (100)", "ticks_fired": 100}),
        ("unknown", {"prompt": "no status writer", "status": "unknown"}),
        ("waiting", {"prompt": "keep checking", "status": "active",
                     "next_due_at": now + 300, "ticks_fired": 2}),
    ])
    write_cron(hermes_home, [
        {"id": "backup", "name": "nightly-backup", "enabled": True, "last_status": "ok",
         "next_run_at": "2026-11-13T03:00:00+08:00",
         "last_fire_error": {"at": now, "detail": "the gateway is absent"}},
    ])

    data = report.build_inbox()
    assert {i["id"] for i in data["attention"]} == {"overdue", "paused", "unknown", "backup"}
    assert {i["id"] for i in data["in_progress"]} == {"waiting"}
    text = report.render_inbox(data)
    assert "overdue by 1h00m" in text
    assert "paused: reached max_ticks (100)" in text
    assert "unknown: no reason recorded" in text
    assert "last fire REFUSED: the gateway is absent" in text
    assert "next in " in text


def test_cron_delivery_outcomes_as_core_records_them(hermes_home):
    """Runs booked by core's own ``mark_job_run``: an undelivered result stays in attention after a
    later silent run turns ``last_status`` back to ok, and a queued send is not an alarm."""
    from cron.jobs import create_job, get_job, mark_job_run

    def job(name):
        return create_job(prompt="p", schedule="every 5m", name=name)["id"]

    lost, masked, queued, healthy = job("lost"), job("masked"), job("queued"), job("healthy")
    mark_job_run(lost, True, delivery_error="chat not found")
    mark_job_run(masked, True, delivery_error="bot was\nblocked")
    mark_job_run(masked, True, silent=True)
    mark_job_run(queued, True, status="delivery_queued")
    mark_job_run(healthy, True, delivery_error="chat not found")
    mark_job_run(healthy, True)  # a later delivered run clears it
    assert get_job(masked)["last_status"] == "ok"

    data = report.build_inbox()
    assert {i["id"] for i in data["attention"]} == {lost, masked}
    assert [i["id"] for i in data["finished_undelivered"]] == [queued]
    text = report.render_inbox(data)
    assert "cron 'lost'  result NOT DELIVERED: chat not found" in text
    assert "cron 'masked'  result NOT DELIVERED: bot was blocked" in text
    assert "cron 'queued'  (result awaiting delivery)" in text


def test_scheduled_header_matches_the_jobs_listed(hermes_home):
    """Enabled jobs without an upcoming run must not inflate the header; with none of
    them scheduled the section must not print a count and then list nothing."""
    write_cron(hermes_home, [
        {"id": "j1", "name": "ok", "enabled": True, "next_run_at": "soon"},
        {"id": "j2", "name": "one-shot done", "enabled": True},
    ])
    text = report.render_inbox(report.build_inbox())
    assert "Scheduled (1 active job(s))" in text
    assert "one-shot done" not in text

    write_cron(hermes_home, [{"id": "j2", "name": "one-shot done", "enabled": True}])
    text = report.render_inbox(report.build_inbox())
    assert "Scheduled" not in text


class TestFmtAge:
    def test_bool_is_not_a_duration(self):
        assert report.fmt_age(True) == "?"
        assert report.fmt_age(False) == "?"

    def test_numbers_still_format(self):
        assert report.fmt_age(0) == "0s"
        assert report.fmt_age(90.4) == "1m"
        assert report.fmt_age(3600) == "1h00m"
