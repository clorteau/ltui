# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Formatting helpers shared by widgets and screens."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

from rich.text import Text

JSON = dict[str, Any]


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:  # Lemmy < 0.19 sent naive UTC timestamps
        dt = dt.replace(tzinfo=UTC)
    return dt


def time_ago(value: str | None, now: datetime | None = None) -> str:
    dt = parse_time(value)
    if dt is None:
        return "?"
    seconds = int(((now or datetime.now(UTC)) - dt).total_seconds())
    if seconds < 0:
        seconds = 0
    for unit, size in (("y", 31536000), ("mo", 2592000), ("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return "now"


def fmt_num(n: int | None) -> str:
    n = n or 0
    if abs(n) >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if abs(n) >= 10_000:
        return f"{n / 1000:.0f}k"
    if abs(n) >= 1_000:
        return f"{n / 1000:.1f}k"
    return str(n)


def host_of(url: str | None) -> str:
    if not url:
        return ""
    return urlparse(url).netloc


def unproxy(url: str | None) -> str | None:
    """Undo Lemmy's /api/v3/image_proxy?url=... wrapping, for display."""
    if not url or "/image_proxy" not in url:
        return url
    target = parse_qs(urlparse(url).query).get("url")
    return target[0] if target else url


def actor_ref(entity: JSON) -> str:
    """'name' for local actors, 'name@host' for remote ones."""
    name = entity.get("name", "?")
    if entity.get("local", True):
        return name
    host = host_of(entity.get("actor_id"))
    return f"{name}@{host}" if host else name


def full_ref(entity: JSON) -> str:
    """Always 'name@host' (usable with the API from any instance)."""
    name = entity.get("name", "?")
    host = host_of(entity.get("actor_id"))
    return f"{name}@{host}" if host else name


def display_name(person: JSON) -> str:
    return person.get("display_name") or person.get("name", "?")


_SPOILER = re.compile(r"^:::\s*spoiler\s*(.*?)\n(.*?)^:::\s*$", re.M | re.S)


def prepare_markdown(text: str | None) -> str:
    """Rewrite Lemmy markdown extensions into something CommonMark renderers show."""
    if not text:
        return ""

    def spoiler(m: re.Match[str]) -> str:
        title = m.group(1).strip() or "spoiler"
        body = "\n".join(f"> {line}" for line in m.group(2).rstrip().splitlines())
        return f"> **▸ {title}**\n>\n{body}\n"

    return _SPOILER.sub(spoiler, text)


def score_text(score: int, my_vote: int | None) -> Text:
    style = "bold orange1" if my_vote == 1 else "bold medium_purple1" if my_vote == -1 else "bold"
    up = Text("▲", style="orange1" if my_vote == 1 else "dim")
    down = Text("▼", style="medium_purple1" if my_vote == -1 else "dim")
    return Text.assemble(up, " ", (fmt_num(score), style), " ", down)


def post_link(post: JSON) -> str | None:
    return unproxy(post.get("url"))


def badge(label: str, style: str) -> Text:
    return Text(f" {label} ", style=style)
