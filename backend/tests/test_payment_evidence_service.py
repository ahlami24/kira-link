from uuid import uuid4

import pytest

from app.modules.payments.service import (
    PaymentAttemptNotFoundError,
    PaymentAttemptNotPendingError,
    PaymentAttemptOwnershipError,
    PaymentEvidenceAlreadyExistsError,
    PaymentEvidenceNotFoundError,
    get_payment_evidence,
    submit_payment_attempt,
    upload_payment_evidence,
)
from tests.test_payment_attempt_service import create_payment_dependencies


class FakeStorage:
    def __init__(self):
        self.saved = {}
        self.deleted = []
        self.save_error = None
        self.save_error_after_write = None
        self.read_error = None

    def save(self, key, content):
        if self.save_error:
            raise self.save_error

        self.saved[key] = content

        if self.save_error_after_write:
            raise self.save_error_after_write

    def read(self, key):
        if self.read_error:
            raise self.read_error
        try:
            return self.saved[key]
        except KeyError:
            raise FileNotFoundError(key) from None

    def delete(self, key):
        self.deleted.append(key)
        self.saved.pop(key, None)


def create_pending_attempt(db_session):
    user, order, method = create_payment_dependencies(db_session)

    attempt = submit_payment_attempt(
        db_session,
        payment_order_id=order.id,
        user_id=user.id,
        payment_method_id=method.id,
        transaction_reference="TXN-EVIDENCE-001",
        claimed_amount=100,
        payer_name="Test Owner",
        payer_phone="+251900000001",
    )

    return user, attempt


def test_upload_payment_evidence_successfully(db_session):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()
    content = b"validated receipt bytes"

    updated_attempt = upload_payment_evidence(
        db_session,
        attempt_id=attempt.id,
        user_id=user.id,
        filename="receipt.pdf",
        content=content,
        storage=storage,
    )

    assert updated_attempt.evidence_storage_key is not None
    assert updated_attempt.evidence_storage_key.startswith(
        f"payment-evidence/{attempt.id}/"
    )
    assert updated_attempt.evidence_storage_key.endswith(".pdf")
    assert storage.saved[updated_attempt.evidence_storage_key] == content


def test_upload_rejects_nonexistent_attempt(db_session):
    user, _ = create_pending_attempt(db_session)

    with pytest.raises(PaymentAttemptNotFoundError):
        upload_payment_evidence(
            db_session,
            attempt_id=uuid4(),
            user_id=user.id,
            filename="receipt.pdf",
            content=b"receipt",
            storage=FakeStorage(),
        )


def test_upload_rejects_another_users_attempt(db_session):
    user, attempt = create_pending_attempt(db_session)

    from app.modules.users.models import User

    another_user = User(
        full_name="Another User",
        phone_number="+251900000099",
        password_hash="test-hash",
    )
    db_session.add(another_user)
    db_session.commit()

    with pytest.raises(PaymentAttemptOwnershipError):
        upload_payment_evidence(
            db_session,
            attempt_id=attempt.id,
            user_id=another_user.id,
            filename="receipt.pdf",
            content=b"receipt",
            storage=FakeStorage(),
        )


def test_upload_rejects_non_pending_attempt(db_session):
    user, attempt = create_pending_attempt(db_session)
    attempt.status = "confirmed"
    db_session.commit()

    with pytest.raises(PaymentAttemptNotPendingError):
        upload_payment_evidence(
            db_session,
            attempt_id=attempt.id,
            user_id=user.id,
            filename="receipt.pdf",
            content=b"receipt",
            storage=FakeStorage(),
        )


def test_upload_rejects_replacing_existing_evidence(db_session):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()

    upload_payment_evidence(
        db_session,
        attempt_id=attempt.id,
        user_id=user.id,
        filename="receipt.pdf",
        content=b"first receipt",
        storage=storage,
    )

    with pytest.raises(PaymentEvidenceAlreadyExistsError):
        upload_payment_evidence(
            db_session,
            attempt_id=attempt.id,
            user_id=user.id,
            filename="another.pdf",
            content=b"replacement receipt",
            storage=storage,
        )


