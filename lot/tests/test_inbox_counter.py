import threading
import uuid as uuidlib
from io import StringIO
from unittest import skipUnless

import psycopg
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, TransactionTestCase

from device.models import Device, ProductCache
from evidence.models import RootAlias, SystemProperty
from dashboard.counters import COUNTERS_CHANNEL
from lot.models import INBOX_TOPIC, DeviceLot, InboxCounter, Lot, LotTag
from user.models import Institution

postgres_only = skipUnless(
    connection.vendor == "postgresql",
    "the Inbox counter triggers exist only on Postgres",
)


def _raw_connection(autocommit):
    """A psycopg connection of its own to the test database, outside Django."""
    s = connection.settings_dict
    return psycopg.connect(
        dbname=s["NAME"], user=s["USER"], password=s["PASSWORD"],
        host=s["HOST"], port=s["PORT"], autocommit=autocommit,
    )


class InboxCounterMixin:

    def setUp(self):
        self.inst = Institution.objects.create(name="Inst")
        self.tag = LotTag.objects.create(name="t", owner=self.inst)
        self.lot1 = Lot.objects.create(name="L1", owner=self.inst, type=self.tag)
        self.lot2 = Lot.objects.create(name="L2", owner=self.inst, type=self.tag)

    def _sp(self, value, inst=None):
        # Goes through the real path: the SystemProperty signal rebuilds the
        # ProductCache row, which fires the counter trigger.
        return SystemProperty.objects.create(
            owner=inst or self.inst, uuid=uuidlib.uuid4(), value=value)

    def stored(self, inst=None):
        return InboxCounter.objects.get(institution=inst or self.inst).unassigned

    def assertCounter(self, expected, inst=None):
        inst = inst or self.inst
        self.assertEqual(self.stored(inst), expected)
        # The incremental value must always match a full recount.
        self.assertEqual(Device.count_unassigned(inst), expected)


