from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from modeldata import dpp, sources
from modeldata.models import ModelData
from modeldata.refresh import link_eprel, refresh

# trimmed copies of real answers of 2026-11-30 (endoflife.date is MIT-licensed; EPREL records are public;
# the contact details are made up, to check that they are dropped)
FAIRPHONE = [
    {"cycle": "6", "releaseLabel": "Fairphone 6", "releaseDate": "2025-06-25", "eol": "2033-06-25", "support": True,
     "link": "https://support.fairphone.com/hc/articles/24463093338898"},
    {"cycle": "5", "releaseLabel": "Fairphone 5", "releaseDate": "2023-09-14", "eol": "2031-09-14", "support": True,
     "link": "https://support.fairphone.com/hc/articles/18020671537041-Fairphone-5-FAQ"},
]
SAMSUNG = [{"cycle": "galaxy-a12", "releaseLabel": "Galaxy A12", "releaseDate": "2020-11-24", "eol": "2024-11-01",
            "support": "2022-11-01", "link": "https://doc.samsungmobile.com/SM-A125F/EUX/doc.html"}]
EPREL_FP5 = {"eprelRegistrationNumber": 2378858, "productGroup": "smartphonestablets20231669",
             "supplierOrTrademark": "Fairphone", "modelIdentifier": "Fairphone 5 5G - Model: FP5",
             "energyClass": "B", "repairabilityClass": "A", "repairabilityIndex": 4.37, "minYearsSoftwareUpdates": 8,
             "batteryEnduranceInCycles": 13, "repeatedFreeFallReliabilityClass": "A", "publishedOnDate": [2026, 4, 8],
             "webLinkRepairInstructions": "https://www.fairphone.com/en/2023/11/03/repairing-the-fairphone-5/",
             "webLinkInfoSparePartsAvailability": " https://shop.fairphone.com/spare-parts\t",
             "contactDetails": {"name": "Somebody", "phone": "+00 000"}, "organisation": {"id": 1}}
# ENERGY STAR computers v9 (public domain), a few real rows and only the columns used
ENERGYSTAR_CSV = """ENERGY STAR Unique ID,Brand Name,Model Name,Model Number,Additional Model Information,Type,TEC of Model (kWh),Maximum TEC Requirements (Etec max) (kWh) ,Date Available On Market,Date Certified,Markets
4480297,HP,HP EliteBook 840 14 inch G11 Notebook PC (ENERGY STAR),HSN-I45C-4,,Notebook,16.7,22.6,03/24/2022,07/25/2025,"United States, Switzerland"
4021616,Lenovo,ThinkPad T14 Gen 6,21QG,"ThinkPad T14 Gen 6 CAT4, ThinkPad T14 Gen 6 5G,21QH, 21QC, 21QD",Notebook,15.8,24.8,05/12/2025,05/09/2025,United States
4015671,Lenovo,ThinkPad T14 Gen 6,21QJ,21QK,Notebook,18.5,28.7,04/24/2025,04/15/2025,United States
4586817,Lenovo,ThinkPad T14 Gen 7,21WN,"ThinkPad T14 Gen 7 CAT4, ThinkPad T14 Gen 7 5G,21WQ",Notebook,10.7,23.5,04/15/2026,03/30/2026,United States
"""


class FakeHttp:
    def __init__(self, fail=()):
        self.calls, self.fail = [], fail

    def get_json(self, url, headers=None):
        self.calls.append(url)
        if any(f in url for f in self.fail):
            raise ConnectionError("unreachable")
        return {"https://endoflife.date/api/fairphone.json": FAIRPHONE,
                "https://endoflife.date/api/samsung-mobile.json": SAMSUNG,
                "https://eprel.ec.europa.eu/api/products/smartphonestablets20231669/2378858": EPREL_FP5}.get(url)

    def get_text(self, url):
        self.calls.append(url)
        if any(f in url for f in self.fail):
            raise ConnectionError("unreachable")
        assert url == sources.ENERGYSTAR_CSV
        return ENERGYSTAR_CSV

    def redirect_location(self, url):
        self.calls.append(url)
        if url.endswith("/qr/2378858"):
            return "https://eprel.ec.europa.eu/screen/product/smartphonestablets20231669/2378858"
        return None


