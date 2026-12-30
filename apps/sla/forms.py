from django import forms

from apps.departments.models import Department
from apps.tickets.models import Priority
from .models import Holiday, SLAPolicy


class SLAPolicyForm(forms.ModelForm):
    """Form for configuring department/priority SLA policies."""

    class Meta:
        model = SLAPolicy
        fields = [
            "name",
            "department",
            "priority",
            "response_hours",
            "resolution_days",
            "warning_threshold_pct",
            "is_default",
            "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "priority": forms.Select(choices=[("", "All priorities")] + list(Priority.CHOICES), attrs={"class": "form-select"}),
            "response_hours": forms.NumberInput(attrs={"class": "form-control", "step": "0.5"}),
            "resolution_days": forms.NumberInput(attrs={"class": "form-control"}),
            "warning_threshold_pct": forms.NumberInput(attrs={"class": "form-control", "min": 10, "max": 99}),
            "is_default": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.filter(is_active=True)
        self.fields["department"].required = False
        self.fields["priority"].required = False

    def clean_priority(self):
        return self.cleaned_data.get("priority") or None


class HolidayForm(forms.ModelForm):
    """Form for managing holidays excluded from working-day SLA calculations."""

    class Meta:
        model = Holiday
        fields = ["date", "name", "department", "description", "is_active"]
        widgets = {
            "date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.filter(is_active=True)
        self.fields["department"].required = False
