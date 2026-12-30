import io
import secrets
import zipfile
from dataclasses import dataclass

import qrcode
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from apps.accounts.models import SystemSetting
from apps.audit.services import log_audit
from .models import Device, QRCode


@dataclass
class QRScanResolution:
    """Outcome of resolving a scanned QR URL."""

    outcome: str  # "ACTIVE_DEVICE" | "INACTIVE_DEVICE" | "INVALID_QR"
    device: Device | None = None
    department: object | None = None
    message: str = ""
    allow_general_fallback: bool = True


def _build_qr_png_bytes(url: str) -> bytes:
    """Generate a high-contrast QR code PNG for the given URL."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _get_qr_pil_image(qr_obj: QRCode) -> Image.Image:
    """Load QR image from storage if available, else render deterministically in memory."""
    if qr_obj.image:
        try:
            qr_obj.image.open("rb")
            try:
                return Image.open(qr_obj.image).convert("RGB")
            finally:
                qr_obj.image.close()
        except (FileNotFoundError, OSError):
            pass
    png_bytes = _build_qr_png_bytes(qr_obj.get_scan_url())
    return Image.open(io.BytesIO(png_bytes)).convert("RGB")


def build_sticker_png_bytes(qr_obj: QRCode) -> bytes:
    """Render a printable QR sticker PNG labeled with Asset ID and Device Name."""
    qr_img = _get_qr_pil_image(qr_obj)

    qr_size = 280
    qr_img = qr_img.resize((qr_size, qr_size), Image.Resampling.NEAREST)
    sticker_w, sticker_h = 320, 380
    sticker = Image.new("RGB", (sticker_w, sticker_h), "white")
    sticker.paste(qr_img, (20, 16))

    draw = ImageDraw.Draw(sticker)
    draw.rectangle([(0, 0), (sticker_w - 1, sticker_h - 1)], outline="#CBD5E1", width=2)
    font = ImageFont.load_default()
    draw.text((20, 308), f"Asset: {qr_obj.device.asset_id}", fill="#0F172A", font=font)
    draw.text((20, 330), qr_obj.device.name[:38], fill="#334155", font=font)
    draw.text((20, 350), "Scan to report IT issue", fill="#475569", font=font)

    out = io.BytesIO()
    sticker.save(out, format="PNG")
    return out.getvalue()


@transaction.atomic
def generate_qr_for_device(*, device: Device, actor=None, regenerate: bool = False, request=None) -> QRCode:
    """Create an active QRCode for a device, optionally revoking any prior one."""
    existing_active = QRCode.objects.filter(device=device, is_active=True).first()
    if existing_active and not regenerate:
        return existing_active

    next_version = 1
    latest = QRCode.objects.filter(device=device).order_by("-version").first()
    if latest:
        next_version = latest.version + 1

    if existing_active and regenerate:
        existing_active.is_active = False
        existing_active.revoked_at = timezone.now()
        existing_active.save(update_fields=["is_active", "revoked_at"])

    token = secrets.token_urlsafe(16)
    qr_obj = QRCode(
        device=device,
        token=token,
        version=next_version,
        is_active=True,
        generated_by=actor,
    )
    scan_url = qr_obj.get_scan_url()
    png_bytes = _build_qr_png_bytes(scan_url)
    filename = f"{device.asset_id}_v{next_version}.png"
    try:
        qr_obj.image.save(filename, ContentFile(png_bytes), save=False)
    except OSError:
        # On read-only serverless filesystems, qr_image_view renders deterministically from token
        pass
    qr_obj.save()

    action = "QR_REGENERATED" if regenerate else "QR_GENERATED"
    log_audit(
        action=action,
        target_model="QRCode",
        target_id=qr_obj.pk,
        summary=f"{'Regenerated' if regenerate else 'Generated'} QR v{next_version} for {device.asset_id}",
        changes={"asset_id": device.asset_id, "version": next_version},
        actor=actor,
        request=request,
    )
    return qr_obj


@transaction.atomic
def create_device(*, data: dict, actor, request=None) -> Device:
    """Register a device and automatically generate its initial QR code."""
    device = Device(**data)
    if device.status in (Device.STATUS_INACTIVE, Device.STATUS_RETIRED):
        device.is_active = False
    device.save()
    generate_qr_for_device(device=device, actor=actor, regenerate=False, request=request)
    log_audit(
        action="DEVICE_CREATED",
        target_model="Device",
        target_id=device.pk,
        summary=f"Registered device '{device.asset_id}' ({device.name})",
        changes={"asset_id": device.asset_id, "department": device.department.code, "status": device.status},
        actor=actor,
        request=request,
    )
    return device


@transaction.atomic
def update_device(*, device: Device, data: dict, actor, request=None) -> Device:
    """Update device details and synchronize is_active with status."""
    changes = {}
    for field, new_val in data.items():
        old_val = getattr(device, field)
        if old_val != new_val:
            changes[field] = {
                "old": str(old_val) if old_val is not None else None,
                "new": str(new_val) if new_val is not None else None,
            }
            setattr(device, field, new_val)

    if device.status in (Device.STATUS_INACTIVE, Device.STATUS_RETIRED):
        device.is_active = False
        device.deleted_at = device.deleted_at or timezone.now()
    else:
        device.is_active = True
        device.deleted_at = None

    device.save()
    if changes:
        log_audit(
            action="DEVICE_UPDATED",
            target_model="Device",
            target_id=device.pk,
            summary=f"Updated device '{device.asset_id}'",
            changes=changes,
            actor=actor,
            request=request,
        )
    return device


@transaction.atomic
def set_device_active_state(*, device: Device, activate: bool, actor, request=None) -> Device:
    """Activate or deactivate a device with audit logging."""
    previous_status = device.status
    if activate:
        device.status = Device.STATUS_ACTIVE
        device.restore()
    else:
        device.status = Device.STATUS_INACTIVE
        device.soft_delete()
    device.save(update_fields=["status", "is_active", "deleted_at", "updated_at"])
    log_audit(
        action="DEVICE_STATUS_CHANGED",
        target_model="Device",
        target_id=device.pk,
        summary=f"{'Activated' if activate else 'Deactivated'} device '{device.asset_id}'",
        changes={"status": {"old": previous_status, "new": device.status}},
        actor=actor,
        request=request,
    )
    return device


def bulk_generate_missing_qrs(*, actor, request=None) -> int:
    """Generate QR codes for any devices lacking an active QR code."""
    count = 0
    devices = Device.objects.all()
    for device in devices:
        if not device.qr_codes.filter(is_active=True).exists():
            generate_qr_for_device(device=device, actor=actor, regenerate=False, request=request)
            count += 1
    return count


def export_qr_zip_bytes(devices) -> bytes:
    """Package labeled QR sticker PNGs for the given devices into a ZIP archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for device in devices:
            qr_obj = device.active_qr or generate_qr_for_device(device=device)
            png_bytes = build_sticker_png_bytes(qr_obj)
            zf.writestr(f"{device.asset_id}.png", png_bytes)
    return buf.getvalue()


