"""Unit tests for app/reporting.py: the report models, build_report() and report_csv().

The API-level behaviour (auth, query params, headers) is covered in test_reports_api.py;
these tests call the module directly.
"""

import csv
from datetime import date, datetime, timedelta, timezone
from io import StringIO

import pytest

from app.models import QueueEntry, Service
from app.reporting import (
    Customer,
    Participation,
    QueueReport,
    ServiceActivity,
    Usage,
    _spreadsheet_cell,
    _usage,
    build_report,
    report_csv,
)
from app.store import UserRecord
from app.users import save_user

T0 = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def participation(status="served", *, wait=None, entry_id="A1", user_id=None, joined=T0, **extra):
    started = joined + timedelta(minutes=wait) if wait is not None else None
    ended = None if status in ("waiting", "serving") else (started or joined) + timedelta(minutes=10)
    return Participation(
        id=entry_id, user_id=user_id, name="Guest", service_id="advising", service_name="Advising",
        ticket=entry_id, status=status, joined_at=joined, started_at=started, ended_at=ended, **extra,
    )


def add_entry(db, service_id, service_name, entry_id, status, *, queue_id=None, user_id=None,
              joined=T0, wait=None):
    started = joined + timedelta(minutes=wait) if wait is not None else None
    db.add(QueueEntry(
        id=entry_id, queue_id=queue_id, service_id=service_id, service_name=service_name,
        user_id=user_id, name="Guest", ticket=entry_id, status=status, joined_at=joined,
        position=1 if status == "waiting" else None, started_at=started,
        ended_at=None if status in ("waiting", "serving") else (started or joined) + timedelta(minutes=10),
    ))
    db.commit()


def add_visit(db, service, entry_id, status, **kwargs):
    add_entry(db, service.id, service.name, entry_id, status, queue_id=service.queue.queue_id, **kwargs)


def add_user(db, user_id, name, role="client"):
    save_user(db, UserRecord(user_id, user_id, "unused", name, role, f"{user_id}@example.com"))


@pytest.fixture
def closed_service(db):
    record = Service(id="billing", name="Billing", description="Pay fees", duration_minutes=5,
                     priority="low", is_open=False, ticket_prefix="B")
    db.add(record)
    db.commit()
    return record


# ---------------------------------------------------------------- Participation.wait_minutes

def test_wait_is_time_from_joining_to_being_called():
    assert participation("served", wait=7.5).wait_minutes == 7.5


@pytest.mark.parametrize("status", ["waiting", "serving", "left", "removed", "cancelled"])
def test_wait_only_counts_served_visits(status):
    visit = participation(status)
    if status == "serving":
        visit = visit.model_copy(update={"started_at": T0 + timedelta(minutes=3)})
    assert visit.wait_minutes is None


def test_wait_is_none_without_a_valid_start():
    assert participation("served").wait_minutes is None
    # A start before the join time is bad data, not a negative wait.
    assert participation("served", wait=-1).wait_minutes is None


def test_wait_minutes_is_serialized():
    assert participation("served", wait=4).model_dump(by_alias=True)["waitMinutes"] == 4


# ---------------------------------------------------------------- _usage()

def test_usage_of_no_visits():
    assert _usage([]) == Usage(total_visits=0, waiting=0, serving=0, served=0, left=0, removed=0,
                               cancelled=0, average_wait_minutes=None)


def test_usage_counts_each_status_and_averages_served_waits():
    visits = [
        participation("served", wait=1, entry_id="A1"),
        participation("served", wait=2, entry_id="A2"),
        participation("served", wait=2, entry_id="A3"),
        participation("served", entry_id="A4"),  # never started: no wait recorded
        participation("waiting", entry_id="A5"),
        participation("serving", entry_id="A6"),
        participation("left", entry_id="A7"),
        participation("removed", entry_id="A8"),
        participation("cancelled", entry_id="A9"),
    ]
    usage = _usage(visits)
    assert usage.total_visits == 9
    assert (usage.waiting, usage.serving, usage.served, usage.left, usage.removed, usage.cancelled) == (
        1, 1, 4, 1, 1, 1,
    )
    # (1 + 2 + 2) / 3 rounded to 2 places
    assert usage.average_wait_minutes == 1.67


