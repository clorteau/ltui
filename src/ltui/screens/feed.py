# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Home feed: subscribed / local / all posts."""

from __future__ import annotations

import random

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, Static

from ..api import LISTING_TYPES, POST_SORTS
from ..util import fmt_num
from ..widgets.paged import PagedList
from .base import BaseScreen, PostSource
from .modals import ChoiceModal, MarkdownModal


class FeedScreen(BaseScreen):
    BINDINGS = [
        Binding("escape", "noop", show=False),
        Binding("q", "app.quit", "Quit", show=False),
        Binding("l", "listing", "Listing"),
        Binding("t", "sort", "Sort"),
        Binding("n", "new_post", "New post"),
        Binding("R,f5", "refresh", "Refresh"),
        Binding("v", "info", "Instance", show=False),
        Binding("1", "set_listing('Subscribed')", show=False),
        Binding("2", "set_listing('Local')", show=False),
        Binding("3", "set_listing('All')", show=False),
        Binding("4", "set_listing('ModeratorView')", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        app = self.lapp
        if app.logged_in:
            lu = app.local_user
            self.listing = lu.get("default_listing_type") or "Subscribed"
            self.sort = lu.get("default_sort_type") or "Active"
        else:
            local = app.local_site
            listing = local.get("default_post_listing_type") or app.config.default_listing
            self.listing = listing if listing in ("Local", "All") else "Local"
            self.sort = local.get("default_sort_type") or app.config.default_sort
        taglines = app.site.get("taglines") or []
        self.tagline = random.choice(taglines)["content"] if taglines else ""

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="bar", classes="bar")
        yield PagedList(self.load, id="posts", empty_text="No posts here yet")
        yield Footer()

    def on_mount(self) -> None:
        self.update_bar()
        self.query_one(PagedList).reload()
        self.query_one(PagedList).focus()

    def update_bar(self) -> None:
        site = self.lapp.site.get("site_view", {}).get("site", {})
        bar = Text()
        bar.append(f" {site.get('name', 'Lemmy')} ", style="bold reverse")
        bar.append("  ")
        bar.append(self.listing, style="bold")
        bar.append(" · ", style="dim")
        bar.append(self.sort, style="bold")
        bar.append("   l listing · t sort · n new post · . actions · ? help", style="dim")
        if self.tagline:
            bar.append(f"\n {self.tagline}", style="italic dim")
        self.query_one("#bar", Static).update(bar)

    async def load(self, page: int):
        return await self._source(page)

    @property
    def _source(self) -> PostSource:
        params = dict(type_=self.listing, sort=self.sort)
        if not hasattr(self, "_src") or self._src.params != params:
            self._src = PostSource(self.lapp, **params)
        return self._src

    def reload(self) -> None:
        self.update_bar()
        self.query_one(PagedList).reload()

    def available_listings(self) -> list[str]:
        app = self.lapp
        if not app.logged_in:
            return ["Local", "All"]
        return [lt for lt in LISTING_TYPES if lt != "ModeratorView" or app.moderates_any]

    def action_noop(self) -> None:
        pass

    def action_set_listing(self, listing: str) -> None:
        if listing not in self.available_listings():
            self.notify(f"{listing} is not available", severity="warning")
            return
        self.listing = listing
        self.reload()

    @work
    async def action_listing(self) -> None:
        choice = await self.app.push_screen_wait(
            ChoiceModal("Listing", self.available_listings(), self.listing)
        )
        if choice:
            self.action_set_listing(choice)

    @work
    async def action_sort(self) -> None:
        choice = await self.app.push_screen_wait(ChoiceModal("Sort posts by", POST_SORTS, self.sort))
        if choice:
            self.sort = choice
            self.reload()

    def action_refresh(self) -> None:
        self.reload()
        self.lapp.refresh_unread()

    @work
    async def action_new_post(self) -> None:
        await self.lapp.new_post_dialog()

    def action_info(self) -> None:
        site_view = self.lapp.site.get("site_view", {})
        site = site_view.get("site", {})
        counts = site_view.get("counts", {})
        admins = ", ".join(f"@{a['person']['name']}" for a in self.lapp.site.get("admins", []))
        text = (
            f"# {site.get('name', '')}\n\n{site.get('description') or ''}\n\n"
            f"Lemmy {self.lapp.site.get('version', '?')} · "
            f"{fmt_num(counts.get('users'))} users · "
            f"{fmt_num(counts.get('users_active_month'))} active this month · "
            f"{fmt_num(counts.get('communities'))} communities · "
            f"{fmt_num(counts.get('posts'))} posts · {fmt_num(counts.get('comments'))} comments\n\n"
            f"**Admins:** {admins}\n\n---\n\n{site.get('sidebar') or ''}"
        )
        self.app.push_screen(MarkdownModal("Instance", text))
