import copy
from types import SimpleNamespace

from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.utils import translation

from evidence.dpp_presentation import (ROLES, as_value, belongs_to_issuer, build_presentation,
                                       negotiated_json_type, qr_svg)

PROFILE = "https://docs.ereuse.org/dpp/ict/0.1"


def ict_credential(**subject):
    s = {
        "type": ["Product"], "id": "did:web:example.org:device:1", "name": "Example Phone (refurbished)",
        "idGranularity": "item", "modelNumber": "EX-1",
        "producedAtFacility": {"type": ["Facility"], "id": "did:web:refurbisher.example.org", "name": "Refurbisher"},
        "countryOfProduction": {"countryCode": "ES"},
        "relatedParty": [{"role": "manufacturer", "party": {"id": "https://example.org/brand", "name": "Example"}},
                         {"role": "remanufacturer", "party": {"id": "did:web:refurbisher.example.org", "name": "Refurbisher"}}],
        "relatedDocument": [{"linkURL": "https://example.org/repair", "linkName": "Repair guide"},
                            {"linkURL": "https://example.org/model", "linkName": "Model passport",
                             "linkType": "https://test.uncefact.org/vocabulary/linkTypes/dpp"}],
        "characteristics": {
            "@context": PROFILE + "/context.jsonld", "profile": PROFILE, "deviceClass": "smartphone", "accessLevel": "public",
            "identification": {"manufacturer": "Example", "modelName": "Phone 1", "gtin": ["01234567890128"],
                               "dmi": {"systemManufacturer": "Example Inc."}},
            "hardware": {"soc": "SoC-1", "ramMB": 8192, "storage": [{"capacityGB": 256, "technology": "UFS"}],
                         "battery": {"ratedCapacityMAh": 4000, "userReplaceable": True}},
            "software": {"osFamily": "android", "osVersion": "15",
                         "declaredSupport": {"minYearsUpdates": 8, "committedEndDate": "2034-02"}},
            "repairability": {"euRepairabilityClass": "A", "repairInstructionsUrl": "https://example.org/repair-guide", "scores": {"fasteners": 4.5, "spareParts": "DISPLAY_BATTERY"}},
            "lifecycle": {"state": "S6", "stateAsOf": "2026-11-29",
                          "events": [{"event": "E12", "date": "2026-11-29", "contributorRole": "refurbisher"},
                                     {"event": "E11", "date": "2026-11-20", "contributorRole": "refurbisher"}]},
            "refurbishment": {"date": "2026-11-29", "batteryHealthPct": 91, "cosmeticGrade": "B", "warrantyMonths": 12,
                              "storageCondition": {"healthy": True, "powerOnHours": 1234},
                              "dataSanitization": {"performed": True, "date": "2026-11-20", "methodType": "clear",
                                                   "methodUsed": "overwrite", "mediaCount": 1},
                              "itemNumberHint": "••••3456"},
            "provenance": [{"path": "/hardware", "evidence": "observed", "source": "diagnostics",
                            "contributorRole": "refurbisher", "assuranceLevel": "selfDeclaration"},
                           {"path": "/repairability", "evidence": "declared", "source": "EPREL 1",
                            "contributorRole": "manufacturer", "assuranceLevel": "selfDeclaration"}],
        },
        "performanceClaim": [{
            "type": ["Claim"], "id": "urn:uuid:1", "name": "EU energy class", "claimDate": "2026-04-08",
            "referenceRegulation": [{"id": "http://data.europa.eu/eli/reg_del/2023/1669/oj", "name": "Regulation (EU) 2023/1669"}],
            "referenceCriteria": [{"id": "http://data.europa.eu/eli/reg_del/2023/1669/oj#anx_II", "name": "Energy classes"}],
            "claimedPerformance": [{"metric": {"name": "EU energy efficiency class"}, "score": {"code": "B"}},
                                   {"metric": {"name": "OS update years"}, "measure": {"value": 8, "unit": "ANN"}}],
            "evidence": [{"linkURL": "https://eprel.ec.europa.eu/screen/product/x/1", "linkName": "EPREL 1"}],
            "conformityTopic": [{"name": "Energy efficiency"}]}],
    }
    s.update(subject)
    return {"@context": ["https://www.w3.org/ns/credentials/v2"], "type": ["DigitalProductPassport", "VerifiableCredential"],
            "id": "urn:uuid:vc", "issuer": {"id": "did:web:refurbisher.example.org", "name": "Refurbisher"},
            "validFrom": "2026-11-29T00:00:00Z", "credentialSubject": s,
            "proof": {"type": "Ed25519Signature2018", "verificationMethod": "did:web:refurbisher.example.org#k", "jws": "x"}}


