"""Talks to the iDotMatrix frame over Bluetooth (or writes previews to disk).

Only the official, documented-by-reverse-engineering BLE commands are used
(the same ones the phone app sends). Nothing is flashed to the device, so the
original firmware and warranty are untouched - power-cycling the frame and
opening the iDotMatrix app returns it to normal.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
import tempfile
from pathlib import Path

from PIL import Image

log = logging.getLogger("hub.display")


def _gif_bytes(frames: list[Image.Image], durations: list[int]) -> bytes:
    buf = io.BytesIO()
    frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=2,
    )
    return buf.getvalue()


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


class Display:
    """Abstract display; see BleDisplay and PreviewDisplay."""

    def __init__(self) -> None:
        self._last_digest: str | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def set_brightness(self, percent: int) -> None: ...

    async def show_image(self, img: Image.Image) -> None:
        data = _png_bytes(img)
        await self._maybe_send("png", data)

    async def show_animation(self, frames: list[Image.Image], durations: list[int]) -> None:
        data = _gif_bytes(frames, durations)
        await self._maybe_send("gif", data)

    async def _maybe_send(self, kind: str, data: bytes) -> None:
        digest = hashlib.sha1(data).hexdigest()
        if digest == self._last_digest:
            return  # identical to what's already on screen - save Bluetooth traffic
        async with self._lock:
            ok = await self._send(kind, data)
        self._last_digest = digest if ok else None

    async def _send(self, kind: str, data: bytes) -> bool:
        raise NotImplementedError


class PreviewDisplay(Display):
    """Writes what would be shown to ./preview/ (no device needed)."""

    def __init__(self, folder: str = "preview") -> None:
        super().__init__()
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.counter = 0

    async def _send(self, kind: str, data: bytes) -> bool:
        self.counter += 1
        path = self.folder / f"{self.counter:04d}.{kind}"
        path.write_bytes(data)
        (self.folder / f"current.{kind}").write_bytes(data)
        log.info("preview: wrote %s (%d bytes)", path, len(data))
        return True

    async def set_brightness(self, percent: int) -> None:
        log.info("preview: brightness %d%%", percent)


class BleDisplay(Display):
    """Real iDotMatrix frame via the `idotmatrix` Python library."""

    def __init__(self, address: str | None, size: int = 32) -> None:
        super().__init__()
        self.address = address or None
        self.size = size
        self._tmpdir = tempfile.mkdtemp(prefix="idm-hub-")

    async def start(self) -> None:
        from idotmatrix import ConnectionManager

        self.conn = ConnectionManager()
        if self.address:
            log.info("connecting to %s ...", self.address)
            await self.conn.connectByAddress(self.address)
        else:
            log.info("scanning for an iDotMatrix device (name starts with IDM-) ...")
            await self.conn.connectBySearch()
            self.address = self.conn.address
        if not self.address:
            raise RuntimeError(
                "No iDotMatrix device found. Is Bluetooth on, the frame powered, "
                "and the phone app closed (the frame accepts one connection at a time)?"
            )
        log.info("connected to %s", self.address)

    async def stop(self) -> None:
        try:
            await self.conn.disconnect()
        except Exception:  # noqa: BLE001
            pass

    async def set_brightness(self, percent: int) -> None:
        from idotmatrix import Common

        percent = max(5, min(100, int(percent)))
        async with self._lock:
            await Common().setBrightness(percent)

    async def _send(self, kind: str, data: bytes) -> bool:
        from idotmatrix import Gif, Image as IdmImage

        path = os.path.join(self._tmpdir, f"frame.{kind}")
        with open(path, "wb") as f:
            f.write(data)
        for attempt in range(3):
            try:
                if kind == "png":
                    await IdmImage().setMode(1)  # enter DIY/image mode
                    result = await IdmImage().uploadUnprocessed(path)
                else:
                    result = await Gif().uploadUnprocessed(path)
                if result is not False:
                    log.debug("sent %s (%d bytes)", kind, len(data))
                    return True
                log.warning("upload failed (attempt %d), reconnecting", attempt + 1)
            except Exception as exc:  # noqa: BLE001
                log.warning("upload error (attempt %d): %s", attempt + 1, exc)
            await self._reconnect()
        log.error("giving up on this frame; will retry on the next update")
        return False

    async def _reconnect(self) -> None:
        try:
            await self.conn.disconnect()
        except Exception:  # noqa: BLE001
            pass
        # bleak can't always reuse a client after a drop - start fresh
        self.conn.client = None
        await asyncio.sleep(2)
        try:
            await self.conn.connect()
        except Exception as exc:  # noqa: BLE001
            log.warning("reconnect failed: %s", exc)