# ---------------------------------------------------------------- _spreadsheet_cell()

@pytest.mark.parametrize("value", ["=SUM(A1:A2)", "+1", "-1+1", "@cmd", "  =HYPERLINK(\"x\")"])
def test_formula_like_text_is_escaped(value):
    assert _spreadsheet_cell(value) == "'" + value


@pytest.mark.parametrize("value", ["Jordan Reyes", "a=b", "", None, -5, 2.5, True])
def test_other_values_are_unchanged(value):
    assert _spreadsheet_cell(value) == value


# ---------------------------------------------------------------- build_report()

def test_empty_database(db):
    report = build_report(db, service_id=None, start_date=None, end_date=None)
    assert report.visits == [] and report.services == [] and report.customers == []
    assert report.usage.total_visits == 0


def test_date_range_includes_whole_days_in_utc(db, service):
    add_visit(db, service, "BEFORE", "left", joined=datetime(2026, 12, 2, 23, 59, 59, 999999, timezone.utc))
    add_visit(db, service, "FIRST", "left", joined=datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc))
    add_visit(db, service, "LAST", "left", joined=datetime(2026, 12, 3, 23, 59, 59, 999999, timezone.utc))
    add_visit(db, service, "AFTER", "left", joined=datetime(2026, 12, 4, 0, 0, tzinfo=timezone.utc))
    day = date(2026, 12, 3)

    def tickets(**dates):
        report = build_report(db, service_id=None, **{"start_date": None, "end_date": None, **dates})
        return [visit.ticket for visit in report.visits]

    assert tickets(start_date=day, end_date=day) == ["LAST", "FIRST"]
    assert tickets(start_date=day) == ["AFTER", "LAST", "FIRST"]
    assert tickets(end_date=day) == ["LAST", "FIRST", "BEFORE"]
    assert tickets() == ["AFTER", "LAST", "FIRST", "BEFORE"]


def test_visits_are_newest_first_with_id_as_tiebreak(db, service):
    add_visit(db, service, "A1", "left")
    add_visit(db, service, "A2", "left")
    add_visit(db, service, "A0", "left", joined=T0 + timedelta(seconds=1))
    report = build_report(db, service_id=None, start_date=None, end_date=None)
    assert [visit.id for visit in report.visits] == ["A0", "A2", "A1"]


def test_service_filter(db, service, closed_service):
    add_visit(db, service, "A1", "served", wait=4)
    add_visit(db, closed_service, "B1", "left")
    report = build_report(db, service_id=service.id, start_date=None, end_date=None)
    assert [visit.id for visit in report.visits] == ["A1"]
    assert [row.service_id for row in report.services] == [service.id]
    assert report.usage.total_visits == 1
    assert report.usage.average_wait_minutes == 4


def test_unknown_service_filter_returns_an_empty_report(db, service):
    add_visit(db, service, "A1", "served", wait=4)
    report = build_report(db, service_id="missing", start_date=None, end_date=None)
    assert report.visits == [] and report.services == []


def test_service_rows_split_current_queue_from_deleted_history(db, service, closed_service):
    add_visit(db, service, "A1", "served", wait=5)
    add_visit(db, service, "A2", "waiting", joined=T0 + timedelta(minutes=1))
    # Same service id but from a queue that no longer exists.
    add_entry(db, service.id, "Advising (old name)", "A0", "served", wait=9, joined=T0 - timedelta(days=1))
    # A service that was deleted.
    add_entry(db, "old-desk", "Old Desk", "D1", "left")

    report = build_report(db, service_id=None, start_date=None, end_date=None)

    rows = [(row.service_id, row.name, row.queue_status, row.usage.total_visits) for row in report.services]
    assert rows == [
        ("advising", "Advising", "open", 2),
        ("billing", "Billing", "closed", 0),
        ("advising", "Advising (old name)", "deleted", 1),
        ("old-desk", "Old Desk", "deleted", 1),
    ]
    current, closed, archived, deleted = report.services
    assert (current.description, current.duration_minutes, current.priority) == ("Course advice", 10, "medium")
    assert current.usage.average_wait_minutes == 5
    assert closed.usage.average_wait_minutes is None
    assert archived.description is None and archived.duration_minutes is None and archived.priority is None
    assert deleted.usage.left == 1
    assert report.usage.total_visits == 4
    assert report.usage.average_wait_minutes == 7


