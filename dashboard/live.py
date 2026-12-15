"""Live sidebar counters: Postgres LISTEN -> per-process hub -> SSE.

One ``CounterHub`` per process (``hub``) keeps a single dedicated database
connection listening on COUNTERS_CHANNEL and fans notifications out to the
SSE streams open in that process. Per notification it does not recount
anything: it calls the topic's reader, which reads stored counters.

- Notifications are coalesced: the first one opens a DEBOUNCE window, and
  every (topic, institution) seen in it is read once when it closes. A bulk
  import costs one read per topic and institution per window, however many
  rows it writes, and only for institutions with an open stream here.
- Reads run in a worker thread (the ORM is sync) on a connection that is
  closed right after, so the hub never holds a request connection.
- After the listener (re)connects, every institution with an open stream
  is refreshed: notifications sent while it was down are lost by design.
- Each stream gets the current values first, so it starts in sync with the
  database whatever changed since the page was rendered.

This only works under ASGI: a stream holds its connection open for its
whole life, which a sync worker cannot afford. ``is_available()`` is what
pages check before asking the browser to connect.
"""

import asyncio
import contextvars
import logging
import random

import psycopg
from asgiref.sync import sync_to_async
from django.core.handlers.asgi import ASGIRequest
from django.db import close_old_connections, connections

from dashboard import counters

logger = logging.getLogger("django")

# Seconds a notification waits for others before the read.
DEBOUNCE = 1.0
# Seconds between SSE comments that keep proxies from closing an idle
# stream (nginx proxy_read_timeout defaults to 60).
HEARTBEAT = 20.0
# A stream ends after this many seconds (plus jitter) and the browser
# reconnects on its own, so a session that ended is noticed and streams
# spread over the workers after a restart.
STREAM_LIFETIME = 30 * 60
# Milliseconds the browser waits before reconnecting after a normal end.
RECONNECT_MS = 5000
# Milliseconds before an unauthenticated browser tries again.
UNAUTHENTICATED_RETRY_MS = 10 * 60 * 1000
# Listener reconnection backoff, in seconds.
LISTEN_RETRY_MIN = 1.0
LISTEN_RETRY_MAX = 30.0


def is_available(request):
    """True if ``request`` can hold a live counters stream."""
    return isinstance(request, ASGIRequest) and counters.is_supported()


def _listen_params():
    # Same server and credentials as the ORM. OPTIONS is not passed on: it
    # mixes Django-only keys with libpq ones, and settings set none today.
    s = connections["default"].settings_dict
    return {
        "dbname": s["NAME"],
        "user": s["USER"],
        "password": s["PASSWORD"],
        "host": s["HOST"] or None,
        "port": s["PORT"] or None,
        "autocommit": True,
        # The connection sits idle until a notification; TCP keepalives
        # detect a peer that vanished without closing it.
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
        "application_name": "devicehub counters listener",
    }


def _read_sync(reader, institution_id):
    close_old_connections()
    try:
        return counters.read_badges(reader, institution_id)
    finally:
        # Pool threads outlive requests; don't leave connections behind.
        connections.close_all()


class Subscriber:
    """One open stream: the latest value of each badge not yet sent."""

    def __init__(self, institution_id):
        self.institution_id = institution_id
        self.pending = {}
        self.wake = asyncio.Event()

    def push(self, badges):
        # Only the latest value of a badge matters, so a slow client never
        # makes this grow beyond one entry per badge.
        self.pending.update(badges)
        if self.pending:
            self.wake.set()

    def take(self):
        badges, self.pending = self.pending, {}
        self.wake.clear()
        return badges


