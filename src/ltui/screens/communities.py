# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Browse, search, subscribe to and create communities."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Checkbox, Footer, Header, Input, Label, ListItem, Select

from ..widgets.items import CommunityItem
from ..widgets.paged import PagedList
from .base import PAGE_SIZE, BaseScreen
from .modals import ConfirmModal, MarkdownEditor

if TYPE_CHECKING:
    from ..app import LemmyApp

JSON = dict[str, Any]
COMMUNITY_SORTS = [
    "Active",
    "Hot",
    "New",
    "Old",
    "TopDay",
    "TopWeek",
    "TopMonth",
    "TopYear",
    "TopAll",
    "MostComments",
    "NewComments",
]


class CommunitiesScreen(BaseScreen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("ctrl+f", "focus_filter", "Filter", show=False),
        Binding("N", "create", "New community"),
    ]

    def compose(self) -> ComposeResult:
        app = self.lapp
        listings = ["Subscribed", "Local", "All"] if app.logged_in else ["Local", "All"]
        with Vertical():
            yield Header()
            with Horizontal(id="search-row"):
                yield Input(placeholder="Filter by name (enter to search)…", id="filter")
                yield Select([(x, x) for x in listings], value=listings[0], allow_blank=False, id="listing")
                yield Select([(s, s) for s in COMMUNITY_SORTS], value="Active", allow_blank=False, id="sort")
            yield PagedList(self.load, id="communities", empty_text="No communities")
            yield Footer()

    def on_mount(self) -> None:
        lst = self.query_one(PagedList)
        lst.reload()
        lst.focus()

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_focus_filter(self) -> None:
        self.query_one("#filter", Input).focus()

    @on(Input.Submitted, "#filter")
    def _filter(self) -> None:
        self.query_one(PagedList).reload()
        self.query_one(PagedList).focus()

    @on(Select.Changed)
    def _changed(self) -> None:
        self.query_one(PagedList).reload()

    async def load(self, page: int) -> list[ListItem]:
        client = self.lapp.client
        assert client is not None
        q = self.query_one("#filter", Input).value.strip()
        listing = self.query_one("#listing", Select).value
        sort = self.query_one("#sort", Select).value
        if q:
            res = await client.search(
                q, type_="Communities", listing_type=listing, sort="TopAll", page=page, limit=PAGE_SIZE
            )
        else:
            res = await client.list_communities(type_=listing, sort=sort, page=page, limit=PAGE_SIZE)
        return [CommunityItem(cv) for cv in res.get("communities", [])]

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "create":
            app = self.lapp
            return app.logged_in and (app.is_admin or not app.local_site.get("community_creation_admin_only"))
        return True

    @work
    async def action_create(self) -> None:
        await create_community_dialog(self.lapp)


class CommunityFormModal(ModalScreen[dict | None]):
    BINDINGS = [
        Binding("ctrl+s", "submit", "Save", priority=True),
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(self, heading: str, community: JSON | None = None) -> None:
        super().__init__()
        self.heading = heading
        self.community = community or {}

    def compose(self) -> ComposeResult:
        c = self.community
        with Vertical(classes="dialog large"):
            yield Label(self.heading, classes="dialog-title")
            with VerticalScroll(classes="form"):
                yield Label("Name (lowercase, used in !name@instance — cannot be changed later)")
                yield Input(c.get("name", ""), id="name", restrict=r"[a-z0-9_]*", disabled=bool(c))
                yield Label("Display name")
                yield Input(c.get("title", ""), id="title")
                yield Label("Icon URL")
                yield Input(c.get("icon") or "", id="icon")
                yield Label("Banner URL")
                yield Input(c.get("banner") or "", id="banner")
                with Horizontal(classes="row"):
                    yield Checkbox("NSFW", c.get("nsfw", False), id="nsfw")
                    yield Checkbox(
                        "Only moderators can post",
                        c.get("posting_restricted_to_mods", False),
                        id="restricted",
                    )
                    yield Select(
                        [("Public", "Public"), ("Local only", "LocalOnly")],
                        value=c.get("visibility") or "Public",
                        allow_blank=False,
                        id="visibility",
                    )
                yield Label("Description / sidebar")
                yield MarkdownEditor(c.get("description") or "", id="description")
            yield Label("ctrl+s save · esc cancel", classes="hint")

    def action_submit(self) -> None:
        def val(name: str) -> str:
            return self.query_one(f"#{name}", Input).value.strip()

        form = dict(
            name=val("name"),
            title=val("title"),
            icon=val("icon") or None,
            banner=val("banner") or None,
            nsfw=self.query_one("#nsfw", Checkbox).value,
            posting_restricted_to_mods=self.query_one("#restricted", Checkbox).value,
            visibility=self.query_one("#visibility", Select).value,
            description=self.query_one("#description", MarkdownEditor).text.strip() or None,
        )
        if not form["title"] or (not self.community and not form["name"]):
            self.notify("Name and display name are required", severity="error")
            return
        self.dismiss(form)

    @work
    async def action_cancel(self) -> None:
        if await self.app.push_screen_wait(ConfirmModal("Discard changes?", "Discard")):
            self.dismiss(None)


async def create_community_dialog(app: LemmyApp) -> None:
    if not app.require_login() or app.client is None:
        return
    form = await app.push_screen_wait(CommunityFormModal("Create a community"))
    if not form:
        return
    res = await app.api(app.client.create_community(**form))
    if res:
        app.notify(f"Community !{form['name']} created")
        await app.refresh_site()
        app.open_community(res["community_view"]["community"])
