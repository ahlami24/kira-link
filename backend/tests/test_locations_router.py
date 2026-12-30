from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.modules.locations.models import (
    Area,
    AreaTranslation,
    Neighborhood,
    NeighborhoodTranslation,
    Town,
    TownTranslation,
)
from app.modules.users.models import AuthSession, User


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_auth_headers(db_session, *, is_admin=False):
    user = User(
        full_name="Location User",
        phone_number="+251900000099" if is_admin else "+251900000001",
        password_hash="test-password-hash",
        is_admin=is_admin,
    )
    db_session.add(user)
    db_session.flush()

    auth_session = AuthSession(
        user_id=user.id,
        expires_at=datetime.now(UTC)
        + timedelta(days=settings.AUTH_SESSION_EXPIRE_DAYS),
        admin_mfa_verified_at=datetime.now(UTC) if user.is_admin else None,
    )
    db_session.add(auth_session)
    db_session.flush()

    return {
        "Authorization": (
            f"Bearer {create_access_token(str(user.id), str(auth_session.id))}"
        )
    }


def test_list_towns_returns_active_towns(client, db_session):
    active_town = Town(
        slug="shashamane",
        is_active=True,
        translations=[
            TownTranslation(locale="en", label="Shashamane"),
        ],
    )

    inactive_town = Town(
        slug="adama",
        is_active=False,
        translations=[
            TownTranslation(locale="en", label="Adama"),
        ],
    )

    db_session.add_all([active_town, inactive_town])
    db_session.commit()

    response = client.get("/locations/towns")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["slug"] == "shashamane"


def test_list_towns_includes_translations(client, db_session):
    town = Town(
        slug="shashamane",
        translations=[
            TownTranslation(locale="en", label="Shashamane"),
            TownTranslation(locale="om", label="Shashemenee"),
        ],
    )

    db_session.add(town)
    db_session.commit()

    response = client.get("/locations/towns")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert len(data[0]["translations"]) == 2
    assert {
        translation["locale"]: translation["label"]
        for translation in data[0]["translations"]
    } == {
        "en": "Shashamane",
        "om": "Shashemenee",
    }


def test_list_towns_returns_expected_response_fields(client, db_session):
    town = Town(
        slug="shashamane",
        translations=[
            TownTranslation(locale="en", label="Shashamane"),
        ],
    )

    db_session.add(town)
    db_session.commit()

    response = client.get("/locations/towns")

    assert response.status_code == 200

    town_data = response.json()[0]

    assert set(town_data.keys()) == {
        "id",
        "slug",
        "primary_language",
        "is_active",
        "translations",
    }
    assert town_data["primary_language"] == "om"


def test_admin_can_create_town_with_primary_language(client, db_session):
    headers = create_auth_headers(db_session, is_admin=True)

    response = client.post(
        "/locations/admin/towns",
        headers=headers,
        json={
            "slug": "adama",
            "primary_language": "am",
            "translations": [{"locale": "en", "label": "Adama"}],
        },
    )

    assert response.status_code == 201
    assert response.json()["primary_language"] == "am"


def test_admin_can_update_town_primary_language(client, db_session):
    town = Town(
        slug="shashamane",
        translations=[TownTranslation(locale="en", label="Shashamane")],
    )
    db_session.add(town)
    db_session.commit()
    headers = create_auth_headers(db_session, is_admin=True)

    response = client.patch(
        f"/locations/admin/towns/{town.id}",
        headers=headers,
        json={"primary_language": "en"},
    )

    assert response.status_code == 200
    assert response.json()["primary_language"] == "en"
    assert response.json()["translations"] == [{"locale": "en", "label": "Shashamane"}]


@pytest.mark.parametrize("method", ["post", "patch"])
def test_town_configuration_requires_admin_authorization(
    client,
    db_session,
    method,
):
    town = Town(
        slug="shashamane",
        translations=[TownTranslation(locale="en", label="Shashamane")],
    )
    db_session.add(town)
    db_session.commit()
    headers = create_auth_headers(db_session)
    path = (
        "/locations/admin/towns"
        if method == "post"
        else f"/locations/admin/towns/{town.id}"
    )
    payload = (
        {
            "slug": "adama",
            "translations": [{"locale": "en", "label": "Adama"}],
        }
        if method == "post"
        else {"primary_language": "am"}
    )

    response = getattr(client, method)(path, headers=headers, json=payload)

    assert response.status_code == 403


