import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.departments.models import Department


@pytest.mark.django_db
def test_admin_can_create_edit_and_toggle_department(client, admin_user, technician_user):
    client.force_login(admin_user)
    resp = client.post(
        reverse("departments:create"),
        {
            "code": "opd",
            "name": "Outpatient Department",
            "location": "Ground Floor, Wing A",
            "head": admin_user.pk,
            "description": "OPD clinics and registration counters",
            "is_active": "on",
        },
    )
    assert resp.status_code == 302
    dept = Department.objects.get(code="OPD")
    assert dept.name == "Outpatient Department"
    assert dept.head == admin_user
    assert AuditLog.objects.filter(action="DEPARTMENT_CREATED", target_id=str(dept.pk)).exists()

    # Toggle deactivate
    resp_toggle = client.post(reverse("departments:toggle", args=[dept.pk]))
    assert resp_toggle.status_code == 302
    dept.refresh_from_db()
    assert dept.is_active is False

    # Technician can view detail but cannot create/edit/toggle
    client.force_login(technician_user)
    assert client.get(reverse("departments:detail", args=[dept.pk])).status_code == 200
    assert client.get(reverse("departments:create")).status_code == 403
    assert client.post(reverse("departments:toggle", args=[dept.pk])).status_code == 403
