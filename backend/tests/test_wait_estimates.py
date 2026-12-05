"""Unit tests for the history-based wait estimator in app/wait_estimates.py.

learn() and estimate_wait() are tested on plain objects, so most tests need no database.
load_models() is tested against the in-memory SQLite fixture.
"""

import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models import QueueEntry, Service
from app.wait_estimates import (
    HISTORY_WINDOW,
    MAX_LEAVE_RATE,
    MAX_VISITS,
    MIN_HISTORY,
    WaitModel,
    estimate_wait,
    learn,
    load_model,
    load_models,
)

NOW = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
CONFIGURED = 10


def svc(duration=CONFIGURED):
    return SimpleNamespace(duration_minutes=duration)


def visit(status, minutes=None, *, ended=NOW, started=...):
    """A finished visit that lasted `minutes` (None means it never started)."""
    if started is ...:
        started = ended - timedelta(minutes=minutes) if minutes is not None else None
    return SimpleNamespace(status=status, started_at=started, ended_at=ended)


def served(count, minutes, *, ended=NOW):
    return [visit("served", minutes, ended=ended - timedelta(minutes=i)) for i in range(count)]


# ---------------------------------------------------------------- WaitModel

def test_configured_model_is_the_basic_formula():
    model = WaitModel.configured(svc(15))
    assert model == WaitModel(15, 15.0, 0.0, 0)
    assert model.basis == "configured"


@pytest.mark.parametrize("visits_used, leave_rate, basis", [
    (0, 0.0, "configured"),
    (MIN_HISTORY - 1, 0.0, "configured"),
    (MIN_HISTORY, 0.0, "history"),
    (0, 0.1, "history"),
])
def test_basis(visits_used, leave_rate, basis):
    assert WaitModel(10, 10.0, leave_rate, visits_used).basis == basis


# ---------------------------------------------------------------- learn()

def test_no_history_uses_configured_duration():
    assert learn(svc(), []) == WaitModel(CONFIGURED, 10.0, 0.0, 0)


def test_too_few_visits_uses_configured_duration():
    model = learn(svc(), served(MIN_HISTORY - 1, 30))
    assert model.visit_minutes == CONFIGURED
    assert model.visits_used == 0
    assert model.leave_rate == 0
    assert model.basis == "configured"


def test_visit_length_blends_median_with_configured_duration():
    # 5 visits of 20 min: (5 * 20 + 5 * 10) / (5 + 5) = 15
    model = learn(svc(), served(5, 20))
    assert model.visit_minutes == pytest.approx(15.0)
    assert model.visits_used == 5
    assert model.basis == "history"


def test_median_ignores_a_single_extreme_visit():
    # Median of [10, 10, 10, 30, 39] is 10, so the estimate stays at the configured 10.
    visits = served(3, 10) + [visit("served", 30), visit("served", 39)]
    assert learn(svc(), visits).visit_minutes == pytest.approx(10.0)


def test_implausible_lengths_are_dropped():
    good = served(4, 12)
    at_limit = [visit("served", CONFIGURED * 4)]          # exactly 4x: kept
    too_long = [visit("served", CONFIGURED * 4 + 1)]      # forgot to press Complete
    zero = [visit("served", 0)]
    negative = [visit("served", -5)]
    model = learn(svc(), good + at_limit + too_long + zero + negative)
    # Kept lengths: [12, 12, 12, 12, 40], median 12 -> (5 * 12 + 5 * 10) / 10 = 11
    assert model.visits_used == 5
    assert model.visit_minutes == pytest.approx(11.0)


def test_served_visits_missing_timestamps_are_ignored():
    visits = served(4, 20) + [
        visit("served", started=None),
        visit("served", 20, ended=None, started=NOW),
    ]
    model = learn(svc(), visits)
    assert model.visits_used == 0
    assert model.visit_minutes == CONFIGURED


def test_only_the_newest_visits_count():
    newest = served(MAX_VISITS, 20)
    oldest = served(10, 5, ended=NOW - timedelta(days=1))
    visits = newest + oldest
    random.Random(1).shuffle(visits)  # learn() accepts visits in any order
    model = learn(svc(), visits)
    assert model.visits_used == MAX_VISITS
    # Only the 20-minute visits are used: (50 * 20 + 5 * 10) / 55
    assert model.visit_minutes == pytest.approx((MAX_VISITS * 20 + 5 * 10) / (MAX_VISITS + 5))


def test_leave_rate_is_shrunk_toward_zero():
    visits = served(6, 10) + [visit("left"), visit("left"), visit("removed"), visit("removed")]
    model = learn(svc(), visits)
    # 4 gave up out of 10 outcomes, shrunk: 4 / (10 + 5)
    assert model.leave_rate == pytest.approx(4 / 15)
    assert model.basis == "history"


def test_leave_rate_is_capped():
    model = learn(svc(), [visit("left") for _ in range(20)])
    assert model.leave_rate == MAX_LEAVE_RATE
    # No served visits, but the leave rate alone makes history the basis.
    assert model.visits_used == 0
    assert model.visit_minutes == CONFIGURED
    assert model.basis == "history"


