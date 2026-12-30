from concurrent.futures import ThreadPoolExecutor
import io
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from django.db import connections
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.assets.models import Device, DeviceCategory
from apps.assets.services import create_device
from apps.departments.models import Department
from apps.tickets.models import ComplaintItem, Priority, ProblemCategory, Ticket, TicketStatus
from apps.tickets.services import create_ticket_with_items


@pytest.fixture
def active_device(admin_user, seeded_roles):
    dept = Department.objects.create(code="LIB", name="Central Library", location="Block C")
    cat = DeviceCategory.objects.get(slug="desktop-computers")
    return create_device(
        data={
            "asset_id": "DEVICE-101",
            "name": "Library Catalog Workstation",
            "category": cat,
            "department": dept,
            "location": "Reading Hall",
            "status": Device.STATUS_ACTIVE,
        },
        actor=admin_user,
    )


@pytest.mark.django_db
def test_submit_multiple_complaints_under_one_ticket(client, active_device):
    qr = active_device.active_qr
    url = reverse("qr_scan_entry", args=[active_device.asset_id]) + f"?t={qr.token}"
    resp = client.post(
        url,
        {
            "reporter_name": "Dr. Arvind Joshi",
            "reporter_phone": "9876543210",
            "reporter_email": "arvind.joshi@stjudehospital.org",
            "priority": Priority.HIGH,
            "item_category": [ProblemCategory.HARDWARE, ProblemCategory.HARDWARE, ProblemCategory.NETWORK],
            "item_description": [
                "Computer not starting",
                "Keyboard not working",
                "Internet connectivity issue",
            ],
        },
    )
    assert resp.status_code == 302
    ticket = Ticket.objects.get()
    assert ticket.ticket_number.startswith(f"TKT-{timezone.localdate().year}-")
    assert ticket.device == active_device
    assert ticket.department == active_device.department
    assert ticket.items.count() == 3
    assert ticket.total_items_count == 3
    assert ticket.resolved_items_count == 0
    assert f"/track/{ticket.tracking_token}/" in resp["Location"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_ticket_number_generation_is_unique(active_device):
    def worker(i):
        connections.close_all()
        return create_ticket_with_items(
            department=active_device.department,
            device=active_device,
            reporter_name=f"Staff Member {i}",
            items_data=[{"category": ProblemCategory.OTHER, "description": f"Issue {i}"}],
        ).ticket_number

    with ThreadPoolExecutor(max_workers=4) as pool:
        numbers = list(pool.map(worker, range(8)))

    assert len(numbers) == 8
    assert len(set(numbers)) == 8


@pytest.mark.django_db
def test_file_upload_validation_and_tracking_isolation(client, active_device):
    # Reject invalid executable disguised or invalid extension
    bad_file = SimpleUploadedFile("payload.exe", b"MZ...", content_type="application/octet-stream")
    with pytest.raises(ValidationError):
        create_ticket_with_items(
            department=active_device.department,
            device=active_device,
            reporter_name="Meera Iyer",
            items_data=[{"category": ProblemCategory.SOFTWARE, "description": "Crash"}],
            files=[bad_file],
        )

    # Valid PNG upload succeeds and requires tracking token or auth to download
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), color="blue").save(buf, format="PNG")
    good_img = SimpleUploadedFile("screen.png", buf.getvalue(), content_type="image/png")

    ticket = create_ticket_with_items(
        department=active_device.department,
        device=active_device,
        reporter_name="Meera Iyer",
        items_data=[{"category": ProblemCategory.SOFTWARE, "description": "Display flicker"}],
        files=[good_img],
    )
    att = ticket.attachments.get()
    dl_url = reverse("tickets:download_attachment", args=[att.pk])
    assert client.get(dl_url).status_code == 403
    assert client.get(dl_url + f"?t={ticket.tracking_token}").status_code == 200

    # Wrong tracking token returns 404
    assert client.get(reverse("public_track", args=["wrong-token"])).status_code == 404


