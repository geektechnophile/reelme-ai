"""Lifecycle wrapper around a flight-controller telemetry stream.

``CompanionRuntime.current_telemetry`` previously did
``await self.fc_adapter.telemetry_stream().__anext__()`` on every call: a **new** async
generator per request (leaking the abandoned one to the garbage collector), no
serialisation of ``connect()``, and no way to close the stream at shutdown.

:class:`TelemetrySource` connects once (guarded by an async lock), keeps a single
generator alive, transparently re-creates it when a finite adapter stream is exhausted,
and closes it (plus the adapter) on shutdown.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

from drone_contracts.telemetry import TelemetryFrame
from drone_fc_bridge.adapter import AdapterError, DroneAdapter


class TelemetrySource:
    """Single-owner, lazily connected telemetry feed."""

    def __init__(self, adapter: DroneAdapter) -> None:
        self._adapter = adapter
        self._stream: AsyncIterator[TelemetryFrame] | None = None
        self._connected = False
        self._lock = asyncio.Lock()
        self._closed = False

    @property
    def adapter(self) -> DroneAdapter:
        return self._adapter

    @property
    def connected(self) -> bool:
        return self._connected

    async def current(self) -> TelemetryFrame:
        """Return the next telemetry frame, connecting on first use."""
        async with self._lock:
            if self._closed:
                raise AdapterError("Telemetry source is closed")
            if not self._connected:
                await self._adapter.connect()
                self._connected = True
            # A finite stream (mock adapter) yields exactly one frame; re-create it rather
            # than surfacing StopAsyncIteration to callers.
            for _ in range(2):
                if self._stream is None:
                    self._stream = self._adapter.telemetry_stream()
                try:
                    return await self._stream.__anext__()
                except StopAsyncIteration:
                    self._stream = None
            raise AdapterError("Flight controller produced no telemetry frame")

    async def aclose(self) -> None:
        """Best-effort shutdown: close the stream then the adapter. Never raises."""
        self._closed = True
        stream, self._stream = self._stream, None
        if stream is not None:
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                with contextlib.suppress(RuntimeError):
                    await aclose()
        if self._connected:
            with contextlib.suppress(AdapterError, OSError):
                await self._adapter.disconnect()
            self._connected = False
