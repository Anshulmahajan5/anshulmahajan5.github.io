"""Sends frames to the iDotMatrix over Bluetooth, keeping the connection alive.

Only the same Bluetooth commands the official app uses are sent. Nothing is
flashed to the device, so firmware and warranty are untouched.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
import tempfile

from PIL import Image

from .state import HubState

log = logging.getLogger("hub.display")


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


async def scan(timeout: float = 8.0) -> list[dict]:
    """Nearby iDotMatrix frames: [{address, name, rssi}]."""
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    out = []
    for dev, adv in found.values():
        name = adv.local_name or dev.name or ""
        if name.startswith("IDM-"):
            out.append({"address": dev.address, "name": name, "rssi": adv.rssi})
    return sorted(out, key=lambda d: -(d["rssi"] or -999))


class Display:
    def __init__(self, state: HubState) -> None:
        self.state = state
        self._last: str | None = None
        self._lock = asyncio.Lock()

    async def run(self) -> None: ...
    async def stop(self) -> None: ...
    async def set_brightness(self, percent: int) -> None: ...
    async def power(self, on: bool) -> None: ...
    def set_address(self, address: str) -> None: ...

    async def show(self, img: Image.Image) -> None:
        data = png_bytes(img)
        self.state.frame_png = data
        digest = hashlib.sha1(data).hexdigest()
        if digest == self._last:
            return
        async with self._lock:
            ok = await self._send(data)
        self._last = digest if ok else None

    async def _send(self, data: bytes) -> bool:
        return True


class PreviewDisplay(Display):
    """No hardware: frames are only shown in the control panel."""

    async def run(self) -> None:
        self.state.device = {"status": "preview", "address": "", "message": "Preview mode (no frame)"}


class BleDisplay(Display):
    def __init__(self, state: HubState, address: str = "") -> None:
        super().__init__(state)
        self.address = address
        self.conn = None
        self.connected = False
        self._image_mode = False
        self._tmp = os.path.join(tempfile.mkdtemp(prefix="pixelhub-"), "frame.png")
        self._brightness: int | None = None
        self._last_error = ""

    def _status(self, status: str, message: str = "") -> None:
        self.state.device = {"status": status, "address": self.address or "", "message": message}
        self.state.poke()

    def set_address(self, address: str) -> None:
        if address != self.address:
            self.address = address
            self.connected = False
            if self.conn:
                self.conn.address = address or None
                self.conn.client = None

    async def run(self) -> None:
        """Connect, and reconnect whenever the link drops."""
        from idotmatrix import ConnectionManager

        self.conn = ConnectionManager()
        while True:
            client = self.conn.client
            if self.connected and client is not None and client.is_connected:
                await asyncio.sleep(3)
                continue
            self.connected = False
            self._image_mode = False
            try:
                if not self.address:
                    self._status("searching", "Looking for a frame named IDM-...")
                    frames = await scan()
                    if not frames:
                        self._status("not found", "No frame found. Is it on, nearby, and the phone app closed?")
                        await asyncio.sleep(15)
                        continue
                    self.address = frames[0]["address"]
                self._status("connecting", f"Connecting to {self.address}")
                if self.conn.client is not None:  # drop a half-dead link first
                    try:
                        await self.conn.disconnect()
                    except Exception:  # noqa: BLE001
                        pass
                self.conn.address = self.address
                self.conn.client = None
                await asyncio.wait_for(self.conn.connect(), timeout=20)
                self.connected = True
                self._last = None  # resend the current frame
                self._last_error = ""
                self._status("connected", f"Connected to {self.address}")
                log.info("frame connected: %s", self.address)
                if self._brightness:
                    await self.set_brightness(self._brightness)
            except Exception as exc:  # noqa: BLE001
                msg = str(exc) or exc.__class__.__name__
                self._status("disconnected", f"Can't connect: {msg}. Retrying...")
                if msg != self._last_error:  # don't repeat the same warning every 10 s
                    log.warning("frame connect failed: %s (will keep retrying)", msg)
                    self._last_error = msg
                await asyncio.sleep(10)

    async def stop(self) -> None:
        try:
            if self.conn:
                await self.conn.disconnect()
        except Exception:  # noqa: BLE001
            pass

    async def set_brightness(self, percent: int) -> None:
        self._brightness = max(5, min(100, int(percent)))
        if not self.connected:
            return
        from idotmatrix import Common

        async with self._lock:
            await Common().setBrightness(self._brightness)

    async def power(self, on: bool) -> None:
        if not self.connected:
            return
        from idotmatrix import Common

        async with self._lock:
            await (Common().screenOn() if on else Common().screenOff())

    async def _send(self, data: bytes) -> bool:
        if not self.connected:
            return False
        from idotmatrix import Image as IdmImage

        with open(self._tmp, "wb") as f:
            f.write(data)
        try:
            if not self._image_mode:
                if await IdmImage().setMode(1) is False:
                    raise RuntimeError("could not enter image mode")
                self._image_mode = True
            if await IdmImage().uploadUnprocessed(self._tmp) is False:
                raise RuntimeError("upload failed")
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("frame upload failed (%s) - reconnecting", exc)
            self.connected = False
            return False
