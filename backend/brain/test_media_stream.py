"""Range-capable media serving for the dev stack.

Production serves /media/ from disk via nginx, which honors HTTP Range and
returns 206 Partial Content so the browser streams large audio (a 15-min WAV is
~41 MB). The dev Django static() handler ignores Range and dumps the whole
file as one 200 response - browsers bail with "audio could not be loaded" for
large files. These tests pin the Range behaviour the dev media view must match.
"""

import os
from django.conf import settings
from django.test import TestCase


class MediaRangeTests(TestCase):
    FNAME = "voice/daily-test-large.wav"
    FSIZE = 1_048_576  # 1 MiB

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        path = os.path.join(settings.MEDIA_ROOT, cls.FNAME)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"\0" * cls.FSIZE)

    @classmethod
    def tearDownClass(cls):
        path = os.path.join(settings.MEDIA_ROOT, cls.FNAME)
        if os.path.exists(path):
            os.remove(path)
        super().tearDownClass()

    def _url(self):
        return f"/media/{self.FNAME}"

    def test_range_request_returns_206_partial_content(self):
        resp = self.client.get(self._url(), HTTP_RANGE="bytes=0-1023")
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(resp["Accept-Ranges"], "bytes")
        self.assertEqual(resp["Content-Range"], f"bytes 0-1023/{self.FSIZE}")
        self.assertEqual(len(resp.content), 1024)

    def test_no_range_returns_full_200_with_accept_ranges(self):
        resp = self.client.get(self._url())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Accept-Ranges"], "bytes")
        self.assertEqual(len(resp.content), self.FSIZE)

    def test_open_ended_range_bytes_to_end(self):
        resp = self.client.get(self._url(), HTTP_RANGE="bytes=1024-")
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(resp["Content-Range"], f"bytes 1024-{self.FSIZE - 1}/{self.FSIZE}")
        self.assertEqual(len(resp.content), self.FSIZE - 1024)

    def test_out_of_bounds_range_returns_416(self):
        resp = self.client.get(self._url(), HTTP_RANGE=f"bytes={self.FSIZE + 9999}-")
        self.assertEqual(resp.status_code, 416)
        self.assertIn("bytes", resp.get("Content-Range", "bytes"))

    def test_missing_file_returns_404(self):
        resp = self.client.get("/media/voice/does-not-exist.wav")
        self.assertEqual(resp.status_code, 404)