def texts(v):
    """All text of a normalised value, flattened."""
    if v["kind"] == "text":
        return [str(v["text"])]
    if v["kind"] == "link":
        return [str(v["text"]), v["url"]]
    if v["kind"] == "list":
        return [t for x in v["items"] for t in texts(x)]
    return [t for r in v["rows"] for t in [str(r["label"])] + texts(r["value"])]


def rows_by_label(view):
    return {str(r["label"]): " ".join(texts(r["value"])) for s in view["sections"] for r in s["rows"]}


class IctProfilePresentation(SimpleTestCase):
    def setUp(self):
        self.view = build_presentation(ict_credential())

    def test_summary_for_consumers(self):
        s = {str(i["label"]): str(i["value"]) for i in self.view["summary"]}
        self.assertEqual(s["Status"], "Available for reuse")
        self.assertEqual(s["Battery health"], "91 %")
        self.assertEqual(s["Data erasure"], "Done")
        self.assertEqual(s["Software updates until"], "2034-02")
        self.assertEqual(s["EU repairability class"], "A")

    def test_sections_are_readable_and_never_python_repr(self):
        r = rows_by_label(self.view)
        self.assertEqual(r["Memory (RAM)"], "8 GB")
        self.assertEqual(r["Storage"], "256 GB UFS")
        self.assertEqual(r["Operating system"], "Android 15")
        self.assertEqual(r["Data erasure"], "Done on 2026-11-20 · clear · overwrite · 1 storage medium")
        self.assertIn("Fasteners", r["Repairability index parameters"])
        self.assertIn("Example Inc.", r["Dmi"])
        everything = " ".join(r.values())
        self.assertNotIn("{'", everything)
        self.assertNotIn("@context", everything)

    def test_sources_attached_to_rows(self):
        rows = {str(r["label"]): r for s in self.view["sections"] for r in s["rows"]}
        self.assertEqual(rows["System on chip"]["source"]["kind"], "observed")
        self.assertEqual(rows["EU repairability class"]["source"]["kind"], "declared")
        self.assertIn("EPREL 1", rows["EU repairability class"]["source"]["title"])
        self.assertEqual(len(self.view["sources"]), 2)

    def test_public_version_shows_only_the_serial_hint(self):
        ids = {str(r["label"]): texts(r["value"]) for r in self.view["identifiers"]}
        self.assertEqual(ids["Serial number (last characters)"], ["••••3456"])
        self.assertNotIn("Serial number", ids)
        restricted = build_presentation(ict_credential(itemNumber="ZZTEST123456"))
        ids = {str(r["label"]): texts(r["value"]) for r in restricted["identifiers"]}
        self.assertEqual(ids["Serial number"], ["ZZTEST123456"])

    def test_claims_show_scores_units_references_and_evidence(self):
        c = self.view["claims"][0]
        self.assertEqual([v["value"] for v in c["values"]], ["B", "8 years"])
        self.assertEqual(c["references"][0]["url"], "http://data.europa.eu/eli/reg_del/2023/1669/oj")
        self.assertEqual(c["evidence"][0]["text"], "EPREL 1")
        self.assertEqual(c["topics"], ["Energy efficiency"])

    def test_lifecycle_and_origin_of_a_refurbished_item(self):
        self.assertEqual([e["code"] for e in self.view["events"]], ["E11", "E12"])
        self.assertEqual(str(self.view["origin"]["facility_label"]), "Refurbished at")
        self.assertEqual([str(p["role"]) for p in self.view["parties"]], ["Manufacturer", "Remanufacturer or refurbisher"])
        self.assertTrue(self.view["documents"][0]["primary"])  # the model passport first

    def test_model_passport_hides_unknown_facility(self):
        vc = ict_credential(idGranularity="model",
                            producedAtFacility={"type": ["Facility"], "id": "urn:ereuse:facility:unknown", "name": "?"},
                            countryOfProduction={"countryCode": "XX"})
        for k in ("lifecycle", "refurbishment"):
            vc["credentialSubject"]["characteristics"].pop(k)
        view = build_presentation(vc)
        self.assertIsNone(view["origin"]["facility"])
        self.assertIsNone(view["origin"]["country"])
        self.assertEqual(str(view["origin"]["facility_label"]), "Produced at")


    def test_refurbisher_named_in_refurbishment_and_linked_to_its_facility_record(self):
        dfr = "https://devicehub.example.org/evidence/credential/dfr-1/"
        view = build_presentation(ict_credential(), {"did:web:refurbisher.example.org": dfr})
        rows = {str(r["label"]): r["value"] for s in view["sections"] for r in s["rows"]}
        self.assertEqual(rows["Refurbished by"], {"kind": "link", "url": dfr, "text": "Refurbisher"})
        self.assertEqual(view["origin"]["facility_url"], dfr)
        self.assertEqual([p["url"] for p in view["parties"]], ["https://example.org/brand", dfr])
        # without a known record the name is still shown, unlinked
        rows = rows_by_label(self.view)
        self.assertEqual(rows["Refurbished by"], "Refurbisher")
        self.assertIsNone(self.view["origin"]["facility_url"])

    def test_facility_record_from_the_credential_itself(self):
        # DeviceHub uses the public page of the institution's latest DFR as the facility id
        page = "https://devicehub.example.org/evidence/credential/dfr-2/"
        vc = ict_credential(producedAtFacility={"type": ["Facility"], "id": page, "name": "Refurbisher"})
        self.assertEqual(build_presentation(vc)["origin"]["facility_url"], page)
        # or a related document of link type dfr
        vc = ict_credential()
        vc["credentialSubject"]["relatedDocument"].append(
            {"linkURL": "https://r.example.org/dfr", "linkName": "Facility record",
             "linkType": "https://test.uncefact.org/vocabulary/linkTypes/dfr"})
        self.assertEqual(build_presentation(vc)["origin"]["facility_url"], "https://r.example.org/dfr")


