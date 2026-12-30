"""Admin mutations versus concurrent revocation, on a migrated PostgreSQL schema.

Real requests run through the application with their own database connections.
The schema is built by Alembic, so the demotion trigger is the real one.
"""

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.core.database import get_db
from app.core.security import decode_access_token
from app.main import app
from app.modules.catalogue.models import PropertyCategory
from app.modules.listings.models import (
    Listing,
    ListingPhotoConfig,
    ListingRevision,
)
from app.modules.locations.models import Town
from app.modules.payments.models import (
    ContactAccessFeePlan,
    PaymentAttempt,
    PaymentConfig,
)
from app.modules.promotions.models import PromotionType
from app.modules.users import admin_ops, service
from app.modules.users.models import AuthSession, User
from app.modules.users.schemas import UserLogin, UserRegister
from tests.test_listings_router import (
    create_listing_revision_for_admin_queue,
    create_public_listing,
    create_public_listing_dependencies,
    register_and_login,
)
from tests.test_payment_attempts_router import (
    create_payment_dependencies,
    submit_attempt,
)

PASSWORD = "admin-password-123"


def _create_admin(sessions, phone):
    with sessions() as db:
        return admin_ops.create_admin(
            db,
            admin_data=UserRegister(
                full_name="Admin", phone_number=phone, password=PASSWORD
            ),
            operator="test",
        ).id


def _signed_in(sessions, phone):
    user_id = _create_admin(sessions, phone)
    with sessions() as db:
        token = service.login_user(
            db, UserLogin(phone_number=phone, password=PASSWORD)
        )["access_token"]
        session_id = uuid.UUID(decode_access_token(token)["sid"])
        db.get(AuthSession, session_id).admin_mfa_verified_at = datetime.now(UTC)
        db.commit()
    return SimpleNamespace(
        id=user_id,
        session_id=session_id,
        phone=phone,
        headers={"Authorization": f"Bearer {token}"},
    )


@pytest.fixture
def world(pg_migrated):
    engine, alembic = pg_migrated
    result = alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    options = {"bind": engine, "autoflush": False, "expire_on_commit": False}
    sessions = sessionmaker(**options)
    request_sessions = sessionmaker(**options)  # used only by HTTP requests

    def request_database():
        with request_sessions() as db:
            yield db

    app.dependency_overrides[get_db] = request_database
    try:
        yield SimpleNamespace(
            sessions=sessions,
            request_sessions=request_sessions,
            name=engine.url.query["options"].split("search_path=")[1].split()[0],
            engine=engine,
            admin=_signed_in(sessions, "+251911000001"),
            client=TestClient(app),
        )
    finally:
        app.dependency_overrides.clear()


def _application_name(world):
    with world.engine.connect() as connection:
        return connection.scalar(text("SHOW application_name"))


def _wait_for_blocked(world, expected):
    name = _application_name(world)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        with world.sessions() as db:
            blocked = db.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE application_name = :name AND wait_event_type = 'Lock'"
                ),
                {"name": name},
            )
        if blocked >= expected:
            return
        time.sleep(0.05)
    pytest.fail(f"Expected {expected} blocked connections.")


def _row_is_locked(world, model, row_id, *, mode=None):
    with world.sessions() as db:
        try:
            db.execute(
                select(model)
                .where(model.id == row_id)
                .with_for_update(nowait=True, **(mode or {"key_share": True}))
            )
        except OperationalError:
            return True
    return False


# One representative mutation for each service group.
# Each returns (method, path, body, a function reading what would change).


def _count(world, model, *conditions):
    def read():
        with world.sessions() as db:
            return db.scalar(select(func.count()).select_from(model).where(*conditions))

    return read


def _value(world, model, column, row_id):
    def read():
        with world.sessions() as db:
            return db.scalar(select(column).where(model.id == row_id))

    return read


def category(world):
    body = {"slug": "new-category", "translations": [{"locale": "en", "label": "N"}]}
    return "post", "/catalogue/categories", body, _count(world, PropertyCategory)


def town(world):
    body = {
        "slug": "new-town",
        "primary_language": "om",
        "translations": [{"locale": "om", "label": "Magaalaa"}],
    }
    return "post", "/locations/admin/towns", body, _count(world, Town)


def photo_config(world):
    body = {"max_photos": 4, "reason": "Test"}
    read = _value(world, ListingPhotoConfig, ListingPhotoConfig.max_photos, 1)
    return "patch", "/listings/admin/photo-config", body, read


