"""One-time invite links: staff create them, anyone can preview, and they redeem once."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.invites import hash_token
from app.main import app
from app.models import JoinInvite, Notification, QueueEntry
from app.store import utc_now
from app.users import save_user


@pytest.fixture
def anon(client):
    """A client with no session (the overrides set up by `client` still apply)."""
    return TestClient(app)


def create(client, service_id="advising", **kwargs):
    return client.post(f"/queues/{service_id}/invites", **kwargs)


def new_token(client):
    response = create(client)
    assert response.status_code == 201, response.json()
    return response.json()["token"]


def invite_count(db):
    return db.scalar(select(func.count()).select_from(JoinInvite))


# ---- creating ----------------------------------------------------------------------------


def test_create_returns_the_token_once_and_stores_only_its_hash(client, service, db):
    response = create(client)
    assert response.status_code == 201
    body = response.json()
    assert body["serviceId"] == "advising" and body["id"].startswith("inv-")
    token = body["token"]
    assert len(token) >= 40
    invite = db.scalar(select(JoinInvite))
    assert invite.token_hash == hash_token(token) and token not in invite.token_hash
    assert invite.created_by == "test-admin" and invite.used_at is None
    assert timedelta(hours=23, minutes=59) < invite.expires_at - utc_now() <= timedelta(hours=24)


def test_each_link_is_different(client, service, db):
    tokens = {new_token(client) for _ in range(3)}
    assert len(tokens) == 3 and invite_count(db) == 3


def test_only_admins_create_links(client, anon, service, db):
    assert create(anon).status_code == 401
    assert create(client, headers=client.headers_for("alice")).status_code == 403
    assert invite_count(db) == 0


def test_create_rejects_unknown_and_closed_services(client, service, db):
    assert create(client, service_id="missing").status_code == 404
    service.is_open = False
    db.commit()
    response = create(client)
    assert response.status_code == 409
    assert response.json()["detail"] == "Open the queue before creating invite links."
    assert invite_count(db) == 0


# ---- previewing and redeeming --------------------------------------------------------------


def test_preview_shows_the_service_without_using_the_invite(client, anon, service):
    token = new_token(client)
    preview = anon.get(f"/invites/{token}")
    assert preview.status_code == 200
    assert preview.json() | {"expiresAt": None} == {
        "serviceId": "advising", "serviceName": "Advising", "isOpen": True,
        "estimatedWaitMinutes": 0, "expiresAt": None,
    }
    assert anon.get(f"/invites/{token}").status_code == 200
    assert anon.get("/invites/not-a-real-token").status_code == 404


def test_guest_redeems_once_with_a_name(client, anon, service, db):
    token = new_token(client)
    missing_name = anon.post(f"/invites/{token}/redeem", json={})
    assert missing_name.status_code == 422
    assert missing_name.json()["errors"] == [{"field": "name", "message": "This field is required."}]

    joined = anon.post(f"/invites/{token}/redeem", json={"name": "Sam"})
    assert joined.status_code == 201
    assert joined.json()["name"] == "Sam"
    assert joined.json()["userId"] is None and joined.json()["position"] == 1
    invite = db.scalar(select(JoinInvite))
    assert invite.used_at is not None and invite.entry_id == joined.json()["id"]

    for response in (anon.post(f"/invites/{token}/redeem", json={"name": "Again"}), anon.get(f"/invites/{token}")):
        assert response.status_code == 410
        assert response.json()["detail"] == "This invite has already been used."
    assert db.scalar(select(func.count()).select_from(QueueEntry)) == 1


def test_signed_in_client_redeems_as_their_account(client, service, store, db):
    token = new_token(client)
    alice = client.headers_for("alice")
    store.users["alice"].display_name = "Alice"
    save_user(client.db, store.users["alice"])
    joined = client.post(f"/invites/{token}/redeem", json={"name": "ignored"}, headers=alice)
    assert joined.status_code == 201
    assert joined.json()["userId"] == "alice" and joined.json()["name"] == "Alice"
    assert db.scalar(select(Notification).where(Notification.user_id == "alice", Notification.type == "joined"))


def test_admins_cannot_redeem(client, service):
    response = client.post(f"/invites/{new_token(client)}/redeem", json={"name": "Staff"})
    assert response.status_code == 403


def test_expired_invite_is_refused(client, anon, service, db):
    token = new_token(client)
    db.scalar(select(JoinInvite)).expires_at = utc_now() - timedelta(seconds=1)
    db.commit()
    for response in (anon.get(f"/invites/{token}"), anon.post(f"/invites/{token}/redeem", json={"name": "Late"})):
        assert response.status_code == 410
        assert "expired" in response.json()["detail"]


def test_failed_join_leaves_the_invite_usable(client, anon, service, db):
    token = new_token(client)
    alice = client.headers_for("alice")
    # Alice is already waiting, so joining again through the invite is refused...
    assert client.post("/queues/advising/join", json={"name": "Alice", "userId": "alice"}, headers=alice).status_code == 201
    assert client.post(f"/invites/{token}/redeem", json={}, headers=alice).status_code == 409
    # ...and so is anyone while the queue is closed.
    service.is_open = False
    db.commit()
    assert anon.post(f"/invites/{token}/redeem", json={"name": "Guest"}).status_code == 409
    assert db.scalar(select(JoinInvite)).used_at is None
    service.is_open = True
    db.commit()
    assert anon.post(f"/invites/{token}/redeem", json={"name": "Guest"}).status_code == 201


def test_deleting_the_service_removes_its_invites(client, anon, service, db):
    token = new_token(client)
    assert client.delete("/services/advising").status_code == 204
    assert invite_count(db) == 0
    assert anon.get(f"/invites/{token}").status_code == 404
