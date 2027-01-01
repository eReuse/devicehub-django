import json
import tempfile
import uuid
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from action.models import DeviceLog, State, StateDefinition
from device.models import ProductCache
from evidence.models import RootAlias, SystemProperty
from action.management.commands.create_default_states import DEFAULT_STATES
from action.models import INITIAL_STATE
from impact_report import sharing
from impact_report.render import render_html
from lot.models import (
    Beneficiary, DeviceBeneficiary, Donor, Lot, LotProperty, LotSubscription, LotTag,
)
from impact_report.services import (
    CATEGORIES, DEFAULT_STATE_ROLES, ReportError, _state_in, _state_patterns,
    donation_lots, build_report, load_factors, net_avoided, parse_period, resolve_states,
)
from user.models import Institution, User

AUCOOP = [
    ("received", "entrada"), ("review", "per-revisar"),
    ("recycling", "per-desmantellar"), ("refurbished", "per-donació"),
    ("blocked", "pendent-donant"),
]
YEAR = (datetime(2026, 1, 1), datetime(2027, 1, 1))


class PeriodTests(SimpleTestCase):
    def test_periods(self):
        self.assertEqual(parse_period("2026"), YEAR)
        self.assertEqual(parse_period("2026-S2"), (datetime(2026, 7, 1), YEAR[1]))
        self.assertEqual(parse_period("2026-12"), (datetime(2026, 12, 1), YEAR[1]))

    def test_invalid(self):
        for text in ("26", "2026-13", "2026-S3", "2026-1"):
            with self.assertRaises(ReportError):
                parse_period(text)


class ReportCase:
    def setUp(self):
        self.inst = self.institution("AUCOOP")

    def institution(self, name):
        inst = Institution.objects.create(name=name, country="ES")
        for _role, state in AUCOOP + [("delivered", "donat")]:
            StateDefinition.objects.create(institution=inst, state=state)
        return inst

    def device(self, changes, kind="Smartphone", inst=None, log=True):
        """``changes``: [(date, state)]; the first one is the arrival."""
        inst = inst or self.inst
        if settings.USE_TZ:
            changes = [(timezone.make_aware(date), state) for date, state in changes]
        root, uid = f"ereuse24:{uuid.uuid4().hex}", uuid.uuid4()
        # bulk_create skips the signal that reads the evidence from Xapian
        SystemProperty.objects.bulk_create(
            [SystemProperty(owner=inst, uuid=uid, key="ereuse24", value=root)])
        SystemProperty.objects.filter(uuid=uid).update(created=changes[0][0])
        RootAlias.objects.create(
            owner=inst, alias=root, root=root, updated=changes[0][0])
        ProductCache.objects.create(owner=inst, root=root, type=kind)
        previous = "None"
        for date, state in changes if log else []:
            entry = DeviceLog.objects.create(
                institution=inst, snapshot_uuid=uid,
                event=f"<Created> State '{state}'. Previous State: '{previous}'")
            DeviceLog.objects.filter(pk=entry.pk).update(date=date)
            previous = state
        date, state = changes[-1]
        State.objects.create(
            institution=inst, root=root, date=date,
            state_definition=StateDefinition.objects.get(institution=inst, state=state))
        return root, uid

    def report(self, pairs=AUCOOP, period=YEAR, **kwargs):
        return build_report(self.inst, *period, resolve_states(self.inst, pairs), **kwargs)

    def total(self, report, key):
        return report["activity"][key]["total"]


