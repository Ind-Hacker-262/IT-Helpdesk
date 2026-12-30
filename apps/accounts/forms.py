from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password

from apps.departments.models import Department
from .models import Role, User


class LoginForm(AuthenticationForm):
    """Styled authentication form."""

    username = forms.CharField(
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "username", "autofocus": True})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "current-password"})
    )


class UserCreateForm(forms.ModelForm):
    """Form for creating Admin and Technician accounts."""

    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
        help_text="Minimum 10 characters.",
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"})
    )

    class Meta:
        model = User
        fields = ["username", "full_name", "email", "phone", "role", "department", "is_active"]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control"}),
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "phone": forms.TextInput(attrs={"class": "form-control"}),
            "role": forms.Select(attrs={"class": "form-select"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = False
        self.fields["role"].queryset = Role.objects.all()
        self.fields["role"].required = True
        self.fields["department"].queryset = Department.objects.filter(is_active=True)
        self.fields["department"].required = False

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip()
        return email or None

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password:
            validate_password(password)
        return password

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        confirm = cleaned.get("confirm_password")
        if password and confirm and password != confirm:
            self.add_error("confirm_password", "Passwords do not match.")
        return cleaned


class UserUpdateForm(forms.ModelForm):
    """Form for updating existing user accounts without forcing password change."""

    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
        help_text="Leave blank to keep current password.",
    )

    class Meta:
        model = User
        fields = ["full_name", "email", "phone", "role", "department", "is_active"]
        widgets = {
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "phone": forms.TextInput(attrs={"class": "form-control"}),
            "role": forms.Select(attrs={"class": "form-select"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = False
        self.fields["role"].queryset = Role.objects.all()
        self.fields["role"].required = True
        self.fields["department"].queryset = Department.objects.filter(is_active=True)
        self.fields["department"].required = False

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip()
        return email or None

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password:
            validate_password(password, user=self.instance)
        return password


WEEKDAY_CHOICES = [
    ("0", "Monday"),
    ("1", "Tuesday"),
    ("2", "Wednesday"),
    ("3", "Thursday"),
    ("4", "Friday"),
    ("5", "Saturday"),
    ("6", "Sunday"),
]


class SystemSettingsForm(forms.Form):
    """Typed operational and SLA configuration form."""

    organization_name = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    working_days = forms.MultipleChoiceField(
        choices=WEEKDAY_CHOICES,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    work_start_time = forms.TimeField(
        input_formats=["%H:%M"],
        widget=forms.TimeInput(format="%H:%M", attrs={"class": "form-control", "type": "time"}),
    )
    work_end_time = forms.TimeField(
        input_formats=["%H:%M"],
        widget=forms.TimeInput(format="%H:%M", attrs={"class": "form-control", "type": "time"}),
    )
    default_sla_resolution_days = forms.IntegerField(
        min_value=1,
        max_value=60,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    default_sla_response_hours = forms.IntegerField(
        min_value=1,
        max_value=72,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    sla_pause_on_hold = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    auto_close_resolved_days = forms.IntegerField(
        min_value=1,
        max_value=30,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    reopen_window_days = forms.IntegerField(
        min_value=1,
        max_value=30,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    enable_general_helpdesk_fallback = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    max_attachment_size_mb = forms.IntegerField(
        min_value=1,
        max_value=25,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    max_attachments_per_ticket = forms.IntegerField(
        min_value=1,
        max_value=10,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("work_start_time")
        end = cleaned.get("work_end_time")
        if start and end and start >= end:
            self.add_error("work_end_time", "Work end time must be after work start time.")
        return cleaned

    def to_settings_dict(self) -> dict:
        data = self.cleaned_data
        return {
            "organization_name": data["organization_name"],
            "working_days": [int(d) for d in data["working_days"]],
            "work_start_time": data["work_start_time"].strftime("%H:%M"),
            "work_end_time": data["work_end_time"].strftime("%H:%M"),
            "default_sla_resolution_days": data["default_sla_resolution_days"],
            "default_sla_response_hours": data["default_sla_response_hours"],
            "sla_pause_on_hold": bool(data["sla_pause_on_hold"]),
            "auto_close_resolved_days": data["auto_close_resolved_days"],
            "reopen_window_days": data["reopen_window_days"],
            "enable_general_helpdesk_fallback": bool(data["enable_general_helpdesk_fallback"]),
            "max_attachment_size_mb": data["max_attachment_size_mb"],
            "max_attachments_per_ticket": data["max_attachments_per_ticket"],
        }