class Matching(SimpleTestCase):
    def test_model_key(self):
        self.assertEqual(sources.model_key("Fairphone B.V.", " FP5 "), ("fairphone", "fp5"))
        self.assertEqual(sources.model_key("samsung", "SM-A125F"), ("samsung", "sm-a125f"))
        self.assertEqual(sources.model_key("Samsung Electronics Co., Ltd.", "SM-A125F"), ("samsung", "sm-a125f"))
        self.assertEqual(sources.model_key("HMD Global", "Nokia G21")[0], "nokia")
        self.assertEqual(sources.model_key("Hewlett-Packard", "HP ProBook 450 G2")[0], "hp")
        self.assertEqual(sources.model_key("", "x"), ("", "x"))

    def test_endoflife_cycle(self):
        self.assertEqual(sources.endoflife_cycle(FAIRPHONE, "Fairphone", "FP5")["cycle"], "5")
        self.assertEqual(sources.endoflife_cycle(FAIRPHONE, "Fairphone", "Fairphone 6")["cycle"], "6")
        self.assertEqual(sources.endoflife_cycle(SAMSUNG, "samsung", "SM-A125F/DSN")["cycle"], "galaxy-a12")
        self.assertIsNone(sources.endoflife_cycle(FAIRPHONE, "Fairphone", "FP9"))

    def test_endoflife_data_keeps_dates_only(self):
        d = sources.endoflife_data("fairphone", FAIRPHONE[1])
        self.assertEqual(d["securityEnd"], "2031-09-14")
        self.assertNotIn("supportEnd", d)  # support: true is not a date

    def test_eprel_number(self):
        self.assertEqual(sources.eprel_number("2378858"), "2378858")
        self.assertEqual(sources.eprel_number("https://eprel.ec.europa.eu/qr/2378858"), "2378858")
        self.assertEqual(sources.eprel_number(
            "https://eprel.ec.europa.eu/screen/product/smartphonestablets20231669/2378858"), "2378858")
        self.assertIsNone(sources.eprel_number("FP5"))


class Refresh(TestCase):
    MODELS = [("Fairphone", "FP5"), ("Fairphone B.V.", "fp5"), ("samsung", "SM-A125F"), ("HP", "ProBook 450 G2")]

    def test_endoflife_for_covered_brands_once_per_brand(self):
        http = FakeHttp()
        counts, unidentified = refresh(self.MODELS, http)
        self.assertEqual(http.calls, ["https://endoflife.date/api/fairphone.json", sources.ENERGYSTAR_CSV,
                                      "https://endoflife.date/api/samsung-mobile.json"])
        self.assertEqual(counts["endoflife ok"], 2)  # FP5 counted once
        self.assertEqual(ModelData.for_model("Fairphone", "FP5")["endoflife"]["securityEnd"], "2031-09-14")
        self.assertEqual(ModelData.objects.get(model="sm-a125f", source="endoflife").reference, "samsung-mobile#galaxy-a12")
        self.assertEqual(unidentified, [("HP", "ProBook 450 G2")])  # no source covers it yet

    def test_only_stale_or_failed_entries_are_fetched_again(self):
        refresh(self.MODELS, FakeHttp())
        http = FakeHttp()
        counts, _ = refresh(self.MODELS, http)
        self.assertEqual(http.calls, [])
        self.assertEqual(counts["fresh"], 2 + 3)  # endoflife: 2 models; ENERGY STAR: 3 models
        later = timezone.now() + timedelta(days=31)
        http = FakeHttp()
        refresh(self.MODELS, http, now=later)
        self.assertEqual(len(http.calls), 3)

    def test_errors_are_recorded_and_retried(self):
        http = FakeHttp(fail=("fairphone",))
        refresh([("Fairphone", "FP5"), ("Fairphone", "FP6")], http)
        self.assertEqual(http.calls, ["https://endoflife.date/api/fairphone.json",  # not once per model
                                      sources.ENERGYSTAR_CSV])
        row = ModelData.objects.get(model="fp5", source="endoflife")
        self.assertEqual(row.status, ModelData.Status.ERROR)
        self.assertIn("unreachable", row.error)
        refresh([("Fairphone", "FP5")], FakeHttp())
        row.refresh_from_db()
        self.assertEqual(row.status, ModelData.Status.OK)

    def test_eprel_linked_by_number_without_contact_details(self):
        row, status = link_eprel("Fairphone", "FP5", "2378858", FakeHttp())
        self.assertEqual(status, ModelData.Status.OK)
        self.assertEqual(row.data["repairabilityClass"], "A")
        self.assertNotIn("contactDetails", row.data)
        self.assertNotIn("organisation", row.data)
        self.assertEqual(set(ModelData.for_model("Fairphone", "FP5")), {"eprel"})
        # refreshed later like the others
        http = FakeHttp()
        refresh([("Fairphone", "FP5")], http, now=timezone.now() + timedelta(days=31))
        self.assertIn("https://eprel.ec.europa.eu/qr/2378858", http.calls)

    def test_unknown_eprel_number_is_not_found(self):
        row, status = link_eprel("Fairphone", "FP5", "1", FakeHttp())
        self.assertEqual(status, ModelData.Status.NOT_FOUND)


class Command(TestCase):
    def test_link_eprel_and_refresh_one_model(self):
        out = StringIO()
        with mock.patch("modeldata.management.commands.refresh_model_data.sources.Http", FakeHttp):
            call_command("refresh_model_data", "--model", "Fairphone", "FP5",
                         "--eprel", "https://eprel.ec.europa.eu/qr/2378858", stdout=out)
        self.assertIn("EPREL 2378858 -> fairphone fp5: Found", out.getvalue())
        self.assertEqual(set(ModelData.for_model("Fairphone", "FP5")), {"eprel", "endoflife"})