class ReportTests(ReportCase, TestCase):
    def test_counts_and_stock(self):
        d = datetime
        self.device([(d(2026, 2, 1), "entrada"), (d(2026, 3, 1), "per-donació")])
        self.device([(d(2026, 2, 1), "entrada"), (d(2026, 3, 1), "per-desmantellar")])
        self.device([(d(2025, 2, 1), "entrada")])
        report = self.report()
        self.assertEqual(self.total(report, "received"), 2)
        self.assertEqual(self.total(report, "refurbished"), 1)
        self.assertEqual(self.total(report, "recycling"), 1)
        self.assertEqual(report["stock_at_end"]["received"], 1)
        self.assertEqual(report["impact"]["devices"], 1)

    def test_device_that_goes_back_is_not_ready(self):
        self.device([(datetime(2026, 2, 1), "entrada"), (datetime(2026, 3, 1), "per-donació"),
                     (datetime(2026, 4, 1), "per-revisar")])
        self.assertEqual(self.total(self.report(), "refurbished"), 0)

    def test_history_places_each_change_in_its_period(self):
        self.device([(datetime(2026, 2, 1), "entrada"), (datetime(2026, 3, 1), "per-donació"),
                     (datetime(2026, 9, 1), "donat")])
        pairs = AUCOOP + [("delivered", "donat")]
        first = self.report(pairs, parse_period("2026-S1"))
        second = self.report(pairs, parse_period("2026-S2"))
        self.assertEqual((self.total(first, "refurbished"), self.total(first, "delivered")), (1, 0))
        self.assertEqual((self.total(second, "refurbished"), self.total(second, "delivered")), (0, 1))
        # the impact counts when it is ready, and not again on delivery
        self.assertEqual(first["impact"]["devices"], 1)
        self.assertEqual(second["impact"]["devices"], 0)

    def test_state_row_is_used_without_log(self):
        self.device([(datetime(2026, 2, 1), "entrada"), (datetime(2026, 3, 1), "per-donació")],
                    log=False)
        self.assertEqual(self.total(self.report(), "refurbished"), 1)

    def test_other_log_entries_are_ignored(self):
        _root, uid = self.device([(datetime(2026, 2, 1), "entrada")])
        DeviceLog.objects.create(
            institution=self.inst, snapshot_uuid=uid, event="<Created> Note: 'per-donació'")
        self.assertEqual(self.total(self.report(), "refurbished"), 0)

    def test_other_institutions_are_not_counted(self):
        self.device([(datetime(2026, 2, 1), "per-donació")], inst=self.institution("Other"))
        report = self.report()
        self.assertEqual(self.total(report, "received"), 0)
        self.assertEqual(self.total(report, "refurbished"), 0)

    def test_states_by_number_and_errors(self):
        self.assertEqual(
            resolve_states(self.inst, [("refurbished", "4")])["per-donació"], "refurbished")
        for pairs in ([("refurbished", "missing")], [("wrong", "entrada")], [],
                      [("refurbished", "entrada"), ("received", "entrada")]):
            with self.assertRaises(ReportError):
                resolve_states(self.inst, pairs)

    def default_institution(self, states):
        inst = Institution.objects.create(name="Defaults", country="ES")
        for state in states:
            StateDefinition.objects.create(institution=inst, state=state)
        self.inst = inst
        return inst

    def test_default_states_need_no_options(self):
        names = [INITIAL_STATE] + [name for name, _description in DEFAULT_STATES]
        self.assertTrue(set(names) <= set(DEFAULT_STATE_ROLES))
        inst = self.default_institution(names)
        arrival = (datetime(2026, 2, 1), "RECEIVED")
        for state in names[-4:]:  # from FOR DELIVERY on
            self.device([arrival, (datetime(2026, 3, 1), state)], kind="Laptop", inst=inst)
        report = self.report([])
        self.assertEqual(
            {k: v["total"] for k, v in report["activity"].items()},
            {"received": 4, "refurbished": 2, "delivered": 1, "recycling": 2, "recycled": 1})
        self.assertEqual(report["impact"]["devices"], 2)

    def test_change_from_the_previous_defaults(self):
        """The first date counts, also if the old state was deleted later."""
        inst = self.default_institution(["RECEIVED", "DELIVERED"])
        _root, uid = self.device(
            [(datetime(2026, 2, 1), "RECEIVED"), (datetime(2026, 12, 20), "DELIVERED")], inst=inst)
        DeviceLog.objects.create(
            institution=inst, snapshot_uuid=uid,
            event="<Created>Estat \"DONATION\". Estat anterior: 'PACKAGING'")
        date = datetime(2026, 5, 1)
        if settings.USE_TZ:
            date = timezone.make_aware(date)
        DeviceLog.objects.filter(event__contains="Estat ").update(date=date)
        self.assertEqual(
            self.total(self.report([], parse_period("2026-05")), "delivered"), 1)
        self.assertEqual(
            self.total(self.report([], parse_period("2026-12")), "delivered"), 0)

    def test_every_wording_of_the_log(self):
        patterns = _state_patterns()
        for event in (
            "<Created> State 'A b'. Previous State: 'x'",
            "<Created> State 'A b'. Previous State: 'x' ",
            "<Created>Estado 'A b'. Estado anterior: 'x'",
            "<Created>Estat \"A b\". Estat anterior: 'x'",
            "<Updated> State 'A b' after merging with 'custom_id:1'. Previous State: 'x'",
        ):
            self.assertEqual(_state_in(event, patterns), "A b")
        self.assertIsNone(_state_in("<Created> Note: 'A b'", patterns))

    def test_scenarios_match_ereuse2026(self):
        self.device([(datetime(2026, 2, 1), "per-donació")], kind="Desktop")
        impact = self.report()["impact"]
        # Production + transport + recycling credit - 400 km by van of 11.3 kg
        avoided = 82.9 + 10.7 + 75.4 - 4.5 - 0.0113 * 400 * 0.842
        self.assertAlmostEqual(net_avoided(impact["by_category"], 100), avoided, places=1)
        self.assertEqual(net_avoided(impact["by_category"], 0), -30.2)

    def test_hours_of_computers_only_if_there_are_computers(self):
        self.device([(datetime(2026, 2, 1), "per-donació")], kind="Smartphone")
        self.assertNotIn("For computers, the hours", render_html(self.report()))
        self.device([(datetime(2026, 2, 1), "per-donació")], kind="Laptop")
        self.assertIn("For computers, the hours", render_html(self.report()))

    def test_unknown_type_has_no_impact_unless_mapped(self):
        self.device([(datetime(2026, 2, 1), "per-donació")], kind="Mòbil")
        self.assertEqual(self.report()["impact"]["devices_without_factor"], 1)
        self.assertEqual(
            self.report(type_map={"Mòbil": "smartphone"})["impact"]["devices"], 1)

    def test_country_without_factors_uses_default(self):
        self.inst.country = "FR"
        self.inst.save()
        self.device([(datetime(2026, 2, 1), "per-donació")], kind="Laptop")
        row = self.report()["impact"]["by_category"][0]
        self.assertEqual((row["avoided_kg"], row["factor_country"]), (150.7, "ES"))

    def test_command_writes_only_aggregates(self):
        root, uid = self.device([(datetime(2026, 2, 1), "per-donació")])
        args = [f"--state={role}={state}" for role, state in AUCOOP]
        with tempfile.TemporaryDirectory() as out:
            call_command("impact_report", "AUCOOP", "--period=2026", "--lang=ca",
                         f"--out={out}", *args, stdout=StringIO())
            html = (Path(out) / "index.html").read_text()
            data = (Path(out) / "report.json").read_text()
        self.assertIn('<html lang="ca">', html)
        for title in ("Reuse impact report", "Informe de impacto de la reutilización",
                      "Informe d&#x27;impacte de la reutilització"):
            self.assertIn(title, html.replace("d'impacte", "d&#x27;impacte"))
        self.assertLess(html.index('id="ca"'), html.index('id="en"'))
        self.assertEqual(json.loads(data)["impact"]["devices"], 1)
        for secret in (root, root.split(":")[1][:6], str(uid)):
            self.assertNotIn(secret, html + data)

    def test_logo_of_the_institution(self):
        self.device([(datetime(2026, 2, 1), "per-donació")])
        with tempfile.TemporaryDirectory() as out:
            good, bad, big = (Path(out) / n for n in ("logo.svg", "logo.txt", "big.png"))
            good.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
            bad.write_text("not an image")
            big.write_bytes(b"\x89PNG\r\n" + bytes(400_000))
            args = ["AUCOOP", "--period=2026", "--state=refurbished=per-donació", f"--out={out}"]
            call_command("impact_report", *args, stdout=StringIO())
            self.assertNotIn('class="own"', (Path(out) / "index.html").read_text())
            call_command("impact_report", *args, f"--logo={good}", stdout=StringIO())
            self.assertIn('<img src="data:image/svg+xml;base64,',
                          (Path(out) / "index.html").read_text())
            for wrong in (bad, big, Path(out) / "missing.png"):
                with self.assertRaises(CommandError):
                    call_command("impact_report", *args, f"--logo={wrong}")

    def test_command_errors(self):
        with self.assertRaises(CommandError):
            call_command("impact_report", "Nobody", "--period=2026")
        with self.assertRaises(CommandError):
            call_command("impact_report", "AUCOOP", "--period=2026", "--state=refurbished")

    def test_every_category_has_its_ords_equivalent(self):
        ords = self.report()["ords"]["categories"]
        self.assertEqual(set(ords), set(CATEGORIES))
        self.assertEqual(ords["smartphone"], {"id": 19, "name": "Mobile"})
        self.assertIsNone(ords["other"])

    def test_factors_file_is_complete(self):
        for entry in load_factors()["categories"].values():
            self.assertIn("ES", entry["by_country"])


