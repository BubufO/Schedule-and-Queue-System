"""Wait-time estimates that learn from each service's past visits.

The basic estimate is "people ahead x the service's configured duration". Past visits in the
queue_entries table make it more accurate in three simple ways:

1. Real visit length. The median length (ended_at - started_at) of the service's recent served
   visits, blended with the configured duration so a few unusual visits can't swing it.
2. Time already spent. The person being served right now only adds the time they likely have
   left, not a full visit.
3. People who leave. If a share of a service's line usually leaves before being served, the
   people ahead count for a little less.

Each adjustment only switches on once a service has MIN_HISTORY finished visits; until then the
estimate is exactly the basic formula.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import QueueEntry, Service
from app.store import utc_now

# Only visits from this window count, so estimates follow how a service runs now.
HISTORY_WINDOW = timedelta(days=30)
# The newest served visits used per service.
MAX_VISITS = 50
# Below this many finished visits, history is too thin and the configured duration is used.
MIN_HISTORY = 5
# When blending, the configured duration counts as this many visits' worth of evidence.
CONFIGURED_WEIGHT = 5
# Visits longer than this many times the configured duration are treated as data errors
# (for example, staff forgetting to press Complete) and ignored.
MAX_LENGTH_FACTOR = 4
# Never assume more than this share of the people ahead will leave.
MAX_LEAVE_RATE = 0.5
# Someone already past the usual visit length still gets this share of a visit as time left.
MIN_REMAINING_SHARE = 0.1


@dataclass(frozen=True)
class WaitModel:
    """What a service's history says about its waits."""

    configured_minutes: int
    # Expected length of one visit, in minutes.
    visit_minutes: float
    # Share of people waiting who leave before they are served (0 to MAX_LEAVE_RATE).
    leave_rate: float
    # Served visits the visit length was learned from.
    visits_used: int

    @property
    def basis(self) -> str:
        """"history" once past visits shape the estimate, otherwise "configured"."""
        return "history" if self.visits_used >= MIN_HISTORY or self.leave_rate > 0 else "configured"

    @classmethod
    def configured(cls, service: Service) -> "WaitModel":
        return cls(service.duration_minutes, float(service.duration_minutes), 0.0, 0)


def learn(service: Service, visits: list[QueueEntry]) -> WaitModel:
    """Build a service's model from its finished visits (any order)."""
    configured = service.duration_minutes
    longest = configured * MAX_LENGTH_FACTOR

    served = sorted(
        (v for v in visits if v.status == "served" and v.started_at and v.ended_at),
        key=lambda v: v.ended_at,
        reverse=True,
    )[:MAX_VISITS]
    lengths = [
        minutes
        for v in served
        if 0 < (minutes := (v.ended_at - v.started_at).total_seconds() / 60) <= longest
    ]
    visit_minutes = float(configured)
    if len(lengths) >= MIN_HISTORY:
        # Median rather than mean: one very long or very short visit barely moves it.
        n = len(lengths)
        visit_minutes = (n * median(lengths) + CONFIGURED_WEIGHT * configured) / (n + CONFIGURED_WEIGHT)

    # Of the people who finished waiting, how many left (or were removed) instead of being served.
    outcomes = [v.status for v in visits if v.status in ("served", "left", "removed")]
    leave_rate = 0.0
    if len(outcomes) >= MIN_HISTORY:
        gave_up = sum(1 for status in outcomes if status != "served")
        # Shrunk toward zero so a small sample can't claim a high rate.
        leave_rate = min(gave_up / (len(outcomes) + CONFIGURED_WEIGHT), MAX_LEAVE_RATE)

    return WaitModel(configured, visit_minutes, leave_rate, len(lengths) if len(lengths) >= MIN_HISTORY else 0)


def load_models(db: Session, services: list[Service], now: datetime | None = None) -> dict[str, WaitModel]:
    """One model per service, from a single query over the recent history window."""
    if not services:
        return {}
    since = (now or utc_now()) - HISTORY_WINDOW
    by_service: dict[str, list[QueueEntry]] = {s.id: [] for s in services}
    for visit in db.scalars(
        select(QueueEntry).where(
            QueueEntry.service_id.in_(by_service),
            QueueEntry.status.in_(("served", "left", "removed")),
            QueueEntry.ended_at >= since,
        )
    ):
        by_service[visit.service_id].append(visit)
    return {s.id: learn(s, by_service[s.id]) for s in services}


def load_model(db: Session, service: Service, now: datetime | None = None) -> WaitModel:
    return load_models(db, [service], now)[service.id]


def estimate_wait(
    model: WaitModel,
    people_ahead: int,
    serving_started_at: datetime | None,
    now: datetime | None = None,
) -> int:
    """Whole minutes until someone with `people_ahead` waiting in front of them is called.

    serving_started_at is when the current visit began, or None if nobody is being served.
    With no usable history this equals people_ahead x configured duration, plus one full
    visit if someone is being served.
    """
    minutes = people_ahead * (1 - model.leave_rate) * model.visit_minutes
    if serving_started_at is not None:
        if model.basis == "history":
            elapsed = ((now or utc_now()) - serving_started_at).total_seconds() / 60
            minutes += max(model.visit_minutes - elapsed, MIN_REMAINING_SHARE * model.visit_minutes)
        else:
            minutes += model.visit_minutes
    # Rounded to 6 places first so floating-point noise (30.0000001) doesn't round up a minute.
    return max(0, math.ceil(round(minutes, 6)))