@pytest.mark.django_db
def test_staff_can_confirm_and_reopen_via_tracking_token(client, active_device):
    ticket = create_ticket_with_items(
        department=active_device.department,
        device=active_device,
        reporter_name="Suresh Pillai",
        items_data=[{"category": ProblemCategory.PRINTER, "description": "Paper jam"}],
    )
    item = ticket.items.get()
    item.status = TicketStatus.RESOLVED
    item.resolved_at = timezone.now()
    item.save()

    # Reopen with reason
    resp_reopen = client.post(
        reverse("public_reopen", args=[ticket.tracking_token, item.pk]),
        {"reason": "Jam occurred again after 2 pages"},
    )
    assert resp_reopen.status_code == 302
    item.refresh_from_db()
    assert item.status == TicketStatus.REOPENED
    assert item.reopened_count == 1

    # Mark resolved again, then confirm resolution
    item.status = TicketStatus.RESOLVED
    item.save()
    resp_confirm = client.post(reverse("public_confirm", args=[ticket.tracking_token]))
    assert resp_confirm.status_code == 302
    item.refresh_from_db()
    ticket.refresh_from_db()
    assert item.status == TicketStatus.CLOSED
    assert ticket.overall_status == TicketStatus.CLOSED


@pytest.mark.django_db
def test_admin_can_view_unassigned_ticket_detail_and_headless_department(client, admin_user, active_device):
    dept_no_head = Department.objects.create(code="OPD3", name="OPD 3")
    ticket = create_ticket_with_items(
        department=dept_no_head,
        reporter_name="Dr. Priya Nair",
        items_data=[{"category": ProblemCategory.HARDWARE, "description": "Mouse not working"}],
    )
    client.force_login(admin_user)
    resp_ticket = client.get(reverse("tickets:detail", args=[ticket.pk]))
    assert resp_ticket.status_code == 200
    assert b"Unassigned" in resp_ticket.content

    resp_dept = client.get(reverse("departments:detail", args=[dept_no_head.pk]))
    assert resp_dept.status_code == 200
    resp_dept_list = client.get(reverse("departments:list"))
    assert resp_dept_list.status_code == 200


@pytest.mark.django_db
def test_rescanning_qr_with_open_ticket_shows_two_options_until_closed(client, active_device):
    qr = active_device.active_qr
    scan_url = reverse("qr_scan_entry", args=[active_device.asset_id]) + f"?t={qr.token}"

    # Before any ticket exists, scan renders complaint form directly
    resp_initial = client.get(scan_url)
    assert resp_initial.status_code == 200
    assert b"Submit ticket" in resp_initial.content
    assert b"View current ticket" not in resp_initial.content

    # Create an open ticket on this device
    ticket = create_ticket_with_items(
        department=active_device.department,
        device=active_device,
        reporter_name="Dr. Anand Verma",
        items_data=[{"category": ProblemCategory.HARDWARE, "description": "Display blank"}],
    )

    # Rescanning shows the two options: View current ticket & Raise another ticket
    resp_rescan = client.get(scan_url)
    assert resp_rescan.status_code == 200
    assert b"View current ticket" in resp_rescan.content
    assert b"Raise another ticket" in resp_rescan.content
    assert ticket.tracking_token.encode() in resp_rescan.content
    assert b"Submit ticket" not in resp_rescan.content

    # Clicking Raise another ticket (?new=1) shows the complaint form
    resp_new = client.get(scan_url + "&new=1")
    assert resp_new.status_code == 200
    assert b"Submit ticket" in resp_new.content

    # Once ticket is closed, scanning goes straight back to the complaint form
    item = ticket.items.get()
    item.status = TicketStatus.CLOSED
    item.save()
    ticket.overall_status = TicketStatus.CLOSED
    ticket.save()

    resp_after_close = client.get(scan_url)
    assert resp_after_close.status_code == 200
    assert b"Submit ticket" in resp_after_close.content
    assert b"View current ticket" not in resp_after_close.content