class FieldHelp(SimpleTestCase):
    def test_field_names_explain_meaning_and_source(self):
        rows = {str(r["label"]): r for s in build_presentation(ict_credential())["sections"] for r in s["rows"]}
        self.assertEqual(rows["Battery health"]["help"], "Battery capacity left compared with when it was new.")
        # the field name explains the field only; the value's source goes in the badge
        self.assertNotIn("Source", rows["System on chip"]["help"])
        self.assertEqual(rows["System on chip"]["source"]["title"],
                         "Value observed on the device by a refurbisher. Source: diagnostics. "
                         "Contributed by: Refurbisher (self-declaration).")
        self.assertIn("declared by the manufacturer", rows["EU repairability class"]["source"]["title"])
        self.assertIn("Source: EPREL 1.", rows["EU repairability class"]["source"]["title"])

    def test_processor_component_is_not_the_processor_role(self):
        vc = ict_credential(characteristics={"cpu_model": "Intel Core i5"})
        with translation.override("es"):
            rows = rows_by_label(build_presentation(vc))
            self.assertIn("Procesador", rows)
            self.assertEqual(str(ROLES["processor"]), "Transformador")

    def test_help_follows_the_language(self):
        with translation.override("ca"):
            rows = {r["path"]: r for s in build_presentation(ict_credential())["sections"] for r in s["rows"]}
        self.assertEqual(rows["/refurbishment/batteryHealthPct"]["help"], "Capacitat que conserva la bateria respecte a quan era nova.")
        self.assertNotIn("Font", rows["/hardware/soc"]["help"])
        self.assertIn("Font: diagnostics.", rows["/hardware/soc"]["source"]["title"])
        self.assertIn("Aportat per: Recondicionador", rows["/hardware/soc"]["source"]["title"])


