import asyncio
import uuid as uuidlib
from unittest import skipUnless
from unittest.mock import patch

from asgiref.sync import sync_to_async
from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse

from dashboard import counters, live
from evidence.models import SystemProperty
from lot.models import INBOX_TOPIC, Lot, LotTag
from user.models import Institution, User

postgres_only = skipUnless(
    connection.vendor == "postgresql", "live counters need Postgres")


async def wait_for(event, timeout=5):
    await asyncio.wait_for(event.wait(), timeout)


class FakeReaders:
    """Replace the registered readers with in-memory ones."""

    def __init__(self, values):
        self.values = values      # {(topic, institution id): {badge: value}}
        self.calls = []

    def reader(self, topic):
        def read(institution_id):
            self.calls.append((topic, institution_id))
            return self.values.get((topic, institution_id), {})
        return read

    def patch(self, test):
        topics = {topic for topic, _ in self.values}
        patcher = patch.object(
            counters, "_READERS", {t: self.reader(t) for t in topics})
        patcher.start()
        test.addCleanup(patcher.stop)
        # No database behind the fake readers.
        patcher = patch.object(
            live, "_read_sync",
            lambda reader, inst: counters.read_badges(reader, inst))
        patcher.start()
        test.addCleanup(patcher.stop)


class SubscriberTests(SimpleTestCase):

    async def test_keeps_only_the_latest_value_of_each_badge(self):
        sub = live.Subscriber(1)
        sub.push({"inbox": "3"})
        sub.push({"inbox": "4", "state-1": "2"})
        self.assertTrue(sub.wake.is_set())
        self.assertEqual(sub.take(), {"inbox": "4", "state-1": "2"})
        self.assertFalse(sub.wake.is_set())
        self.assertEqual(sub.take(), {})

    async def test_empty_push_does_not_wake(self):
        sub = live.Subscriber(1)
        sub.push({})
        self.assertFalse(sub.wake.is_set())


class ReadBadgesTests(SimpleTestCase):

    def test_zero_renders_empty(self):
        self.assertEqual(
            counters.read_badges(lambda i: {"inbox": 0, "x": 5}, 1),
            {"inbox": "", "x": "5"})

    def test_rejects_names_unsafe_as_sse_events(self):
        with self.assertRaises(ValueError):
            counters.read_badges(lambda i: {"in box": 1}, 1)


class HubTests(SimpleTestCase):
    """Notification handling, with the listener kept out of the way."""

    def setUp(self):
        self.readers = FakeReaders({
            ("inbox", 1): {"inbox": 3},
            ("inbox", 2): {"inbox": 9},
            ("states", 1): {"state-5": 1},
        })
        self.readers.patch(self)
        patcher = patch.object(live, "DEBOUNCE", 0.05)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hub = live.CounterHub()
        patcher = patch.object(self.hub, "_ensure_listener", self._no_listener)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _no_listener(self):
        self.hub._loop = asyncio.get_running_loop()

    async def test_snapshot_reads_every_topic(self):
        self.assertEqual(
            await self.hub.snapshot(1), {"inbox": "3", "state-5": "1"})

    async def test_notifications_are_coalesced(self):
        sub = self.hub.subscribe(1)
        for _ in range(10):
            self.hub.on_payload("inbox:1")
        await wait_for(sub.wake)
        self.assertEqual(sub.take(), {"inbox": "3"})
        self.assertEqual(self.readers.calls, [("inbox", 1)])

    async def test_only_the_institution_of_the_notification(self):
        sub1 = self.hub.subscribe(1)
        sub2 = self.hub.subscribe(2)
        self.hub.on_payload("inbox:2")
        await wait_for(sub2.wake)
        self.assertEqual(sub2.take(), {"inbox": "9"})
        self.assertFalse(sub1.wake.is_set())

    async def test_every_stream_of_the_institution(self):
        subs = [self.hub.subscribe(1) for _ in range(3)]
        self.hub.on_payload("states:1")
        for sub in subs:
            await wait_for(sub.wake)
            self.assertEqual(sub.take(), {"state-5": "1"})
        self.assertEqual(self.readers.calls, [("states", 1)])

    async def test_ignores_institutions_without_streams(self):
        self.hub.on_payload("inbox:2")
        self.assertIsNone(self.hub._flush_task)
        self.assertEqual(self.readers.calls, [])

    async def test_ignores_malformed_and_unknown(self):
        self.hub.subscribe(1)
        with self.assertLogs("django", "WARNING"):
            self.hub.on_payload("garbage")
            self.hub.on_payload("nope:1")
        self.assertIsNone(self.hub._flush_task)

    async def test_unsubscribe_forgets_the_institution(self):
        sub = self.hub.subscribe(1)
        self.hub.unsubscribe(sub)
        self.hub.on_payload("inbox:1")
        self.assertIsNone(self.hub._flush_task)

    async def test_a_failing_reader_does_not_stop_the_others(self):
        def broken(institution_id):
            raise RuntimeError("boom")
        counters._READERS["broken"] = broken
        sub = self.hub.subscribe(1)
        with self.assertLogs("django", "ERROR"):
            self.hub.on_payload("broken:1")
            self.hub.on_payload("inbox:1")
            await wait_for(sub.wake)
            await asyncio.sleep(0.1)
        self.assertEqual(sub.take(), {"inbox": "3"})

    async def test_reconnection_refreshes_every_stream(self):
        sub = self.hub.subscribe(1)
        self.hub._mark_all_dirty()
        await wait_for(sub.wake)
        self.assertEqual(sub.take(), {"inbox": "3", "state-5": "1"})


