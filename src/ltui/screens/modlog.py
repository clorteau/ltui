# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""The moderation log (instance-wide or for one community)."""

from __future__ import annotations

from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.widgets import Footer, Header, ListItem, Static

from ..util import full_ref, parse_time, time_ago
from ..widgets.items import TextItem
from ..widgets.paged import PagedList
from .base import PAGE_SIZE, BaseScreen

JSON = dict[str, Any]


def _who(entry: JSON) -> str:
    mod = entry.get("moderator") or entry.get("admin")
    return f"@{full_ref(mod)}" if mod else "a moderator"


def describe(kind: str, e: JSON) -> tuple[str | None, Text]:
    """Return (timestamp, description) for one modlog entry."""
    record = next((v for k, v in e.items() if k.startswith(("mod_", "admin_")) and isinstance(v, dict)), {})
    when = record.get("when_")
    t = Text()
    t.append(_who(e), style="cyan")
    t.append(" ")

    def comm() -> str:
        return f"!{full_ref(e['community'])}" if e.get("community") else ""

    if kind == "removed_posts":
        t.append(
            "removed" if record.get("removed") else "restored",
            style="red" if record.get("removed") else "green",
        )
        t.append(f" post “{e['post']['name']}” in {comm()}")
    elif kind == "locked_posts":
        t.append("locked" if record.get("locked") else "unlocked", style="yellow")
        t.append(f" post “{e['post']['name']}” in {comm()}")
    elif kind == "featured_posts":
        t.append("pinned" if record.get("featured") else "unpinned", style="green")
        where = comm() if record.get("is_featured_community") else "the instance"
        t.append(f" post “{e['post']['name']}” in {where}")
    elif kind == "removed_comments":
        t.append(
            "removed" if record.get("removed") else "restored",
            style="red" if record.get("removed") else "green",
        )
        t.append(f" a comment by @{full_ref(e['commenter'])} on “{e['post']['name']}”")
    elif kind == "removed_communities":
        t.append("removed" if record.get("removed") else "restored", style="red")
        t.append(f" community {comm()}")
    elif kind == "banned_from_community":
        t.append(
            "banned" if record.get("banned") else "unbanned", style="red" if record.get("banned") else "green"
        )
        t.append(f" @{full_ref(e['banned_person'])} from {comm()}")
    elif kind == "banned":
        t.append(
            "banned" if record.get("banned") else "unbanned", style="red" if record.get("banned") else "green"
        )
        t.append(f" @{full_ref(e['banned_person'])} from the site")
    elif kind == "added_to_community":
        t.append("removed" if record.get("removed") else "appointed", style="yellow")
        t.append(f" @{full_ref(e['modded_person'])} as moderator of {comm()}")
    elif kind == "transferred_to_community":
        t.append("transferred", style="yellow")
        t.append(f" {comm()} to @{full_ref(e['modded_person'])}")
    elif kind == "added":
        t.append("removed" if record.get("removed") else "appointed", style="yellow")
        t.append(f" @{full_ref(e['modded_person'])} as admin")
    elif kind == "hidden_communities":
        t.append("hid" if record.get("hidden") else "unhid", style="yellow")
        t.append(f" community {comm()}")
    elif kind.startswith("admin_purged_"):
        t.append("purged", style="bold red")
        t.append(f" a {kind.removeprefix('admin_purged_').rstrip('s')}")
    else:
        t.append(kind.replace("_", " "))
    if record.get("reason"):
        t.append(f" — reason: {record['reason']}", style="italic")
    if record.get("expires"):
        t.append(f" (until {record['expires'][:10]})", style="dim")
    t.append(f"  · {time_ago(when)} ago", style="dim")
    return when, t


class ModlogScreen(BaseScreen):
    def __init__(self, community: JSON | None = None) -> None:
        super().__init__()
        self.community = community

    def compose(self) -> ComposeResult:
        yield Header()
        where = f"!{full_ref(self.community)}" if self.community else "the instance"
        yield Static(f"[b reverse] Modlog [/]  {where}", classes="bar")
        yield PagedList(self.load, id="modlog", empty_text="No moderation actions")
        yield Footer()

    def on_mount(self) -> None:
        lst = self.query_one(PagedList)
        lst.reload()
        lst.focus()

    async def load(self, page: int) -> list[ListItem]:
        client = self.lapp.client
        assert client is not None
        res = await client.get_modlog(
            community_id=self.community["id"] if self.community else None,
            page=page,
            limit=PAGE_SIZE,
            type_="All",
        )
        entries: list[tuple[str, Text]] = []
        for kind, values in res.items():
            if isinstance(values, list):
                for e in values:
                    when, text = describe(kind, e)
                    entries.append((when or "", text))
        entries.sort(key=lambda x: parse_time(x[0]) or 0, reverse=True)  # type: ignore[arg-type,return-value]
        return [TextItem(text) for _, text in entries]