def test_town_creation_requires_authentication(client):
    response = client.post(
        "/locations/admin/towns",
        json={
            "slug": "adama",
            "translations": [{"locale": "en", "label": "Adama"}],
        },
    )

    assert response.status_code == 401


def test_list_neighborhoods_returns_available_neighborhoods(
    client,
    db_session,
):
    town = Town(
        slug="shashamane",
        translations=[
            TownTranslation(locale="en", label="Shashamane"),
        ],
    )

    neighborhood = Neighborhood(
        slug="abosto",
        translations=[
            NeighborhoodTranslation(locale="en", label="Abosto"),
            NeighborhoodTranslation(locale="om", label="Abostoo"),
        ],
    )

    area = Area(
        slug="area-01",
        translations=[
            AreaTranslation(locale="en", label="Area 01"),
        ],
    )

    neighborhood.areas.append(area)
    town.neighborhoods.append(neighborhood)

    db_session.add(town)
    db_session.commit()

    response = client.get(f"/locations/towns/{town.id}/neighborhoods")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["slug"] == "abosto"
    assert {
        translation["locale"]: translation["label"]
        for translation in data[0]["translations"]
    } == {
        "en": "Abosto",
        "om": "Abostoo",
    }


def test_list_neighborhoods_excludes_neighborhoods_without_active_areas(
    client,
    db_session,
):
    town = Town(
        slug="shashamane",
        translations=[
            TownTranslation(locale="en", label="Shashamane"),
        ],
    )

    neighborhood_with_area = Neighborhood(
        slug="abosto",
        translations=[
            NeighborhoodTranslation(locale="en", label="Abosto"),
        ],
        areas=[
            Area(
                slug="area-01",
                is_active=True,
                translations=[
                    AreaTranslation(locale="en", label="Area 01"),
                ],
            ),
        ],
    )

    neighborhood_without_area = Neighborhood(
        slug="arada",
        translations=[
            NeighborhoodTranslation(locale="en", label="Arada"),
        ],
    )

    neighborhood_with_inactive_area = Neighborhood(
        slug="sidamo",
        translations=[
            NeighborhoodTranslation(locale="en", label="Sidamo"),
        ],
        areas=[
            Area(
                slug="area-02",
                is_active=False,
                translations=[
                    AreaTranslation(locale="en", label="Area 02"),
                ],
            ),
        ],
    )

    town.neighborhoods.extend(
        [
            neighborhood_with_area,
            neighborhood_without_area,
            neighborhood_with_inactive_area,
        ]
    )

    db_session.add(town)
    db_session.commit()

    response = client.get(f"/locations/towns/{town.id}/neighborhoods")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["slug"] == "abosto"


def test_list_neighborhoods_returns_empty_list_when_none_available(
    client,
    db_session,
):
    town = Town(
        slug="shashamane",
        translations=[
            TownTranslation(locale="en", label="Shashamane"),
        ],
        neighborhoods=[
            Neighborhood(
                slug="abosto",
                translations=[
                    NeighborhoodTranslation(
                        locale="en",
                        label="Abosto",
                    ),
                ],
            ),
        ],
    )

    db_session.add(town)
    db_session.commit()

    response = client.get(f"/locations/towns/{town.id}/neighborhoods")

    assert response.status_code == 200
    assert response.json() == []


def test_list_neighborhoods_returns_404_for_unknown_town(client):
    unknown_town_id = "00000000-0000-0000-0000-000000000001"

    response = client.get(f"/locations/towns/{unknown_town_id}/neighborhoods")

    assert response.status_code == 404
    assert response.json()["detail"] == "Town not found."


def test_list_neighborhoods_returns_404_for_inactive_town(
    client,
    db_session,
):
    town = Town(
        slug="shashamane",
        is_active=False,
        translations=[
            TownTranslation(locale="en", label="Shashamane"),
        ],
    )

    db_session.add(town)
    db_session.commit()

    response = client.get(f"/locations/towns/{town.id}/neighborhoods")

    assert response.status_code == 404
    assert response.json()["detail"] == "Town not found."


