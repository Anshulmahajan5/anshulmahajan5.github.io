"""Sends frames to the iDotMatrix over Bluetooth, keeping the connection alive.

Only the same Bluetooth commands the official app uses are sent. Nothing is
flashed to the device, so firmware and warranty are untouched.
"""

from __future__ import annotations

import asyncio
import collections
import hashlib
import time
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
        self.powered: bool | None = None
        self.paused_until: float | None = None  # stepped aside for the iDotMatrix phone app
        # timestamps of image uploads in the last 24 h (shown as "frame updates")
        state.writes = collections.deque(maxlen=200_000)

    async def run(self) -> None: ...
    async def stop(self) -> None: ...
    async def set_brightness(self, percent: int) -> None: ...
    async def power(self, on: bool) -> None: ...
    def set_address(self, address: str) -> None: ...

    async def show(self, img: Image.Image) -> bool:
        """Upload if different from what's on the frame. Returns True if uploaded."""
        data = png_bytes(img)
        digest = hashlib.sha1(data).hexdigest()
        if digest == self._last:
            return False
        async with self._lock:
            ok = await self._send(data)
        if ok:
            self.state.frame_png = data
            self._record_write()
        self._last = digest if ok else None
        return ok

    async def show_native_clock(self, style: int, show_date: bool, hour24: bool, rgb) -> bool:
        """Switch the frame to its own clock (no images uploaded while it shows)."""
        key = f"native:{style}:{show_date}:{hour24}:{tuple(rgb)}"
        if key == self._last:
            return False
        async with self._lock:
            ok = await self._native_clock(style, show_date, hour24, rgb)
        self._last = key if ok else None
        return ok

    async def show_effect(self, style: int, colors: list) -> bool:
        """Frame's own built-in animation: it animates by itself, no images sent."""
        cols = [tuple(int(c) for c in rgb) for rgb in colors][:7]
        while len(cols) < 2:
            cols.append((255, 255, 255))
        key = f"effect:{style}:{cols}"
        if key == self._last:
            return False
        async with self._lock:
            ok = await self._effect(int(style) % 7, cols)
        self._last = key if ok else None
        return ok

    async def show_gif(self, data: bytes) -> bool:
        """Upload an animated GIF once; the frame then loops it by itself."""
        key = "gif:" + hashlib.sha1(data).hexdigest()
        if key == self._last:
            return False
        async with self._lock:
            ok = await self._gif(data)
        if ok:
            self._record_write()
        self._last = key if ok else None
        return ok

    async def _effect(self, style, cols) -> bool:
        return True

    async def _gif(self, data: bytes) -> bool:
        return True

    # ---- hand the frame back / step aside -------------------------------------
    def paused(self) -> bool:
        return self.paused_until is not None and time.time() < self.paused_until

    async def show_own(self) -> bool:
        """Leave Pixel Hub's drawing mode so the frame shows its own content again
        (whatever the iDotMatrix app last put on it, e.g. its GIF)."""
        if self._last == "own":
            return False
        async with self._lock:
            ok = await self._own()
        self._last = "own" if ok else None
        return ok

    async def hand_back(self, mode: str, effect: int = 1, colors=None, clock_style: int = 0,
                        hour24: bool = False) -> None:
        """What the frame shows when Pixel Hub closes or pauses."""
        log.info("handing the frame back: %s", mode)
        if mode == "own":
            await self.show_own()
        elif mode == "clock":
            await self.show_native_clock(clock_style, True, hour24, (255, 255, 255))
        elif mode == "animation":
            await self.show_effect(effect, colors or [(255, 45, 117), (0, 200, 255)])
        elif mode == "off":
            await self.power(False)

    async def pause(self, seconds: float, **handback) -> None:
        """Step aside so the iDotMatrix app can connect (the frame takes one connection)."""
        if handback.get("mode", "none") != "none":
            try:
                await asyncio.wait_for(self.hand_back(**handback), timeout=8)
            except Exception as exc:  # noqa: BLE001
                log.warning("hand-back before pausing failed: %s", exc)
        self.paused_until = time.time() + seconds
        await self._release()
        self.state.poke()

    def resume(self) -> None:
        self.paused_until = None
        self._last = None
        self.powered = None
        self.state.poke()

    async def _own(self) -> bool:
        return True

    async def _release(self) -> None:
        pass

    def _record_write(self) -> None:
        w = self.state.writes
        w.append(time.time())
        cutoff = time.time() - 86400
        while w and w[0] < cutoff:
            w.popleft()

    async def _send(self, data: bytes) -> bool:
        return True

    async def _native_clock(self, style, show_date, hour24, rgb) -> bool:
        return True


