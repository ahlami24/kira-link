"""The real commands in a real terminal, and their concurrency, on PostgreSQL."""

import os
import select as io_select
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.modules.users import admin_ops, service
from app.modules.users.models import (
    AdminEnrollmentGrant,
    AuthSession,
    SecurityAuditEvent,
    User,
)
from app.modules.users.schemas import UserLogin, UserRegister

PHONE = "+251911000001"
PASSWORD = "original-password-SENTINEL"
NEW_PASSWORD = "replacement-password-SENTINEL"
BACKEND = Path(__file__).parents[1]


def _data(phone=PHONE):
    return UserRegister(full_name="Admin", phone_number=phone, password=PASSWORD)


def _create(sessions, phone=PHONE):
    with sessions() as db:
        return admin_ops.create_admin(db, admin_data=_data(phone), operator="Hana")


def _attempt(function, sessions):
    with sessions() as db:
        try:
            function(db)
        except (admin_ops.AdminOperationError, service.InvalidCredentialsError):
            return "refused"
    return "ok"


def _login(db):
    return service.login_user(db, UserLogin(phone_number=PHONE, password=PASSWORD))


def _reset_password(db):
    admin_ops.reset_admin_password(
        db, phone_number=PHONE, new_password=NEW_PASSWORD, operator="Hana"
    )


def _issue(db):
    admin_ops.issue_enrollment_grant(db, phone_number=PHONE, operator="Hana")


def _wait_for_blocked(sessions, name, expected):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        with sessions() as db:
            blocked = db.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE application_name = :name AND wait_event_type = 'Lock'"
                ),
                {"name": name},
            )
        if blocked == expected:
            return
        time.sleep(0.05)
    pytest.fail(f"Expected {expected} blocked connections.")


def _lock_user(db, user_id):
    db.execute(select(User).where(User.id == user_id).with_for_update())


def test_login_waiting_behind_a_password_reset_is_refused(pg):
    sessions, name = pg
    user = _create(sessions)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with sessions() as blocker:
            _lock_user(blocker, user.id)
            login = pool.submit(_attempt, _login, sessions)
            _wait_for_blocked(sessions, name, 1)
            _reset_password(blocker)
        assert login.result(timeout=15) == "refused"

    with sessions() as db:
        assert db.scalars(select(AuthSession)).all() == []


def test_password_reset_waiting_behind_a_login_revokes_it(pg, monkeypatch):
    sessions, name = pg
    _create(sessions)
    inside, release = threading.Event(), threading.Event()
    original = service.create_refresh_token

    def paused():
        inside.set()
        assert release.wait(timeout=10)
        return original()

    monkeypatch.setattr(service, "create_refresh_token", paused)

    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            login = pool.submit(_attempt, _login, sessions)
            assert inside.wait(timeout=10)
            reset = pool.submit(_attempt, _reset_password, sessions)
            _wait_for_blocked(sessions, name, 1)
        finally:
            release.set()
        assert login.result(timeout=15) == "ok"
        assert reset.result(timeout=15) == "ok"

    with sessions() as db:
        assert db.scalars(select(AuthSession)).one().revoked_at is not None


def test_concurrent_grant_issue_leaves_one_live_grant(pg):
    sessions, name = pg
    user = _create(sessions)

    with ThreadPoolExecutor(max_workers=2) as pool:
        with sessions() as blocker:
            _lock_user(blocker, user.id)
            futures = [pool.submit(_attempt, _issue, sessions) for _ in range(2)]
            _wait_for_blocked(sessions, name, 2)
        assert [f.result(timeout=15) for f in futures] == ["ok", "ok"]

    with sessions() as db:
        grants = db.scalars(select(AdminEnrollmentGrant)).all()
    assert len(grants) == 2
    assert sum(grant.revoked_at is None for grant in grants) == 1


@pytest.mark.parametrize("new_status", ["suspended", "deleted"])
def test_grant_issue_waiting_behind_a_status_change_is_refused(pg, new_status):
    sessions, name = pg
    actor = _create(sessions, "+251911000002")
    target = _create(sessions)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with sessions() as blocker:
            _lock_user(blocker, target.id)
            issue = pool.submit(_attempt, _issue, sessions)
            _wait_for_blocked(sessions, name, 1)
            service.change_account_status(
                blocker,
                target_user_id=target.id,
                actor=actor,
                new_status=new_status,
                reason="Race test",
            )
        assert issue.result(timeout=15) == "refused"

    with sessions() as db:
        assert db.scalars(select(AdminEnrollmentGrant)).all() == []


