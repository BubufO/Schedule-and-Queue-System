"""Queue Management module.

Each service's queue is a row in the queues table (its status and created date), and the people
in it are rows in the queue_entries table.

Users join and leave a service's queue. Administrators view the queue, serve the next
person, and can remove or reorder people. Waiting lists are kept in serving order: priority
first, then arrival (see app.queueing).

Administrator actions need an admin session. Anything done for a userId needs that user's own
session; guests who joined with a link act by entryId and need no session.
"""

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import QueueEntry, Service
from app.queueing import (
    QueueState,
    add_entry,
    all_queue_states,
    archive,
    find_user_visit,
    finished_visits,
    insert_index,
    queue_state,
    start_serving,
)
from app.routers.services import all_services, find_service
from app.notifications import forget, notify_joined, notify_left, notify_now_serving, notify_removed, refresh_positions #hook the triggers
from app.schemas import (
    ID_MAX,
    JoinQueueRequest,
    LeaveQueueRequest,
    MoveEntryRequest,
    QueueEntryOut,
    QueueOut,
    ServingOut,
    VisitOut,
    WaitingEntryOut,
)
from app.security import current_user, ensure_self, require_admin
from app.store import Store, UserRecord, get_store
from app.wait_estimates import WaitModel, estimate_wait, load_model, load_models

router = APIRouter(prefix="/queues", tags=["queues"])

ACTIVE_VISIT = "You already have an active queue visit."
NOT_WAITING = "That person is not waiting in this queue."
GUEST_NEEDS_INVITE = "To join without an account, use the one-time invite link you were sent."


# ---- response builders ----------------------------------------------------------------


def _wait(model: WaitModel, state: QueueState, people_ahead: int) -> int:
    return estimate_wait(model, people_ahead, state.serving.started_at if state.serving else None)


def _waiting_out(model: WaitModel, state: QueueState, index: int, entry: QueueEntry) -> WaitingEntryOut:
    return WaitingEntryOut(
        **QueueEntryOut.model_validate(entry).model_dump(),
        position=index + 1,
        estimated_wait_minutes=_wait(model, state, index),
    )


def _serving_out(entry: QueueEntry | None) -> ServingOut | None:
    if entry is None:
        return None
    return ServingOut(entry=QueueEntryOut.model_validate(entry), started_at=entry.started_at)


def join_wait(model: WaitModel, state: QueueState) -> int:
    """Wait for a default (medium-priority) arrival joining now, behind everyone of the same or higher priority."""
    return _wait(model, state, insert_index(state.waiting, "medium"))


def _queue_out(service: Service, state: QueueState, model: WaitModel) -> QueueOut:
    return QueueOut(
        queue_id=service.queue.queue_id if service.queue else None,
        created_at=service.queue.created_at if service.queue else None,
        service_id=service.id,
        service_name=service.name,
        is_open=service.is_open,
        waiting=[_waiting_out(model, state, i, e) for i, e in enumerate(state.waiting)],
        now_serving=_serving_out(state.serving),
        estimated_wait_minutes=join_wait(model, state),
        average_visit_minutes=round(model.visit_minutes, 1),
        estimate_basis=model.basis,
        history_visits=model.visits_used,
    )


def _find_waiting(state: QueueState, entry_id: str) -> int:
    for index, entry in enumerate(state.waiting):
        if entry.id == entry_id:
            return index
    raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_WAITING)


def _commit_and_notify(db: Session, store: Store, service: Service, state_after: QueueState, notify=None) -> None:
    """Save the change, then save its notifications, so a failed change never notifies anyone."""
    db.commit()
    with store.lock:
        if notify:
            notify()
        refresh_positions(db, store, service, state_after.waiting)
    db.commit()


# ---- viewing --------------------------------------------------------------------------


@router.get("", response_model=list[QueueOut])
def list_queues(db: Session = Depends(get_db)):
    """Every service's queue, for dashboards that show all of them at once."""
    states = all_queue_states(db)
    services = all_services(db)
    models = load_models(db, services)
    return [_queue_out(s, states.get(s.id, QueueState()), models[s.id]) for s in services]


@router.get("/history", response_model=list[VisitOut])
def visit_history(
    user_id: str = Query(alias="userId", min_length=1, max_length=ID_MAX),
    user: UserRecord | None = Depends(current_user),
    db: Session = Depends(get_db),
):
    """A user's finished visits, newest first."""
    ensure_self(user, user_id)
    return finished_visits(db, user_id)


@router.get("/{service_id}", response_model=QueueOut)
def view_queue(service_id: str, db: Session = Depends(get_db)):
    service = find_service(db, service_id)
    return _queue_out(service, queue_state(db, service), load_model(db, service))


# ---- users ----------------------------------------------------------------------------


def join_service(
    db: Session,
    store: Store,
    service: Service,
    name: str,
    *,
    user_id: str | None,
    priority: str = "medium",
    before_commit: Callable[[QueueEntry], None] | None = None,
) -> tuple[QueueEntry, QueueState, int]:
    """Add someone to a service's queue, commit, and send the joined/position notifications.

    Shared by joining directly and redeeming an invite. before_commit runs in the same
    transaction, so whatever it changes is saved only if the join is. Returns the new entry,
    the queue after the join, and the entry's index in the waiting list.
    """
    if not service.is_open:
        raise HTTPException(status.HTTP_409_CONFLICT, "This service is currently closed.")
    if user_id and find_user_visit(db, user_id):
        raise HTTPException(status.HTTP_409_CONFLICT, ACTIVE_VISIT)
    try:
        entry = add_entry(db, service, name, priority=priority, user_id=user_id)
        state = queue_state(db, service)
        if before_commit:
            before_commit(entry)
        db.commit()
    except IntegrityError:
        # Another request for the same user got in first (uq_queue_entries_user_active).
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, ACTIVE_VISIT)
    index = entry.position - 1
    model = load_model(db, service)
    with store.lock:
        notify_joined(db, service, entry, _wait(model, state, index))
        refresh_positions(db, store, service, state.waiting)
    db.commit()
    return entry, state, index


