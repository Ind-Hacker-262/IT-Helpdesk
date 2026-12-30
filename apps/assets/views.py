from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from apps.departments.models import Department
from .forms import DeviceCategoryForm, DeviceForm
from .models import Device, DeviceCategory
from .services import (
    _build_qr_png_bytes,
    build_sticker_png_bytes,
    bulk_generate_missing_qrs,
    create_device,
    export_qr_pdf_bytes,
    export_qr_zip_bytes,
    generate_qr_for_device,
    resolve_qr_scan,
    set_device_active_state,
    update_device,
)


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def device_list(request):
    """List IT devices with search and filters."""
    qs = Device.objects.select_related("category", "department").all()
    query = request.GET.get("q", "").strip()
    dept_id = request.GET.get("department", "").strip()
    cat_id = request.GET.get("category", "").strip()
    status = request.GET.get("status", "").strip()

    if query:
        qs = qs.filter(
            Q(asset_id__icontains=query)
            | Q(name__icontains=query)
            | Q(serial_number__icontains=query)
            | Q(location__icontains=query)
        )
    if dept_id:
        qs = qs.filter(department_id=dept_id)
    if cat_id:
        qs = qs.filter(category_id=cat_id)
    if status:
        qs = qs.filter(status=status)

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "assets/device_list.html",
        {
            "page_obj": page_obj,
            "departments": Department.objects.filter(is_active=True),
            "categories": DeviceCategory.objects.filter(is_active=True),
            "status_choices": Device.STATUS_CHOICES,
            "can_manage": request.user.has_perm_code("assets.manage"),
            "filters": {"q": query, "department": dept_id, "category": cat_id, "status": status},
        },
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def device_create(request):
    """Register a new IT device and generate its QR code."""
    form = DeviceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        device = create_device(data=form.cleaned_data, actor=request.user, request=request)
        messages.success(request, f"Device '{device.asset_id}' registered with QR code.")
        return redirect("assets:device_detail", pk=device.pk)
    return render(request, "assets/device_form.html", {"form": form, "is_edit": False})


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def device_edit(request, pk):
    """Update an existing IT device."""
    device = get_object_or_404(Device, pk=pk)
    form = DeviceForm(request.POST or None, instance=device)
    if request.method == "POST" and form.is_valid():
        update_device(device=device, data=form.cleaned_data, actor=request.user, request=request)
        messages.success(request, f"Device '{device.asset_id}' updated.")
        return redirect("assets:device_detail", pk=device.pk)
    return render(request, "assets/device_form.html", {"form": form, "is_edit": True, "device": device})


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def device_detail(request, pk):
    """Display device details, active QR code, and linked tickets."""
    device = get_object_or_404(Device.objects.select_related("category", "department"), pk=pk)
    active_qr = device.active_qr
    tickets = device.tickets.all()[:15] if hasattr(device, "tickets") else []
    return render(
        request,
        "assets/device_detail.html",
        {
            "device": device,
            "active_qr": active_qr,
            "scan_url": active_qr.get_scan_url() if active_qr else "",
            "tickets": tickets,
            "can_manage": request.user.has_perm_code("assets.manage"),
        },
    )


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def device_toggle_active(request, pk):
    """Activate or deactivate an IT device."""
    device = get_object_or_404(Device, pk=pk)
    activate = not device.is_operational
    set_device_active_state(device=device, activate=activate, actor=request.user, request=request)
    messages.success(request, f"Device '{device.asset_id}' marked {device.get_status_display()}.")
    return redirect("assets:device_detail", pk=device.pk)


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def regenerate_qr(request, pk):
    """Revoke previous QR code and issue a new QR version for the device."""
    device = get_object_or_404(Device, pk=pk)
    generate_qr_for_device(device=device, actor=request.user, regenerate=True, request=request)
    messages.success(request, f"New QR code generated for '{device.asset_id}'. Prior QR code revoked.")
    return redirect("assets:device_detail", pk=device.pk)


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def qr_image_view(request, pk):
    """Serve raw QR PNG rendered deterministically from DB token (serverless-safe)."""
    device = get_object_or_404(Device, pk=pk)
    qr_obj = device.active_qr or generate_qr_for_device(device=device, actor=request.user, request=request)
    png_bytes = _build_qr_png_bytes(qr_obj.get_scan_url())
    resp = HttpResponse(png_bytes, content_type="image/png")
    resp["Cache-Control"] = "private, max-age=3600"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def download_qr_png(request, pk):
    """Download labeled QR sticker PNG for a device."""
    device = get_object_or_404(Device, pk=pk)
    qr_obj = device.active_qr or generate_qr_for_device(device=device, actor=request.user, request=request)
    png_bytes = build_sticker_png_bytes(qr_obj)
    resp = HttpResponse(png_bytes, content_type="image/png")
    resp["Content-Disposition"] = f'attachment; filename="{device.asset_id}_qr.png"'
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def qr_print_view(request):
    """HTML print view for QR stickers."""
    ids = [i for i in request.GET.getlist("ids") if i.isdigit()]
    qs = Device.objects.select_related("department").all()
    if ids:
        qs = qs.filter(pk__in=ids)
    devices = list(qs)
    for d in devices:
        if not d.active_qr:
            generate_qr_for_device(device=d, actor=request.user, request=request)
    return render(request, "assets/qr_print.html", {"devices": devices})


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def qr_bulk_generate(request):
    """Generate active QR codes for all devices without one."""
    count = bulk_generate_missing_qrs(actor=request.user, request=request)
    messages.success(request, f"Generated QR codes for {count} device(s).")
    return redirect("assets:device_list")


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def qr_export_zip(request):
    """Export labeled QR PNGs in a ZIP archive."""
    ids = [i for i in request.GET.getlist("ids") if i.isdigit()]
    qs = Device.objects.select_related("department").all()
    if ids:
        qs = qs.filter(pk__in=ids)
    zip_bytes = export_qr_zip_bytes(qs)
    resp = HttpResponse(zip_bytes, content_type="application/zip")
    resp["Content-Disposition"] = 'attachment; filename="device_qr_codes.zip"'
    return resp


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def qr_export_pdf(request):
    """Export printable PDF sticker sheet of QR codes with asset IDs."""
    ids = [i for i in request.GET.getlist("ids") if i.isdigit()]
    qs = Device.objects.select_related("department").all()
    if ids:
        qs = qs.filter(pk__in=ids)
    pdf_bytes = export_qr_pdf_bytes(qs)
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = 'attachment; filename="device_qr_stickers.pdf"'
    return resp


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def category_list(request):
    """Manage device categories."""
    categories = DeviceCategory.objects.all()
    form = DeviceCategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cat = form.save()
        messages.success(request, f"Category '{cat.name}' added.")
        return redirect("assets:category_list")
    return render(request, "assets/category_list.html", {"categories": categories, "form": form})


def qr_scan_entry(request, asset_id: str):
    """Public QR scan entry point; routes active devices vs inactive/invalid fallback."""
    token = request.GET.get("t", "").strip()
    resolution = resolve_qr_scan(asset_id, token)
    return render(
        request,
        "assets/qr_scan_landing.html",
        {
            "resolution": resolution,
            "departments": Department.objects.filter(is_active=True),
            "categories": DeviceCategory.objects.filter(is_active=True),
        },
    )
