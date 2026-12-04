"""Read queue activity from the database and render it for administrators."""

import csv
from collections import Counter, defaultdict
from datetime import date, datetime, time, timezone
from io import StringIO
from typing import Literal

from pydantic import computed_field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import QueueEntry, Service, UserCredentials, UserProfile
from app.schemas import ApiModel, Priority


class Usage(ApiModel):
    total_visits: int
    waiting: int
    serving: int
    served: int
    left: int
    removed: int
    cancelled: int
    average_wait_minutes: float | None


class ServiceActivity(ApiModel):
    service_id: str
    name: str
    description: str | None = None
    duration_minutes: int | None = None
    priority: Priority | None = None
    queue_status: Literal["open", "closed", "deleted"]
    usage: Usage


class Customer(ApiModel):
    user_id: str
    name: str
    total_visits: int


class Participation(ApiModel):
    id: str
    user_id: str | None
    name: str
    service_id: str
    service_name: str
    ticket: str
    status: Literal["waiting", "serving", "served", "left", "removed", "cancelled"]
    joined_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    @computed_field
    @property
    def wait_minutes(self) -> float | None:
        if self.status == "served" and self.started_at and self.started_at >= self.joined_at:
            return (self.started_at - self.joined_at).total_seconds() / 60
        return None


class QueueReport(ApiModel):
    usage: Usage
    services: list[ServiceActivity]
    customers: list[Customer]
    visits: list[Participation]


def _usage(visits: list[Participation]) -> Usage:
    counts = Counter(visit.status for visit in visits)
    waits = [visit.wait_minutes for visit in visits if visit.wait_minutes is not None]
    return Usage(
        total_visits=len(visits),
        waiting=counts["waiting"],
        serving=counts["serving"],
        served=counts["served"],
        left=counts["left"],
        removed=counts["removed"],
        cancelled=counts["cancelled"],
        average_wait_minutes=round(sum(waits) / len(waits), 2) if waits else None,
    )


def build_report(
    db: Session, *, service_id: str | None, start_date: date | None, end_date: date | None
) -> QueueReport:
    visit_query = select(QueueEntry).order_by(QueueEntry.joined_at.desc(), QueueEntry.id.desc())
    service_query = select(Service).order_by(Service.name)
    if service_id:
        visit_query = visit_query.where(QueueEntry.service_id == service_id)
        service_query = service_query.where(Service.id == service_id)
    if start_date:
        visit_query = visit_query.where(
            QueueEntry.joined_at >= datetime.combine(start_date, time.min, timezone.utc)
        )
    if end_date:
        visit_query = visit_query.where(
            QueueEntry.joined_at <= datetime.combine(end_date, time.max, timezone.utc)
        )

    current_services = {service.id: service for service in db.scalars(service_query)}
    visits = []
    current_activity = defaultdict(list)
    archived_activity = defaultdict(list)
    for entry in db.scalars(visit_query):
        visit = Participation.model_validate(entry)
        visits.append(visit)
        service = current_services.get(entry.service_id)
        if service and service.queue and entry.queue_id == service.queue.queue_id:
            current_activity[entry.service_id].append(visit)
        else:
            archived_activity[entry.service_id, entry.service_name].append(visit)

    services = [
        ServiceActivity(
            service_id=service.id,
            name=service.name,
            description=service.description,
            duration_minutes=service.duration_minutes,
            priority=service.priority,
            queue_status="open" if service.is_open else "closed",
            usage=_usage(current_activity[service.id]),
        )
        for service in current_services.values()
    ]
    services.extend(
        ServiceActivity(service_id=id_, name=name, queue_status="deleted", usage=_usage(activity))
        for (id_, name), activity in sorted(archived_activity.items())
    )

    customer_counts = Counter(visit.user_id for visit in visits if visit.user_id)
    customer_query = (
        select(UserProfile.user_id, UserProfile.display_name)
        .join(UserCredentials)
        .where(UserCredentials.role == "client")
        .order_by(UserProfile.display_name, UserProfile.user_id)
    )
    if service_id or start_date or end_date:
        # Match the visit query in SQL without creating one parameter per customer.
        customer_query = customer_query.where(
            UserProfile.user_id.in_(visit_query.with_only_columns(QueueEntry.user_id).order_by(None))
        )
    customers = [
        Customer(user_id=id_, name=name, total_visits=customer_counts[id_])
        for id_, name in db.execute(customer_query)
    ]
    return QueueReport(usage=_usage(visits), services=services, customers=customers, visits=visits)


def _spreadsheet_cell(value):
    # Names and descriptions are user-entered. Keep spreadsheet apps from treating them as formulas.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def report_csv(report: QueueReport) -> str:
    output = StringIO(newline="")
    columns = [
        "row_type", "user_id", "name", "service_id", "service_name", "description",
        "duration_minutes", "priority", "queue_status", "entry_id", "ticket", "status",
        "joined_at", "started_at", "ended_at", "wait_minutes", *Usage.model_fields,
    ]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()

    def write(row_type: str, **fields) -> None:
        writer.writerow({"row_type": row_type, **{key: _spreadsheet_cell(value) for key, value in fields.items()}})

    write("summary", **report.usage.model_dump())
    for service in report.services:
        write("service", service_name=service.name, **service.model_dump(exclude={"usage", "name"}),
              **service.usage.model_dump())
    for customer in report.customers:
        write("customer", **customer.model_dump())
    for visit in report.visits:
        fields = visit.model_dump(mode="json", exclude={"id", "wait_minutes"})
        wait = round(visit.wait_minutes, 2) if visit.wait_minutes is not None else None
        write("visit", entry_id=visit.id, wait_minutes=wait, **fields)
    return output.getvalue()
