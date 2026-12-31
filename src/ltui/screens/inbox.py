# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Inbox: replies, mentions and private messages."""

from __future__ import annotations

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, ListItem, Static, TabbedContent, TabPane

from ..widgets.items import InboxCommentItem, MessageItem
from ..widgets.paged import PagedList
from .base import PAGE_SIZE, BaseScreen
from .modals import ConfirmModal


class InboxScreen(BaseScreen):
    BINDINGS = [
        Binding("U", "toggle_unread", "Unread only/all"),
        Binding("M", "mark_all", "Mark all read"),
        Binding("w", "app.write_message", "New message"),
        Binding("R,f5", "refresh", "Refresh"),
        Binding("left", "tab(-1)", "Prev tab", show=False),
        Binding("right", "tab(1)", "Next tab", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.unread_only = True

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="inbox-bar", classes="bar")
        with TabbedContent(id="tabs"):
            with TabPane("Replies", id="replies"):
                yield PagedList(self._replies, id="list-replies", empty_text="No replies")
            with TabPane("Mentions", id="mentions"):
                yield PagedList(self._mentions, id="list-mentions", empty_text="No mentions")
            with TabPane("Messages", id="messages"):
                yield PagedList(self._messages, id="list-messages", empty_text="No messages")
        yield Footer()

    def on_mount(self) -> None:
        self.update_bar()
        self._activate("replies")

    def update_bar(self) -> None:
        what = "unread only" if self.unread_only else "all"
        self.query_one("#inbox-bar", Static).update(
            f"[b reverse] Inbox [/]  showing [b]{what}[/]   "
            "[dim]U toggle unread · M mark all read · m mark one · r reply · w new message · ←/→ tabs[/]"
        )

    async def _replies(self, page: int) -> list[ListItem]:
        assert self.lapp.client is not None
        res = await self.lapp.client.get_replies(
            sort="New", page=page, limit=PAGE_SIZE, unread_only=self.unread_only
        )
        return [InboxCommentItem(v, "reply") for v in res["replies"]]

    async def _mentions(self, page: int) -> list[ListItem]:
        assert self.lapp.client is not None
        res = await self.lapp.client.get_mentions(
            sort="New", page=page, limit=PAGE_SIZE, unread_only=self.unread_only
        )
        return [InboxCommentItem(v, "mention") for v in res["mentions"]]

    async def _messages(self, page: int) -> list[ListItem]:
        assert self.lapp.client is not None
        res = await self.lapp.client.get_private_messages(
            page=page, limit=PAGE_SIZE, unread_only=self.unread_only
        )
        return [MessageItem(v) for v in res["private_messages"]]

    @on(TabbedContent.TabActivated)
    def _tab(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id:
            self._activate(event.pane.id)

    def _activate(self, pane_id: str) -> None:
        lst = self.query_one(f"#list-{pane_id}", PagedList)
        if lst.page == 0 and not lst.exhausted:
            lst.reload()
        lst.focus()

    def action_tab(self, delta: int) -> None:
        tabs = self.query_one(TabbedContent)
        ids = ["replies", "mentions", "messages"]
        tabs.active = ids[(ids.index(tabs.active) + delta) % len(ids)]

    def action_refresh(self) -> None:
        for lst in self.query(PagedList):
            lst.page = 0
            lst.exhausted = False
        self._activate(self.query_one(TabbedContent).active)
        self.lapp.refresh_unread()

    def action_toggle_unread(self) -> None:
        self.unread_only = not self.unread_only
        self.update_bar()
        self.action_refresh()

    @work
    async def action_mark_all(self) -> None:
        app = self.lapp
        if app.client is None:
            return
        if not await app.push_screen_wait(
            ConfirmModal("Mark everything in your inbox as read?", "Mark read", danger=False)
        ):
            return
        if await app.api(app.client.mark_all_read()) is not None:
            # mark_all_as_read does not cover private messages: do those one by one.
            res = await app.api(app.client.get_private_messages(unread_only=True, limit=50))
            for pmv in (res or {}).get("private_messages", []):
                if pmv["private_message"]["recipient_id"] == app.me_id:
                    await app.api(
                        app.client.mark_private_message_read(pmv["private_message"]["id"]), quiet=True
                    )
            app.notify("Inbox marked as read")
            self.action_refresh()