class DonationCase(ReportCase):
    """Reports of a lot and of a donor."""

    def lot(self, name, date, roots=(), donor=None, inst=None):
        inst = inst or self.inst
        tag, _created = LotTag.objects.get_or_create(owner=inst, name="Entrada")
        lot = Lot.objects.create(owner=inst, name=name, type=tag)
        if settings.USE_TZ:
            date = timezone.make_aware(date)
        Lot.objects.filter(pk=lot.pk).update(created=date)
        for root in roots:
            lot.add(root)
        if donor:
            Donor.objects.create(lot=lot, email=donor)
        return lot

    def donation(self, period=None, **kwargs):
        lots = donation_lots(self.inst, period=period, **kwargs)
        return build_report(self.inst, *(period or (None, None)),
                            resolve_states(self.inst, [*AUCOOP, ("delivered", "donat")]), lots=lots)

    def three_lots(self):
        ready = [(datetime(2025, 12, 1), "entrada"), (datetime(2026, 3, 1), "per-donació")]
        waste = [(datetime(2025, 12, 1), "entrada"), (datetime(2026, 3, 1), "per-desmantellar")]
        a, b, c, d = (self.device(x)[0] for x in (ready, waste, ready, ready))
        self.device(ready)  # in no lot
        return (self.lot("A", datetime(2025, 12, 1), [a, b], "IT@Hospital.example"),
                self.lot("B", datetime(2026, 5, 1), [b, c], "it@hospital.example"),
                self.lot("C", datetime(2026, 6, 1), [d], "other-it@hospital.example"))


