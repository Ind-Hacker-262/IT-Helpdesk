from django import forms

from apps.accounts.models import User
from .models import Department


class DepartmentForm(forms.ModelForm):
    """Form for creating and editing departments."""

    class Meta:
        model = Department
        fields = ["code", "name", "location", "head", "description", "is_active"]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. OPD"}),
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Outpatient Department"}),
            "location": forms.TextInput(attrs={"class": "form-control", "placeholder": "Building / Floor"}),
            "head": forms.Select(attrs={"class": "form-select"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["head"].queryset = User.objects.filter(is_active=True).order_by("full_name", "username")
        self.fields["head"].required = False

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()
