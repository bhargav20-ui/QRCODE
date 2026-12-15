import re
import uuid
from io import BytesIO
from urllib.parse import urlsplit

import qrcode
from django.core.files.storage import default_storage
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.validators import URLValidator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from qrcode.exceptions import DataOverflowError
from qrcode.image.pil import PilImage

from .models import QRRecord

validate_url = URLValidator(schemes=["http", "https"])


def normalize_url(value):
    if "://" not in value:
        if re.fullmatch(r"[a-zA-Z0-9-]+", value):
            value = f"www.{value}.com"
        value = "https://" + value
    validate_url(value)
    parts = urlsplit(value)
    if parts.username is not None or len(value.encode()) > 2000:
        raise ValidationError("Use a shorter URL without login details.")
    return value


def generate_png(target):
    buffer = BytesIO()
    image = qrcode.make(target, image_factory=PilImage, box_size=6, border=4)
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def create_records(request, owner):
    values = request.POST.get("text", "").replace(",", " ").split()
    files = request.FILES.getlist("files")
    if not 1 <= len(values) + len(files) <= 10:
        raise ValidationError("Choose between one and ten links or files.")
    if sum(file.size for file in files) > 10 * 1024 * 1024:
        raise ValidationError("Uploads must total 10 MB or less.")
    if any(not file.size for file in files):
        raise ValidationError("Choose a non-empty file.")

    records = []
    for value in values:
        target = normalize_url(value)
        records.append(QRRecord(owner=owner, name=urlsplit(target).hostname, target=target))
    for file in files:
        record = QRRecord(owner=owner, name=file.name, attachment=file.read())
        path = reverse("attachment", args=[record.pk])
        record.target = request.build_absolute_uri(path)
        records.append(record)
    for record in records:
        record.image = generate_png(record.target)
    QRRecord.objects.bulk_create(records)


def home(request):
    error = None
    if request.method == "POST":
        owner = request.session.setdefault("owner", str(uuid.uuid4()))
        try:
            create_records(request, owner)
        except ValidationError as exc:
            error = exc.messages[0]
        except DataOverflowError:
            error = "One link is too long to encode. Try a shorter URL."
        else:
            return redirect("home")
    records = (
        QRRecord.objects.filter(owner=request.session.get("owner"))
        .defer("image", "attachment")
        .annotate(is_file=Q(attachment__isnull=False))
    )
    page = Paginator(records, 10).get_page(request.GET.get("page"))
    return render(request, "qr.html", {"qr_codes": page, "error": error})


def attachment(request, pk):
    record = get_object_or_404(QRRecord.objects.defer("image"), pk=pk, attachment__isnull=False)
    response = FileResponse(BytesIO(record.attachment), as_attachment=True,
                            filename=record.name, content_type="application/octet-stream")
    response["Cache-Control"] = "private, no-store"
    return response


def image(request, pk):
    record = get_object_or_404(QRRecord.objects.only("image"), pk=pk,
                               owner=request.session.get("owner"))
    return HttpResponse(record.image, content_type="image/png", headers={"Cache-Control": "private, no-store"})


@require_POST
def delete(request, pk):
    record = get_object_or_404(QRRecord.objects.only("pk"), pk=pk,
                               owner=request.session.get("owner"))
    record.delete()
    return redirect("home")


def legacy_file(request, name):
    """Serve uploads referenced by QR codes generated before record storage."""
    try:
        file = default_storage.open(name, "rb")
    except (FileNotFoundError, IsADirectoryError):
        raise Http404
    return FileResponse(file, as_attachment=True, filename=name,
                        content_type="application/octet-stream")
