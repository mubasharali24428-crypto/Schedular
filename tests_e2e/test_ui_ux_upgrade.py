"""UI/UX walk fixes: searchable pickers, destructive-action confirmation, nav truth.

Each assertion is about what a person sees, not an internal call: the picker
pages must not pre-render the whole session catalogue, a delete must ask first,
and the sidebar must not offer a page the role gate will refuse.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from scheduler.models import Session
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture()
def admin(db):
    User.objects.filter(username="ux-admin").delete()
    user = User.objects.create_superuser("ux-admin", password="Ux-Admin-2026!")
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture()
def hod(db):
    group, _ = Group.objects.get_or_create(name="hod")
    User.objects.filter(username="ux-cse-hod").delete()
    user = User.objects.create_user("ux-cse-hod", password="Ux-Hod-2026!")
    user.groups.add(group)
    AppUser.objects.create(user=user, name="ux-cse-hod", role="hod", department="CSE")
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture()
def seeded(db):
    from datetime import date

    from scheduler.models_recurrence import Term

    call_command("seed_mock", verbosity=0)
    Term.objects.create(code="ux-term", name="UX Term", start_date=date(2026, 10, 1),
                        end_date=date(2026, 12, 20))
    Session.objects.create(code="UX-MECH-1", course="ME-101 Workshop", duration_min=60,
                           section_ids=["UXM1"], combined_strength=20, dept="MECH")
    return None


# --- pickers ----------------------------------------------------------------

def test_term_editor_does_not_pre_render_the_session_catalogue(admin, seeded):
    body = admin.get(reverse("ui:term_editor")).content.decode()
    assert 'list="mtg-session-options"' in body          # searchable input
    assert '<datalist id="mtg-session-options"></datalist>' in body  # filled on focus
    assert '<option value="S1">' not in body              # no pre-rendered catalogue


def test_exam_form_uses_the_same_searchable_picker(admin, seeded):
    body = admin.get(reverse("ui:exams_page")).content.decode()
    assert 'list="ex-session-options"' in body
    assert '<datalist id="ex-session-options"></datalist>' in body


def test_session_options_endpoint_is_department_scoped(hod, seeded):
    body = hod.get(reverse("ui:session_options")).content.decode()
    assert 'value="S1"' in body
    assert "UX-MECH-1" not in body  # another faculty's session is not offered


# --- destructive actions ask first ------------------------------------------

def test_row_deletes_are_confirmed(admin, seeded):
    pages = {
        reverse("ui:sessions"): "Delete session",
        reverse("ui:sections"): "Delete section",
        reverse("ui:rooms"): "Delete room",
        reverse("ui:windows"): "Remove this window",
    }
    for url, phrase in pages.items():
        body = admin.get(url).content.decode()
        assert "hx-confirm=" in body, f"{url} deletes without asking"
        assert phrase in body, f"{url} confirmation does not name the row"


# --- navigation tells the truth --------------------------------------------

def test_audit_link_is_admin_only(admin, hod, seeded):
    assert "Audit log" in admin.get(reverse("ui:dashboard")).content.decode()
    assert "Audit log" not in hod.get(reverse("ui:dashboard")).content.decode()


def test_settings_is_not_marked_active_on_the_people_page(admin):
    body = admin.get(reverse("ui:settings_people")).content.decode()
    assert body.count('nav-link active') == 1  # only "People & roles", not both


# --- disruption history follows the caller's department ---------------------

def test_disruption_history_ignores_a_later_foreign_publication(hod, seeded):
    other = TimetableVersion.objects.create(semester="ZZ-MECH", department="MECH",
                                            state="draft")
    TimetableVersion.objects.filter(pk=other.pk).update(state="published")
    try:
        body = hod.get(reverse("ui:disruptions_page")).content.decode()
        assert "ZZ-MECH" not in body
    finally:
        other.state = "archived"
        other.save(update_fields=["state"])
        other.delete()