def payment_config(world):
    body = {"payment_window_hours": 47, "reason": "Test"}
    read = _value(world, PaymentConfig, PaymentConfig.payment_window_hours, 1)
    return "patch", "/admin/payment-config", body, read


def fee_plan(world):
    read = _count(world, ContactAccessFeePlan)
    return "post", "/admin/contact-access-fee-plans", {"amount": "10.00"}, read


def promotion_type(world):
    body = {"code": "new_type", "display_name": "New"}
    return "post", "/admin/promotion-types", body, _count(world, PromotionType)


def payment_confirmation(world):
    with world.sessions() as db:
        # The helper inserts its own configuration row; the migration seeded one.
        db.execute(text("DELETE FROM payment_configs"))
        owner, order, method = create_payment_dependencies(db)
        db.commit()
        # The helper only flushes its session row, so the request must use `db`.
        request_database = app.dependency_overrides[get_db]
        app.dependency_overrides[get_db] = lambda: db
        response = submit_attempt(world.client, db, order, method, owner)
        app.dependency_overrides[get_db] = request_database
        assert response.status_code == 201, response.text
        attempt_id = uuid.UUID(response.json()["id"])
        db.commit()
    body = {"verified_amount": str(order.amount)}
    read = _value(world, PaymentAttempt, PaymentAttempt.status, attempt_id)
    return "post", f"/admin/payment-attempts/{attempt_id}/confirm", body, read


def listing_approval(world):
    with world.sessions() as db:
        owner, _ = register_and_login(world.client, db)
        property_type, area = create_public_listing_dependencies(db)
        listing = create_public_listing(
            db, owner, property_type, area, lifecycle_status="pending_review"
        )
        db.commit()
    read = _value(world, Listing, Listing.lifecycle_status, listing.id)
    return "post", f"/listings/admin/{listing.id}/approve", None, read


def stale_revision(world):
    """Approving a stale revision commits the "stale" marking, then refuses."""
    with world.sessions() as db:
        _, owner_headers = register_and_login(world.client, db)
        property_type, area = create_public_listing_dependencies(db)
        db.commit()
        revision = create_listing_revision_for_admin_queue(
            world.client,
            db,
            owner_headers,
            world.admin.headers,
            property_type,
            area,
        )
        revision_id = revision.id
        db.get(Listing, revision.listing_id).content_version += 1
        db.commit()
    read = _value(world, ListingRevision, ListingRevision.status, revision_id)
    return "post", f"/listings/admin/revisions/{revision_id}/approve", None, read


OPERATIONS = [
    category,
    town,
    photo_config,
    payment_config,
    fee_plan,
    promotion_type,
    payment_confirmation,
    listing_approval,
    stale_revision,
]


def _send(world, method, path, body, admin=None):
    headers = (admin or world.admin).headers
    kwargs = {} if body is None else {"json": body}
    return getattr(world.client, method)(path, headers=headers, **kwargs)


# Revocations, each performed in the transaction `db` and committed by it.


def logout(world, db):
    db.get(AuthSession, world.admin.session_id).revoked_at = datetime.now(UTC)
    db.commit()


def suspension(world, db):
    actor_id = _create_admin(world.sessions, "+251911000009")
    with world.sessions() as other:
        actor = other.get(User, actor_id)
    service.change_account_status(
        db,
        target_user_id=world.admin.id,
        actor=actor,
        new_status="suspended",
        reason="Race test",
    )


def password_reset(world, db):
    admin_ops.reset_admin_password(
        db,
        phone_number=world.admin.phone,
        new_password="replacement-password",
        operator="test",
    )


def mfa_reset(world, db):
    admin_ops.reset_admin_mfa(db, phone_number=world.admin.phone, operator="test")


def demotion(world, db):
    # Plain SQL: the migration trigger must revoke the session.
    db.execute(
        text("UPDATE users SET is_admin = false WHERE id = :id"),
        {"id": world.admin.id},
    )
    db.commit()


def mfa_expiry(world, db):
    auth_session = db.get(AuthSession, world.admin.session_id)
    auth_session.admin_mfa_verified_at = datetime.now(UTC) - timedelta(hours=13)
    db.commit()


REVOCATIONS = {
    logout: 401,
    suspension: 401,
    password_reset: 401,
    mfa_reset: 401,
    demotion: 403,
    mfa_expiry: 403,
}


