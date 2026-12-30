"""Administrator MFA enforcement through real HTTP routes."""

import ast
import inspect
import textwrap
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pyotp
import pytest
from fastapi.routing import APIRoute

from app.core.dependencies import get_current_admin, get_current_admin_for_mutation
from app.core.security import decode_access_token
from app.main import app
from app.modules.users import admin_ops
from app.modules.users.models import AuthSession
from app.modules.users.schemas import UserRegister
from tests.admin_mfa import verify_admin_sessions

PHONE = "+251911000001"
PASSWORD = "admin-password-123"
ADMIN_ROUTE = "/admin/payment-config"
MFA_REQUIRED = {"detail": "Administrator MFA verification is required."}


@pytest.fixture
def client(db_session):
    from fastapi.testclient import TestClient

    from app.core.database import get_db

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def admin(db_session):
    return admin_ops.create_admin(
        db_session,
        admin_data=UserRegister(
            full_name="Admin", phone_number=PHONE, password=PASSWORD
        ),
        operator="Hana",
    )


def _login(client):
    response = client.post(
        "/auth/login", json={"phone_number": PHONE, "password": PASSWORD}
    )
    assert response.status_code == 200
    return response.json()


def _headers(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _session(db_session, tokens):
    session_id = decode_access_token(tokens["access_token"])["sid"]
    return next(s for s in db_session.query(AuthSession) if str(s.id) == session_id)


def _status(client, tokens, path=ADMIN_ROUTE):
    return client.get(path, headers=_headers(tokens))


def test_enrollment_is_what_opens_admin_routes(client, db_session, admin):
    before = _login(client)
    refused = _status(client, before)
    assert (refused.status_code, refused.json()) == (403, MFA_REQUIRED)

    grant = admin_ops.issue_enrollment_grant(
        db_session, phone_number=PHONE, operator="Hana"
    )
    started = client.post(
        "/auth/mfa/enroll/start",
        json={"grant": grant, "password": PASSWORD},
        headers=_headers(before),
    )
    uri = started.json()["provisioning_uri"]
    secret = parse_qs(urlparse(uri).query)["secret"][0]
    confirmed = client.post(
        "/auth/mfa/enroll/confirm",
        json={"grant": grant, "code": pyotp.TOTP(secret).at(int(time.time()))},
        headers=_headers(before),
    )
    assert confirmed.status_code == 200

    assert _status(client, confirmed.json()).status_code != 403
    assert _status(client, before).status_code == 401
    # A new password login is unverified again, even though MFA is enrolled.
    assert _status(client, _login(client)).status_code == 403


def test_verification_applies_only_to_its_own_session(client, db_session, admin):
    verified = _login(client)
    verify_admin_sessions(db_session, admin)
    other = _login(client)

    assert _status(client, verified, "/listings/admin/photo-config").status_code == 200
    assert _status(client, other, "/listings/admin/photo-config").status_code == 403


def test_refresh_does_not_extend_mfa(client, db_session, admin):
    tokens = _login(client)
    nearly_expired = datetime.now(UTC) - timedelta(hours=11, minutes=59)
    verify_admin_sessions(db_session, admin, verified_at=nearly_expired)
    stamp = _session(db_session, tokens).admin_mfa_verified_at

    refreshed = client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    ).json()

    assert _session(db_session, refreshed).admin_mfa_verified_at == stamp
    auth_session = _session(db_session, refreshed)
    auth_session.admin_mfa_verified_at = datetime.now(UTC) - timedelta(hours=13)
    db_session.commit()
    again = client.post(
        "/auth/refresh", json={"refresh_token": refreshed["refresh_token"]}
    ).json()
    response = _status(client, again, "/listings/admin/photo-config")
    assert (response.status_code, response.json()) == (403, MFA_REQUIRED)


def test_unverified_admin_keeps_ordinary_access(client, db_session, admin):
    tokens = _login(client)

    assert _status(client, tokens, "/auth/me").status_code == 200
    assert _status(client, tokens, "/listings/mine").status_code == 200


def _api_routes(routes):
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        else:
            router = getattr(route, "original_router", None)
            yield from _api_routes(router.routes if router else [])


def _calls(dependant):
    for dependency in dependant.dependencies:
        yield dependency.call
        yield from _calls(dependency)


def test_every_admin_path_requires_the_admin_dependency():
    admin_routes = [
        route for route in _api_routes(app.routes) if "/admin" in route.path
    ]

    assert len(admin_routes) >= 20
    unguarded = [
        route.path
        for route in admin_routes
        if get_current_admin not in set(_calls(route.dependant))
    ]
    assert unguarded == []


def _mutation_routes():
    return [
        route
        for route in _api_routes(app.routes)
        if route.methods - {"GET", "HEAD", "OPTIONS"}
        and get_current_admin in set(_calls(route.dependant))
    ]


def _first_statement(function):
    node = ast.parse(textwrap.dedent(inspect.getsource(function))).body[0]
    body = node.body
    if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    return body[0]


def test_every_admin_mutation_route_authorizes_under_lock_first():
    routes = _mutation_routes()

    assert len(routes) == 29
    for route in routes:
        assert get_current_admin_for_mutation in set(_calls(route.dependant)), (
            route.path
        )
        statement = _first_statement(route.endpoint)
        call = getattr(statement, "value", None)
        assert isinstance(call, ast.Call), route.path
        assert ast.unparse(call) == "authorize_admin()", route.path
