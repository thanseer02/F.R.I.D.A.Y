"""Unit tests for task/note rule-based parser, relative dates, DST, month ends, and recurring rules."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from friday.core.tasks.parser import (
    next_recurrence_due,
    parse_note_summarize_request,
    parse_relative_datetime,
    parse_task_note_command,
)

FIXED_NOW = datetime(2026, 12, 1, 10, 0)  # Tuesday Dec 1, 2026


@pytest.mark.parametrize(
    "phrase,expected_action",
    [
        ("add milk to my list", "add_task"),
        ("Add eggs and bread to shopping list", "add_task"),
        ("add urgent pay electric bill to bills list", "add_task"),
        ("todo: call the bank tomorrow 5 pm", "add_task"),
        ("to-do: finish quarterly slides next Monday", "add_task"),
        ("task: water plants every weekday", "add_task"),
        ("add task review pull request in 2 hours", "add_task"),
        ("add a task to renew passport tomorrow at 9:30 am", "add_task"),
        ("todo: standup sync every Monday 10 am", "add_task"),
        ("todo check backups daily", "add_task"),
        ("show my tasks", "list_tasks"),
        ("list tasks in work", "list_tasks"),
        ("what are my tasks?", "list_tasks"),
        ("my todo list", "list_tasks"),
        ("what's due today", "due_today"),
        ("what is due today?", "due_today"),
        ("tasks due today", "due_today"),
        ("what's overdue", "overdue_tasks"),
        ("overdue tasks", "overdue_tasks"),
        ("mark 3 done", "complete_task"),
        ("mark task 5 done", "complete_task"),
        ("complete task 2", "complete_task"),
        ("tick 7", "complete_task"),
        ("check off 4", "complete_task"),
        ("delete task 2", "delete_task"),
        ("remove todo 8", "delete_task"),
        ("snooze task 2 for 30 minutes", "snooze_task"),
        ("reschedule task 3 to tomorrow 4 pm", "reschedule_task"),
        ("note: wifi password idea cozy-otter-99 #home", "add_note"),
        ("add note: bank account routing check #finance", "add_note"),
        ("take a note: SQLite WAL mode keeps reads fast", "add_note"),
        ("show my notes", "list_notes"),
        ("search notes for bank", "search_notes"),
        ("find notes about wifi", "search_notes"),
        ("delete note 4", "delete_note"),
    ],
)
def test_parser_30_plus_phrases(phrase: str, expected_action: str) -> None:
    cmd = parse_task_note_command(phrase, now=FIXED_NOW)
    assert cmd is not None, f"Expected command for: {phrase}"
    assert cmd.action == expected_action


@pytest.mark.parametrize(
    "chat_text",
    [
        "how do I make oat milk at home?",
        "what does todo mean in software?",
        "can you explain SQLite FTS5 ranking?",
        "why does a bank charge wire fees?",
        "tell me a joke about Monday mornings",
        "write a Python function to sort a list of numbers",
        "latest news about space exploration",
        "hi Friday, how are you?",
    ],
)
def test_normal_chat_messages_are_not_task_commands(chat_text: str) -> None:
    assert parse_task_note_command(chat_text, now=FIXED_NOW) is None


def test_relative_dates_month_ends_and_dst() -> None:
    # 1. Basic relative dates from Tuesday Dec 1 10:00
    dt_tmrw, _, title = parse_relative_datetime("call the bank tomorrow 5 pm", now=FIXED_NOW)
    assert dt_tmrw == datetime(2026, 12, 2, 17, 0)
    assert title == "call the bank"

    dt_in2h, _, _ = parse_relative_datetime("submit report in 2 hours", now=FIXED_NOW)
    assert dt_in2h == datetime(2026, 12, 1, 12, 0)

    dt_next_mon, _, _ = parse_relative_datetime("team sync next Monday 9:30 am", now=FIXED_NOW)
    assert dt_next_mon == datetime(2026, 12, 7, 9, 30)

    dt_today_pm, _, _ = parse_relative_datetime("buy groceries 6 pm", now=FIXED_NOW)
    assert dt_today_pm == datetime(2026, 12, 1, 18, 0)

    # 2. Month ends & leap year rollover
    jan31 = datetime(2026, 1, 31, 14, 0)
    dt_feb1, _, _ = parse_relative_datetime("pay rent tomorrow 9 am", now=jan31)
    assert dt_feb1 == datetime(2026, 2, 1, 9, 0)

    feb28_non_leap = datetime(2026, 2, 28, 16, 0)
    dt_mar1, _, _ = parse_relative_datetime("standup tomorrow", now=feb28_non_leap)
    assert dt_mar1 == datetime(2026, 3, 1, 9, 0)

    feb28_leap = datetime(2024, 2, 28, 16, 0)
    dt_feb29, _, _ = parse_relative_datetime("leap day review tomorrow", now=feb28_leap)
    assert dt_feb29 == datetime(2024, 2, 29, 9, 0)

    # 3. DST spring-forward (2026-03-08 02:00 EST -> EDT) and fall-back (2026-11-01)
    ny = ZoneInfo("America/New_York")
    before_spring = datetime(2026, 3, 7, 23, 0, tzinfo=ny)
    dt_wall, _, _ = parse_relative_datetime("morning sync tomorrow 9 am", now=before_spring)
    assert dt_wall is not None
    assert (dt_wall.year, dt_wall.month, dt_wall.day, dt_wall.hour, dt_wall.minute) == (2026, 3, 8, 9, 0)

    before_elapsed = datetime(2026, 3, 8, 1, 30, tzinfo=ny)
    dt_elapsed, _, _ = parse_relative_datetime("check deploy in 2 hours", now=before_elapsed)
    assert dt_elapsed is not None
    # 01:30 EST + 2 elapsed hours skips 02:00..02:59 -> 04:30 EDT
    assert dt_elapsed.hour == 4 and dt_elapsed.minute == 30


def test_recurring_rules_progression() -> None:
    fri = datetime(2026, 12, 4, 9, 0)  # Friday
    next_wd = next_recurrence_due(fri, "weekdays")
    assert next_wd == datetime(2026, 12, 7, 9, 0)  # Monday!

    mon = datetime(2026, 12, 7, 10, 0)
    next_mon = next_recurrence_due(mon, "weekly:0")
    assert next_mon == datetime(2026, 12, 14, 10, 0)

    next_day = next_recurrence_due(fri, "daily")
    assert next_day == datetime(2026, 12, 5, 9, 0)


def test_parse_note_summarize_request() -> None:
    assert parse_note_summarize_request("summarize my notes about bank") == "bank"
    assert parse_note_summarize_request("summarize notes on quarterly roadmap") == "quarterly roadmap"
    assert parse_note_summarize_request("summarize my notes") == ""
    assert parse_note_summarize_request("show my tasks") is None