@router.post("/{service_id}/join", response_model=WaitingEntryOut, status_code=status.HTTP_201_CREATED)
def join_queue(
    service_id: str,
    body: JoinQueueRequest,
    user: UserRecord | None = Depends(current_user),
    db: Session = Depends(get_db),
    store: Store = Depends(get_store),
):
    """A signed-in user joins for themselves (userId), or staff add a walk-in by name.

    People without an account join through a one-time invite link (see app.routers.invites).
    """
    if body.user_id is not None:
        ensure_self(user, body.user_id)
    elif user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, GUEST_NEEDS_INVITE,
                            headers={"WWW-Authenticate": "Bearer"})
    elif user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, GUEST_NEEDS_INVITE)
    service = find_service(db, service_id)
    entry, state, index = join_service(db, store, service, body.name, user_id=body.user_id, priority=body.priority)
    return _waiting_out(load_model(db, service), state, index, entry)


@router.post("/{service_id}/leave", response_model=VisitOut)
def leave_queue(
    service_id: str,
    body: LeaveQueueRequest,
    user: UserRecord | None = Depends(current_user),
    db: Session = Depends(get_db),
    store: Store = Depends(get_store),
):
    if body.user_id is not None:
        ensure_self(user, body.user_id)
    service = find_service(db, service_id)
    state = queue_state(db, service, lock=True)
    serving = state.serving
    if body.user_id is not None:
        if serving and serving.user_id == body.user_id:
            raise HTTPException(status.HTTP_409_CONFLICT, "Your service has started. Please contact staff.")
        entry = next((e for e in state.waiting if e.user_id == body.user_id), None)
        if entry is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "You are not waiting in this queue.")
    else:
        if serving and serving.id == body.entry_id:
            raise HTTPException(status.HTTP_409_CONFLICT, "Your service has started. Please contact staff.")
        entry = state.waiting[_find_waiting(state, body.entry_id)]
    archive(db, entry, "left", service.name)

    def notify():
        forget(store, entry.id)
        notify_left(db, service, entry)

    _commit_and_notify(db, store, service, queue_state(db, service), notify)
    return entry


# ---- administrators -------------------------------------------------------------------


@router.post("/{service_id}/serve-next", response_model=ServingOut, dependencies=[Depends(require_admin)])
def serve_next(service_id: str, db: Session = Depends(get_db), store: Store = Depends(get_store)):
    """Finish the current visit, if any, and call the person at the front of the line."""
    service = find_service(db, service_id)
    state = queue_state(db, service, lock=True)
    if not state.waiting:
        raise HTTPException(status.HTTP_409_CONFLICT, "No one is waiting in this queue.")
    if state.serving:
        archive(db, state.serving, "served", service.name)
    entry = state.waiting[0]
    start_serving(db, entry)

    def notify():
        forget(store, entry.id)
        notify_now_serving(db, service, entry)

    _commit_and_notify(db, store, service, queue_state(db, service), notify)
    return _serving_out(entry)


@router.post("/{service_id}/complete", response_model=VisitOut, dependencies=[Depends(require_admin)])
def complete_current(service_id: str, db: Session = Depends(get_db)):
    """Mark the person being served as done without calling anyone else."""
    service = find_service(db, service_id)
    current = queue_state(db, service, lock=True).serving
    if current is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No one is being served right now.")
    archive(db, current, "served", service.name)
    db.commit()
    return current


@router.delete("/{service_id}/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin)])
def remove_entry(service_id: str, entry_id: str, db: Session = Depends(get_db), store: Store = Depends(get_store)):
    service = find_service(db, service_id)
    state = queue_state(db, service, lock=True)
    entry = state.waiting[_find_waiting(state, entry_id)]
    archive(db, entry, "removed", service.name)

    def notify():
        forget(store, entry.id)
        notify_removed(db, service, entry)

    _commit_and_notify(db, store, service, queue_state(db, service), notify)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{service_id}/entries/{entry_id}/move", response_model=QueueOut, dependencies=[Depends(require_admin)])
def move_entry(service_id: str, entry_id: str, body: MoveEntryRequest, db: Session = Depends(get_db), store: Store = Depends(get_store)):
    """Manual override: swap someone with the person directly ahead of or behind them."""
    service = find_service(db, service_id)
    state = queue_state(db, service, lock=True)
    index = _find_waiting(state, entry_id)
    target = index - 1 if body.direction == "up" else index + 1
    if not 0 <= target < len(state.waiting):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already at the {'front' if body.direction == 'up' else 'back'} of the queue.")
    queue = state.waiting
    queue[index].position, queue[target].position = queue[target].position, queue[index].position
    queue[index], queue[target] = queue[target], queue[index]
    _commit_and_notify(db, store, service, state)
    return _queue_out(service, state, load_model(db, service))