class LegacyCharacteristics(SimpleTestCase):
    def test_serial_number_hint_of_the_current_builder(self):
        vc = ict_credential(characteristics={"chassis": "Laptop", "itemNumberHint": "••••3456"})
        view = build_presentation(vc)
        ids = {str(x["label"]): x["value"] for x in view["identifiers"]}
        self.assertEqual(ids["Serial number (last characters)"]["text"], "••••3456")
        self.assertNotIn("Item number hint", " ".join(rows_by_label(view)))  # not repeated among characteristics

    def test_flat_keys_of_the_current_builder(self):
        vc = ict_credential(characteristics={"chassis": "Laptop", "ram_total": 8192, "serial": "ZZTEST123456",
                                             "warrantyPromise": {"durationMonths": 12}, "itemCondition": "GradeB",
                                             "securityUpdatesUntil": "2031-09-14", "itemNumberHint": "••••3456",
                                             "nested": {"a": 1, "b": [{"c": "d"}]}},
                            itemNumber="ZZTEST123456")
        view = build_presentation(vc)
        self.assertFalse(view["is_ict"])
        r = rows_by_label(view)
        self.assertEqual(r["Memory (RAM)"], "8 GB")
        self.assertEqual(r["Warranty"], "12 months")
        self.assertEqual(r["Condition"], "Grade B (Good)")
        self.assertEqual(r["Security updates until (community data)"], "2031-09-14")  # from modeldata
        ids = {str(x["label"]): x["value"] for x in view["identifiers"]}
        self.assertEqual(ids["Serial number"]["text"], "ZZTEST123456")  # itemNumber, in credentials issued before
        self.assertNotIn("Serial", " ".join(r))  # shown once, among the identifiers
        self.assertNotIn("{'", " ".join(r.values()))


