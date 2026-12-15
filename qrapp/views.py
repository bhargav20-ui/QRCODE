import re
import uuid
from io import BytesIO
from urllib.parse import urlsplit
from zipfile import ZipFile

import qrcode
from django.core.files.storage import default_storage
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.validators import URLValidator
from django.db import connection
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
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


COLORS = {"Ink": "#19182b", "Violet": "#5735bd", "Ocean": "#15559b",
          "Forest": "#086353", "Berry": "#992653"}


def generate_png(target, color="Ink"):
    buffer = BytesIO()
    code = qrcode.QRCode(box_size=12, border=4)
    code.add_data(target)
    image = code.make_image(image_factory=PilImage, fill_color=COLORS.get(color, COLORS["Ink"]))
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
        record.image = generate_png(record.target, request.POST.get("color"))
    QRRecord.objects.bulk_create(records)


@require_POST
def preview(request):
    value = request.POST.get("text", "").strip()
    try:
        target = normalize_url(value) if value else request.build_absolute_uri("/")
        png = generate_png(target, request.POST.get("color"))
    except (ValidationError, DataOverflowError):
        return HttpResponse(status=400)
    return HttpResponse(png, content_type="image/png")


@never_cache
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
            return redirect(reverse("home") + "#history")
    records = (
        QRRecord.objects.filter(owner=request.session.get("owner"))
        .defer("image", "attachment")
    )
    query = request.GET.get("q", "").strip()[:150]
    if query:
        records = records.filter(Q(name__icontains=query) | Q(target__icontains=query))
    page = Paginator(records, 10).get_page(request.GET.get("page"))
    return render(request, "qr.html", {
        "qr_codes": page, "error": error, "colors": COLORS, "query": query,
        "selected": request.POST.get("color", "Ink"),
    })


@require_POST
def archive(request):
    ids = request.POST.getlist("ids")
    if not 1 <= len(ids) <= 10:
        raise Http404
    try:
        records = list(QRRecord.objects.filter(
            owner=request.session.get("owner"), pk__in=ids
        ).only("image"))
    except ValidationError:
        raise Http404
    if len(records) != len(ids):
        raise Http404
    buffer = BytesIO()
    with ZipFile(buffer, "w") as bundle:
        for record in records:
            bundle.writestr(f"qr-{record.pk}.png", record.image)
    buffer.seek(0)
    return FileResponse(buffer, as_attachment=True, filename="instant-qr.zip")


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
    return redirect(reverse("home") + "#history")


def legacy_file(request, name):
    """Serve uploads referenced by QR codes generated before record storage."""
    try:
        file = default_storage.open(name, "rb")
    except (FileNotFoundError, IsADirectoryError):
        raise Http404
    return FileResponse(file, as_attachment=True, filename=name,
                        content_type="application/octet-stream")



def health_check(request):
    """Return readiness only when the database can be reached."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        return JsonResponse({"status": "unhealthy"}, status=503)
    return JsonResponse({"status": "ok", "service": "instant-qr-generator"})
