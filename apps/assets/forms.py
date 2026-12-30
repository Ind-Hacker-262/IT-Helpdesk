from django import forms
from django.utils.text import slugify

from apps.departments.models import Department
from .models import Device, DeviceCategory


class DeviceCategoryForm(forms.ModelForm):
    """Form for creating and updating IT device categories."""

    class Meta:
        model = DeviceCategory
        fields = ["name", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.slug = slugify(instance.name)
        if commit:
            instance.save()
        return instance


class DeviceForm(forms.ModelForm):
    """Form for registering and editing IT assets."""

    class Meta:
        model = Device
        fields = [
            "asset_id",
            "name",
            "category",
            "manufacturer",
            "model_name",
            "serial_number",
            "department",
            "location",
            "ip_address",
            "purchase_date",
            "warranty_expiry",
            "warranty_details",
            "status",
        ]
        widgets = {
            "asset_id": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. DEVICE-001"}),
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. OPD Reception Laser Printer"}),
            "category": forms.Select(attrs={"class": "form-select"}),
            "manufacturer": forms.TextInput(attrs={"class": "form-control"}),
            "model_name": forms.TextInput(attrs={"class": "form-control"}),
            "serial_number": forms.TextInput(attrs={"class": "form-control"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "location": forms.TextInput(attrs={"class": "form-control", "placeholder": "Room / Counter / Floor"}),
            "ip_address": forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional"}),
            "purchase_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "warranty_expiry": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "warranty_details": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "status": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = DeviceCategory.objects.filter(is_active=True)
        self.fields["department"].queryset = Department.objects.filter(is_active=True)

    def clean_asset_id(self):
        return self.cleaned_data["asset_id"].strip().upper()

    def clean_serial_number(self):
        val = (self.cleaned_data.get("serial_number") or "").strip()
        return val or None
