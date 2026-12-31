# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Search posts, comments, communities and users (with federation lookup)."""

from __future__ import annotations

import re
from typing import Any

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Footer, Header, Input, ListItem, Select

from ..api import SEARCH_TYPES, LemmyError
from ..widgets.items import CommentItem, CommunityItem, PersonItem, PostItem
from ..widgets.paged import PagedList
from .base import PAGE_SIZE, BaseScreen

JSON = dict[str, Any]
SEARCH_SORTS = ["TopAll", "TopYear", "TopMonth", "TopWeek", "New", "Old", "Hot", "Active", "MostComments"]
REMOTE_REF = re.compile(r"^[!@][\w.]+@[\w.-]+\.\w+$|^https?://")


class SearchScreen(BaseScreen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("ctrl+f", "focus_query", "Edit query", show=False),
    ]

    def __init__(self, query: str = "", type_: str = "All", community_id: int | None = None) -> None:
        super().__init__()
        self.initial = query
        self.type_ = type_
        self.community_id = community_id

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="search-row"):
            yield Input(
                self.initial,
                placeholder="Search…  (also !community@instance, @user@instance or a URL)",
                id="query",
            )
            yield Select([(t, t) for t in SEARCH_TYPES], value=self.type_, allow_blank=False, id="type")
            yield Select([(s, s) for s in SEARCH_SORTS], value="TopAll", allow_blank=False, id="sort")
            yield Select(
                [(x, x) for x in ("All", "Local", "Subscribed")],
                value="All",
                allow_blank=False,
                id="listing",
            )
        yield PagedList(self.load, id="results", empty_text="No results")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#query", Input).focus()
        if self.initial:
            self.run_search()

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_focus_query(self) -> None:
        self.query_one("#query", Input).focus()

    @on(Input.Submitted, "#query")
    def _submitted(self) -> None:
        self.run_search()
        self.query_one(PagedList).focus()

    @on(Select.Changed)
    def _changed(self) -> None:
        if self.query_one("#query", Input).value.strip():
            self.run_search()

    def run_search(self) -> None:
        self.query_one(PagedList).reload()

    async def load(self, page: int) -> list[ListItem]:
        app = self.lapp
        assert app.client is not None
        q = self.query_one("#query", Input).value.strip()
        if not q:
            return []
        items: list[ListItem] = []
        if page == 1 and REMOTE_REF.match(q) and app.logged_in:
            # Federation lookup: fetches the object from its home instance.
            try:
                res = await app.client.resolve_object(q)
            except LemmyError:
                res = {}
            items += self._items(
                {
                    "posts": [res["post"]] if res.get("post") else [],
                    "comments": [res["comment"]] if res.get("comment") else [],
                    "communities": [res["community"]] if res.get("community") else [],
                    "users": [res["person"]] if res.get("person") else [],
                }
            )
            if items:
                return items
        type_ = self.query_one("#type", Select).value
        res = await app.client.search(
            q,
            type_=type_,
            sort=self.query_one("#sort", Select).value,
            listing_type=self.query_one("#listing", Select).value,
            community_id=self.community_id,
            page=page,
            limit=PAGE_SIZE,
        )
        return items + self._items(res)

    @staticmethod
    def _items(res: JSON) -> list[ListItem]:
        items: list[ListItem] = []
        items += [CommunityItem(cv) for cv in res.get("communities", [])]
        items += [PersonItem(pv) for pv in res.get("users", [])]
        items += [PostItem(pv) for pv in res.get("posts", [])]
        items += [CommentItem(cv) for cv in res.get("comments", [])]
        return items