@postgres_only
class InboxCounterTriggerTests(InboxCounterMixin, TestCase):

    def test_new_institution_starts_at_zero(self):
        self.assertCounter(0)

    def test_new_device_enters_inbox(self):
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:bbbbbb")
        self.assertCounter(2)

    def test_new_evidence_of_known_device_does_not_count_twice(self):
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:aaaaaa")
        self.assertCounter(1)

    def test_first_lot_takes_device_out_and_last_lot_brings_it_back(self):
        self._sp("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:aaaaaa")
        self.assertCounter(0)
        self.lot2.add("ereuse24:aaaaaa")
        self.assertCounter(0)
        self.lot1.remove("ereuse24:aaaaaa")
        self.assertCounter(0)
        self.lot2.remove("ereuse24:aaaaaa")
        self.assertCounter(1)

    def test_one_delete_of_several_rows_of_a_root_counts_it_once(self):
        # Per-row triggers would add one per deleted row.
        self._sp("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:aaaaaa")
        self.lot2.add("ereuse24:aaaaaa")
        DeviceLot.objects.filter(device_id="ereuse24:aaaaaa").delete()
        self.assertCounter(1)

    def test_one_insert_of_several_rows_of_a_root_counts_it_once(self):
        self._sp("ereuse24:aaaaaa")
        DeviceLot.objects.bulk_create([
            DeviceLot(lot=self.lot1, device_id="ereuse24:aaaaaa"),
            DeviceLot(lot=self.lot2, device_id="ereuse24:aaaaaa"),
        ])
        self.assertCounter(0)

    def test_deleting_a_lot_returns_its_devices(self):
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:bbbbbb")
        self.lot1.add("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:bbbbbb")
        self.lot2.add("ereuse24:bbbbbb")
        self.assertCounter(0)
        self.lot1.delete()
        self.assertCounter(1)   # b is still in lot2

    def test_lot_row_without_product_is_ignored(self):
        # An id with no ProductCache row is not a device of the Inbox.
        self.lot1.add("ereuse24:unknown")
        self.assertCounter(0)
        self.lot1.remove("ereuse24:unknown")
        self.assertCounter(0)

    def test_dropping_a_product_in_a_lot_does_not_count(self):
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:bbbbbb")
        self.lot1.add("ereuse24:aaaaaa")
        ProductCache.objects.filter(root="ereuse24:aaaaaa").delete()
        self.assertCounter(1)
        ProductCache.objects.filter(root="ereuse24:bbbbbb").delete()
        self.assertCounter(0)

    def test_product_rebuild_does_not_count(self):
        self._sp("ereuse24:aaaaaa")
        ProductCache.objects.filter(root="ereuse24:aaaaaa").update(model="X")
        self.assertCounter(1)

    def test_product_identity_change_counts_both_sides(self):
        self._sp("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:bbbbbb")
        # Moved onto a root that is in a lot: leaves the Inbox.
        ProductCache.objects.filter(root="ereuse24:aaaaaa").update(
            root="ereuse24:bbbbbb")
        self.assertCounter(0)

    def test_devicelot_rewrite_counts_both_roots(self):
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:bbbbbb")
        self.lot1.add("ereuse24:aaaaaa")
        self.assertCounter(1)
        DeviceLot.objects.filter(device_id="ereuse24:aaaaaa").update(
            device_id="ereuse24:bbbbbb")
        self.assertCounter(1)   # a back in the Inbox, b out of it

    def test_merge_device_in_lot_into_device_in_inbox(self):
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:bbbbbb")
        self.lot1.add("ereuse24:aaaaaa")
        self.assertCounter(1)
        # a's lot moves to b and a's product row is dropped: nothing left.
        RootAlias.set_alias(self.inst, "ereuse24:aaaaaa", "ereuse24:bbbbbb")
        self.assertCounter(0)

    def test_merge_device_in_inbox_into_device_in_lot(self):
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:bbbbbb")
        self.lot1.add("ereuse24:bbbbbb")
        self.assertCounter(1)
        RootAlias.set_alias(self.inst, "ereuse24:aaaaaa", "ereuse24:bbbbbb")
        self.assertCounter(0)

    def test_merge_two_devices_in_inbox(self):
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:bbbbbb")
        RootAlias.set_alias(self.inst, "ereuse24:aaaaaa", "ereuse24:bbbbbb")
        self.assertCounter(1)

    def test_institutions_sharing_a_value_are_counted_apart(self):
        other = Institution.objects.create(name="Other")
        other_tag = LotTag.objects.create(name="t", owner=other)
        other_lot = Lot.objects.create(name="L", owner=other, type=other_tag)
        self._sp("ereuse24:aaaaaa")
        self._sp("ereuse24:aaaaaa", inst=other)
        other_lot.add("ereuse24:aaaaaa")
        self.assertCounter(1)
        self.assertCounter(0, inst=other)

    def test_missing_row_makes_triggers_a_noop(self):
        InboxCounter.objects.filter(institution=self.inst).delete()
        self._sp("ereuse24:aaaaaa")
        self.assertFalse(
            InboxCounter.objects.filter(institution=self.inst).exists())

    def test_deleting_an_institution(self):
        self._sp("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:aaaaaa")
        self.inst.delete()
        self.assertFalse(InboxCounter.objects.exists())


@postgres_only
class InboxCounterRecountTests(InboxCounterMixin, TestCase):

    def test_get_value_reads_the_row(self):
        self._sp("ereuse24:aaaaaa")
        InboxCounter.objects.filter(institution=self.inst).update(unassigned=7)
        self.assertEqual(InboxCounter.get_value(self.inst), 7)

    def test_get_value_recreates_a_missing_row(self):
        self._sp("ereuse24:aaaaaa")
        InboxCounter.objects.filter(institution=self.inst).delete()
        self.assertEqual(InboxCounter.get_value(self.inst), 1)
        self.assertCounter(1)

    def test_recount_fixes_drift(self):
        self._sp("ereuse24:aaaaaa")
        InboxCounter.objects.filter(institution=self.inst).update(unassigned=7)
        self.assertEqual(InboxCounter.recount(self.inst), (7, 1))
        self.assertCounter(1)

    def test_recount_leaves_a_right_value(self):
        self._sp("ereuse24:aaaaaa")
        self.assertEqual(InboxCounter.recount(self.inst), (1, 1))

    def test_command_reports_only_corrections(self):
        other = Institution.objects.create(name="Other")
        self._sp("ereuse24:aaaaaa")
        InboxCounter.objects.filter(institution=self.inst).update(unassigned=7)
        out = StringIO()
        call_command("reconcile_inbox_counter", stdout=out)
        self.assertIn("Inst (id %s): 7 -> 1" % self.inst.pk, out.getvalue())
        self.assertNotIn("Other", out.getvalue())
        self.assertIn("1 corrected", out.getvalue())
        self.assertCounter(1)
        self.assertCounter(0, inst=other)


