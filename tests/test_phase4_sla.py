from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import ValidationError

from apps.departments.models import Department
from apps.sla.calculator import add_working_days, add_working_hours
from apps.sla.models import Holiday, SLAExtension, SLAPolicy
from apps.sla.services import extend_ticket_sla, select_sla_policy
from apps.tickets.models import Priority, ProblemCategory
from apps.tickets.services import create_ticket_with_items


def test_working_day_calculation_excludes_weekends_and_holidays():
    tz = ZoneInfo("Asia/Kolkata")
    working_days = {0, 1, 2, 3, 4, 5}  # Mon-Sat (Sunday off)
    work_start = time(9, 0)
    work_end = time(17, 0)
    # 2026-01-02 (Fri) is a holiday, 2026-01-04 is Sunday
    holidays = {date(2026, 1, 2)}

    # Thursday 2026-01-01 10:00 + 2 working days -> skips Fri (holiday), counts Sat (1), skips Sun, lands Mon 2026-01-05 10:00
    start = datetime(2026, 1, 1, 10, 0, tzinfo=tz)
    due = add_working_days(
        start,
        2,
        working_days=working_days,
        work_start=work_start,
        work_end=work_end,
        holidays=holidays,
        tz=tz,
    )
    assert due.date() == date(2026, 1, 5)
    assert due.hour == 10 and due.minute == 0


def test_working_hours_after_shift_snaps_to_next_day():
    tz = ZoneInfo("Asia/Kolkata")
    working_days = {0, 1, 2, 3, 4}  # Mon-Fri
    start = datetime(2026, 1, 2, 18, 30, tzinfo=tz)  # Friday evening after shift
    due = add_working_hours(
        start,
        4,
        working_days=working_days,
        work_start=time(9, 0),
        work_end=time(17, 0),
        holidays=set(),
        tz=tz,
    )
    # Snaps to Monday 2026-01-05 09:00 + 4h = 13:00
    assert due.date() == date(2026, 1, 5)
    assert due.hour == 13 and due.minute == 0


@pytest.mark.django_db
def test_policy_specificity_and_sla_extension(admin_user, seeded_roles):
    dept = Department.objects.create(code="ICU", name="Intensive Care Unit")
    Holiday.objects.create(date=date(2026, 1, 26), name="Republic Day")
    critical_policy = SLAPolicy.objects.create(
        name="ICU Critical",
        department=dept,
        priority=Priority.CRITICAL,
        response_hours=1,
        resolution_days=1,
        is_active=True,
    )
    assert select_sla_policy(dept, Priority.CRITICAL) == critical_policy

    ticket = create_ticket_with_items(
        department=dept,
        reporter_name="Dr. Neha Kulkarni",
        priority=Priority.CRITICAL,
        items_data=[{"category": ProblemCategory.HARDWARE, "description": "Bedside monitor offline"}],
    )
    assert ticket.sla_policy_id == critical_policy.pk
    old_due = ticket.resolution_due_at
    assert old_due is not None

    with pytest.raises(ValidationError):
        extend_ticket_sla(ticket=ticket, extended_working_hours=4, reason="", actor=admin_user)

    ext = extend_ticket_sla(
        ticket=ticket,
        extended_working_hours=4,
        reason="Vendor spare unit arriving tomorrow morning",
        actor=admin_user,
    )
    ticket.refresh_from_db()
    assert ticket.resolution_due_at > old_due
    assert SLAExtension.objects.filter(pk=ext.pk).exists()
