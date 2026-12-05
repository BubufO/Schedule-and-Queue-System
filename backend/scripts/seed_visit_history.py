"""Add past visits to public.queue_entries so wait estimates have history to learn from.

Creates finished visits over the last few days for every service: most were served (with
started_at and ended_at), and some people left the line before their turn. Each service gets
its own realistic pace, so some run longer than their configured duration and some shorter.

Uses DATABASE_URL from backend/.env. Services that already have enough recent history are
skipped, so it is safe to run more than once.

    python scripts/seed_visit_history.py             # add history
    python scripts/seed_visit_history.py --dry-run   # show what would be added, write nothing
"""

import argparse
import random
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.database import get_engine  # noqa: E402
from app.models import QueueEntry, Service  # noqa: E402
from app.queueing import _next_number  # noqa: E402
from app.store import utc_now  # noqa: E402
from app.wait_estimates import HISTORY_WINDOW, MIN_HISTORY  # noqa: E402

# How each service really runs compared with its configured duration (1.0 = exactly as set).
# Services not listed get a pace between 0.8 and 1.3.
PACE = {
    "advising": 1.3,       # appointments run long
    "it-help": 1.4,        # troubleshooting takes longer than planned
    "financial-aid": 0.8,  # quicker than expected
    "registrar": 0.8,
    "career": 1.2,
    "counseling": 1.1,
    "housing": 0.9,
    "tutoring": 1.15,
}
# Share of people who leave the line before their turn.
LEAVE_SHARE = {"advising": 0.15, "it-help": 0.2, "registrar": 0.05, "financial-aid": 0.1}

FIRST_NAMES = ["Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Jamie", "Avery", "Quinn",
               "Drew", "Sam", "Cameron", "Reese", "Skyler", "Dakota", "Rowan", "Elliot", "Hayden"]
LAST_NAMES = ["Nguyen", "Patel", "Garcia", "Smith", "Kim", "Johnson", "Lopez", "Brown", "Chen",
              "Davis", "Martinez", "Wilson", "Okafor", "Rossi", "Hassan", "Foster", "Reed", "Ali"]


def plan_visits(service: Service, rng: random.Random, days: int, now):
    """Finished visits for one service, oldest first, as dicts of QueueEntry fields."""
    pace = PACE.get(service.id, rng.uniform(0.8, 1.3))
    mean_length = max(1.0, service.duration_minutes * pace)
    leave_share = LEAVE_SHARE.get(service.id, rng.uniform(0.05, 0.15))
    visits = []
    for day in range(days, 0, -1):
        date = now - timedelta(days=day)
        if date.weekday() >= 5:  # closed on weekends
            continue
        # Office hours 9:00 to 16:30 Central (15:00 to 22:30 UTC).
        opens = date.replace(hour=15, minute=0, second=0, microsecond=0)
        for _ in range(rng.randint(2, 4)):
            joined = opens + timedelta(minutes=rng.uniform(0, 450))
            name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
            priority = rng.choices(["medium", "high", "low"], weights=[8, 1, 1])[0]
            waited = timedelta(minutes=rng.uniform(2, 40))
            if rng.random() < leave_share:
                visits.append(dict(name=name, priority=priority, status="left", joined_at=joined,
                                   started_at=None, ended_at=joined + waited))
                continue
            length = max(1.0, rng.gauss(mean_length, mean_length * 0.25))
            started = joined + waited
            visits.append(dict(name=name, priority=priority, status="served", joined_at=joined,
                               started_at=started, ended_at=started + timedelta(minutes=length)))
    return sorted(visits, key=lambda v: v["joined_at"]), mean_length


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=14, help="how many days back to cover (default 14)")
    parser.add_argument("--dry-run", action="store_true", help="show what would be added, write nothing")
    parser.add_argument("--seed", type=int, default=42, help="random seed, for repeatable data")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    now = utc_now()
    total = 0
    with Session(get_engine()) as db:
        services = list(db.scalars(select(Service).order_by(Service.name)))
        for service in services:
            if service.queue is None:
                print(f"  {service.name}: skipped, it has no queue row")
                continue
            recent = db.scalar(select(func.count()).select_from(QueueEntry).where(
                QueueEntry.service_id == service.id,
                QueueEntry.status == "served",
                QueueEntry.ended_at >= now - HISTORY_WINDOW,
            ))
            if recent >= MIN_HISTORY:
                print(f"  {service.name}: skipped, already has {recent} recent served visits")
                continue
            visits, mean_length = plan_visits(service, rng, args.days, now)
            served = sum(1 for v in visits if v["status"] == "served")
            print(f"  {service.name}: {served} served, {len(visits) - served} left "
                  f"(configured {service.duration_minutes} min, really about {mean_length:.0f} min)")
            total += len(visits)
            if args.dry_run:
                continue
            for visit in visits:
                number = _next_number(db)
                db.add(QueueEntry(
                    id=f"entry-{number}",
                    queue_id=service.queue.queue_id,
                    service_id=service.id,
                    service_name=service.name,
                    user_id=None,
                    ticket=f"{service.ticket_prefix}{number:03d}",
                    position=None,
                    **visit,
                ))
                db.flush()
        if not args.dry_run:
            db.commit()
    print(f"{'Would add' if args.dry_run else 'Added'} {total} past visits.")


if __name__ == "__main__":
    main()
