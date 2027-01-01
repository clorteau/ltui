# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Inline images, for terminals that can draw them.

Uses textual-image, which speaks the kitty graphics protocol and sixel, and
can fall back to coloured half-blocks.  The terminal must be probed *before*
Textual starts (Textual then owns stdin), so `init_images()` is called from
the command line entry point.
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Center, Vertical
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Label, Static

from . import __version__
from .util import unproxy

MODES = ("auto", "always", "off")
MAX_BYTES = 20 * 1024 * 1024
IMAGE_EXT = re.compile(r"\.(png|jpe?g|gif|webp|avif|bmp|tiff?)$", re.I)
MD_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*<?(https?://[^\s)>]+)>?(?:\s+\"[^\"]*\")?\s*\)")


@dataclass
class ImageSupport:
    enabled: bool = False
    protocol: str = "none"  # kitty, sixel, halfcell, unicode or none
    widget_cls: Any = None

    @property
    def description(self) -> str:
        names = {
            "kitty": "kitty graphics protocol",
            "sixel": "sixel graphics",
            "halfcell": "coloured half-blocks",
            "unicode": "text only",
            "none": "unavailable",
        }
        state = "on" if self.enabled else "off"
        return f"{state} ({names.get(self.protocol, self.protocol)})"


support = ImageSupport()


def init_images(mode: str = "auto") -> ImageSupport:
    """Probe the terminal and decide whether images are shown.

    auto: only with a real graphics protocol (kitty, sixel);
    always: also with half-block rendering; off: never.
    """
    global support
    if mode == "off":
        support = ImageSupport(False, "none")
        return support
    # A terminal that ignores the probe makes textual-image log a warning with a
    # traceback; with logging unconfigured Python would print it on stderr.
    logging.getLogger("textual_image").addHandler(logging.NullHandler())
    try:
        from textual_image import widget as image_widget  # probes the terminal on import
        from textual_image.renderable import HalfcellImage, SixelImage, TGPImage
        from textual_image.renderable import Image as Renderable
    except Exception:  # missing package, or a terminal that answers oddly
        support = ImageSupport(False, "none")
        return support
    protocol = {TGPImage: "kitty", SixelImage: "sixel", HalfcellImage: "halfcell"}.get(Renderable, "unicode")
    enabled = protocol in ("kitty", "sixel") or (mode == "always" and protocol == "halfcell")
    support = ImageSupport(enabled, protocol, image_widget.Image)
    return support


def set_support(value: ImageSupport) -> None:
    """Force a configuration (tests, embedding)."""
    global support
    support = value


def cell_size() -> tuple[int, int]:
    """Pixel size of one terminal cell (width, height)."""
    try:
        from textual_image._terminal import get_cell_size

        size = get_cell_size()
        if size.width > 0 and size.height > 0:
            return size.width, size.height
    except Exception:
        pass
    return 10, 20


def fit(pixels: tuple[int, int], max_cols: int, max_rows: int) -> tuple[int, int]:
    """Largest cell box keeping the aspect ratio, within max_cols × max_rows."""
    width, height = pixels
    cw, ch = cell_size()
    if width <= 0 or height <= 0:
        return 0, 0
    cols = width / cw
    rows = height / ch
    scale = min(1.0, max_cols / cols, max_rows / rows)
    return max(1, round(cols * scale)), max(1, round(rows * scale))


# ----------------------------------------------------------------- urls


def is_image_url(url: str | None) -> bool:
    if not url:
        return False
    return bool(IMAGE_EXT.search(urlparse(unproxy(url) or url).path))


def post_image(post: dict) -> str | None:
    """The image to show for a post: its link if it is an image, else its thumbnail."""
    url = post.get("url")
    if url and ((post.get("url_content_type") or "").startswith("image/") or is_image_url(url)):
        return url
    return post.get("thumbnail_url")


def markdown_images(text: str | None, limit: int = 4) -> list[str]:
    seen: list[str] = []
    for url in MD_IMAGE.findall(text or ""):
        if url not in seen:
            seen.append(url)
        if len(seen) >= limit:
            break
    return seen


def sized_url(url: str, px: int | None) -> str:
    """Ask pict-rs for a smaller rendition when the image is hosted by Lemmy."""
    if px and "/pictrs/image/" in url and "?" not in url:
        return f"{url}?thumbnail={px}&format=jpg"
    return url


# ---------------------------------------------------------------- fetch


class ImageCache:
    """Downloads and decodes images, with an LRU cache and limited concurrency.

    Uses its own HTTP client: images often live on other hosts, which must
    never receive the user's Lemmy token.
    """

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, max_items: int = 96) -> None:
        self.transport = transport
        self.max_items = max_items
        self._cache: OrderedDict[str, Any] = OrderedDict()
        self._pending: dict[str, asyncio.Future] = {}
        self._sem = asyncio.Semaphore(4)
        self._http: httpx.AsyncClient | None = None

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=20,
                follow_redirects=True,
                headers={"User-Agent": f"ltui/{__version__}", "Accept": "image/*"},
                transport=self.transport,
            )
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def get(self, url: str, max_px: int | None = None) -> Any:
        """Return a PIL image, or None if it cannot be fetched or decoded."""
        key = f"{max_px}|{url}"
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        task = self._pending.get(key)
        if task is None:
            # The download runs in its own task: a widget that goes away while
            # waiting cancels only its wait, not the download others may share.
            task = asyncio.ensure_future(self._fetch_safe(key, url, max_px))
            self._pending[key] = task
        return await asyncio.shield(task)

    async def _fetch_safe(self, key: str, url: str, max_px: int | None) -> Any:
        try:
            image = await self._fetch(url, max_px)
        except Exception:
            image = None
        finally:
            self._pending.pop(key, None)
        self._cache[key] = image
        while len(self._cache) > self.max_items:
            self._cache.popitem(last=False)
        return image

    async def _fetch(self, url: str, max_px: int | None) -> Any:
        async with self._sem:
            data = await self._download(sized_url(url, max_px))
            if data is None and sized_url(url, max_px) != url:
                data = await self._download(url)
        if data is None:
            return None
        return await asyncio.to_thread(_decode, data, max_px or 1600)

    async def _download(self, url: str) -> bytes | None:
        async with self._client().stream("GET", url) as response:
            if response.status_code != 200:
                return None
            ctype = response.headers.get("content-type", "")
            if ctype and not ctype.startswith(("image/", "application/octet-stream")):
                return None
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > MAX_BYTES:
                    return None
                chunks.append(chunk)
            return b"".join(chunks)


