import threading
import time
import uuid as uuidlib
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections, transaction
from django.test import (
    TestCase,
    TransactionTestCase,
    skipUnlessDBFeature,
)
from django.urls import reverse

from api.models import Token
from device.models import Device
from device.product_cache import ProductCache
from evidence.models import RootAlias, SystemProperty
from lot.models import DeviceLot, Lot, LotTag
from user.models import Institution, InstitutionCache, User


class InstitutionCacheTests(TestCase):
    """The cache row and its API. Rows are written straight to the tables
    so the test does not depend on the anchor points that bump the counter.
    """

    def setUp(self):
        self.inst = Institution.objects.create(name="inst")
        self.other = Institution.objects.create(name="other")
        self.lot = self._lot(self.inst, "L1")

    def _lot(self, owner, name):
        tag = LotTag.objects.create(name=f"t-{name}", owner=owner)
        return Lot.objects.create(name=name, owner=owner, type=tag)

    def _product(self, owner, root):
        ProductCache.objects.create(owner=owner, root=root, data={})

    def _count(self, inst):
        return InstitutionCache.objects.get(institution=inst).inbox_count

    def test_new_institution_gets_its_row(self):
        inst = Institution.objects.create(name="new")
        self.assertEqual(self._count(inst), 0)

    def test_lock_creates_a_missing_row(self):
        InstitutionCache.objects.filter(institution=self.inst).delete()
        row = InstitutionCache.lock(self.inst)
        self.assertEqual(row.inbox_count, 0)

    def test_recount_counts_products_in_no_lot_of_the_institution(self):
        self._product(self.inst, "r-free")
        self._product(self.inst, "r-in-lot")
        self._product(self.inst, "r-in-two-lots")
        self._product(self.inst, "r-in-foreign-lot")
        self._product(self.other, "r-other")
        lot2 = self._lot(self.inst, "L2")
        foreign = self._lot(self.other, "F")
        DeviceLot.objects.create(lot=self.lot, device_id="r-in-lot")
        DeviceLot.objects.create(lot=self.lot, device_id="r-in-two-lots")
        DeviceLot.objects.create(lot=lot2, device_id="r-in-two-lots")
        DeviceLot.objects.create(lot=foreign, device_id="r-in-foreign-lot")
        # A lot entry without a ProductCache row does not count.
        DeviceLot.objects.create(lot=self.lot, device_id="r-no-product")

        self.assertEqual(InstitutionCache.recount_inbox(self.inst), 2)
        self.assertEqual(self._count(self.inst), 2)

    def test_bump_adds_the_delta(self):
        InstitutionCache.bump_inbox(self.inst, 3)
        InstitutionCache.bump_inbox(self.inst, -1)
        self.assertEqual(self._count(self.inst), 2)
        self.assertEqual(self._count(self.other), 0)

    def test_reconcile_writes_when_value_is_unchanged(self):
        self.assertTrue(InstitutionCache.reconcile_inbox(self.inst, 0, 5))
        self.assertEqual(self._count(self.inst), 5)

    def test_reconcile_skips_when_a_bump_landed_in_between(self):
        v0 = self._count(self.inst)
        InstitutionCache.bump_inbox(self.inst, 1)
        self.assertFalse(InstitutionCache.reconcile_inbox(self.inst, v0, 5))
        self.assertEqual(self._count(self.inst), 1)

    def test_reconcile_skips_when_total_matches(self):
        self.assertFalse(InstitutionCache.reconcile_inbox(self.inst, 0, 0))


