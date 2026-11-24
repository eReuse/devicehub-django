import io
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from evidence.forms import PhotoForm
from evidence.image_processing import Build, photo_bundle_hash
from evidence.models import Evidence, SystemProperty
from user.models import Institution, User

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
