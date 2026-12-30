from django import forms

from apps.departments.models import Department
from .models import Priority, ProblemCategory


class PublicTicketForm(forms.Form):
    """Staff-facing complaint registration form (no login required)."""

    department = forms.ModelChoiceField(
        queryset=Department.objects.filter(is_active=True),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    reporter_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Full name"}),
    )
    reporter_phone = forms.CharField(
        max_length=25,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Extension or mobile (optional)"}),
    )
    reporter_email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "Email (optional)"}),
    )
    priority = forms.ChoiceField(
        choices=Priority.CHOICES,
        initial=Priority.MEDIUM,
        widget=forms.Select(attrs={"class": "form-select"}),
    )


class PriorityUpdateForm(forms.Form):
    """Admin form to update ticket priority."""

    priority = forms.ChoiceField(choices=Priority.CHOICES, widget=forms.Select(attrs={"class": "form-select form-select-sm"}))
    reason = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control form-control-sm", "placeholder": "Reason (optional)"}),
    )


class CommentForm(forms.Form):
    """Form for adding public replies or internal work notes."""

    body = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3, "placeholder": "Enter details"}),
    )
    is_internal = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )


def parse_complaint_items_from_post(post_data) -> list[dict]:
    """Extract dynamic complaint item arrays from POST data."""
    categories = post_data.getlist("item_category")
    descriptions = post_data.getlist("item_description")
    valid_cats = {c[0] for c in ProblemCategory.CHOICES}
    items = []
    for cat, desc in zip(categories, descriptions):
        desc_clean = (desc or "").strip()
        if not desc_clean:
            continue
        cat_clean = cat if cat in valid_cats else ProblemCategory.OTHER
        items.append({"category": cat_clean, "description": desc_clean})
    return items
