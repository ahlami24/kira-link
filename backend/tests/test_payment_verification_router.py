from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import get_db
from app.main import app
from app.modules.payments.models import PaymentAttempt, PaymentDecisionAudit
from app.modules.users.models import User
from tests.test_payment_attempts_router import (
    auth_headers,
    create_payment_dependencies,
    submit_attempt,
)


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_admin(db_session):
    admin = User(
        full_name="Payment Admin",
        phone_number="+251900000099",
        password_hash="test-password-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.commit()
    return admin


def create_pending_attempt(client, db_session):
    owner, order, method = create_payment_dependencies(db_session)

    response = submit_attempt(client, order, method, owner)
    assert response.status_code == 201

    attempt_id = UUID(response.json()["id"])
    admin = create_admin(db_session)

    return owner, order, method, attempt_id, admin


def test_admin_can_confirm_payment_attempt(client, db_session):
    _, order, _, attempt_id, admin = create_pending_attempt(client, db_session)

    response = client.post(
        f"/admin/payment-attempts/{attempt_id}/confirm",
        headers=auth_headers(admin),
        json={"verified_amount": "100.00"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "confirmed"

    attempt = db_session.get(PaymentAttempt, attempt_id)
    db_session.refresh(order)

    assert attempt.verified_amount == Decimal("100.00")
    assert attempt.verified_by == admin.id
    assert order.status == "paid"

    audit = db_session.scalar(select(PaymentDecisionAudit))
    assert audit.decision == "confirmed"
    assert audit.admin_id == admin.id


def test_admin_can_confirm_with_amount_mismatch_override(client, db_session):
    _, _, _, attempt_id, admin = create_pending_attempt(client, db_session)

    response = client.post(
        f"/admin/payment-attempts/{attempt_id}/confirm",
        headers=auth_headers(admin),
        json={
            "verified_amount": "90.00",
            "amount_mismatch_override": True,
            "reason": "Verified partial payment.",
        },
    )

    assert response.status_code == 200

    audit = db_session.scalar(select(PaymentDecisionAudit))
    assert audit.amount_mismatch_override is True
    assert audit.reason == "Verified partial payment."


def test_admin_can_reject_payment_attempt(client, db_session):
    _, order, _, attempt_id, admin = create_pending_attempt(client, db_session)

    response = client.post(
        f"/admin/payment-attempts/{attempt_id}/reject",
        headers=auth_headers(admin),
        json={"reason": "Transaction reference could not be verified."},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"

    attempt = db_session.get(PaymentAttempt, attempt_id)
    db_session.refresh(order)

    assert attempt.rejection_reason == "Transaction reference could not be verified."
    assert order.status == "awaiting_payment"

    audit = db_session.scalar(select(PaymentDecisionAudit))
    assert audit.decision == "rejected"
    assert audit.admin_id == admin.id


@pytest.mark.parametrize(
    "endpoint,payload",
    [
        ("confirm", {"verified_amount": "90.00"}),
        ("confirm", {"verified_amount": "100.00", "unexpected": True}),
        ("reject", {"reason": "   "}),
        ("reject", {"reason": "Invalid", "unexpected": True}),
    ],
)
def test_invalid_payment_decision_payload_is_rejected(
    client, db_session, endpoint, payload
):
    _, _, _, attempt_id, admin = create_pending_attempt(client, db_session)

    response = client.post(
        f"/admin/payment-attempts/{attempt_id}/{endpoint}",
        headers=auth_headers(admin),
        json=payload,
    )

    assert response.status_code == 422

    attempt = db_session.get(PaymentAttempt, attempt_id)
    assert attempt.status == "pending"


def test_non_admin_cannot_verify_payment_attempt(client, db_session):
    owner, _, _, attempt_id, _ = create_pending_attempt(client, db_session)

    response = client.post(
        f"/admin/payment-attempts/{attempt_id}/confirm",
        headers=auth_headers(owner),
        json={"verified_amount": "100.00"},
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_verify_payment_attempt(client, db_session):
    _, _, _, attempt_id, _ = create_pending_attempt(client, db_session)

    response = client.post(
        f"/admin/payment-attempts/{attempt_id}/confirm",
        json={"verified_amount": "100.00"},
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "endpoint,payload",
    [
        ("confirm", {"verified_amount": "100.00"}),
        ("reject", {"reason": "Invalid transaction."}),
    ],
)
def test_admin_gets_404_for_missing_payment_attempt(
    client, db_session, endpoint, payload
):
    admin = create_admin(db_session)

    response = client.post(
        f"/admin/payment-attempts/{uuid4()}/{endpoint}",
        headers=auth_headers(admin),
        json=payload,
    )

    assert response.status_code == 404


def test_admin_cannot_decide_payment_attempt_twice(client, db_session):
    _, _, _, attempt_id, admin = create_pending_attempt(client, db_session)

    first_response = client.post(
        f"/admin/payment-attempts/{attempt_id}/confirm",
        headers=auth_headers(admin),
        json={"verified_amount": "100.00"},
    )
    assert first_response.status_code == 200

    second_response = client.post(
        f"/admin/payment-attempts/{attempt_id}/reject",
        headers=auth_headers(admin),
        json={"reason": "Trying to reverse the decision."},
    )

    assert second_response.status_code == 409
