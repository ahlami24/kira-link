from app.core.database import Base
from app.modules.payments import models as payment_models  # noqa: F401


def test_contact_package_tables_are_not_registered_in_orm_metadata():
    assert "contact_packages" not in Base.metadata.tables
    assert "contact_package_plans" not in Base.metadata.tables