class PreviewDisplay(Display):
    """No hardware: frames are only shown in the control panel."""

    async def run(self) -> None:
        while True:
            if self.paused():
                self.state.device = {"status": "paused", "address": "", "message": "Paused for the iDotMatrix app"}
            else:
                self.state.device = {"status": "preview", "address": "", "message": "Preview mode (no frame)"}
            await asyncio.sleep(1)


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
            if self.paused():
                if self.connected:
                    await self._release()
                until = "until you resume" if self.paused_until == float("inf") else \
                    "until " + time.strftime("%H:%M", time.localtime(self.paused_until))
                self._status("paused", f"Disconnected so the iDotMatrix app can connect ({until})")
                await asyncio.sleep(2)
                continue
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
                self.powered = None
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
        await self._release()

    async def _release(self) -> None:
        """Let go of the Bluetooth connection (the frame then accepts the phone app)."""
        self.connected = False
        try:
            if self.conn:
                await self.conn.disconnect()
                self.conn.client = None
        except Exception:  # noqa: BLE001
            pass

    async def _own(self) -> bool:
        if not self.connected:
            return False
        from idotmatrix import Image as IdmImage

        if await IdmImage().setMode(0) is False:  # 0 = leave DIY/drawing mode
            return False
        self._image_mode = False
        return True

    async def set_brightness(self, percent: int) -> None:
        self._brightness = max(5, min(100, int(percent)))
        if not self.connected:
            return
        from idotmatrix import Common

        async with self._lock:
            await Common().setBrightness(self._brightness)

    async def power(self, on: bool) -> None:
        if not self.connected or self.powered == on:
            return
        from idotmatrix import Common

        async with self._lock:
            await (Common().screenOn() if on else Common().screenOff())
        self.powered = on

    async def sync_time(self) -> None:
        from datetime import datetime

        from idotmatrix import Common

        n = datetime.now()
        async with self._lock:
            await Common().setTime(n.year, n.month, n.day, n.hour, n.minute, n.second)
        self._synced = time.time()

    async def _effect(self, style, cols) -> bool:
        if not self.connected:
            return False
        from idotmatrix import Effect

        if await Effect().setMode(style, cols) is False:
            return False
        self._image_mode = False
        return True

    async def _gif(self, data: bytes) -> bool:
        if not self.connected:
            return False
        from idotmatrix import Gif

        path = self._tmp.replace("frame.png", "idle.gif")
        with open(path, "wb") as f:
            f.write(data)
        if await Gif().uploadUnprocessed(path) is False:
            return False
        self._image_mode = False
        return True

    async def _native_clock(self, style, show_date, hour24, rgb) -> bool:
        if not self.connected:
            return False
        from idotmatrix import Clock

        if time.time() - getattr(self, "_synced", 0) > 6 * 3600:
            # the built-in clock needs the right time (we already hold the lock here)
            from datetime import datetime

            from idotmatrix import Common

            n = datetime.now()
            await Common().setTime(n.year, n.month, n.day, n.hour, n.minute, n.second)
            self._synced = time.time()
        r, g, b = (int(c) for c in rgb)
        ok = await Clock().setMode(int(style) % 8, bool(show_date), bool(hour24), r, g, b)
        if ok is False:
            return False
        self._image_mode = False  # next image upload must re-enter image mode
        return True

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