def export_qr_pdf_bytes(devices) -> bytes:
    """Render an A4 printable PDF sticker sheet (3 columns x 4 rows per page)."""
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    page_w, page_h = A4
    cols, rows = 3, 4
    margin_x, margin_y = 14 * mm, 15 * mm
    cell_w = (page_w - 2 * margin_x) / cols
    cell_h = (page_h - 2 * margin_y) / rows

    for idx, device in enumerate(devices):
        if idx > 0 and idx % (cols * rows) == 0:
            pdf.showPage()
        slot = idx % (cols * rows)
        col = slot % cols
        row = slot // cols
        x = margin_x + col * cell_w
        y = page_h - margin_y - (row + 1) * cell_h

        qr_obj = device.active_qr or generate_qr_for_device(device=device)
        qr_pil = _get_qr_pil_image(qr_obj)
        qr_buf = io.BytesIO()
        qr_pil.save(qr_buf, format="PNG")
        qr_buf.seek(0)
        qr_reader = ImageReader(qr_buf)

        pdf.setStrokeColorRGB(0.82, 0.85, 0.89)
        pdf.rect(x + 2 * mm, y + 2 * mm, cell_w - 4 * mm, cell_h - 4 * mm)

        qr_dim = 36 * mm
        pdf.drawImage(qr_reader, x + (cell_w - qr_dim) / 2, y + 18 * mm, width=qr_dim, height=qr_dim)

        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawCentredString(x + cell_w / 2, y + 13 * mm, device.asset_id)
        pdf.setFont("Helvetica", 7.5)
        pdf.drawCentredString(x + cell_w / 2, y + 8.5 * mm, device.name[:30])
        pdf.setFont("Helvetica", 6.5)
        pdf.drawCentredString(x + cell_w / 2, y + 4.5 * mm, device.department.name[:34])

    pdf.save()
    return buf.getvalue()


def resolve_qr_scan(asset_id: str, token: str | None) -> QRScanResolution:
    """Validate a scanned QR URL and determine active device vs fallback behavior."""
    allow_general = bool(SystemSetting.get_value("enable_general_helpdesk_fallback", True))
    normalized_id = (asset_id or "").strip().upper()
    device = Device.objects.select_related("department", "category").filter(asset_id=normalized_id).first()

    if device is None:
        return QRScanResolution(
            outcome="INVALID_QR",
            message="This QR code does not match a registered IT device.",
            allow_general_fallback=allow_general,
        )

    active_qr = device.qr_codes.filter(is_active=True).first()
    if active_qr is None or not token or not secrets.compare_digest(active_qr.token, token):
        return QRScanResolution(
            outcome="INVALID_QR",
            message="This QR code has been revoked or is no longer valid. Please scan the updated label.",
            allow_general_fallback=allow_general,
        )

    if not device.is_operational:
        return QRScanResolution(
            outcome="INACTIVE_DEVICE",
            device=device,
            department=device.department,
            message=(
                f"Device {device.asset_id} ({device.name}) is currently {device.get_status_display().lower()} "
                f"and cannot accept device-specific complaints. You may submit a general complaint for "
                f"{device.department.name} below."
            ),
            allow_general_fallback=True,
        )

    return QRScanResolution(
        outcome="ACTIVE_DEVICE",
        device=device,
        department=device.department,
    )