def _decode(data: bytes, max_px: int) -> Any:
    from PIL import Image, ImageOps

    image = Image.open(io.BytesIO(data))
    image.seek(0)  # first frame of animations
    image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
    image.thumbnail((max_px, max_px))
    image.load()
    return image


# --------------------------------------------------------------- widgets


class RemoteImage(Widget):
    """Downloads an image and shows it, fitted in max_cols × max_rows cells."""

    DEFAULT_CSS = """
    RemoteImage { height: auto; width: 1fr; }
    RemoteImage > .image-status { color: $text-muted; height: 1; }
    """

    def __init__(
        self,
        url: str,
        *,
        max_rows: int = 20,
        max_cols: int | None = None,
        max_px: int | None = None,
        quiet: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.url = url
        self.max_rows = max_rows
        self.max_cols = max_cols
        self.max_px = max_px
        self.quiet = quiet

    def compose(self) -> ComposeResult:
        yield Static("" if self.quiet else "🖼  loading image…", classes="image-status")

    def on_mount(self) -> None:
        self.run_worker(self._load(), exclusive=True)

    async def _load(self) -> None:
        cache: ImageCache = self.app.images  # type: ignore[attr-defined]
        image = await cache.get(self.url, self.max_px)
        if not self.is_attached:  # is_mounted stays True after removal
            return
        status = self.query_one(".image-status", Static)
        if image is None or support.widget_cls is None:
            if self.quiet:
                self.display = False
            else:
                status.update("🖼  image unavailable (o opens the link)")
            return
        available = self.max_cols or self.size.width or (self.app.size.width - 8)
        cols, rows = fit(image.size, min(available, self.size.width or available), self.max_rows)
        widget = support.widget_cls(image)
        widget.styles.width = cols
        widget.styles.height = rows
        await status.remove()
        await self.mount(widget)


class ImageModal(ModalScreen[None]):
    """One image, as large as the screen allows."""

    BINDINGS = [
        Binding("escape,q,I,enter", "dismiss(None)", "Close"),
        Binding("o", "open", "Open externally"),
    ]

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog large image-viewer"):
            yield Label(unproxy(self.url) or self.url, classes="dialog-title")
            with Center():
                yield RemoteImage(
                    self.url,
                    max_rows=max(5, self.app.size.height - 10),
                    max_cols=max(10, self.app.size.width - 12),
                )

    def action_open(self) -> None:
        self.app.open_external(unproxy(self.url) or self.url)  # type: ignore[attr-defined]
