import pytest
from django.urls import reverse

from apps.accounts.models import Role, SystemSetting, User
from apps.audit.models import AuditLog
from apps.audit.services import log_audit


@pytest.mark.django_db
def test_seed_defaults_is_idempotent(seeded_roles):
    assert set(seeded_roles.keys()) == {Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN}
    assert SystemSetting.get_value("working_days") == [0, 1, 2, 3, 4, 5]
    assert SystemSetting.get_value("default_sla_resolution_days") == 7
    assert SystemSetting.get_value("sla_pause_on_hold") is True


@pytest.mark.django_db
def test_login_and_audit_log_recorded(client, admin_user):
    resp = client.post(
        reverse("accounts:login"),
        {"username": "rkulkarni", "password": "StrongPassword#2026"},
    )
    assert resp.status_code == 302
    assert AuditLog.objects.filter(action="USER_LOGIN", actor=admin_user).exists()


@pytest.mark.django_db
def test_rbac_blocks_unauthorized_user_management(client, admin_user, technician_user):
    # Technician cannot view user list
    client.force_login(technician_user)
    assert client.get(reverse("accounts:user_list")).status_code == 403
    assert client.get(reverse("accounts:system_settings")).status_code == 403
    assert client.get(reverse("audit:list")).status_code == 403

    # Admin can view technicians list & read-only settings, but cannot create users or edit settings or view audit
    client.force_login(admin_user)
    resp_list = client.get(reverse("accounts:user_list"))
    assert resp_list.status_code == 200
    assert b"Priya Nair" in resp_list.content
    assert client.get(reverse("accounts:user_create")).status_code == 403
    assert client.get(reverse("audit:list")).status_code == 403
    assert client.post(reverse("accounts:system_settings"), {"organization_name": "Hacked"}).status_code == 403


@pytest.mark.django_db
def test_super_admin_can_create_user_and_update_settings(client, super_admin_user, seeded_roles):
    client.force_login(super_admin_user)
    resp = client.post(
        reverse("accounts:user_create"),
        {
            "username": "vdesai",
            "full_name": "Vikram Desai",
            "email": "v.desai@stjudehospital.org",
            "phone": "+919820112233",
            "role": seeded_roles[Role.TECHNICIAN].pk,
            "password": "StrongPassword#2026",
            "confirm_password": "StrongPassword#2026",
            "is_active": "on",
        },
    )
    assert resp.status_code == 302
    assert User.objects.filter(username="vdesai").exists()
    assert AuditLog.objects.filter(action="USER_CREATED", target_model="User").exists()

    # Creating multiple users without email succeeds
    for uname in ("tech_no_email_1", "tech_no_email_2"):
        r_no_email = client.post(
            reverse("accounts:user_create"),
            {
                "username": uname,
                "full_name": f"Tech {uname}",
                "email": "",
                "phone": "",
                "role": seeded_roles[Role.TECHNICIAN].pk,
                "password": "StrongPassword#2026",
                "confirm_password": "StrongPassword#2026",
                "is_active": "on",
            },
        )
        assert r_no_email.status_code == 302
        assert User.objects.get(username=uname).email is None

    # Weak password displays error under password field
    r_weak = client.post(
        reverse("accounts:user_create"),
        {
            "username": "weakuser",
            "full_name": "Weak User",
            "email": "",
            "role": seeded_roles[Role.TECHNICIAN].pk,
            "password": "123",
            "confirm_password": "123",
        },
    )
    assert r_weak.status_code == 200
    assert b"too short" in r_weak.content.lower()

    resp_settings = client.post(
        reverse("accounts:system_settings"),
        {
            "organization_name": "St. Jude Medical Center",
            "working_days": ["0", "1", "2", "3", "4", "5"],
            "work_start_time": "08:30",
            "work_end_time": "17:30",
            "default_sla_resolution_days": 7,
            "default_sla_response_hours": 4,
            "sla_pause_on_hold": "on",
            "auto_close_resolved_days": 5,
            "reopen_window_days": 7,
            "enable_general_helpdesk_fallback": "on",
            "max_attachment_size_mb": 5,
            "max_attachments_per_ticket": 5,
        },
    )
    assert resp_settings.status_code == 302
    assert SystemSetting.get_value("organization_name") == "St. Jude Medical Center"
    assert SystemSetting.get_value("work_start_time") == "08:30"


@pytest.mark.django_db
def test_audit_log_is_immutable(super_admin_user):
    entry = log_audit(
        action="TEST_EVENT",
        target_model="SystemSetting",
        target_id="1",
        summary="Initial audit entry",
        actor=super_admin_user,
    )
    with pytest.raises(PermissionError):
        entry.summary = "Tampered"
        entry.save()

    with pytest.raises(PermissionError):
        entry.delete()

    with pytest.raises(PermissionError):
        AuditLog.objects.filter(pk=entry.pk).update(summary="Bulk tampered")

    with pytest.raises(PermissionError):
        AuditLog.objects.filter(pk=entry.pk).delete()