def test_get_payment_evidence_successfully(db_session):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()

    upload_payment_evidence(
        db_session,
        attempt_id=attempt.id,
        user_id=user.id,
        filename="receipt.pdf",
        content=b"private receipt",
        storage=storage,
    )

    content, media_type = get_payment_evidence(
        db_session,
        attempt_id=attempt.id,
        user_id=user.id,
        is_admin=False,
        storage=storage,
    )

    assert content == b"private receipt"
    assert media_type == "application/pdf"


def test_admin_can_get_payment_evidence(db_session):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()

    upload_payment_evidence(
        db_session,
        attempt_id=attempt.id,
        user_id=user.id,
        filename="receipt.pdf",
        content=b"private receipt",
        storage=storage,
    )

    content, media_type = get_payment_evidence(
        db_session,
        attempt_id=attempt.id,
        user_id=uuid4(),
        is_admin=True,
        storage=storage,
    )

    assert content == b"private receipt"
    assert media_type == "application/pdf"


def test_unrelated_user_cannot_get_payment_evidence(db_session):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()

    upload_payment_evidence(
        db_session,
        attempt_id=attempt.id,
        user_id=user.id,
        filename="receipt.pdf",
        content=b"private receipt",
        storage=storage,
    )

    with pytest.raises(PaymentAttemptOwnershipError):
        get_payment_evidence(
            db_session,
            attempt_id=attempt.id,
            user_id=uuid4(),
            is_admin=False,
            storage=storage,
        )


def test_get_rejects_attempt_without_evidence(db_session):
    user, attempt = create_pending_attempt(db_session)

    with pytest.raises(PaymentEvidenceNotFoundError):
        get_payment_evidence(
            db_session,
            attempt_id=attempt.id,
            user_id=user.id,
            is_admin=False,
            storage=FakeStorage(),
        )


def test_upload_storage_failure_does_not_save_evidence(db_session):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()
    storage.save_error = OSError("Storage unavailable")

    with pytest.raises(OSError):
        upload_payment_evidence(
            db_session,
            attempt_id=attempt.id,
            user_id=user.id,
            filename="receipt.pdf",
            content=b"receipt",
            storage=storage,
        )

    db_session.refresh(attempt)
    assert attempt.evidence_storage_key is None


def test_upload_storage_value_error_after_write_cleans_up(
    db_session,
):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()
    storage.save_error_after_write = ValueError("Storage rejected the operation")

    with pytest.raises(ValueError, match="Storage rejected the operation"):
        upload_payment_evidence(
            db_session,
            attempt_id=attempt.id,
            user_id=user.id,
            filename="receipt.pdf",
            content=b"receipt",
            storage=storage,
        )

    assert len(storage.deleted) == 1
    assert storage.saved == {}

    db_session.refresh(attempt)
    assert attempt.evidence_storage_key is None


def test_upload_database_failure_cleans_up_storage(db_session, monkeypatch):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()

    def fail_commit():
        raise RuntimeError("Database commit failed")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="Database commit failed"):
        upload_payment_evidence(
            db_session,
            attempt_id=attempt.id,
            user_id=user.id,
            filename="receipt.pdf",
            content=b"receipt",
            storage=storage,
        )

    assert len(storage.deleted) == 1
    assert storage.saved == {}


def test_upload_refresh_failure_keeps_committed_storage_object(
    db_session, monkeypatch
):
    user, attempt = create_pending_attempt(db_session)
    storage = FakeStorage()

    def fail_refresh(instance):
        raise RuntimeError("Database refresh failed")

    with monkeypatch.context() as patch:
        patch.setattr(db_session, "refresh", fail_refresh)

        with pytest.raises(RuntimeError, match="Database refresh failed"):
            upload_payment_evidence(
                db_session,
                attempt_id=attempt.id,
                user_id=user.id,
                filename="receipt.pdf",
                content=b"receipt",
                storage=storage,
            )

    assert storage.deleted == []
    assert len(storage.saved) == 1

    db_session.refresh(attempt)
    assert attempt.evidence_storage_key in storage.saved
