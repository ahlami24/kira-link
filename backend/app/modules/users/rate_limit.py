"""Persistent password and TOTP attempt limits.

Every limit is a rolling window, so none of them is a permanent lockout.
Refused requests are not recorded and therefore cannot extend a limit.
"""

import hashlib
import hmac
import math
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.secrets_check import require_attempt_hash_key
from app.modules.users.models import AuthAttempt

# An attempt still "pending" after this long was abandoned and is ignored.
PENDING_ATTEMPT_TTL = timedelta(minutes=2)

# (maximum counted attempts, window)
PASSWORD_ACCOUNT_LIMIT = (20, timedelta(hours=1))
PASSWORD_SOURCE_LIMIT = (100, timedelta(hours=1))
TOTP_LIMITS = ((5, timedelta(minutes=15)), (5, timedelta(hours=24)))

# Account and source together: escalating delay after repeated failures.
DELAY_THRESHOLD = 5
DELAY_WINDOW = timedelta(hours=24)
MAXIMUM_DELAY_MINUTES = 15

# First half of the two-integer advisory lock key (ASCII "RATE").
ATTEMPT_LOCK_NAMESPACE = 0x52415445


class RateLimitedError(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Too many attempts. Try again later.")
        self.retry_after = retry_after


def hash_bucket(bucket_type: str, value: str) -> str:
    key = require_attempt_hash_key()
    message = f"{bucket_type}\x00{value}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes.
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _counted_times(
    db: Session,
    bucket_type: str,
    bucket_key_hash: str,
    window: timedelta,
    now: datetime,
) -> list[datetime]:
    """Failures and live pending attempts in the window, oldest first."""
    times = db.scalars(
        select(AuthAttempt.attempted_at)
        .where(
            AuthAttempt.bucket_type == bucket_type,
            AuthAttempt.bucket_key_hash == bucket_key_hash,
            AuthAttempt.attempted_at > now - window,
            or_(
                AuthAttempt.outcome == "failure",
                and_(
                    AuthAttempt.outcome == "pending",
                    AuthAttempt.attempted_at > now - PENDING_ATTEMPT_TTL,
                ),
            ),
        )
        .order_by(AuthAttempt.attempted_at)
    )
    return [_as_utc(value) for value in times]


def _window_wait(
    times: list[datetime], limit: int, window: timedelta, now: datetime
) -> timedelta:
    if len(times) < limit:
        return timedelta(0)
    return times[len(times) - limit] + window - now


def _delay_wait(times: list[datetime], now: datetime) -> timedelta:
    if len(times) < DELAY_THRESHOLD:
        return timedelta(0)
    exponent = min(len(times) - DELAY_THRESHOLD, 10)
    minutes = min(2**exponent, MAXIMUM_DELAY_MINUTES)
    return times[-1] + timedelta(minutes=minutes) - now


def _raise_if_waiting(waits: list[timedelta]) -> None:
    longest = max(waits)
    if longest > timedelta(0):
        raise RateLimitedError(math.ceil(longest.total_seconds()))


def _lock_buckets(db: Session, hashes: list[str]) -> None:
    """Serialize reservations per bucket until the transaction ends."""
    if db.get_bind().dialect.name != "postgresql":
        return

    keys = sorted(
        int.from_bytes(bytes.fromhex(value[:8]), "big", signed=True) for value in hashes
    )
    for key in keys:
        db.execute(select(func.pg_advisory_xact_lock(ATTEMPT_LOCK_NAMESPACE, key)))


def reserve_password_attempt(
    db: Session,
    *,
    phone_number: str,
    source: str | None,
    now: datetime | None = None,
) -> list[uuid.UUID]:
    """Check the password limits and record a pending attempt.

    Commits on its own so that no lock is held while the password is hashed.
    """
    source = source or "unknown"
    buckets = {
        bucket_type: hash_bucket(bucket_type, value)
        for bucket_type, value in (
            ("password_account", phone_number),
            ("password_source", source),
            ("password_account_source", f"{phone_number}\x00{source}"),
        )
    }

    try:
        _lock_buckets(db, list(buckets.values()))
        now = now or datetime.now(UTC)

        waits = [
            _window_wait(
                _counted_times(db, bucket_type, buckets[bucket_type], window, now),
                limit,
                window,
                now,
            )
            for bucket_type, (limit, window) in (
                ("password_account", PASSWORD_ACCOUNT_LIMIT),
                ("password_source", PASSWORD_SOURCE_LIMIT),
            )
        ]
        waits.append(
            _delay_wait(
                _counted_times(
                    db,
                    "password_account_source",
                    buckets["password_account_source"],
                    DELAY_WINDOW,
                    now,
                ),
                now,
            )
        )
        _raise_if_waiting(waits)

        attempts = [
            AuthAttempt(
                id=uuid.uuid4(),
                bucket_type=bucket_type,
                bucket_key_hash=bucket_hash,
                attempted_at=now,
                outcome="pending",
            )
            for bucket_type, bucket_hash in buckets.items()
        ]
        attempt_ids = [attempt.id for attempt in attempts]
        db.add_all(attempts)
        db.commit()
    except Exception:
        db.rollback()
        raise

    return attempt_ids


def record_outcome(db: Session, attempt_ids: list[uuid.UUID], outcome: str) -> None:
    """Set the result of reserved attempts. The caller commits."""
    db.execute(
        update(AuthAttempt)
        .where(AuthAttempt.id.in_(attempt_ids))
        .values(outcome=outcome)
    )


def check_totp_limit(
    db: Session, *, user_id: uuid.UUID, now: datetime | None = None
) -> None:
    """Refuse if the account has used up its TOTP failures.

    The caller must hold the user row lock, record the result in the same
    transaction and commit a failure before reporting it.
    """
    now = now or datetime.now(UTC)
    bucket = hash_bucket("totp_account", str(user_id))
    _raise_if_waiting(
        [
            _window_wait(
                _counted_times(db, "totp_account", bucket, window, now),
                limit,
                window,
                now,
            )
            for limit, window in TOTP_LIMITS
        ]
    )


def add_totp_attempt(
    db: Session,
    *,
    user_id: uuid.UUID,
    outcome: str,
    now: datetime | None = None,
) -> None:
    """Record a TOTP result. The caller commits."""
    db.add(
        AuthAttempt(
            bucket_type="totp_account",
            bucket_key_hash=hash_bucket("totp_account", str(user_id)),
            attempted_at=now or datetime.now(UTC),
            outcome=outcome,
        )
    )