class StreamTests(HubTests):

    async def _collect(self, gen, n):
        return [await anext(gen) for _ in range(n)]

    async def test_starts_with_retry_and_current_values(self):
        gen = live.stream(1, hub=self.hub)
        try:
            chunks = await self._collect(gen, 3)
        finally:
            await gen.aclose()
        self.assertEqual(chunks[0], f"retry: {live.RECONNECT_MS}\n\n")
        self.assertCountEqual(chunks[1:], [
            "event: inbox\ndata: 3\n\n", "event: state-5\ndata: 1\n\n"])

    async def test_sends_changes(self):
        gen = live.stream(1, hub=self.hub)
        try:
            await self._collect(gen, 3)
            self.readers.values[("inbox", 1)] = {"inbox": 0}
            self.hub.on_payload("inbox:1")
            self.assertEqual(await anext(gen), "event: inbox\ndata: \n\n")
        finally:
            await gen.aclose()

    async def test_heartbeat_and_lifetime(self):
        with patch.object(live, "HEARTBEAT", 0.05), \
                patch.object(live, "STREAM_LIFETIME", 0.12):
            gen = live.stream(1, hub=self.hub)
            chunks = [chunk async for chunk in gen]
        self.assertIn(": ping\n\n", chunks)

    async def test_closing_the_stream_unsubscribes(self):
        gen = live.stream(1, hub=self.hub)
        await self._collect(gen, 1)
        self.assertIn(1, self.hub._subscribers)
        await gen.aclose()
        self.assertNotIn(1, self.hub._subscribers)


class ViewTests(TestCase):

    def setUp(self):
        self.inst = Institution.objects.create(name="Inst")
        self.user = User.objects.create(
            email="u@test.local", institution=self.inst)
        LotTag.objects.create(name="Inbox", owner=self.inst, inbox=True)

    def test_page_under_wsgi_does_not_connect(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:unassigned"))
        self.assertContains(response, 'sse-swap="inbox"')
        self.assertNotContains(response, "sse-connect")

    def test_stream_under_wsgi_tells_the_browser_to_wait(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:counters_stream"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.content.decode(),
            f"retry: {live.UNAUTHENTICATED_RETRY_MS}\n\n")

    async def test_anonymous_stream_tells_the_browser_to_wait(self):
        response = await self.async_client.get(
            reverse("dashboard:counters_stream"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.streaming)


@postgres_only
class ViewAsgiTests(TransactionTestCase):

    def setUp(self):
        self.inst = Institution.objects.create(name="Inst")
        self.user = User.objects.create(
            email="u@test.local", institution=self.inst)
        LotTag.objects.create(name="Inbox", owner=self.inst, inbox=True)
        SystemProperty.objects.create(
            owner=self.inst, uuid=uuidlib.uuid4(), value="ereuse24:aaaaaa")

    async def test_page_under_asgi_connects(self):
        await self.async_client.aforce_login(self.user)
        response = await self.async_client.get(reverse("dashboard:unassigned"))
        self.assertContains(response, "sse-connect")

    async def test_stream_under_asgi(self):
        await self.async_client.aforce_login(self.user)
        response = await self.async_client.get(
            reverse("dashboard:counters_stream"))
        self.assertTrue(response.streaming)
        self.assertEqual(response["Content-Type"], "text/event-stream")
        self.assertEqual(response["X-Accel-Buffering"], "no")
        chunks = aiter(response.streaming_content)
        try:
            self.assertEqual(
                await anext(chunks), f"retry: {live.RECONNECT_MS}\n\n".encode())
            self.assertEqual(await anext(chunks), b"event: inbox\ndata: 1\n\n")
        finally:
            await chunks.aclose()
            await live.hub.stop()


@postgres_only
class ListenerTests(TransactionTestCase):
    """The real path: a committed write reaches a subscriber."""

    def setUp(self):
        self.inst = Institution.objects.create(name="Inst")
        tag = LotTag.objects.create(name="t", owner=self.inst)
        self.lot = Lot.objects.create(name="L", owner=self.inst, type=tag)
        for patcher in (patch.object(live, "DEBOUNCE", 0.05),
                        patch.object(live, "LISTEN_RETRY_MIN", 0.05)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.hub = live.CounterHub()

    async def asyncTearDown(self):
        await self.hub.stop()

    async def _sp(self, value):
        await sync_to_async(SystemProperty.objects.create)(
            owner=self.inst, uuid=uuidlib.uuid4(), value=value)

    async def _listening_subscriber(self):
        sub = self.hub.subscribe(self.inst.pk)
        await wait_for(self.hub.listening)
        # Drain the refresh every (re)connection sends.
        await wait_for(sub.wake)
        sub.take()
        return sub

    async def test_committed_change_reaches_the_stream(self):
        try:
            sub = await self._listening_subscriber()
            await self._sp("ereuse24:aaaaaa")
            await wait_for(sub.wake)
            self.assertEqual(sub.take(), {INBOX_TOPIC: "1"})

            await sync_to_async(self.lot.add)("ereuse24:aaaaaa")
            await wait_for(sub.wake)
            self.assertEqual(sub.take(), {INBOX_TOPIC: ""})
        finally:
            await self.hub.stop()

    async def test_listener_reconnects_and_resyncs(self):
        try:
            sub = await self._listening_subscriber()

            def kill_listener():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                        " WHERE application_name = %s",
                        ["devicehub counters listener"])

            with self.assertLogs("django", "WARNING"):
                await sync_to_async(kill_listener)()
                # A change while the listener is down is lost as a
                # notification...
                await self._sp("ereuse24:aaaaaa")
                # ...and recovered by the refresh after reconnecting.
                await wait_for(sub.wake)
            self.assertEqual(sub.take(), {INBOX_TOPIC: "1"})
            self.assertTrue(self.hub.listening.is_set())
        finally:
            await self.hub.stop()
