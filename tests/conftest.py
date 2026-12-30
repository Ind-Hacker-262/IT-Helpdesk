import pytest

from apps.accounts.models import Role, User
from apps.accounts.services import seed_defaults


@pytest.fixture
def seeded_roles(db):
    seed_defaults()
    return {r.code: r for r in Role.objects.all()}


@pytest.fixture
def super_admin_user(seeded_roles):
    return User.objects.create_user(
        username="kmenon",
        email="k.menon@stjudehospital.org",
        password="StrongPassword#2026",
        full_name="Dr. Kavita Menon",
        role=seeded_roles[Role.SUPER_ADMIN],
    )


@pytest.fixture
def admin_user(seeded_roles):
    return User.objects.create_user(
        username="rkulkarni",
        email="r.kulkarni@stjudehospital.org",
        password="StrongPassword#2026",
        full_name="Rajesh Kulkarni",
        role=seeded_roles[Role.ADMIN],
    )


@pytest.fixture
def technician_user(seeded_roles):
    return User.objects.create_user(
        username="pnair",
        email="p.nair@stjudehospital.org",
        password="StrongPassword#2026",
        full_name="Priya Nair",
        role=seeded_roles[Role.TECHNICIAN],
    )