class InboxCountAnchorTests(TestCase):
    """inbox_count follows the writes that move a root in or out of the
    Inbox: ProductCache.rebuild/drop/rebuild_all and Lot.add/remove.
    """

    def setUp(self):
        self.inst = Institution.objects.create(name="inst")
        self.other = Institution.objects.create(name="other")
        self.lot1 = self._lot(self.inst, "L1")
        self.lot2 = self._lot(self.inst, "L2")

    def _lot(self, owner, name):
        tag = LotTag.objects.create(name=f"t-{name}", owner=owner)
        return Lot.objects.create(name=name, owner=owner, type=tag)

    def _evidence(self, value, owner=None):
        # post_save of SystemProperty rebuilds the ProductCache row.
        SystemProperty.objects.create(
            owner=owner or self.inst, uuid=uuidlib.uuid4(), value=value)

    def _count(self, inst=None):
        return InstitutionCache.objects.get(
            institution=inst or self.inst).inbox_count

    def test_new_device_enters_the_inbox(self):
        self._evidence("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 1)

    def test_second_evidence_of_the_same_device_does_not_count_twice(self):
        self._evidence("ereuse24:aaaaaa")
        self._evidence("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 1)

    def test_add_and_remove_with_two_lots(self):
        self._evidence("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 0)
        self.lot2.add("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 0)
        self.lot1.remove("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 0)
        self.lot2.remove("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 1)

    def test_adding_twice_to_the_same_lot_changes_nothing(self):
        self._evidence("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 0)
        self.lot1.remove("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 1)

    def test_removing_a_root_not_in_the_lot_changes_nothing(self):
        self._evidence("ereuse24:aaaaaa")
        self.lot1.remove("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 1)

    def test_lot_of_another_institution_does_not_count(self):
        self._evidence("ereuse24:aaaaaa")
        self._evidence("ereuse24:aaaaaa", owner=self.other)
        self._lot(self.other, "F").add("ereuse24:aaaaaa")
        self.assertEqual(self._count(), 1)
        self.assertEqual(self._count(self.other), 0)

    def test_root_without_product_does_not_move_the_counter(self):
        self.lot1.add("ereuse24:nothing")
        self.assertEqual(self._count(), 0)
        self.lot1.remove("ereuse24:nothing")
        self.assertEqual(self._count(), 0)

    def test_drop_of_a_free_root_leaves_the_inbox(self):
        self._evidence("ereuse24:aaaaaa")
        ProductCache.drop(self.inst, "ereuse24:aaaaaa")
        self.assertEqual(self._count(), 0)

    def test_drop_of_a_root_in_a_lot_changes_nothing(self):
        self._evidence("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:aaaaaa")
        ProductCache.drop(self.inst, "ereuse24:aaaaaa")
        self.assertEqual(self._count(), 0)

    def test_rebuild_without_evidence_removes_the_row_and_the_count(self):
        self._evidence("ereuse24:aaaaaa")
        SystemProperty.objects.filter(value="ereuse24:aaaaaa").delete()
        ProductCache.rebuild(self.inst, "ereuse24:aaaaaa")
        self.assertEqual(self._count(), 0)

    def test_rebuild_all_repairs_drift(self):
        self._evidence("ereuse24:aaaaaa")
        self._evidence("ereuse24:bbbbbb")
        InstitutionCache.objects.filter(institution=self.inst).update(
            inbox_count=99)
        ProductCache.rebuild_all()
        self.assertEqual(self._count(), 2)
        self.assertEqual(self._count(self.other), 0)


class InboxRecountAnchorTests(TestCase):
    """Writes that touch DeviceLot directly, without Lot.add/remove, and
    end with a recount: set_alias, the lots API and the lot deletion view.
    """

    A = "ereuse24:aaaaaa"
    B = "ereuse24:bbbbbb"

    def setUp(self):
        self.inst = Institution.objects.create(name="inst")
        self.user = User.objects.create(
            email="u@example.org", institution=self.inst)
        self.tag = LotTag.objects.create(name="t", owner=self.inst)
        self.lot1 = self._lot("L1")
        self.lot2 = self._lot("L2")
        for value in (self.A, self.B):
            # post_save of SystemProperty rebuilds the ProductCache row.
            SystemProperty.objects.create(
                owner=self.inst, uuid=uuidlib.uuid4(), value=value)

    def _lot(self, name):
        return Lot.objects.create(name=name, owner=self.inst, type=self.tag)

    def assertInbox(self, expected):
        row = InstitutionCache.objects.get(institution=self.inst)
        self.assertEqual(row.inbox_count, expected)

    # -- RootAlias.set_alias ---------------------------------------------

    def test_rename_of_a_root_in_a_lot(self):
        self.lot1.add(self.A)
        RootAlias.set_alias(self.inst, self.A, "custom_id:x")
        self.assertInbox(1)

    def test_rename_of_a_free_root(self):
        RootAlias.set_alias(self.inst, self.A, "custom_id:x")
        self.assertInbox(2)

    def test_merge_of_two_free_roots(self):
        RootAlias.set_alias(self.inst, self.A, self.B)
        self.assertInbox(1)

    def test_merge_of_a_root_in_a_lot_into_a_free_one(self):
        self.lot1.add(self.A)
        RootAlias.set_alias(self.inst, self.A, self.B)
        self.assertInbox(0)

    def test_merge_of_two_roots_in_the_same_lot(self):
        self.lot1.add(self.A)
        self.lot1.add(self.B)
        RootAlias.set_alias(self.inst, self.A, self.B)
        self.assertInbox(0)

    def test_split_of_a_merged_root(self):
        RootAlias.set_alias(self.inst, self.A, self.B)
        RootAlias.set_alias(self.inst, self.A, self.A)
        self.assertInbox(2)

    # -- lots API ----------------------------------------------------------

    def _api(self, method, lot, ids):
        token = Token.objects.create(
            tag="t", token=uuidlib.uuid4(), owner=self.user)
        response = getattr(self.client, method)(
            f"/api/v1/lots/{lot.pk}/devices/",
            data={"device_ids": ids},
            content_type="application/json",
            headers={"Authorization": f"Bearer {token.token}"},
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_api_assign(self):
        self._api("post", self.lot1, [self.A, self.B])
        self.assertInbox(0)

    def test_api_remove_counts_only_roots_left_in_no_lot(self):
        self.lot1.add(self.A)
        self.lot1.add(self.B)
        self.lot2.add(self.B)
        self._api("delete", self.lot1, [self.A, self.B])
        self.assertInbox(1)

    # -- DeleteLotsView ----------------------------------------------------

    def test_deleting_lots_returns_their_roots_to_the_inbox(self):
        self.lot1.add(self.A)
        self.lot1.add(self.B)
        self.lot2.add(self.B)
        self.client.force_login(self.user)
        self.client.post(
            reverse("lot:delete"), {"selected_ids": [self.lot1.pk]})
        self.assertFalse(Lot.objects.filter(pk=self.lot1.pk).exists())
        self.assertInbox(1)


class ReconcileInstitutionCacheCommandTests(TestCase):

    def setUp(self):
        self.inst = Institution.objects.create(name="inst")
        self.other = Institution.objects.create(name="other")
        for inst in (self.inst, self.other):
            ProductCache.objects.create(owner=inst, root="r:1", data={})
            self._set(inst, 9)

    def _set(self, inst, value):
        InstitutionCache.objects.filter(institution=inst).update(
            inbox_count=value)

    def _count(self, inst):
        return InstitutionCache.objects.get(institution=inst).inbox_count

    def _run(self, **options):
        out = StringIO()
        call_command("reconcile_institution_cache", stdout=out, **options)
        return out.getvalue()

    def test_fixes_every_institution_and_is_idempotent(self):
        out = self._run()
        self.assertIn("9 -> 1", out)
        self.assertIn("2 corrected", out)
        self.assertEqual(self._count(self.inst), 1)
        self.assertEqual(self._count(self.other), 1)
        self.assertIn("0 corrected", self._run())

    def test_owner_limits_the_scope(self):
        self._run(owner=self.inst.pk)
        self.assertEqual(self._count(self.inst), 1)
        self.assertEqual(self._count(self.other), 9)

    def test_unknown_owner(self):
        with self.assertRaises(CommandError):
            self._run(owner=999999)

    def _run_with_bumps(self, times):
        """Run on one institution, landing a bump during the first
        ``times`` counts."""
        original = Device.count_unassigned
        pending = [1] * times

        def bump_and_count(institution):
            if pending:
                InstitutionCache.bump_inbox(institution, pending.pop())
            return original(institution)

        with patch.object(Device, "count_unassigned", bump_and_count):
            return self._run(owner=self.inst.pk)

    def test_counts_again_when_a_bump_lands_while_counting(self):
        self.assertIn("1 corrected", self._run_with_bumps(1))
        self.assertEqual(self._count(self.inst), 1)

    def test_gives_up_without_overwriting_if_it_keeps_changing(self):
        self.assertIn("1 skipped", self._run_with_bumps(3))
        self.assertEqual(self._count(self.inst), 12)


@skipUnlessDBFeature("has_select_for_update")
class InboxCountConcurrencyTests(TransactionTestCase):
    """Concurrent writers of one institution queue up on its cache row.

    Skipped on SQLite, where select_for_update() locks nothing. Run it on
    Postgres.
    """

    ROOT = "ereuse24:aaaaaa"

    def setUp(self):
        self.inst = Institution.objects.create(name="inst")
        self.other = Institution.objects.create(name="other")
        tag = LotTag.objects.create(name="t", owner=self.inst)
        self.lots = [
            Lot.objects.create(name=name, owner=self.inst, type=tag)
            for name in ("L1", "L2")
        ]
        SystemProperty.objects.create(
            owner=self.inst, uuid=uuidlib.uuid4(), value=self.ROOT)

    def _count(self):
        return InstitutionCache.objects.get(institution=self.inst).inbox_count

    def _run_together(self, *functions):
        """Run each function in its own thread and database connection."""
        errors = []
        barrier = threading.Barrier(len(functions))

        def target(function):
            try:
                barrier.wait(timeout=10)
                function()
            except Exception as err:
                errors.append(err)
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=target, args=(f,), daemon=True)
            for f in functions
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertFalse(any(t.is_alive() for t in threads), "blocked")
        self.assertEqual(errors, [])

    def _run_slowly_on_both_lots(self, operation):
        """Call lot.<operation>(ROOT) on the two lots at once, with a pause
        after each check so that, without the lock, both would see the same
        state before writing."""
        original = InstitutionCache._counted_in_inbox

        def check_and_pause(institution, root):
            counted = original(institution, root)
            time.sleep(0.3)
            return counted

        with patch.object(
                InstitutionCache, "_counted_in_inbox", check_and_pause):
            self._run_together(*[
                lambda lot=lot: getattr(lot, operation)(self.ROOT)
                for lot in self.lots
            ])

    def test_adding_a_root_to_two_lots_at_once_subtracts_once(self):
        self.assertEqual(self._count(), 1)
        self._run_slowly_on_both_lots("add")
        self.assertEqual(
            DeviceLot.objects.filter(device_id=self.ROOT).count(), 2)
        self.assertEqual(self._count(), 0)

    def test_removing_a_root_from_two_lots_at_once_adds_once(self):
        for lot in self.lots:
            lot.add(self.ROOT)
        self.assertEqual(self._count(), 0)
        self._run_slowly_on_both_lots("remove")
        self.assertEqual(self._count(), 1)

    def test_institutions_do_not_wait_for_each_other(self):
        with transaction.atomic():
            InstitutionCache.lock(self.inst)
            self._run_together(
                lambda: InstitutionCache.recount_inbox(self.other))