class DonationTests(DonationCase, TestCase):
    def test_one_lot(self):
        first, _second, _third = self.three_lots()
        report = self.donation(ids=[first.pk])
        self.assertEqual([self.total(report, k) for k in ("received", "refurbished", "recycling")],
                         [2, 1, 1])
        self.assertEqual(report["donation"]["name"], "A")
        self.assertIsNone(report["period"])

    def test_donor_matches_the_whole_address_in_any_case(self):
        self.three_lots()
        report = self.donation(donors=["it@hospital.example"])
        self.assertEqual([lot["name"] for lot in report["donation"]["lots"]], ["A", "B"])
        self.assertEqual(self.total(report, "received"), 3)  # b is in both lots

    def test_period_selects_lots_and_not_changes(self):
        """The devices of lot A were refurbished in 2026, after its period."""
        self.three_lots()
        report = self.donation(parse_period("2025"), donors=["it@hospital.example"])
        self.assertEqual([lot["name"] for lot in report["donation"]["lots"]], ["A"])
        self.assertEqual(self.total(report, "refurbished"), 1)

    def test_device_aliased_after_it_was_added(self):
        root, _uid = self.device([(datetime(2026, 2, 1), "per-donació")])
        lot = self.lot("A", datetime(2026, 1, 1), ["custom_id:old"])
        RootAlias.objects.create(owner=self.inst, alias="custom_id:old", root=root,
                                 updated=timezone.now())
        self.assertEqual(self.total(self.donation(ids=[lot.pk]), "refurbished"), 1)

    def test_device_recycled_after_reuse(self):
        d = datetime
        used = [(d(2024, 1, 1), "entrada"), (d(2024, 3, 1), "per-donació"), (d(2024, 4, 1), "donat")]
        waste = (d(2026, 3, 1), "per-desmantellar")
        recycled, _uid = self.device([*used, waste])
        returned, _uid = self.device([*used, (d(2026, 3, 1), "per-revisar")])
        discarded, _uid = self.device([*used[:2], waste])  # never delivered
        lot = self.lot("A", d(2024, 1, 1), [recycled, returned, discarded])
        report = self.donation(ids=[lot.pk])
        self.assertEqual(
            [self.total(report, k) for k in ("refurbished", "delivered", "recycling")], [2, 2, 2])
        self.assertEqual(report["impact"]["devices"], 2)
        self.assertEqual(report["indicators"]["recycled_after_reuse"], 1)
        self.assertEqual(report["indicators"]["reuse_rate_percent"], 66.7)
        row = report["donation"]["lots"][0]
        self.assertEqual((row["refurbished"], row["recycling"]), (2, 2))
        self.assertIn("1 device destined for recycling had been reused before",
                      render_html(report))
        # In the year when it is recycled it is not reused again.
        roles = resolve_states(self.inst, [*AUCOOP, ("delivered", "donat")])
        report = build_report(self.inst, *parse_period("2026"), roles)
        self.assertEqual(self.total(report, "refurbished"), 0)
        self.assertEqual(self.total(report, "recycling"), 2)
        self.assertEqual(report["indicators"]["recycled_after_reuse"], 1)

    def test_unknown_lots_and_donors(self):
        self.three_lots()
        foreign = self.lot("X", datetime(2026, 1, 1), inst=self.institution("Other"),
                           donor="x@x.example")
        for wrong in ({"ids": [foreign.pk]}, {"donors": ["x@x.example"]},
                      {"donors": ["hospital"]},
                      {"donors": ["it@hospital.example"], "period": parse_period("2020")}):
            with self.assertRaises(ReportError):
                donation_lots(self.inst, **wrong)

    def test_command_for_a_donor(self):
        first, _second, _third = self.three_lots()
        out = StringIO()
        call_command("impact_report", "AUCOOP", "--list-lots", stdout=out)
        self.assertIn(f"{first.pk}\t2025-12-01\tEntrada\tA\t2 devices\tIT@Hospital.example",
                      out.getvalue())
        with tempfile.TemporaryDirectory() as out:
            args = ["AUCOOP", "--state=refurbished=per-donació", f"--out={out}"]
            call_command("impact_report", *args, "--donor=it@hospital.example",
                         "--donor-name=Hospital <1>", stdout=StringIO())
            text = "".join((Path(out) / n).read_text() for n in ("index.html", "report.json"))
            self.assertIn("Hospital &lt;1&gt; · AUCOOP", text)
            self.assertNotIn("hospital.example", text.lower())
            for wrong in ([], ["--period=2026", "--donor-name=x"]):
                with self.assertRaises(CommandError):
                    call_command("impact_report", *args, *wrong)

    def test_name_of_the_donor(self):
        first, _second, _third = self.three_lots()
        LotProperty.objects.create(owner=self.inst, lot=first, key="donor_name", value="Hospital")
        for which in ({"ids": [first.pk]}, {"donors": ["it@hospital.example"]}):
            self.assertEqual(self.donation(**which)["donation"]["name"], "Hospital")

    def test_indicators(self):
        first, _second, _third = self.three_lots()
        ProductCache.objects.update(type="Desktop")
        shop = LotSubscription.objects.create(
            lot=first, user=User.objects.create_user("s@x.example", self.inst, "x"),
            type=LotSubscription.Type.SHOP)
        for email, device in (("a@x.example", 0), ("A@x.example", 1), ("b@x.example", 0)):
            DeviceBeneficiary.objects.create(
                beneficiary=Beneficiary.objects.create(lot=first, shop=shop, email=email),
                device_id=first.devices[device].device_id,
                status=DeviceBeneficiary.Status.DELIVERED)
        self.assertEqual(self.donation(ids=[first.pk])["indicators"], {
            "reuse_rate_percent": 50.0, "work_hours": {"reuse": 2, "recycling": 1},
            "recycled_after_reuse": 0, "beneficiaries": 2})


