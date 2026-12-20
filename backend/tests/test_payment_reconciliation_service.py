from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from app.modules.payments.models import (
    ListingFeePlan,
    PaymentDecisionAudit,
    PaymentMethod,
)
from app.modules.payments.service import get_payment_reconciliation
from app.modules.users.models import User
from tests.test_payment_attempt_models import create_payment_attempt
from tests.test_payment_order_models import (
    create_order_dependencies,
    create_payment_order,
)


def create_reconciliation_records(db_session):
    owner, etb_plan, listing = create_order_dependencies(db_session)
    usd_plan = ListingFeePlan(
        property_type_id=etb_plan.property_type_id,
        version=2,
        amount=Decimal("100.00"),
        currency="USD",
        validity_days=etb_plan.validity_days,
        is_active=False,
        created_by=owner.id,
    )
    db_session.add(usd_plan)

    telebirr = PaymentMethod(
        name="Telebirr",
        code="telebirr",
        instructions="Send payment to the listed account.",
        created_by=owner.id,
    )
    bank = PaymentMethod(
        name="Bank transfer",
        code="bank",
        instructions="Transfer to the listed account.",
        created_by=owner.id,
    )
    admin = User(
        full_name="Payment Admin",
        phone_number="+251900000099",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add_all([telebirr, bank, admin])
    db_session.flush()

    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    record_specs = [
        {
            "id": UUID(int=1),
            "status": "pending",
            "plan": etb_plan,
            "method": telebirr,
            "created_at": base_time,
            "claimed_amount": Decimal("100.00"),
        },
        {
            "id": UUID(int=2),
            "status": "confirmed",
            "plan": etb_plan,
            "method": telebirr,
            "created_at": datetime(2026, 1, 2, tzinfo=UTC),
            "claimed_amount": Decimal("120.00"),
            "verified_amount": Decimal("118.00"),
        },
        {
            "id": UUID(int=3),
            "status": "rejected",
            "plan": usd_plan,
            "method": bank,
            "created_at": datetime(2026, 1, 2, tzinfo=UTC),
            "claimed_amount": Decimal("150.00"),
        },
        {
            "id": UUID(int=4),
            "status": "pending",
            "plan": usd_plan,
            "method": bank,
            "created_at": datetime(2026, 1, 3, tzinfo=UTC),
            "claimed_amount": Decimal("80.00"),
        },
    ]

    records = {}
    for index, spec in enumerate(record_specs, start=1):
        order_status = {
            "pending": "payment_submitted",
            "confirmed": "paid",
            "rejected": "awaiting_payment",
        }[spec["status"]]
        order = create_payment_order(
            db_session,
            listing,
            owner,
            spec["plan"],
            status=order_status,
        )
        db_session.flush()
        attempt = create_payment_attempt(
            db_session,
            order,
            spec["method"],
            id=spec["id"],
            transaction_reference=f"RECON-{index}",
            normalized_reference=f"recon-{index}",
            claimed_amount=spec["claimed_amount"],
            currency=spec["plan"].currency,
            status=spec["status"],
            created_at=spec["created_at"],
            verified_amount=spec.get("verified_amount"),
            verified_by=admin.id if spec["status"] != "pending" else None,
            verified_at=(
                spec["created_at"] if spec["status"] != "pending" else None
            ),
            rejection_reason=(
                "Could not verify transfer."
                if spec["status"] == "rejected"
                else None
            ),
        )

        if spec["status"] != "pending":
            db_session.add(
                PaymentDecisionAudit(
                    payment_attempt_id=attempt.id,
                    payment_order_id=order.id,
                    admin_id=admin.id,
                    decision=spec["status"],
                    attempt_status_before="pending",
                    attempt_status_after=spec["status"],
                    order_status_before="payment_submitted",
                    order_status_after=order_status,
                    verified_amount=spec.get("verified_amount"),
                    amount_mismatch_override=False,
                    reason=(
                        "Could not verify transfer."
                        if spec["status"] == "rejected"
                        else None
                    ),
                    created_at=spec["created_at"],
                )
            )

        records[attempt.id] = (attempt, order, spec["method"])

    db_session.commit()
    return records, telebirr, bank


def test_reconciliation_includes_pending_decisions_and_audit_details(db_session):
    records, _, _ = create_reconciliation_records(db_session)

    result = get_payment_reconciliation(db_session)

    assert {item.attempt.status for item in result.items} == {
        "pending",
        "confirmed",
        "rejected",
    }

    by_id = {item.attempt.id: item for item in result.items}
    pending = by_id[UUID(int=1)]
    confirmed = by_id[UUID(int=2)]
    rejected = by_id[UUID(int=3)]

    assert pending.verification is None
    assert confirmed.verification is not None
    assert confirmed.verification.decision == "confirmed"
    assert confirmed.verification.admin_id is not None
    assert confirmed.verification.verified_amount == Decimal("118.00")
    assert rejected.verification is not None
    assert rejected.verification.decision == "rejected"
    assert rejected.verification.reason == "Could not verify transfer."
    assert rejected.verification.verified_amount is None

    assert len(result.items) == len(records)


def test_reconciliation_filters_independently_and_in_combination(db_session):
    records, telebirr, bank = create_reconciliation_records(db_session)
    start = datetime(2026, 1, 2, tzinfo=UTC)
    end = datetime(2026, 1, 3, tzinfo=UTC)

    by_method = get_payment_reconciliation(
        db_session,
        payment_method_id=telebirr.id,
    )
    assert {item.attempt.id for item in by_method.items} == {
        UUID(int=1),
        UUID(int=2),
    }

    by_status = get_payment_reconciliation(db_session, status="confirmed")
    assert [item.attempt.id for item in by_status.items] == [UUID(int=2)]

    from_start = get_payment_reconciliation(db_session, created_from=start)
    assert {item.attempt.id for item in from_start.items} == {
        UUID(int=2),
        UUID(int=3),
        UUID(int=4),
    }

    before_end = get_payment_reconciliation(db_session, created_before=end)
    assert {item.attempt.id for item in before_end.items} == {
        UUID(int=1),
        UUID(int=2),
        UUID(int=3),
    }

    combined = get_payment_reconciliation(
        db_session,
        payment_method_id=bank.id,
        status="rejected",
        created_from=start,
        created_before=end,
    )
    assert [item.attempt.id for item in combined.items] == [UUID(int=3)]
    assert set(records) == {
        UUID(int=1),
        UUID(int=2),
        UUID(int=3),
        UUID(int=4),
    }


def test_reconciliation_paginates_stably_and_summarizes_all_filtered_rows(
    db_session,
):
    create_reconciliation_records(db_session)

    first_page = get_payment_reconciliation(db_session, limit=2)
    second_page = get_payment_reconciliation(db_session, limit=2, offset=2)

    assert [item.attempt.id for item in first_page.items] == [
        UUID(int=4),
        UUID(int=3),
    ]
    assert [item.attempt.id for item in second_page.items] == [
        UUID(int=2),
        UUID(int=1),
    ]
    assert first_page.pagination.total == 4
    assert second_page.pagination.total == 4
    assert first_page.summary == second_page.summary
    assert first_page.summary.counts_by_status.model_dump() == {
        "pending": 2,
        "confirmed": 1,
        "rejected": 1,
    }
    assert [
        (total.currency, total.claimed_amount, total.verified_amount)
        for total in first_page.summary.amounts_by_currency
    ] == [
        ("ETB", Decimal("220.00"), Decimal("118.00")),
        ("USD", Decimal("230.00"), Decimal("0.00")),
    ]


@pytest.mark.parametrize(
    "filters",
    [
        {"created_from": datetime(2026, 1, 1)},
        {"created_before": datetime(2026, 1, 3)},
        {
            "created_from": datetime(2026, 1, 3, tzinfo=UTC),
            "created_before": datetime(2026, 1, 2, tzinfo=UTC),
        },
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ],
)
def test_reconciliation_rejects_invalid_filters(db_session, filters):
    with pytest.raises(ValueError):
        get_payment_reconciliation(db_session, **filters)