def test_leave_rate_needs_enough_outcomes():
    model = learn(svc(), [visit("left") for _ in range(MIN_HISTORY - 1)])
    assert model.leave_rate == 0.0
    assert model.basis == "configured"


def test_cancelled_and_active_entries_are_not_outcomes():
    visits = served(4, 10) + [visit("cancelled"), visit("cancelled"), visit("waiting", ended=None),
                              visit("serving", ended=None, started=NOW)]
    assert learn(svc(), visits).leave_rate == 0.0


# ---------------------------------------------------------------- estimate_wait()

@pytest.mark.parametrize("people_ahead, serving, expected", [
    (0, False, 0),
    (3, False, 30),
    (0, True, 10),
    (3, True, 40),
])
def test_configured_estimate_matches_basic_formula(people_ahead, serving, expected):
    model = WaitModel.configured(svc())
    # Without history, the current visit counts in full no matter how long it has run.
    started = NOW - timedelta(minutes=8) if serving else None
    assert estimate_wait(model, people_ahead, started, NOW) == expected


def test_history_estimate_discounts_people_who_leave():
    model = WaitModel(10, 12.0, 0.25, 20)
    # 4 ahead * 0.75 stay * 12 min
    assert estimate_wait(model, 4, None, NOW) == 36


def test_history_estimate_counts_only_time_left_on_current_visit():
    model = WaitModel(10, 12.0, 0.25, 20)
    started = NOW - timedelta(minutes=5)
    # 36 for the people ahead + 7 minutes left on the current visit
    assert estimate_wait(model, 4, started, NOW) == 43


def test_overrunning_visit_still_adds_a_minimum_share():
    model = WaitModel(10, 12.0, 0.25, 20)
    started = NOW - timedelta(minutes=30)
    # 36 + max(12 - 30, 0.1 * 12) = 37.2 -> rounded up to 38
    assert estimate_wait(model, 4, started, NOW) == 38


def test_partial_minutes_round_up():
    assert estimate_wait(WaitModel(10, 10.5, 0.0, 5), 1, None, NOW) == 11


def test_floating_point_noise_does_not_add_a_minute():
    # 3 * (1 - 0.2) * 10 is 24.000000000000004 in floating point.
    assert estimate_wait(WaitModel(10, 10.0, 0.2, 5), 3, None, NOW) == 24


def test_now_defaults_to_current_time():
    model = WaitModel(10, 12.0, 0.0, 20)
    started = datetime.now(timezone.utc) - timedelta(minutes=2)
    # About 10 minutes left; allow for the clock ticking during the test.
    assert estimate_wait(model, 0, started) in (10, 11)


# ---------------------------------------------------------------- load_models()

def add_entry(db, service, entry_id, status, *, minutes=None, ended=None):
    started = ended - timedelta(minutes=minutes) if (ended and minutes is not None) else None
    db.add(QueueEntry(
        id=entry_id, queue_id=None, service_id=service.id, service_name=service.name, name="Guest",
        ticket=entry_id, status=status, joined_at=(started or ended or NOW) - timedelta(minutes=5),
        position=1 if status == "waiting" else None, started_at=started, ended_at=ended,
    ))


@pytest.fixture
def other_service(db):
    record = Service(id="it-help", name="IT Help", description="Laptop fixes", duration_minutes=15,
                     priority="medium", is_open=True, ticket_prefix="I")
    db.add(record)
    db.commit()
    return record


def test_load_models_with_no_services(db):
    assert load_models(db, [], NOW) == {}


def test_load_models_uses_recent_finished_visits_only(db, service, other_service):
    recent = NOW - timedelta(days=1)
    for i in range(5):
        add_entry(db, service, f"R{i}", "served", minutes=20, ended=recent - timedelta(minutes=i))
    # Outside the history window: would pull the median down to 2 if counted.
    old = NOW - HISTORY_WINDOW - timedelta(days=1)
    for i in range(6):
        add_entry(db, service, f"O{i}", "served", minutes=2, ended=old - timedelta(minutes=i))
    # Another service's history must not leak in.
    for i in range(6):
        add_entry(db, other_service, f"X{i}", "left", ended=recent)
    add_entry(db, service, "W1", "waiting")
    db.commit()

    models = load_models(db, [service, other_service], NOW)

    assert set(models) == {service.id, other_service.id}
    assert models[service.id].visits_used == 5
    assert models[service.id].visit_minutes == pytest.approx(15.0)
    assert models[service.id].leave_rate == 0.0
    assert models[other_service.id].visits_used == 0
    assert models[other_service.id].visit_minutes == 15
    # 6 / (6 + 5) is above the cap.
    assert models[other_service.id].leave_rate == MAX_LEAVE_RATE
    assert load_model(db, service, NOW) == models[service.id]


def test_load_model_without_history_is_configured(db, service):
    assert load_model(db, service, NOW) == WaitModel.configured(service)