@override_settings(IMPACT_STATES="refurbished=per-donació, recycling=per-desmantellar",
                   IMPACT_PUBLIC_LINKS=True, IMPACT_LINK_DAYS=30)
class ViewTests(DonationCase, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.lots = self.three_lots()
        self.admin = User.objects.create_user("admin@x.example", self.inst, "x")
        self.admin.is_admin = True
        self.admin.save()

    def page(self, user, lot=None):
        self.client.force_login(user)
        response = self.client.get(reverse("impact_report:lot", args=[(lot or self.lots[0]).pk]))
        self.client.logout()
        return response

    def shared(self, token, lot=None, **query):
        return self.client.get(
            reverse("impact_report:shared", args=[(lot or self.lots[0]).pk, token]), query)

    def test_page_for_administrators(self):
        response = self.page(self.admin)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["reports"]), 4)  # lot, donor, 2026 and 2025
        self.assertNotIn("error", response.context)
        self.assertContains(response, sharing.lot_token(self.lots[0]))

    def test_page_for_others(self):
        user = User.objects.create_user("user@x.example", self.inst, "x")
        self.assertEqual(self.page(user).status_code, 404)
        LotSubscription.objects.create(
            lot=self.lots[0], user=user, type=LotSubscription.Type.CIRCUIT_MANAGER)
        self.assertEqual(len(self.page(user).context["reports"]), 1)
        other = User.objects.create_user("o@x.example", self.institution("Other"), "x")
        other.is_admin = True
        other.save()
        self.assertEqual(self.page(other).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("impact_report:lot", args=[self.lots[0].pk])).status_code, 302)

    def test_shared_without_account(self):
        donor = self.lots[0].donor_set.get()
        response = self.shared(sharing.lot_token(self.lots[0]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertNotContains(response, "report.json")
        response = self.shared(sharing.donor_token(donor), period="2026", download=1)
        self.assertIn("attachment", response["Content-Disposition"])
        text = response.content.decode().lower()
        for secret in ("hospital.example", str(donor.pk)):
            self.assertNotIn(secret, text)

    def test_wrong_addresses(self):
        token = sharing.lot_token(self.lots[0])
        self.assertEqual(self.shared(token, self.lots[1]).status_code, 404)
        self.assertEqual(self.shared("x").status_code, 404)
        donor = self.lots[0].donor_set.get()
        token = sharing.donor_token(donor)
        for period in ("2020", "abc"):
            self.assertEqual(self.shared(token, period=period).status_code, 404)
        donor.delete()
        self.assertEqual(self.shared(token).status_code, 404)

    def test_logo_only_from_a_web_address(self):
        token = sharing.lot_token(self.lots[0])
        for logo, shown in (("https://x.example/l.png", True), ("javascript:alert(1)", False)):
            Institution.objects.filter(pk=self.inst.pk).update(logo=logo)
            cache.clear()
            self.assertEqual(logo in self.shared(token).content.decode(), shown)

    def test_period_out_of_range(self):
        token = sharing.donor_token(self.lots[0].donor_set.get())
        for period in ("0000", "9999", "9999-12", "٢٠٢٦"):
            self.assertEqual(self.shared(token, period=period).status_code, 404)

    def test_addresses_are_off_unless_activated(self):
        token = sharing.lot_token(self.lots[0])
        with override_settings(IMPACT_PUBLIC_LINKS=False):
            self.assertEqual(self.shared(token).status_code, 404)
            response = self.page(self.admin)
            self.assertNotContains(response, "/impact/shared/")
            self.client.force_login(self.admin)
            for report in response.context["reports"]:
                self.assertEqual(self.client.get(report["url"]).status_code, 200)
                self.assertIn("attachment", self.client.get(
                    report["download"])["Content-Disposition"])

    def test_addresses_expire(self):
        token = sharing.lot_token(self.lots[0])
        for days, status in ((0, 200), (30, 200), (31, 404), (-1, 404)):
            with mock.patch("impact_report.sharing.now",
                            return_value=timezone.now() + timedelta(days=days)):
                self.assertEqual(self.shared(token).status_code, status, days)
        day, signature = token.split("-")
        later = sharing.int_to_base36(sharing.base36_to_int(day) - 1)
        self.assertEqual(self.shared(f"{later}-{signature}").status_code, 404)

    def test_address_of_a_donor_that_changes(self):
        donor = self.lots[0].donor_set.get()
        token = sharing.donor_token(donor)
        self.assertEqual(self.shared(token).status_code, 200)
        donor.email = "other-it@hospital.example"
        donor.save()
        self.assertEqual(self.shared(token).status_code, 404)

    def test_addresses_use_https(self):
        for debug, scheme in ((False, "https://"), (True, "http://")):
            with override_settings(DEBUG=debug):
                for report in self.page(self.admin).context["reports"]:
                    self.assertTrue(report["shared"].startswith(scheme))

    def test_shared_reports_are_cached(self):
        tokens = [sharing.lot_token(self.lots[0]),
                  sharing.donor_token(self.lots[0].donor_set.get())]
        with mock.patch("impact_report.views.build_report", side_effect=build_report) as build:
            pages = [self.shared(token).content for token in tokens * 2]
            self.assertEqual(build.call_count, 2)
        self.assertEqual(pages[:2], pages[2:])
        self.assertNotEqual(pages[0], pages[1])

    def test_report_of_the_donor_only_for_administrators(self):
        user = User.objects.create_user("user@x.example", self.inst, "x")
        address = reverse("impact_report:view", args=[self.lots[0].pk])
        self.assertEqual(self.client.get(address).status_code, 302)
        self.client.force_login(user)
        self.assertEqual(self.client.get(address).status_code, 404)
        LotSubscription.objects.create(
            lot=self.lots[0], user=user, type=LotSubscription.Type.CIRCUIT_MANAGER)
        self.assertEqual(self.client.get(address).status_code, 200)
        self.assertEqual(self.client.get(address, {"of": "donor"}).status_code, 404)
        other = User.objects.create_user("o@x.example", self.institution("Other"), "x")
        other.is_admin = True
        other.save()
        self.client.force_login(other)
        self.assertEqual(self.client.get(address).status_code, 404)
