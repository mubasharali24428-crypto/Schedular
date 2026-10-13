"""P41 — AppUser <-> auth-user link + department (reserved-fields promise)."""
import pytest
from django.contrib.auth import get_user_model
from django.db import models

from scheduler.models_version import AppUser

User = get_user_model()


@pytest.fixture
def test_user(db):
    """Create a test user for each test."""
    user = User.objects.create_user("P41-test")
    yield user


@pytest.fixture
def test_appuser(db):
    """Create a test AppUser for each test."""
    user = User.objects.create_user("P41-appuser-test")
    appuser = AppUser.objects.create(name="P41-appuser-test", user=user, department="CSE")
    yield appuser


def test_migration_applied_and_matches_model(db):
    from django.core.management import call_command
    call_command("makemigrations", "--check", "--dry-run", verbosity=0)
    user_f = AppUser._meta.get_field("user")
    assert isinstance(user_f, models.OneToOneField) and user_f.null and user_f.blank
    dept_f = AppUser._meta.get_field("department")
    assert isinstance(dept_f, models.CharField) and dept_f.max_length == 64 and dept_f.blank


def test_link_roundtrips(db):
    auth = User.objects.create_user("P41-link")
    row = AppUser.objects.create(name="P41-link", user=auth, department="CSE")
    assert AppUser.objects.get(pk=row.pk).user_id == auth.pk
    assert auth.app_profile.pk == row.pk


def test_for_user_creates_then_returns_same_row(db):
    auth = User.objects.create_user("P41-lazy")
    first = AppUser.for_user(auth)
    assert first.name == "P41-lazy"
    assert AppUser.for_user(auth).pk == first.pk


def test_for_user_none_returns_none(db):
    assert AppUser.for_user(None) is None


def test_existing_rows_unaffected(db):
    legacy = AppUser.objects.create(name="P41-legacy")
    assert legacy.user_id is None and legacy.department == ""
