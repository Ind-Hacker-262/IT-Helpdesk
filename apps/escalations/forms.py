from django import forms

from apps.accounts.models import Role, User
from apps.tickets.models import Priority
from .models import EscalationRule


class EscalationRuleForm(forms.ModelForm):
    """Form for configuring automatic escalation rules."""

    class Meta:
        model = EscalationRule
        fields = ["name", "priority", "trigger_type", "threshold_hours", "level", "target_role", "target_user", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "priority": forms.Select(choices=[("", "All priorities")] + list(Priority.CHOICES), attrs={"class": "form-select"}),
            "trigger_type": forms.Select(attrs={"class": "form-select"}),
            "threshold_hours": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "level": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 3}),
            "target_role": forms.Select(attrs={"class": "form-select"}),
            "target_user": forms.Select(attrs={"class": "form-select"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["priority"].required = False
        self.fields["target_user"].queryset = User.objects.filter(
            role__code__in=[Role.SUPER_ADMIN, Role.ADMIN],
            is_active=True,
        )
        self.fields["target_user"].required = False

    def clean_priority(self):
        return self.cleaned_data.get("priority") or None
