import io
import os
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image, features

from evidence.forms import PhotoForm
from evidence.image_processing import Build, photo_bundle_hash
from evidence.models import Evidence, SystemProperty
from user.models import Institution, User
from utils.photo_evidence import get_photos_dir

NO_OCR = {"ocr_text": None, "ocr_error": None, "barcodes": [], "barcode_error": None}


def png(color, name="photo.png"):
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


def evidence_with(doc):
    """An Evidence around a document, without reading the index."""
    evidence = Evidence.__new__(Evidence)
    evidence.doc = doc
    return evidence


class PhotoBundleHashTests(TestCase):
    def test_one_photo_keeps_its_own_hash(self):
        self.assertEqual(photo_bundle_hash([{"hash": "abc"}]), "abc")

    def test_several_photos_hash_does_not_depend_on_order(self):
        a = photo_bundle_hash([{"hash": "abc"}, {"hash": "def"}])
        b = photo_bundle_hash([{"hash": "def"}, {"hash": "abc"}])

        self.assertEqual(a, b)
        self.assertNotIn(a, ("abc", "def"))

    def test_build_reads_new_and_legacy_documents(self):
        new = Build.__new__(Build)
        new.json = {"photos": [{"hash": "abc"}, {"hash": "def"}]}
        new.get_details()
        legacy = Build.__new__(Build)
        legacy.json = {"photo": {"hash": "abc"}}
        legacy.get_details()

        self.assertEqual(new.hash, photo_bundle_hash([{"hash": "abc"}, {"hash": "def"}]))
        self.assertEqual(legacy.hash, "abc")
        self.assertEqual(new.type, "Image")


class EvidencePhotosTests(TestCase):
    def test_collection_is_returned_as_is(self):
        photos = [{"name": "a.png"}, {"name": "b.png"}]

        self.assertEqual(evidence_with({"type": "photo25", "photos": photos}).get_photos(), photos)

    def test_legacy_photo_looks_like_a_one_item_collection(self):
        doc = {
            "type": "photo25",
            "photo": {"name": "a.png", "hash": "abc"},
            "data": {"ocr": {"text": "SN 123"}, "barcodes": ["123"]},
        }

        photos = evidence_with(doc).get_photos()

        self.assertEqual(len(photos), 1)
        self.assertEqual(photos[0]["name"], "a.png")
        self.assertEqual(photos[0]["ocr"], {"text": "SN 123"})
        self.assertEqual(photos[0]["barcodes"], ["123"])

    def test_no_photo_means_empty_list(self):
        self.assertEqual(evidence_with({"type": "photo25"}).get_photos(), [])


