"""Security audit events.

Only listed actions and reasons can be recorded, so a secret cannot reach an
event through free text. The one caller-supplied string is the actor label.
"""

import uuid

from sqlalchemy.orm import Session

from app.modules.users.models import SecurityAuditEvent

ACTIONS = frozenset(
    {
        "admin_created",
        "enrollment_grant_issued",
        "enrollment_started",
        "mfa_enrolled",
        "mfa_limit_reached",
        "mfa_reset",
        "mfa_verified",
        "password_reset",
        "totp_replay_rejected",
    }
)


def add_audit_event(
    db: Session, *, action: str, target_id: uuid.UUID, actor: str
) -> None:
    """Add an event to the current transaction. The caller commits."""
    if action not in ACTIONS:
        raise ValueError("Unknown security audit action.")

    db.add(
        SecurityAuditEvent(
            action=action,
            target_identifier=str(target_id),
            actor_identifier=actor,
        )
    )
