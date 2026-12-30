import pytest
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.accounts.services import ensure_default_admin
from apps.assets.models import Device, DeviceCategory
from apps.assets.services import create_device
from apps.departments.models import Department


@pytest.mark.django_db
def test_ensure_default_admin_and_login(client, seeded_roles):
    admin = ensure_default_admin()
    assert admin.username == "admin"
    assert admin.role.code == Role.SUPER_ADMIN
    assert Department.objects.exists()

    resp = client.post(
        reverse("accounts:login"),
        {"username": "admin", "password": "admin"},
    )
    assert resp.status_code == 302
    assert User.objects.filter(username="admin").exists()


@pytest.mark.django_db
def test_stateless_qr_image_endpoint_and_cron_auth(client, monkeypatch, admin_user, seeded_roles):
    dept = Department.objects.create(code="WARD1", name="General Ward")
    cat = DeviceCategory.objects.get(slug="desktop-computers")
    device = create_device(
        data={
            "asset_id": "WS-001",
            "name": "Nurse Station PC",
            "category": cat,
            "department": dept,
            "location": "Ward 1",
            "status": Device.STATUS_ACTIVE,
        },
        actor=admin_user,
    )
    client.force_login(admin_user)
    img_resp = client.get(reverse("assets:qr_image", args=[device.pk]))
    assert img_resp.status_code == 200
    assert img_resp["Content-Type"] == "image/png"
    assert img_resp.content.startswith(b"\x89PNG")

    # Cron endpoint rejects missing/wrong secret and accepts valid Bearer secret
    monkeypatch.setenv("CRON_SECRET", "vercel-cron-secret-123")
    cron_url = reverse("sla:cron_evaluate")
    assert client.get(cron_url).status_code == 401
    assert client.get(cron_url, HTTP_AUTHORIZATION="Bearer wrong").status_code == 401
    ok_resp = client.get(cron_url, HTTP_AUTHORIZATION="Bearer vercel-cron-secret-123")
    assert ok_resp.status_code == 200
    assert "overdue" in ok_resp.json()


@pytest.mark.django_db
def test_db_attachment_storage_on_vercel_and_download(client, monkeypatch, admin_user):
    import io
    from PIL import Image
    from django.core.files.uploadedfile import SimpleUploadedFile
    from apps.tickets.models import ProblemCategory
    from apps.tickets.services import create_ticket_with_items

    monkeypatch.setenv("VERCEL", "1")
    dept = Department.objects.create(code="ER", name="Emergency")
    buf = io.BytesIO()
    Image.new("RGB", (30, 30), color="red").save(buf, format="PNG")
    img = SimpleUploadedFile("fault.png", buf.getvalue(), content_type="image/png")

    ticket = create_ticket_with_items(
        department=dept,
        reporter_name="Dr. K. Sharma",
        items_data=[{"category": ProblemCategory.HARDWARE, "description": "Screen cracked"}],
        files=[img],
    )
    att = ticket.attachments.get()
    assert att.file_data is not None
    dl_url = reverse("tickets:download_attachment", args=[att.pk]) + f"?t={ticket.tracking_token}"
    resp = client.get(dl_url)
    assert resp.status_code == 200
    assert bytes(att.file_data) == resp.content
