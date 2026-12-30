from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.core.database import get_db
from app.core.dependencies import get_storage_backend
from app.main import app
from app.modules.payments.models import PaymentAttempt, PaymentOrder
from app.modules.users.models import AuthSession, User
from tests.test_payment_attempts_router import (
    auth_headers,
    create_payment_dependencies,
    create_promotion_dependencies,
)


class FakeStorage:
    def __init__(self):
        self.files = {}

    def save(self, key: str, content: bytes) -> None:
        self.files[key] = content

    def read(self, key: str) -> bytes:
        if key not in self.files:
            raise FileNotFoundError(key)
        return self.files[key]

    def delete(self, key: str) -> None:
        self.files.pop(key, None)


@pytest.fixture
def storage():
    return FakeStorage()


@pytest.fixture
def client(db_session, storage):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_storage_backend] = lambda: storage

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_valid_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)

    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def create_attempt(client, db_session, user, order, method, claimed_amount="100.00"):
    response = client.post(
        f"/payment-orders/{order.id}/attempts",
        headers=auth_headers(db_session, user),
        json={
            "payment_method_id": str(method.id),
            "transaction_reference": "TEST-RECEIPT-001",
            "claimed_amount": claimed_amount,
            "payer_phone": "+251911000000",
        },
    )

    assert response.status_code == 201, response.json()
    return response.json()["id"]


def create_promotion_attempt(client, db_session):
    user, listing, plan, method = create_promotion_dependencies(db_session)

    order = PaymentOrder(
        listing_id=listing.id,
        user_id=user.id,
        purchase_type="listing_promotion",
        promotion_plan_id=plan.id,
        plan_version=plan.version,
        promotion_duration_days=plan.duration_days,
        amount=plan.amount,
        currency=plan.currency,
        status="awaiting_payment",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(order)
    db_session.commit()

    attempt_id = create_attempt(
        client,
        db_session,
        user,
        order,
        method,
        claimed_amount=str(plan.amount),
    )
    return user, attempt_id


def create_other_user(db_session):
    user = User(
        full_name="Other User",
        phone_number="+251900000002",
        password_hash="test-password-hash",
    )
    db_session.add(user)
    db_session.flush()
    return user


def upload_evidence(
    client,
    db_session,
    attempt_id,
    user,
    filename="receipt.pdf",
    content=None,
    content_type="application/pdf",
):
    if content is None:
        content = create_valid_pdf()

    return client.post(
        f"/payment-attempts/{attempt_id}/evidence",
        headers=auth_headers(db_session, user),
        files={
            "file": (
                filename,
                content,
                content_type,
            )
        },
    )


def test_upload_payment_evidence_success(client, db_session, storage):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)
    pdf_content = create_valid_pdf()

    response = upload_evidence(
        client,
        db_session,
        attempt_id,
        user,
        content=pdf_content,
    )

    assert response.status_code == 201, response.json()
    assert response.json()["status"] == "pending"
    assert "evidence_storage_key" not in response.json()
    assert len(storage.files) == 1


def test_upload_payment_evidence_retrieval(client, db_session, storage):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)
    pdf_content = create_valid_pdf()

    upload_response = upload_evidence(
        client,
        db_session,
        attempt_id,
        user,
        content=pdf_content,
    )

    assert upload_response.status_code == 201

    response = client.get(
        f"/payment-attempts/{attempt_id}/evidence",
        headers=auth_headers(db_session, user),
    )

    assert response.status_code == 200
    assert response.content == pdf_content
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"


def test_other_user_cannot_upload_payment_evidence(client, db_session, storage):
    owner, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, owner, order, method)
    other_user = create_other_user(db_session)

    response = upload_evidence(
        client,
        db_session,
        attempt_id,
        other_user,
    )

    assert response.status_code == 403
    assert storage.files == {}


