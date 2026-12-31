# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Base screen and post-list data source."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import ListItem

from ..widgets.items import PostItem

if TYPE_CHECKING:
    from ..app import LemmyApp

JSON = dict[str, Any]
PAGE_SIZE = 20


class BaseScreen(Screen[None]):
    """A screen you can leave with escape or q."""

    BINDINGS = [Binding("escape,q", "back", "Back")]

    @property
    def lapp(self) -> LemmyApp:
        return self.app  # type: ignore[return-value]

    def action_back(self) -> None:
        if len(self.app.screen_stack) > 2:
            self.app.pop_screen()


class PostSource:
    """Loads pages of posts for a PagedList (cursor pagination, de-duplicated)."""

    def __init__(self, app: LemmyApp, show_community: bool = True, **params: Any) -> None:
        self.app = app
        self.params = params
        self.show_community = show_community
        self.cursor: str | None = None
        self.seen: set[int] = set()

    async def __call__(self, page: int) -> list[ListItem]:
        assert self.app.client is not None
        if page == 1:
            self.cursor = None
            self.seen = set()
        for _ in range(3):  # skip pages made only of duplicates
            params = dict(self.params, limit=PAGE_SIZE)
            if self.cursor:
                params["page_cursor"] = self.cursor
            else:
                params["page"] = page
            res = await self.app.client.get_posts(**params)
            posts = res.get("posts", [])
            self.cursor = res.get("next_page")
            fresh = [pv for pv in posts if pv["post"]["id"] not in self.seen]
            self.seen.update(pv["post"]["id"] for pv in fresh)
            if fresh or not posts:
                return [PostItem(pv, self.show_community) for pv in fresh]
            if not self.cursor:
                page += 1
        return []