class EnergyStar(SimpleTestCase):
    def setUp(self):
        self.rows = sources.energystar_rows(FakeHttp())

    def test_match_by_name_ignoring_screen_size_and_marketing_words(self):
        m = sources.energystar_match(self.rows, "HP", "HP EliteBook 840 14 inch G11 Notebook PC")
        self.assertEqual(m["id"], "4480297")
        d = sources.energystar_data(m)
        self.assertEqual((d["tecKwh"], d["tecMaxKwh"], d["marketDate"]), (16.7, 22.6, "2022-03-24"))
        self.assertEqual(d["url"], "https://www.energystar.gov/productfinder/product/certified-computers/details/4480297")

    def test_strict(self):
        self.assertIsNone(sources.energystar_match(self.rows, "HP", "HP EliteBook 840 G10"))  # another generation
        self.assertIsNone(sources.energystar_match(self.rows, "HP", "HP ProBook 450 G2"))  # not certified under v9
        # two certifications share the name (different configurations): ambiguous, so none
        self.assertIsNone(sources.energystar_match(self.rows, "LENOVO", "ThinkPad T14 Gen 6"))
        self.assertEqual(sources.energystar_match(self.rows, "LENOVO", "ThinkPad T14 Gen 7")["id"], "4586817")

    def test_lenovo_machine_type_resolves_the_configuration(self):
        self.assertEqual(sources.energystar_match(self.rows, "LENOVO", "21QJS0AB00")["id"], "4015671")
        self.assertEqual(sources.energystar_match(self.rows, "LENOVO", "21QHCTO1WW ThinkPad T14 Gen 6")["id"], "4021616")

    def test_not_for_phones(self):
        self.assertIsNone(sources.energystar_match(self.rows, "Fairphone", "FP5"))


class PassportData(TestCase):
    def test_nothing_known_changes_nothing(self):
        subject = {"characteristics": {"model": "X"}}
        self.assertEqual(dpp.enrich(subject, "Nobody", "X"), [])
        self.assertEqual(subject, {"characteristics": {"model": "X"}})

    def test_eprel_and_endoflife_in_standard_fields(self):
        link_eprel("Fairphone", "FP5", "2378858", FakeHttp())
        refresh([("Fairphone", "FP5")], FakeHttp())
        subject = {"characteristics": {"model": "FP5"},
                   "relatedDocument": [{"linkURL": "https://www.fairphone.com/en/2023/11/03/repairing-the-fairphone-5/",
                                        "linkName": "Device Repair Guide"}]}
        self.assertEqual(dpp.enrich(subject, "Fairphone", "FP5"), ["endoflife", "eprel"])
        claims = {c["name"]: c for c in subject["performanceClaim"]}
        self.assertEqual(set(claims), {"EU energy efficiency class", "EU repairability class",
                                       "Battery endurance in cycles (EU label)",
                                       "Repeated free fall reliability class (EU label)",
                                       "Minimum years of operating system updates"})
        rep = claims["EU repairability class"]
        self.assertEqual(rep["claimedPerformance"][0]["score"]["code"], "A")
        self.assertEqual(rep["claimedPerformance"][0]["measure"]["value"], 4.37)
        self.assertEqual(rep["referenceRegulation"][0]["id"], "http://data.europa.eu/eli/reg_del/2023/1669/oj")
        self.assertEqual(rep["evidence"][0]["linkURL"],
                         "https://eprel.ec.europa.eu/screen/product/smartphonestablets20231669/2378858")
        self.assertEqual(rep["claimDate"], "2026-04-08")
        self.assertEqual(claims["Battery endurance in cycles (EU label)"]["claimedPerformance"][0]["measure"]["value"], 1300)
        urls = [d["linkURL"] for d in subject["relatedDocument"]]
        self.assertEqual(urls.count("https://www.fairphone.com/en/2023/11/03/repairing-the-fairphone-5/"), 1)
        self.assertIn("https://shop.fairphone.com/spare-parts", urls)  # spaces and tab trimmed
        self.assertIn("https://endoflife.date/fairphone", urls)
        self.assertEqual(subject["characteristics"]["securityUpdatesUntil"], "2031-09-14")
        self.assertNotIn("contactDetails", str(subject))

    def test_energystar_claim(self):
        refresh([("HP", "HP EliteBook 840 14 inch G11 Notebook PC")], FakeHttp())
        subject = {"characteristics": {}}
        self.assertEqual(dpp.enrich(subject, "HP", "HP EliteBook 840 14 inch G11 Notebook PC"), ["energystar"])
        (claim,) = subject["performanceClaim"]
        self.assertEqual(claim["claimedPerformance"][0]["measure"], {"value": 16.7, "unit": "KWH"})
        self.assertIn("22.6 kWh", claim["referenceCriteria"][0]["name"])
        self.assertEqual(claim["referenceStandard"][0]["name"], "ENERGY STAR Computers Version 9.0")
        self.assertNotIn("securityUpdatesUntil", subject["characteristics"])