@postgres_only
class InboxCounterNotifyTests(InboxCounterMixin, TransactionTestCase):
    """NOTIFY only reaches listeners on commit, so these tests commit."""

    def setUp(self):
        super().setUp()
        self.listener = _raw_connection(autocommit=True)
        self.addCleanup(self.listener.close)
        self.listener.execute(f"LISTEN {COUNTERS_CHANNEL}")

    def received(self):
        return [
            n.payload
            for n in self.listener.notifies(timeout=0.5, stop_after=None)
        ]

    def test_one_notification_per_institution_and_transaction(self):
        from django.db import transaction
        with transaction.atomic():
            for i in range(5):
                self._sp(f"ereuse24:{i:06d}")
        self.assertEqual(self.received(), [f"{INBOX_TOPIC}:{self.inst.pk}"])

    def test_recount_notifies_only_a_correction(self):
        self._sp("ereuse24:aaaaaa")
        self.received()
        InboxCounter.recount(self.inst)
        self.assertEqual(self.received(), [])
        InboxCounter.objects.filter(institution=self.inst).update(unassigned=7)
        InboxCounter.recount(self.inst)
        self.assertEqual(self.received(), [f"{INBOX_TOPIC}:{self.inst.pk}"])

    def test_no_notification_when_the_inbox_does_not_change(self):
        self._sp("ereuse24:aaaaaa")
        self.lot1.add("ereuse24:aaaaaa")
        self.received()
        self.lot2.add("ereuse24:aaaaaa")    # already out of the Inbox
        self.assertEqual(self.received(), [])

    def test_rollback_sends_nothing(self):
        from django.db import transaction
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self._sp("ereuse24:aaaaaa")
                raise RuntimeError
        self.assertEqual(self.received(), [])
        self.assertCounter(0)


@postgres_only
class InboxCounterConcurrencyTests(InboxCounterMixin, TransactionTestCase):

    def test_same_root_into_two_lots_at_once(self):
        """Two open transactions each put the root in a different lot.

        Without the counter row lock both would see "no other lot" and
        subtract one each, leaving the counter at -1.
        """
        self._sp("ereuse24:aaaaaa")
        self.assertCounter(1)
        insert = "INSERT INTO lot_devicelot (lot_id, device_id) VALUES (%s, %s)"

        first = _raw_connection(autocommit=False)
        second = _raw_connection(autocommit=False)
        self.addCleanup(first.close)
        self.addCleanup(second.close)

        first.execute(insert, [self.lot1.pk, "ereuse24:aaaaaa"])

        done = threading.Event()

        def run_second():
            # Blocks on the counter row until ``first`` commits.
            second.execute(insert, [self.lot2.pk, "ereuse24:aaaaaa"])
            second.commit()
            done.set()

        worker = threading.Thread(target=run_second)
        worker.start()
        self.assertFalse(done.wait(0.5), "second writer should be waiting")
        first.commit()
        worker.join(timeout=10)
        self.assertTrue(done.is_set())

        self.assertCounter(0)

    def _blocks(self, holder_sql, holder_params, writer_sql, writer_params):
        """Whether ``writer`` waits while ``holder`` keeps its transaction open."""
        holder = _raw_connection(autocommit=False)
        writer = _raw_connection(autocommit=False)
        self.addCleanup(holder.close)
        self.addCleanup(writer.close)
        holder.execute(holder_sql, holder_params)
        done = threading.Event()

        def run_writer():
            writer.execute(writer_sql, writer_params)
            writer.commit()
            done.set()

        worker = threading.Thread(target=run_writer)
        worker.start()
        blocked = not done.wait(0.5)
        holder.commit()
        worker.join(timeout=10)
        self.assertTrue(done.is_set())
        return blocked

    def test_lock_is_shared_and_per_institution(self):
        """Any holder of the institution's counters lock (here, what another
        counter's trigger or recount() would take) holds back the Inbox
        triggers of that institution, and only of that institution."""
        other = Institution.objects.create(name="Other")
        other_tag = LotTag.objects.create(name="t", owner=other)
        other_lot = Lot.objects.create(name="L", owner=other, type=other_tag)
        lock = "SELECT dhub_counters_lock(ARRAY[%s]::bigint[])"
        insert = "INSERT INTO lot_devicelot (lot_id, device_id) VALUES (%s, %s)"

        self.assertTrue(self._blocks(
            lock, [self.inst.pk], insert, [self.lot1.pk, "ereuse24:aaaaaa"]))
        self.assertFalse(self._blocks(
            lock, [self.inst.pk], insert, [other_lot.pk, "ereuse24:aaaaaa"]))
