from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image

from .models import QRRecord


class QRTests(TestCase):
    def test_batch_history_and_image(self):
        response = self.client.post("/", {"text": "github, example.com/A?q=AbC"}, follow=True)
        self.assertContains(response, "Download PNG", count=2)
        self.assertEqual(QRRecord.objects.count(), 2)
        self.assertTrue(QRRecord.objects.filter(target="https://www.github.com").exists())
        record = QRRecord.objects.get(target="https://example.com/A?q=AbC")
        self.assertContains(self.client.get("/"), record.name)
        png = self.client.get(reverse("image", args=[record.pk]))
        self.assertEqual(Image.open(BytesIO(png.content)).format, "PNG")

    def test_public_file_private_management(self):
        upload = SimpleUploadedFile("notes.txt", b"hello")
        self.client.post("/", {"files": upload}, secure=True)
        record = QRRecord.objects.get()
        self.assertTrue(record.target.startswith("https://testserver/files/"))
        other = Client()
        self.assertNotContains(other.get("/"), "notes.txt")
        self.assertEqual(other.get(reverse("image", args=[record.pk])).status_code, 404)
        file = other.get(record.target)
        self.assertIn("attachment", file["Content-Disposition"])
        self.assertEqual(b"".join(file.streaming_content), b"hello")
        delete = reverse("delete", args=[record.pk])
        self.assertEqual(other.post(delete).status_code, 404)
        self.assertEqual(self.client.get(delete).status_code, 405)
        self.assertRedirects(self.client.post(delete), "/")
        self.assertEqual(other.get(record.target).status_code, 404)

    def test_invalid_batches_leave_no_records(self):
        for value in ["", "example.org ftp://example.org", "abc " * 11]:
            with self.subTest(value=value):
                self.assertContains(self.client.post("/", {"text": value}), 'role="alert"')
        self.assertFalse(QRRecord.objects.exists())

    def test_file_size_limit(self):
        upload = SimpleUploadedFile("big.bin", b"x" * (10 * 1024 * 1024 + 1))
        self.assertContains(self.client.post("/", {"files": upload}), "10 MB or less")
        self.assertFalse(QRRecord.objects.exists())