@patch("evidence.image_processing.process_image", return_value=NO_OCR)
class PhotoUploadTests(TestCase):
    def setUp(self):
        # Photos and the search index go to a fresh directory per test, so a
        # photo saved by one test does not count as "already exists" in another.
        self.evidences_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.evidences_dir)
        settings_override = override_settings(EVIDENCES_DIR=self.evidences_dir)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self.institution = Institution.objects.create(name="PhotoTest")
        self.user = User.objects.create_user("p@example.org", self.institution, "1234")

    def form(self, files):
        return PhotoForm(data={}, files={"photo_file": files}, user=self.user)

    def test_several_photos_make_one_evidence(self, _ocr):
        form = self.form([png("red", "a.png"), png("blue", "b.png")])
        self.assertTrue(form.is_valid(), form.errors)

        doc = form.save()

        self.assertEqual(len(doc["photos"]), 2)
        self.assertEqual(doc["data"]["photo_count"], 2)
        prop = SystemProperty.objects.get(uuid=doc["uuid"])
        self.assertEqual(prop.value, "photo25:" + doc["photo_hash"])

    def test_the_same_photo_twice_is_rejected(self, _ocr):
        form = self.form([png("red", "a.png"), png("red", "b.png")])

        self.assertFalse(form.is_valid())

    def test_more_than_ten_photos_is_rejected(self, _ocr):
        colors = [(i * 20, 0, 0) for i in range(11)]
        form = self.form([png(c, f"{i}.png") for i, c in enumerate(colors)])

        self.assertFalse(form.is_valid())

    def test_no_photo_is_rejected(self, _ocr):
        self.assertFalse(self.form([]).is_valid())

    def test_each_photo_is_served_by_index(self, _ocr):
        form = self.form([png("red", "a.png"), png("blue", "b.png")])
        self.assertTrue(form.is_valid(), form.errors)
        doc = form.save()
        self.client.force_login(self.user)
        base = f"/evidence/{doc['uuid']}/photo"

        self.assertEqual(self.client.get(base).status_code, 200)
        self.assertEqual(self.client.get(base + "/1").status_code, 200)
        self.assertEqual(self.client.get(base + "/2").status_code, 404)

    def _large_jpeg(self, size=(2400, 1800), name="camera.jpg"):
        im = Image.effect_noise(size, 60).convert("RGB")
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=95)
        return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")

    def test_uploaded_photo_is_resized_and_compressed_as_webp(self, _ocr):
        upload = self._large_jpeg()
        form = self.form([upload])
        self.assertTrue(form.is_valid(), form.errors)
        doc = form.save()
        photo = doc["photos"][0]

        self.assertEqual(photo["extension"], ".webp")
        self.assertEqual(photo["mime_type"], "image/webp")
        self.assertEqual(photo["original_size"], upload.size)
        self.assertLess(photo["size"], upload.size)

        stored_path = os.path.join(get_photos_dir(self.institution.name), photo["name"])
        with Image.open(stored_path) as stored:
            self.assertLessEqual(max(stored.size), 1600)

        self.client.force_login(self.user)
        resp = self.client.get(f"/evidence/{doc['uuid']}/photo")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "image/webp")

    def test_avif_format_setting_stores_avif(self, _ocr):
        if not features.check("avif"):
            self.skipTest("Pillow build lacks AVIF support")
        with override_settings(PHOTO_COMPRESSION_FORMAT="avif", PHOTO_COMPRESSION_QUALITY=55):
            form = self.form([self._large_jpeg((1800, 1200))])
            self.assertTrue(form.is_valid(), form.errors)
            doc = form.save()

        photo = doc["photos"][0]
        self.assertEqual(photo["extension"], ".avif")
        self.assertEqual(photo["mime_type"], "image/avif")
        self.client.force_login(self.user)
        resp = self.client.get(f"/evidence/{doc['uuid']}/photo")
        self.assertEqual(resp["Content-Type"], "image/avif")

    def test_original_format_setting_keeps_upload_untouched(self, _ocr):
        upload = png("green", "raw.png")
        with override_settings(PHOTO_COMPRESSION_FORMAT="original"):
            form = self.form([upload])
            self.assertTrue(form.is_valid(), form.errors)
            doc = form.save()

        photo = doc["photos"][0]
        self.assertEqual(photo["extension"], ".png")
        self.assertEqual(photo["mime_type"], "image/png")
        self.assertEqual(photo["size"], upload.size)

    def test_ocr_runs_on_original_upload_before_compression(self, mock_ocr):
        seen_sizes = []

        def inspect_size(path):
            with Image.open(path) as im:
                seen_sizes.append(im.size)
            return NO_OCR

        mock_ocr.side_effect = inspect_size
        form = self.form([self._large_jpeg((2400, 1800))])
        self.assertTrue(form.is_valid(), form.errors)
        doc = form.save()

        self.assertEqual(seen_sizes, [(2400, 1800)])
        stored_path = os.path.join(get_photos_dir(self.institution.name), doc["photos"][0]["name"])
        with Image.open(stored_path) as stored:
            self.assertEqual(stored.size, (1600, 1200))

    def test_duplicate_upload_is_rejected_after_compression(self, _ocr):
        first = png("red", "a.png")
        form1 = self.form([first])
        self.assertTrue(form1.is_valid(), form1.errors)
        form1.save()

        form2 = self.form([png("red", "a.png")])
        self.assertFalse(form2.is_valid())