class Rendering(SimpleTestCase):
    def test_template_renders_ict_and_legacy_credentials(self):
        for vc in (ict_credential(), ict_credential(characteristics={"chassis": "Laptop"})):
            html = render_to_string("dpp_credential.html", {"credential": vc, "dpp": build_presentation(vc),
                                                            "page_url": "https://example.org/evidence/credential/1/",
                                                            "qr_svg": None, "verification_url": None})
            self.assertIn("Digital Passport", html)
            self.assertNotIn("{&#x27;", html)
            self.assertIn('rel="alternate" type="application/ld+json"', html)
            # same assets as the rest of DeviceHub, but no application bar: it is a public document
            self.assertIn("/static/css/dashboard.css", html)
            self.assertNotIn("navbar", html)

    def test_issuer_view_adds_back_link_and_serial(self):
        vc = ict_credential()
        ctx = {"credential": vc, "dpp": build_presentation(vc), "verification_url": None}
        public = render_to_string("dpp_credential.html", ctx)
        self.assertNotIn("Back to device", public)
        self.assertNotIn("ZZTEST123456", public)
        html = render_to_string("dpp_credential.html", ctx | {"issuer_view": {
            "device_url": "/product/custom_id:abc123/", "serial": "ZZTEST123456"}})
        self.assertIn('href="/product/custom_id:abc123/"', html)
        self.assertIn("Back to device", html)
        self.assertIn('data-copy="ZZTEST123456"', html)
        self.assertIn("Only visible to your organisation", html)
        hinted = ict_credential(characteristics={"chassis": "Laptop", "itemNumberHint": "••••3456"})
        ctx = {"credential": hinted, "dpp": build_presentation(hinted), "verification_url": None}
        self.assertIn("••••3456", render_to_string("dpp_credential.html", ctx))
        self.assertNotIn("••••3456", render_to_string("dpp_credential.html", ctx | {"issuer_view": {
            "device_url": "/product/x/", "serial": "ZZTEST123456"}}))  # not repeated under the full number
        self.assertRegex(html, r'class="info-row row mb-2 no-print">\s*<div[^>]*>[^\n]*Serial number')

    @override_settings(ROOT_URLCONF="django.conf.urls.i18n",
                       LANGUAGES=[("es", "español"), ("en", "english"), ("ca", "català")])
    def test_language_picker_in_the_footer(self):
        vc = ict_credential()
        html = render_to_string("dpp_credential.html", {"credential": vc, "dpp": build_presentation(vc), "verification_url": None})
        for code in ("es", "en", "ca"):
            self.assertIn(f'name="language" value="{code}"', html)

    def test_url_values_link_the_field_name(self):
        vc = ict_credential()
        html = render_to_string("dpp_credential.html", {"credential": vc, "dpp": build_presentation(vc), "verification_url": None})
        self.assertIn('href="https://example.org/repair-guide"', html)
        self.assertRegex(html, r'href="https://example.org/repair-guide"[^>]*>Repair instructions</a>')
        self.assertIn('data-copy="https://example.org/repair-guide"', html)
        self.assertNotIn(">https://example.org/repair-guide<", html)  # the URL itself is not printed as the value
        self.assertIn('title="Organisation that issued and signed this credential."', html)

    def test_catalan_labels(self):
        vc = ict_credential()
        with translation.override("ca"):
            html = render_to_string("dpp_credential.html", {"credential": vc, "dpp": build_presentation(vc),
                                                            "verification_url": None})
        self.assertIn("Salut de la bateria", html)
        self.assertIn("Disponible per a la reutilització", html)
        self.assertIn("Passaport digital", html)
        self.assertIn('<html lang="ca"', html)

    def test_spanish_labels(self):
        vc = ict_credential()
        with translation.override("es"):
            html = render_to_string("dpp_credential.html", {"credential": vc, "dpp": build_presentation(vc),
                                                            "verification_url": None})
        self.assertIn("Salud de la batería", html)
        self.assertIn("Disponible para reutilización", html)
        self.assertIn('<html lang="es"', html)
        self.assertIn(">Emisor</h2>", html)

    def test_value_normalisation(self):
        self.assertEqual(as_value({"url": "https://x"})["kind"], "link")
        self.assertEqual(as_value([1, 2])["kind"], "list")
        self.assertEqual(as_value({"rows": []})["kind"], "rows")


@override_settings(LANGUAGE_CODE="en-us", LANGUAGES=[("es", "español"), ("en", "english"), ("ca", "català")])
class LanguageFromBrowser(SimpleTestCase):
    """DeviceHub's LocaleMiddleware picks the page language from Accept-Language among es, en and ca."""
    def lang(self, accept):
        return translation.get_language_from_request(RequestFactory().get("/", HTTP_ACCEPT_LANGUAGE=accept))

    def test_preferred_supported_language(self):
        self.assertEqual(self.lang("ca-ES,ca;q=0.9,es;q=0.8,en;q=0.5"), "ca")
        self.assertEqual(self.lang("es-ES,es;q=0.9"), "es")
        self.assertEqual(self.lang("fr-FR,fr;q=0.9,es;q=0.6,en;q=0.4"), "es")
        self.assertEqual(self.lang("de-DE"), "en")  # LANGUAGE_CODE en-us falls back to the supported "en"


class Categories(SimpleTestCase):
    PHONE = {"code": "4722", "schemeId": "https://unstats.un.org/unsd/classifications/Econ/cpc/",
             "schemeName": "UN Central Product Classification (CPC)",
             "name": "Telephone sets and other apparatus for the transmission or reception of voice, images or other data"}

    def test_short_label_and_official_name_as_tooltip(self):
        vc = ict_credential(productCategory=[self.PHONE, {"code": "X1", "name": "Something else"}])
        cats = build_presentation(vc)["categories"]
        self.assertEqual(str(cats[0]["label"]), "Phones and similar devices")
        self.assertIn("4722: Telephone sets and other apparatus", cats[0]["title"])
        self.assertEqual(cats[1]["label"], "Something else")  # unknown code: the name as given
        html = render_to_string("dpp_credential.html", {"credential": vc, "dpp": build_presentation(vc), "verification_url": None})
        self.assertNotIn(">\n                        Telephone sets", html)
        with translation.override("es"):
            self.assertEqual(str(build_presentation(vc)["categories"][0]["label"]), "Teléfonos y similares")