def test_list_areas_returns_active_areas_with_translations(
    client,
    db_session,
):
    town = Town(
        slug="shashamane",
        translations=[
            TownTranslation(locale="en", label="Shashamane"),
        ],
    )

    neighborhood = Neighborhood(
        slug="abosto",
        translations=[
            NeighborhoodTranslation(locale="en", label="Abosto"),
        ],
        areas=[
            Area(
                slug="area-01",
                is_active=True,
                translations=[
                    AreaTranslation(locale="en", label="Area 01"),
                    AreaTranslation(locale="om", label="Naannoo 01"),
                ],
            ),
        ],
    )

    town.neighborhoods.append(neighborhood)

    db_session.add(town)
    db_session.commit()

    response = client.get(f"/locations/neighborhoods/{neighborhood.id}/areas")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["slug"] == "area-01"
    assert {
        translation["locale"]: translation["label"]
        for translation in data[0]["translations"]
    } == {
        "en": "Area 01",
        "om": "Naannoo 01",
    }


def test_list_areas_excludes_inactive_areas(client, db_session):
    town = Town(
        slug="shashamane",
        neighborhoods=[
            Neighborhood(
                slug="abosto",
                areas=[
                    Area(
                        slug="area-01",
                        is_active=True,
                        translations=[
                            AreaTranslation(locale="en", label="Area 01"),
                        ],
                    ),
                    Area(
                        slug="area-02",
                        is_active=False,
                        translations=[
                            AreaTranslation(locale="en", label="Area 02"),
                        ],
                    ),
                ],
            ),
        ],
    )

    db_session.add(town)
    db_session.commit()

    neighborhood = town.neighborhoods[0]

    response = client.get(f"/locations/neighborhoods/{neighborhood.id}/areas")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["slug"] == "area-01"


def test_list_areas_returns_empty_list_when_none_are_active(
    client,
    db_session,
):
    town = Town(
        slug="shashamane",
        neighborhoods=[
            Neighborhood(
                slug="abosto",
                areas=[
                    Area(
                        slug="area-01",
                        is_active=False,
                        translations=[
                            AreaTranslation(locale="en", label="Area 01"),
                        ],
                    ),
                ],
            ),
        ],
    )

    db_session.add(town)
    db_session.commit()

    neighborhood = town.neighborhoods[0]

    response = client.get(f"/locations/neighborhoods/{neighborhood.id}/areas")

    assert response.status_code == 200
    assert response.json() == []


def test_list_areas_returns_404_for_unknown_neighborhood(client):
    response = client.get(
        "/locations/neighborhoods/00000000-0000-0000-0000-000000000001/areas"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Neighborhood not found."


def test_list_areas_returns_404_for_inactive_neighborhood(
    client,
    db_session,
):
    town = Town(
        slug="shashamane",
        neighborhoods=[
            Neighborhood(
                slug="abosto",
                is_active=False,
                areas=[
                    Area(
                        slug="area-01",
                        translations=[
                            AreaTranslation(locale="en", label="Area 01"),
                        ],
                    ),
                ],
            ),
        ],
    )

    db_session.add(town)
    db_session.commit()

    neighborhood = town.neighborhoods[0]

    response = client.get(f"/locations/neighborhoods/{neighborhood.id}/areas")

    assert response.status_code == 404
    assert response.json()["detail"] == "Neighborhood not found."


def test_list_areas_returns_404_when_parent_town_is_inactive(
    client,
    db_session,
):
    town = Town(
        slug="shashamane",
        is_active=False,
        neighborhoods=[
            Neighborhood(
                slug="abosto",
                is_active=True,
                areas=[
                    Area(
                        slug="area-01",
                        translations=[
                            AreaTranslation(locale="en", label="Area 01"),
                        ],
                    ),
                ],
            ),
        ],
    )

    db_session.add(town)
    db_session.commit()

    neighborhood = town.neighborhoods[0]

    response = client.get(f"/locations/neighborhoods/{neighborhood.id}/areas")

    assert response.status_code == 404
    assert response.json()["detail"] == "Neighborhood not found."
