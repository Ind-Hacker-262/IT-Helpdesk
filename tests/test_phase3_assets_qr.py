import zipfile
import io
import pytest
from django.urls import reverse

from apps.assets.models import Device, DeviceCategory, QRCode
from apps.assets.services import create_device, resolve_qr_scan
from apps.departments.models import Department


@pytest.fixture
def sample_department(db):
    return Department.objects.create(code="PHARM", name="Pharmacy", location="Block B")


@pytest.fixture
def printer_category(seeded_roles):
    return DeviceCategory.objects.get(slug="printers")


@pytest.mark.django_db
def test_device_creation_generates_qr_and_scan_resolves(client, admin_user, sample_department, printer_category):
    device = create_device(
        data={
            "asset_id": "DEVICE-001",
            "name": "Pharmacy Label Printer",
            "category": printer_category,
            "manufacturer": "Brother",
            "model_name": "QL-800",
            "serial_number": "SN-PHARM-901",
            "department": sample_department,
            "location": "Counter 2",
            "status": Device.STATUS_ACTIVE,
        },
        actor=admin_user,
    )
    qr = device.active_qr
    assert qr is not None
    assert qr.version == 1
    assert "DEVICE-001" in qr.get_scan_url()
    assert "SN-PHARM-901" not in qr.get_scan_url()

    res = resolve_qr_scan("DEVICE-001", qr.token)
    assert res.outcome == "ACTIVE_DEVICE"
    assert res.device == device
    assert res.department == sample_department


@pytest.mark.django_db
def test_qr_regeneration_revokes_previous_qr(client, admin_user, sample_department, printer_category):
    device = create_device(
        data={
            "asset_id": "DEVICE-002",
            "name": "Reception Terminal",
            "category": printer_category,
            "department": sample_department,
            "location": "Lobby",
            "status": Device.STATUS_ACTIVE,
        },
        actor=admin_user,
    )
    old_token = device.active_qr.token

    client.force_login(admin_user)
    resp = client.post(reverse("assets:qr_regenerate", args=[device.pk]))
    assert resp.status_code == 302

    new_qr = device.active_qr
    assert new_qr.version == 2
    assert new_qr.token != old_token
    assert QRCode.objects.filter(device=device, is_active=False, token=old_token).exists()

    # Old QR token must be rejected
    old_res = resolve_qr_scan("DEVICE-002", old_token)
    assert old_res.outcome == "INVALID_QR"

    # New QR token resolves
    new_res = resolve_qr_scan("DEVICE-002", new_qr.token)
    assert new_res.outcome == "ACTIVE_DEVICE"


@pytest.mark.django_db
def test_inactive_device_fallback_and_invalid_qr(client, admin_user, sample_department, printer_category):
    device = create_device(
        data={
            "asset_id": "DEVICE-003",
            "name": "Retired Biometric Scanner",
            "category": printer_category,
            "department": sample_department,
            "location": "Ward 3",
            "status": Device.STATUS_RETIRED,
        },
        actor=admin_user,
    )
    qr = device.active_qr
    res = resolve_qr_scan("DEVICE-003", qr.token)
    assert res.outcome == "INACTIVE_DEVICE"
    assert res.department == sample_department

    resp = client.get(reverse("qr_scan_entry", args=["DEVICE-003"]) + f"?t={qr.token}")
    assert resp.status_code == 200
    assert b"retired" in resp.content.lower()
    assert b"Pharmacy" in resp.content

    bad_res = resolve_qr_scan("UNKNOWN-999", "badtoken")
    assert bad_res.outcome == "INVALID_QR"
    assert bad_res.allow_general_fallback is True


@pytest.mark.django_db
def test_qr_downloads_and_bulk_exports(client, admin_user, sample_department, printer_category):
    device = create_device(
        data={
            "asset_id": "DEVICE-004",
            "name": "OPD Desktop",
            "category": printer_category,
            "department": sample_department,
            "location": "Room 12",
            "status": Device.STATUS_ACTIVE,
        },
        actor=admin_user,
    )
    client.force_login(admin_user)
    png_resp = client.get(reverse("assets:qr_download", args=[device.pk]))
    assert png_resp.status_code == 200
    assert png_resp["Content-Type"] == "image/png"

    zip_resp = client.get(reverse("assets:qr_export_zip"))
    assert zip_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
        assert "DEVICE-004.png" in zf.namelist()

    pdf_resp = client.get(reverse("assets:qr_export_pdf"))
    assert pdf_resp.status_code == 200
    assert pdf_resp["Content-Type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF")
