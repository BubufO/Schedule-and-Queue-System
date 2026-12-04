import csv
from datetime import datetime, timedelta, timezone
from io import StringIO

import pytest

from app.models import QueueEntry

REPORT = "/reports/queue-activity"
JOINED = datetime(2026, 12, 3, 23, 55, tzinfo=timezone.utc)


def add_visit(db, service, entry_id, status, *, user_id=None, name="Demo Guest", joined=JOINED, wait=None):
    started = joined + timedelta(minutes=wait) if wait is not None else None
    entry = QueueEntry(
        id=entry_id, queue_id=service.queue.queue_id, service_id=service.id, service_name=service.name,
        user_id=user_id, name=name, ticket=entry_id, status=status, joined_at=joined,
        position=1 if status == "waiting" else None, started_at=started,
        ended_at=None if status in ("waiting", "serving") else (started or joined) + timedelta(minutes=10),
    )
    db.add(entry)
    db.commit()
    return entry


@pytest.mark.parametrize("path", [REPORT, REPORT + ".csv"])
def test_report_access_requires_admin(client, path):
    member = client.headers_for("student")
    assert client.get(path, headers=member).status_code == 403
    assert client.get(path, headers={"Authorization": ""}).status_code == 401
    assert client.get(path).status_code == 200


def test_report_uses_join_date_and_recorded_waits(client, db, service):
    client.headers_for("student")
    client.headers_for("no-visits")
    help_desk = client.post("/services", json={
        "name": "IT Help", "description": "Technical support", "durationMinutes": 15,
    }).json()
    add_visit(db, service, "A1", "served", user_id="student", wait=5)
    add_visit(db, service, "A2", "served", wait=10)
    add_visit(db, service, "A3", "left")
    add_visit(db, service, "A4", "serving", wait=20)
    add_visit(db, service, "A5", "served", wait=15, joined=JOINED + timedelta(minutes=5))
    add_visit(db, service, "A6", "waiting", joined=JOINED + timedelta(minutes=4, seconds=59, microseconds=999999))
    db.expire_all()

    response = client.get(REPORT, params={
        "serviceId": service.id, "startDate": "2026-12-03", "endDate": "2026-12-03",
    })
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    report = response.json()
    assert report["usage"] == {
        "totalVisits": 5, "waiting": 1, "serving": 1, "served": 2, "left": 1,
        "removed": 0, "cancelled": 0, "averageWaitMinutes": 7.5,
    }
    assert [entry["ticket"] for entry in report["visits"]] == ["A6", "A4", "A3", "A2", "A1"]
    assert report["visits"][-1]["waitMinutes"] == 5
    assert report["visits"][1]["waitMinutes"] is None
    assert report["customers"] == [{"userId": "student", "name": "student", "totalVisits": 1}]
    assert report["services"][0]["usage"] == report["usage"]

    unfiltered = client.get(REPORT).json()
    assert unfiltered["usage"]["averageWaitMinutes"] == 10
    assert unfiltered["customers"][0]["totalVisits"] == 0
    empty_service = next(row for row in unfiltered["services"] if row["serviceId"] == help_desk["id"])
    assert empty_service["queueStatus"] == "closed"
    assert empty_service["usage"]["averageWaitMinutes"] is None


@pytest.mark.parametrize("params", [
    {"startDate": "2026-02-30"},
    {"startDate": "2026-12-04", "endDate": "2026-12-03"},
])
def test_invalid_dates_are_rejected_for_both_formats(client, params):
    for path in (REPORT, REPORT + ".csv"):
        assert client.get(path, params=params).status_code == 422


def test_report_has_visit_history_after_service_deletion(client, service):
    guest = client.post(f"/queues/{service.id}/join", json={"name": "Example Visitor"}).json()
    assert client.post(f"/queues/{service.id}/serve-next").status_code == 200
    assert client.post(f"/queues/{service.id}/complete").status_code == 200
    assert client.post(f"/queues/{service.id}/join", json={"name": "Another Visitor"}).status_code == 201
    assert client.delete(f"/services/{service.id}").status_code == 204

    report = client.get(REPORT, params={"serviceId": service.id}).json()
    assert report["usage"]["served"] == 1
    assert report["usage"]["cancelled"] == 1
    assert report["visits"][1]["ticket"] == guest["ticket"]
    assert report["services"][0]["queueStatus"] == "deleted"


def test_csv_exports_all_sections_and_escapes_spreadsheet_formulas(client, db, service):
    client.headers_for("student")
    add_visit(db, service, "A1", "served", user_id="student", name='=Demo("Zoë, Example")', wait=5)
    response = client.get(REPORT + ".csv", params={"serviceId": service.id})
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == 'attachment; filename="queuesmart-queue-report.csv"'
    assert response.headers["cache-control"] == "no-store"
    summary, activity, customer, visit = csv.DictReader(StringIO(response.content.decode("utf-8-sig")))
    assert [row["row_type"] for row in (summary, activity, customer, visit)] == [
        "summary", "service", "customer", "visit",
    ]
    assert summary["served"] == "1"
    assert summary["average_wait_minutes"] == visit["wait_minutes"] == "5.0"
    assert activity["service_name"] == service.name
    assert customer["total_visits"] == "1"
    assert customer["user_id"] == visit["user_id"] == "student"
    assert visit["name"] == "'=Demo(\"Zoë, Example\")"