def test_other_user_cannot_retrieve_payment_evidence(client, db_session, storage):
    owner, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, owner, order, method)

    upload_response = upload_evidence(client, db_session, attempt_id, owner)
    assert upload_response.status_code == 201

    other_user = create_other_user(db_session)

    response = client.get(
        f"/payment-attempts/{attempt_id}/evidence",
        headers=auth_headers(db_session, other_user),
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_upload_evidence(client, db_session, storage):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)

    response = client.post(
        f"/payment-attempts/{attempt_id}/evidence",
        files={
            "file": (
                "receipt.pdf",
                create_valid_pdf(),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 401
    assert storage.files == {}


def test_unauthenticated_user_cannot_retrieve_evidence(client, db_session):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)
    upload_response = upload_evidence(client, db_session, attempt_id, user)

    assert upload_response.status_code == 201

    response = client.get(
        f"/payment-attempts/{attempt_id}/evidence",
    )

    assert response.status_code == 401


def test_upload_rejects_invalid_pdf_content(client, db_session, storage):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)

    response = upload_evidence(
        client,
        db_session,
        attempt_id,
        user,
        content=b"This is not a valid PDF file.",
    )

    assert response.status_code == 422
    assert storage.files == {}


def test_upload_rejects_unsupported_file_extension(client, db_session, storage):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)

    response = upload_evidence(
        client,
        db_session,
        attempt_id,
        user,
        filename="receipt.txt",
        content=b"Some text",
        content_type="text/plain",
    )

    assert response.status_code == 422
    assert storage.files == {}


def test_upload_rejects_oversized_evidence(client, db_session, storage):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)

    oversized_content = b"x" * (5 * 1024 * 1024 + 1)

    response = upload_evidence(
        client,
        db_session,
        attempt_id,
        user,
        content=oversized_content,
    )

    assert response.status_code == 413
    assert storage.files == {}


def test_cannot_upload_evidence_twice(client, db_session, storage):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)

    first_response = upload_evidence(client, db_session, attempt_id, user)
    assert first_response.status_code == 201

    second_response = upload_evidence(client, db_session, attempt_id, user)

    assert second_response.status_code == 409
    assert len(storage.files) == 1


def test_cannot_upload_evidence_for_non_pending_attempt(client, db_session, storage):
    user, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, user, order, method)

    attempt = db_session.get(PaymentAttempt, UUID(attempt_id))
    assert attempt is not None

    attempt.status = "confirmed"
    db_session.commit()

    response = upload_evidence(client, db_session, attempt_id, user)

    assert response.status_code == 409
    assert storage.files == {}


def test_promotion_payment_evidence_upload_and_retrieval(client, db_session, storage):
    user, attempt_id = create_promotion_attempt(client, db_session)
    evidence = create_valid_pdf()

    upload_response = upload_evidence(
        client,
        db_session,
        attempt_id,
        user,
        content=evidence,
    )

    assert upload_response.status_code == 201
    assert len(storage.files) == 1

    retrieval_response = client.get(
        f"/payment-attempts/{attempt_id}/evidence",
        headers=auth_headers(db_session, user),
    )

    assert retrieval_response.status_code == 200
    assert retrieval_response.content == evidence
    assert retrieval_response.headers["content-type"] == "application/pdf"
    assert retrieval_response.headers["cache-control"] == "private, no-store"


def _uploaded_evidence(client, db_session, *, owner_is_admin=False):
    owner, order, method = create_payment_dependencies(db_session)
    attempt_id = create_attempt(client, db_session, owner, order, method)
    if owner_is_admin:
        owner.is_admin = True
        db_session.flush()
    assert upload_evidence(client, db_session, attempt_id, owner).status_code == 201
    return owner, f"/payment-attempts/{attempt_id}/evidence"


@pytest.mark.parametrize(
    ("verified_age", "expected"),
    [(None, 403), (timedelta(hours=13), 403), (timedelta(hours=1), 200)],
    ids=["never-verified", "expired", "verified"],
)
def test_admin_needs_valid_mfa_for_another_users_evidence(
    client, db_session, storage, verified_age, expected
):
    _, path = _uploaded_evidence(client, db_session)
    admin = create_other_user(db_session)
    admin.is_admin = True
    db_session.flush()
    headers = auth_headers(db_session, admin)
    auth_session = db_session.query(AuthSession).filter_by(user_id=admin.id).one()
    auth_session.admin_mfa_verified_at = (
        None if verified_age is None else datetime.now(UTC) - verified_age
    )
    db_session.commit()

    assert client.get(path, headers=headers).status_code == expected


def test_unverified_admin_can_read_their_own_evidence(client, db_session, storage):
    owner, path = _uploaded_evidence(client, db_session, owner_is_admin=True)
    headers = auth_headers(db_session, owner)
    for auth_session in db_session.query(AuthSession).filter_by(user_id=owner.id):
        auth_session.admin_mfa_verified_at = None
    db_session.commit()

    assert client.get(path, headers=headers).status_code == 200
