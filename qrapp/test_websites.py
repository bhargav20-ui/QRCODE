import socket
from unittest.mock import patch

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from .models import QRRecord
from .websites import normalize, probe, Review


class Names(SimpleTestCase):
    def test_common_errors(self):
        cases = {"flipkrt": "www.flipkart.com", "googel": "google.com",
                 "amzon": "amazon.com", "youtubee": "youtube.com",
                 "gitub": "github.com", "linkdin": "linkedin.com",
                 "flippkart.com": "www.flipkart.com", "myntra.con": "myntra.com"}
        for value, expected in cases.items():
            with self.subTest(value=value), self.assertRaises(Review) as raised:
                normalize(value)
            self.assertEqual(raised.exception.suggestion, "https://" + expected)

    def test_keep_path_and_query(self):
        with self.assertRaises(Review) as raised:
            normalize("https://www.flipkrt.com/Case?q=Phone#offers")
        self.assertEqual(raised.exception.suggestion, "https://www.flipkart.com/Case?q=Phone#offers")

    def test_reject_invalid_hosts(self):
        for value in ["localhost:8000", "127.0.0.1", "http://[::1]", "x.invalid",
                      "https://user:pwd@example.org", "ftp://example.org", "https://example.org:8080"]:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                normalize(value)

    @patch("qrapp.websites.socket.socket")
    @patch("qrapp.websites.socket.getaddrinfo")
    def test_non_public_address(self, lookup, connect):
        for ip in ("127.0.0.1", "192.168.1.5", "169.254.169.254", "::1", "ff02::1"):
            lookup.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 443))]
            self.assertFalse(probe("https", "example.org"))
        connect.assert_not_called()


class VerifiedLinks(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        check = patch("qrapp.websites.probe", return_value=True)
        self.check = check.start()
        self.addCleanup(check.stop)

    def test_no_typo_png_or_record(self):
        result = self.client.post("/preview/", {"text": "flipkrt"})
        self.assertEqual(result.status_code, 422)
        self.assertEqual(result.json()["suggestion"], "https://www.flipkart.com")
        self.assertContains(self.client.post("/", {"text": "flipkrt"}), "Did you mean")
        self.check.assert_not_called()
        self.assertFalse(QRRecord.objects.exists())
        self.client.post("/", {"text": result.json()["suggestion"]})
        self.assertEqual(QRRecord.objects.get().target, "https://www.flipkart.com")

    def test_unreachable(self):
        self.check.return_value = False
        for value in ["doesnotexist123456.net", "zqxwlk92", "flipkart"]:
            self.assertEqual(self.client.post("/preview/", {"text": value}).status_code, 400)
            self.assertContains(self.client.post("/", {"text": value}), "Could not verify")
        self.assertFalse(QRRecord.objects.exists())

    def test_batch_atomic(self):
        self.check.side_effect = lambda scheme, host: host != "unreachable.org"
        self.client.post("/", {"text": "example.com unreachable.org"})
        self.assertFalse(QRRecord.objects.exists())

    def test_unknown_full_link_and_cache(self):
        value = "https://journal.example.org/Article?token=private"
        self.client.post("/preview/", {"text": value})
        self.client.post("/", {"text": value})
        self.assertEqual(QRRecord.objects.get().target, value)
        self.check.assert_called_once_with("https", "journal.example.org")

    def test_confirm_shorthand(self):
        self.assertContains(self.client.post("/", {"text": "mybookclub"}), "https://mybookclub.com")
        self.assertFalse(QRRecord.objects.exists())

    def test_acceptance_cannot_skip_verification(self):
        self.check.return_value = False
        self.client.post("/", {"text": "flipkrt.com", "accepted": "flipkrt.com"})
        self.assertEqual(self.check.call_count, 2)
        self.check.assert_any_call("https", "flipkrt.com")
        self.check.assert_any_call("https", "www.flipkrt.com")
        self.assertFalse(QRRecord.objects.exists())

    def test_timeout_is_not_success(self):
        self.check.side_effect = TimeoutError
        self.assertEqual(self.client.post("/preview/", {"text": "example.org"}).status_code, 400)
        self.assertFalse(QRRecord.objects.exists())

    def test_www_only(self):
        self.check.side_effect = lambda scheme, host: host == "www.bookshop.org"
        result = self.client.post("/preview/", {"text": "bookshop.org/Sale"})
        self.assertEqual(result.json()["suggestion"], "https://www.bookshop.org/Sale")
        self.assertFalse(QRRecord.objects.exists())
        self.client.post("/", {"text": result.json()["suggestion"]})
        self.assertEqual(QRRecord.objects.get().target, "https://www.bookshop.org/Sale")
