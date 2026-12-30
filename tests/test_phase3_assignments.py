import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.assignments.models import AssignmentStatus, TechnicianAssignment
from apps.assignments.services import (
    accept_assignment,
    assign_complaint_item,
    reject_assignment,
    update_complaint_status,
)
from apps.departments.models import Department
from apps.tickets.models import ProblemCategory, TicketStatus
from apps.tickets.services import create_ticket_with_items


@pytest.fixture
def second_technician(seeded_roles):
    return User.objects.create_user(
        username="amohan",
        email="a.mohan@stjudehospital.org",
        password="StrongPassword#2026",
        full_name="Anil Mohan",
        role=seeded_roles[Role.TECHNICIAN],
    )


@pytest.fixture
def multi_item_ticket(db):
    dept = Department.objects.create(code="IPD", name="Inpatient Ward", location="Floor 2")
    return create_ticket_with_items(
        department=dept,
        reporter_name="Sister Rosy Thomas",
        items_data=[
            {"category": ProblemCategory.HARDWARE, "description": "Monitor no signal"},
            {"category": ProblemCategory.NETWORK, "description": "LAN port disconnected"},
        ],
    )


@pytest.mark.django_db
def test_full_assignment_and_status_lifecycle(admin_user, technician_user, second_technician, multi_item_ticket):
    item1, item2 = list(multi_item_ticket.items.order_by("item_number"))

    # Assign item1 to technician_user
    assign_complaint_item(item=item1, technician=technician_user, assigned_by=admin_user)
    item1.refresh_from_db()
    multi_item_ticket.refresh_from_db()
    assert item1.status == TicketStatus.ASSIGNED
    assert multi_item_ticket.overall_status == TicketStatus.ASSIGNED

    # Unauthorized technician cannot accept item1
    with pytest.raises(PermissionDenied):
        accept_assignment(item=item1, technician=second_technician)

    # Reject requires mandatory reason
    with pytest.raises(ValidationError):
        reject_assignment(item=item1, technician=technician_user, reason="   ")

    # Reject with reason returns item1 to NEW
    reject_assignment(item=item1, technician=technician_user, reason="Out on field duty in annex")
    item1.refresh_from_db()
    assert item1.status == TicketStatus.NEW
    assert item1.assigned_technician is None
    assert TechnicianAssignment.objects.filter(complaint_item=item1, status=AssignmentStatus.REJECTED).exists()

    # Reassign item1 to second_technician, accept, start, hold, resume, resolve
    assign_complaint_item(item=item1, technician=second_technician, assigned_by=admin_user)
    accept_assignment(item=item1, technician=second_technician)
    update_complaint_status(item=item1, target_status=TicketStatus.IN_PROGRESS, actor=second_technician)

    # Hold requires reason
    with pytest.raises(ValidationError):
        update_complaint_status(item=item1, target_status=TicketStatus.ON_HOLD, actor=second_technician, reason="")

    update_complaint_status(
        item=item1,
        target_status=TicketStatus.ON_HOLD,
        actor=second_technician,
        reason="Waiting for VGA cable replacement",
    )
    update_complaint_status(item=item1, target_status=TicketStatus.IN_PROGRESS, actor=second_technician)

    # Cannot jump to invalid status
    with pytest.raises(ValidationError):
        update_complaint_status(item=item1, target_status=TicketStatus.NEW, actor=second_technician)

    # Resolve requires resolution_details
    with pytest.raises(ValidationError):
        update_complaint_status(item=item1, target_status=TicketStatus.RESOLVED, actor=second_technician)

    update_complaint_status(
        item=item1,
        target_status=TicketStatus.RESOLVED,
        actor=second_technician,
        resolution_details="Replaced faulty VGA cable and verified display.",
    )
    item1.refresh_from_db()
    multi_item_ticket.refresh_from_db()
    assert item1.status == TicketStatus.RESOLVED
    # Item 2 is still NEW, so main ticket is NOT Resolved yet!
    assert multi_item_ticket.overall_status == TicketStatus.NEW

    # Resolve item 2 as well -> main ticket becomes RESOLVED
    assign_complaint_item(item=item2, technician=technician_user, assigned_by=admin_user)
    accept_assignment(item=item2, technician=technician_user)
    update_complaint_status(item=item2, target_status=TicketStatus.IN_PROGRESS, actor=technician_user)
    update_complaint_status(
        item=item2,
        target_status=TicketStatus.RESOLVED,
        actor=technician_user,
        resolution_details="Re-terminated RJ45 jack.",
    )
    multi_item_ticket.refresh_from_db()
    assert multi_item_ticket.overall_status == TicketStatus.RESOLVED
    assert multi_item_ticket.resolved_items_count == 2


@pytest.mark.django_db
def test_technician_cannot_assign_or_view_workload(client, technician_user, multi_item_ticket):
    item = multi_item_ticket.items.first()
    client.force_login(technician_user)
    assert client.get(reverse("assignments:workload")).status_code == 403
    assert client.post(reverse("assignments:assign_item", args=[item.pk]), {"technician_id": technician_user.pk}).status_code == 403