class CounterHub:

    def __init__(self):
        self._subscribers = {}      # institution id -> set of Subscriber
        self._dirty = set()         # (topic, institution id) to read
        self._flush_task = None
        self._listen_task = None
        self._loop = None
        # Set while the listener has LISTEN in place; tests wait on it.
        self.listening = None

    # -- streams ---------------------------------------------------------

    def subscribe(self, institution_id):
        self._ensure_listener()
        sub = Subscriber(institution_id)
        self._subscribers.setdefault(institution_id, set()).add(sub)
        return sub

    def unsubscribe(self, sub):
        subs = self._subscribers.get(sub.institution_id)
        if subs is not None:
            subs.discard(sub)
            if not subs:
                del self._subscribers[sub.institution_id]

    async def snapshot(self, institution_id):
        """Current badges of every topic for ``institution_id``."""
        badges = {}
        for topic in counters.readers():
            try:
                badges.update(await self._read(topic, institution_id))
            except Exception:
                # A broken topic must not take the others down with it.
                logger.exception(
                    "counters: reading %r of institution %s failed",
                    topic, institution_id)
        return badges

    # -- notifications ---------------------------------------------------

    def on_payload(self, payload):
        parsed = counters.parse_payload(payload)
        if parsed is None:
            logger.warning("counters: malformed notification %r", payload)
            return
        topic, institution_id = parsed
        if topic not in counters.readers():
            logger.warning("counters: notification for unknown topic %r", topic)
            return
        if institution_id not in self._subscribers:
            return
        self._dirty.add((topic, institution_id))
        if self._flush_task is None:
            self._flush_task = self._spawn(self._flush_later())

    def _mark_all_dirty(self):
        for institution_id in self._subscribers:
            for topic in counters.readers():
                self._dirty.add((topic, institution_id))
        if self._dirty and self._flush_task is None:
            self._flush_task = self._spawn(self._flush_later())

    async def _flush_later(self):
        try:
            await asyncio.sleep(DEBOUNCE)
        finally:
            self._flush_task = None
        batch, self._dirty = self._dirty, set()
        by_institution = {}
        for topic, institution_id in sorted(batch):
            by_institution.setdefault(institution_id, []).append(topic)
        for institution_id, topics in by_institution.items():
            if institution_id not in self._subscribers:
                continue
            # Every topic of the institution first, then one push, so each
            # stream wakes up once per window.
            badges = {}
            for topic in topics:
                try:
                    badges.update(await self._read(topic, institution_id))
                except Exception:
                    logger.exception(
                        "counters: reading %r of institution %s failed",
                        topic, institution_id)
            for sub in tuple(self._subscribers.get(institution_id, ())):
                sub.push(badges)

    async def _read(self, topic, institution_id):
        reader = counters.readers()[topic]
        return await sync_to_async(_read_sync, thread_sensitive=False)(
            reader, institution_id)

    # -- listener --------------------------------------------------------

    def _spawn(self, coro):
        # A fresh context: the task must not carry the contextvars of the
        # request that happened to start it.
        return self._loop.create_task(coro, context=contextvars.Context())

    def _ensure_listener(self):
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            # First stream of this process, or a new loop (tests).
            self._loop = loop
            self._listen_task = None
            self._flush_task = None
            self.listening = asyncio.Event()
        if self._listen_task is None or self._listen_task.done():
            self._listen_task = self._spawn(self._listen())

    async def _listen(self):
        delay = LISTEN_RETRY_MIN
        while True:
            try:
                conn = await psycopg.AsyncConnection.connect(**_listen_params())
                async with conn:
                    await conn.execute(f"LISTEN {counters.COUNTERS_CHANNEL}")
                    self.listening.set()
                    delay = LISTEN_RETRY_MIN
                    # Anything sent before LISTEN was in place is lost.
                    self._mark_all_dirty()
                    async for notify in conn.notifies():
                        self.on_payload(notify.payload)
                logger.warning("counters: listener connection closed")
            except asyncio.CancelledError:
                raise
            except Exception as err:
                logger.warning("counters: listener failed: %s", err)
            self.listening.clear()
            await asyncio.sleep(delay * random.uniform(1, 1.5))
            delay = min(delay * 2, LISTEN_RETRY_MAX)

    async def stop(self):
        """Cancel the background tasks (tests)."""
        for task in (self._listen_task, self._flush_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._listen_task = self._flush_task = None
        if self.listening is not None:
            self.listening.clear()


hub = CounterHub()


def _event(name, data):
    return f"event: {name}\ndata: {data}\n\n"


async def stream(institution_id, hub=hub):
    """Server-sent events with the badges of ``institution_id``."""
    sub = hub.subscribe(institution_id)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + STREAM_LIFETIME * random.uniform(1, 1.2)
    try:
        yield f"retry: {RECONNECT_MS}\n\n"
        sub.push(await hub.snapshot(institution_id))
        while True:
            for name, data in sub.take().items():
                yield _event(name, data)
            remaining = deadline - loop.time()
            if remaining <= 0:
                return
            try:
                await asyncio.wait_for(
                    sub.wake.wait(), timeout=min(HEARTBEAT, remaining))
            except TimeoutError:
                yield ": ping\n\n"
    finally:
        hub.unsubscribe(sub)