class Succession(SimpleTestCase):
    PREVIOUS = {"linkURL": "https://dh.example.org/evidence/credential/1/", "linkName": "Previous passport (2026-05-03)",
                "linkType": "https://test.uncefact.org/vocabulary/linkTypes/dpp"}

    def test_link_to_the_superseded_passport(self):
        vc = ict_credential(relatedDocument=[{"linkURL": "https://example.org/repair", "linkName": "Repair guide"},
                                             self.PREVIOUS])
        view = build_presentation(vc)
        self.assertEqual(view["previous_passport"], {"url": self.PREVIOUS["linkURL"], "date": "2026-05-03"})
        doc = next(d for d in view["documents"] if d["url"] == self.PREVIOUS["linkURL"])
        self.assertFalse(doc["primary"])  # not taken for the model passport
        self.assertEqual(str(doc["text"]), "Previous passport (2026-05-03)")
        html = render_to_string("dpp_credential.html", {"credential": vc, "dpp": view, "verification_url": None})
        self.assertIn("Supersedes the passport issued on 2026-05-03.", html)
        with translation.override("es"):
            html = render_to_string("dpp_credential.html", {"credential": vc, "dpp": build_presentation(vc),
                                                            "verification_url": None})
            self.assertIn("Sustituye al pasaporte emitido el 2026-05-03.", html)

    def test_notice_on_a_superseded_passport(self):
        from datetime import datetime, timezone
        vc = ict_credential()
        ctx = {"credential": vc, "dpp": build_presentation(vc), "verification_url": None}
        self.assertNotIn("supersedes this one", render_to_string("dpp_credential.html", ctx))
        html = render_to_string("dpp_credential.html", ctx | {"newer_passport": {
            "url": "/evidence/credential/2/", "date": datetime(2026, 11, 30, 12, tzinfo=timezone.utc)}})
        self.assertIn("A newer passport of this unit was issued on 2026-11-30, and it supersedes this one.", html)
        self.assertIn('href="/evidence/credential/2/"', html)


class IssuerOnly(SimpleTestCase):
    def test_only_signed_in_users_of_the_issuing_institution(self):
        member = SimpleNamespace(is_authenticated=True, institution_id=7)
        self.assertTrue(belongs_to_issuer(member, 7))
        self.assertFalse(belongs_to_issuer(member, 8))  # another institution
        self.assertFalse(belongs_to_issuer(SimpleNamespace(is_authenticated=False, institution_id=7), 7))
        self.assertFalse(belongs_to_issuer(SimpleNamespace(is_authenticated=False), 7))  # AnonymousUser
        self.assertFalse(belongs_to_issuer(SimpleNamespace(is_authenticated=True, institution_id=None), None))


class ContentNegotiation(SimpleTestCase):
    def test_json_only_when_preferred_over_html(self):
        self.assertEqual(negotiated_json_type("application/ld+json"), "application/ld+json")
        self.assertEqual(negotiated_json_type('application/ld+json;profile="https://www.w3.org/ns/json-ld#expanded"'),
                         "application/ld+json")
        self.assertEqual(negotiated_json_type("application/vc, application/json;q=0.5"), "application/vc")
        browser = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        self.assertIsNone(negotiated_json_type(browser))
        self.assertIsNone(negotiated_json_type("text/html, application/json;q=0.9"))
        self.assertIsNone(negotiated_json_type(""))
        self.assertIsNone(negotiated_json_type("*/*"))

    def test_qr_code_is_inline_svg(self):
        svg = qr_svg("https://example.org/evidence/credential/1/")
        self.assertTrue(svg is None or svg.lstrip().startswith("<svg"))