@pytest.mark.parametrize("revoke", list(REVOCATIONS), ids=lambda f: f.__name__)
def test_revocation_committed_while_the_request_waits_is_refused(world, revoke):
    method, path, body, read = category(world)
    before = read()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with world.sessions() as blocker:
            blocker.execute(
                select(User).where(User.id == world.admin.id).with_for_update()
            )
            # Passes get_current_admin, then waits for the user row.
            request = pool.submit(_send, world, method, path, body)
            _wait_for_blocked(world, 1)
            revoke(world, blocker)
        response = request.result(timeout=15)

    assert response.status_code == REVOCATIONS[revoke], response.text
    assert read() == before
    assert not _row_is_locked(world, User, world.admin.id, mode={"read": False})

    if revoke is demotion:
        with world.sessions() as db:
            auth_session = db.get(AuthSession, world.admin.session_id)
        assert auth_session.revoke_reason == "admin_demoted"


class _PausedCommit:
    """Hold the first request commit open so locks can be inspected."""

    def __init__(self, sessions):
        self.sessions = sessions
        self.reached, self.release = threading.Event(), threading.Event()

    def _pause(self, _session):
        if not self.reached.is_set():
            self.reached.set()
            assert self.release.wait(timeout=20)

    def __enter__(self):
        event.listen(self.sessions, "before_commit", self._pause)
        return self

    def __exit__(self, *exc):
        # The listener stays: the sessionmaker is discarded with the test, and
        # removing it here would race the thread that is still inside it.
        self.release.set()


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda f: f.__name__)
def test_admin_stays_locked_until_the_mutation_commits(world, operation):
    method, path, body, read = operation(world)
    before = read()
    expected_stale = operation is stale_revision

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _PausedCommit(world.request_sessions) as commit:
            request = pool.submit(_send, world, method, path, body)
            assert commit.reached.wait(timeout=15), request.result(timeout=1).text
            assert _row_is_locked(world, User, world.admin.id)
            assert _row_is_locked(world, AuthSession, world.admin.session_id)
            # Other transactions may still reference the admin by foreign key.
            assert not _row_is_locked(
                world, User, world.admin.id, mode={"read": True, "key_share": True}
            )
            assert read() == before
        response = request.result(timeout=15)

    assert response.status_code in (200, 201, 409), response.text
    assert (response.status_code == 409) is expected_stale
    assert read() != before
    assert not _row_is_locked(world, User, world.admin.id, mode={"read": False})


@pytest.mark.parametrize(
    "revoke",
    [logout, suspension, password_reset, mfa_reset, demotion],
    ids=lambda f: f.__name__,
)
def test_revocation_waits_for_a_mutation_that_holds_the_lock(world, revoke):
    method, path, body, read = category(world)

    def revoke_in_own_transaction():
        with world.sessions() as db:
            revoke(world, db)

    with ThreadPoolExecutor(max_workers=2) as pool:
        with _PausedCommit(world.request_sessions) as commit:
            request = pool.submit(_send, world, method, path, body)
            assert commit.reached.wait(timeout=15)
            revocation = pool.submit(revoke_in_own_transaction)
            _wait_for_blocked(world, 1)
            assert not revocation.done()
        assert request.result(timeout=15).status_code == 201
        revocation.result(timeout=15)

    assert read() == 1
    body = {"slug": "second", "translations": [{"locale": "en", "label": "S"}]}
    assert _send(world, method, path, body).status_code in (401, 403)
    assert read() == 1


def test_other_administrators_are_not_blocked(world):
    other = _signed_in(world.sessions, "+251911000002")
    method, path, body, read = category(world)
    second = {"slug": "second", "translations": [{"locale": "en", "label": "S"}]}

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _PausedCommit(world.request_sessions) as commit:
            first = pool.submit(_send, world, method, path, body)
            assert commit.reached.wait(timeout=15)
            assert _send(world, method, path, second, admin=other).status_code == 201
        assert first.result(timeout=15).status_code == 201


def test_one_administrators_mutations_run_one_at_a_time(world):
    method, path, body, read = category(world)
    second = {"slug": "second", "translations": [{"locale": "en", "label": "S"}]}

    with ThreadPoolExecutor(max_workers=2) as pool:
        with _PausedCommit(world.request_sessions) as commit:
            first = pool.submit(_send, world, method, path, body)
            assert commit.reached.wait(timeout=15)
            queued = pool.submit(_send, world, method, path, second)
            _wait_for_blocked(world, 1)
            assert not queued.done()
        assert first.result(timeout=15).status_code == 201
        assert queued.result(timeout=15).status_code == 201

    assert read() == 2