def test_customers_are_clients_with_their_visit_counts(db, service, closed_service):
    add_user(db, "c-bea", "Bea")
    add_user(db, "c-al", "Al")
    add_user(db, "staff", "Aaron Admin", role="admin")
    add_visit(db, service, "A1", "served", user_id="c-bea", wait=1)
    add_visit(db, closed_service, "B1", "left", user_id="c-bea")
    add_visit(db, service, "A2", "served", user_id="staff", wait=1)
    add_visit(db, service, "A3", "left")  # guest, no account

    everyone = build_report(db, service_id=None, start_date=None, end_date=None)
    assert everyone.customers == [
        Customer(user_id="c-al", name="Al", total_visits=0),
        Customer(user_id="c-bea", name="Bea", total_visits=2),
    ]

    # With any filter, only clients who have a matching visit are listed.
    filtered = build_report(db, service_id=service.id, start_date=None, end_date=None)
    assert filtered.customers == [Customer(user_id="c-bea", name="Bea", total_visits=1)]
    by_date = build_report(db, service_id=None, start_date=date(2026, 12, 4), end_date=None)
    assert by_date.customers == []


# ---------------------------------------------------------------- report_csv()

def sample_report():
    visit = participation("served", entry_id="A1", user_id="c-bea").model_copy(update={
        "name": "=cmd()", "started_at": T0 + timedelta(seconds=10),
    })
    waiting = participation("waiting", entry_id="A2", joined=T0 + timedelta(minutes=1))
    usage = _usage([visit, waiting])
    return QueueReport(
        usage=usage,
        services=[ServiceActivity(service_id="advising", name="Advising", description="-drop-in",
                                  duration_minutes=10, priority="medium", queue_status="open", usage=usage)],
        customers=[Customer(user_id="c-bea", name="Bea", total_visits=1)],
        visits=[waiting, visit],
    )


def read_csv(text):
    return list(csv.DictReader(StringIO(text)))


def test_csv_header_and_row_order():
    text = report_csv(sample_report())
    header = text.splitlines()[0].split(",")
    assert header[:16] == [
        "row_type", "user_id", "name", "service_id", "service_name", "description",
        "duration_minutes", "priority", "queue_status", "entry_id", "ticket", "status",
        "joined_at", "started_at", "ended_at", "wait_minutes",
    ]
    assert header[16:] == list(Usage.model_fields)
    assert [row["row_type"] for row in read_csv(text)] == ["summary", "service", "customer", "visit", "visit"]


def test_csv_row_contents():
    summary, service, customer, waiting, served = read_csv(report_csv(sample_report()))

    assert summary["total_visits"] == "2"
    assert summary["served"] == summary["waiting"] == "1"
    assert summary["average_wait_minutes"] == "0.17"
    assert summary["service_id"] == summary["entry_id"] == ""

    assert service["service_id"] == "advising"
    assert service["service_name"] == "Advising"
    assert service["name"] == ""  # service names go in service_name
    assert service["description"] == "'-drop-in"
    assert service["queue_status"] == "open"
    assert service["total_visits"] == "2"

    assert (customer["user_id"], customer["name"], customer["total_visits"]) == ("c-bea", "Bea", "1")

    assert served["entry_id"] == served["ticket"] == "A1"
    assert served["name"] == "'=cmd()"
    assert served["wait_minutes"] == "0.17"
    assert served["joined_at"] == "2026-12-03T12:00:00Z"
    assert served["started_at"] == "2026-12-03T12:00:10Z"
    assert waiting["wait_minutes"] == waiting["started_at"] == waiting["ended_at"] == ""
    assert waiting["status"] == "waiting"


def test_csv_of_empty_report():
    usage = _usage([])
    rows = read_csv(report_csv(QueueReport(usage=usage, services=[], customers=[], visits=[])))
    assert len(rows) == 1
    assert rows[0]["row_type"] == "summary"
    assert rows[0]["total_visits"] == "0"
    assert rows[0]["average_wait_minutes"] == ""