def test_concurrent_create_admin_creates_one_account(pg):
    sessions, _ = pg

    def create(db):
        admin_ops.create_admin(db, admin_data=_data(), operator="Hana")

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = sorted(pool.map(lambda _: _attempt(create, sessions), range(4)))

    assert results == ["ok", "refused", "refused", "refused"]
    with sessions() as db:
        assert len(db.scalars(select(User)).all()) == 1
        assert len(db.scalars(select(SecurityAuditEvent)).all()) == 1


# The command line itself


def _run_in_terminal(environment, arguments, answers):
    """Run the CLI on a pseudo-terminal, answering each prompt in turn."""
    import pty

    command = [sys.executable, "-m", "app.cli", *arguments]
    pid, terminal = pty.fork()
    if pid == 0:
        os.chdir(BACKEND)
        os.execve(sys.executable, command, environment)

    output, command_lines, answered_up_to = "", [], 0
    pending = list(answers)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if io_select.select([terminal], [], [], 0.2)[0]:
            try:
                chunk = os.read(terminal, 1024)
            except OSError:
                break
            if not chunk:
                break
            output += chunk.decode(errors="replace")
        if pending and pending[0][0] in output[answered_up_to:]:
            prompt, answer = pending.pop(0)
            answered_up_to = output.index(prompt, answered_up_to) + len(prompt)
            command_lines.append(Path(f"/proc/{pid}/cmdline").read_bytes())
            time.sleep(0.1)  # let getpass switch echo off
            os.write(terminal, f"{answer}\n".encode())

    status = os.waitpid(pid, 0)[1]
    os.close(terminal)
    assert not pending, output
    return os.waitstatus_to_exitcode(status), output, b" ".join(command_lines)


@pytest.fixture
def cli(pg_migrated):
    engine, alembic = pg_migrated
    assert alembic("upgrade", "head").returncode == 0
    environment = {
        **os.environ,
        "DATABASE_URL": engine.url.render_as_string(hide_password=False),
    }
    # The commands must not depend on the server's security keys.
    environment.pop("TOTP_ENCRYPTION_KEY", None)
    environment.pop("AUTH_ATTEMPT_HASH_KEY", None)
    return engine, environment


def _grant_from(output):
    lines = [line.strip() for line in output.splitlines()]
    return lines[
        lines.index("Enrollment grant (shown once, valid for 15 minutes):") + 1
    ]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs a Linux pty")
def test_all_four_commands_in_a_terminal(cli):
    engine, environment = cli
    phone = ("Phone number: ", PHONE)
    passwords = [("Password: ", PASSWORD), ("Repeat password: ", PASSWORD)]
    new_passwords = [
        ("Password: ", NEW_PASSWORD),
        ("Repeat password: ", NEW_PASSWORD),
    ]
    yes = ("Type yes to continue: ", "yes")
    outputs, command_lines = [], b""

    for command, answers in (
        ("create-admin", [("Full name: ", "Admin"), phone, *passwords]),
        ("issue-enrollment-grant", [phone, yes]),
        ("reset-admin-mfa", [phone, yes]),
        ("reset-admin-password", [phone, *new_passwords, yes]),
    ):
        code, output, seen = _run_in_terminal(
            environment, [command, "--operator", "Hana"], answers
        )
        assert code == 0, output
        outputs.append(output)
        command_lines += seen

    grants = [_grant_from(outputs[1]), _grant_from(outputs[2])]
    everything = "".join(outputs)
    for grant in grants:
        assert everything.count(grant) == 1
        assert grant.encode() not in command_lines
    for password in (PASSWORD, NEW_PASSWORD):
        assert password not in everything  # never echoed
        assert password.encode() not in command_lines
    assert PHONE.encode() not in command_lines

    with engine.connect() as connection:
        rows = connection.execute(select(SecurityAuditEvent.__table__)).all()
        assert len(rows) == 5
        for secret in (PASSWORD, NEW_PASSWORD, *grants):
            assert secret not in str(rows)


def _run_without_terminal(environment, *arguments):
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *arguments],
        cwd=BACKEND,
        env=environment,
        input=f"{PHONE}\nyes\n",
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_command_refuses_piped_input(cli):
    engine, environment = cli

    result = _run_without_terminal(environment, "reset-admin-mfa", "--operator", "Hana")

    assert result.returncode == 2
    assert "interactive terminal" in result.stderr


@pytest.mark.parametrize(
    "arguments",
    [
        ["create-admin", "--operator", "H", "--password", PASSWORD],
        ["create-admin", "--operator", "H", PASSWORD],
        ["reset-admin-password", "--operator", "H", f"--password={PASSWORD}"],
        [PASSWORD],
    ],
)
def test_secrets_passed_as_arguments_are_refused_and_not_repeated(cli, arguments):
    _, environment = cli

    result = _run_without_terminal(environment, *arguments)

    assert result.returncode == 2
    assert PASSWORD not in result.stdout + result.stderr
