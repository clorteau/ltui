# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Moderator tools: report queues and (for admins) registration applications."""

from __future__ import annotations

from typing import Any

from rich.console import Group, RenderableType
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, ListItem, Static, TabbedContent, TabPane

from ..actions import _Base
from ..screens.modals import Action
from ..util import full_ref, time_ago
from ..widgets.items import comment_body, truncate
from ..widgets.paged import PagedList
from .base import PAGE_SIZE, BaseScreen

JSON = dict[str, Any]


class ReportItem(_Base, ListItem):
    DEFAULT_ACTION = "open"

    def __init__(self, kind: str, view: JSON) -> None:
        super().__init__()
        self.kind = kind  # post | comment | pm
        self.view = view

    @property
    def report(self) -> JSON:
        return self.view[
            {"post": "post_report", "comment": "comment_report", "pm": "private_message_report"}[self.kind]
        ]

    def render_report(self) -> RenderableType:
        r = self.report
        v = self.view
        head = Text()
        if r.get("resolved"):
            head.append(" resolved ", style="bold black on green")
        else:
            head.append(" open ", style="bold black on yellow")
        head.append(f" @{full_ref(v['creator'])}", style="cyan")
        head.append(" reported ", style="dim")
        if self.kind == "post":
            head.append(f"post “{v['post']['name']}”", style="bold")
            head.append(f" by @{full_ref(v['post_creator'])} in !{full_ref(v['community'])}", style="dim")
            body: RenderableType = Text(
                truncate(v["post"].get("body") or v["post"].get("url") or ""), style="dim"
            )
        elif self.kind == "comment":
            head.append(f"a comment by @{full_ref(v['comment_creator'])}", style="bold")
            head.append(f" on “{v['post']['name']}” in !{full_ref(v['community'])}", style="dim")
            c = dict(v["comment"])
            c["content"] = truncate(c.get("content") or "")
            body = comment_body(c)
        else:
            head.append(f"a message by @{full_ref(v['private_message_creator'])}", style="bold")
            body = Text(truncate(v["private_message"].get("content") or ""), style="dim")
        head.append(f" · {time_ago(r.get('published'))}", style="dim")
        reason = Text(f"Reason: {r.get('reason')}", style="italic yellow")
        if r.get("resolved") and v.get("resolver"):
            reason.append(f"  (resolved by @{full_ref(v['resolver'])})", style="dim")
        return Group(head, reason, body)

    def compose(self) -> ComposeResult:
        yield Static(self.render_report())

    def refresh_view(self) -> None:
        self.query_one(Static).update(self.render_report())

    def actions(self) -> list[Action]:
        acts = []
        if self.kind != "pm":
            acts.append(Action("open", "Open reported content", "enter"))
        acts.append(Action("mark", "Unresolve" if self.report.get("resolved") else "Resolve", "m"))
        if self.kind == "post":
            removed = self.view["post"].get("removed")
            acts.append(Action("remove", "Restore post" if removed else "Remove post"))
        elif self.kind == "comment":
            removed = self.view["comment"].get("removed")
            acts.append(Action("remove", "Restore comment" if removed else "Remove comment"))
        return acts

    async def do_open(self) -> None:
        if self.kind == "post":
            self.app.open_post(self.view["post"]["id"])
        elif self.kind == "comment":
            self.app.open_post(self.view["comment"]["post_id"], comment_id=self.view["comment"]["id"])

    async def do_mark(self) -> None:
        app = self.app
        resolved = not self.report.get("resolved")
        fn = {
            "post": app.client.resolve_post_report,
            "comment": app.client.resolve_comment_report,
            "pm": app.client.resolve_pm_report,
        }[self.kind]
        res = await app.api(fn(self.report["id"], resolved))
        if res:
            self.view = next(iter(res.values()))
            self.refresh_view()
            app.refresh_unread()

    async def do_remove(self) -> None:
        app = self.app
        reason = await self._ask("Reason (optional)", allow_empty=True)
        if reason is None:
            return
        if self.kind == "post":
            removed = not self.view["post"].get("removed")
            res = await app.api(app.client.remove_post(self.view["post"]["id"], removed, reason or None))
            if res:
                self.view["post"] = res["post_view"]["post"]
        else:
            removed = not self.view["comment"].get("removed")
            res = await app.api(
                app.client.remove_comment(self.view["comment"]["id"], removed, reason or None)
            )
            if res:
                self.view["comment"] = res["comment_view"]["comment"]
        if res:
            if removed and not self.report.get("resolved"):
                await self.do_mark()
            self.refresh_view()


class ApplicationItem(_Base, ListItem):
    def __init__(self, view: JSON) -> None:
        super().__init__()
        self.view = view

    def render_application(self) -> RenderableType:
        app_ = self.view["registration_application"]
        person = self.view["creator"]
        head = Text()
        if self.view.get("admin"):
            approved = self.view["creator_local_user"].get("accepted_application")
            head.append(
                " approved " if approved else " denied ",
                style="bold black on " + ("green" if approved else "red"),
            )
        else:
            head.append(" pending ", style="bold black on yellow")
        head.append(f" @{person['name']}", style="cyan")
        email = self.view["creator_local_user"].get("email")
        if email:
            head.append(f" <{email}>", style="dim")
        head.append(f" · {time_ago(app_.get('published'))}", style="dim")
        answer = Text(app_.get("answer") or "", style="italic")
        if app_.get("deny_reason"):
            answer.append(f"\nDenied: {app_['deny_reason']}", style="red")
        return Group(head, answer)

    def compose(self) -> ComposeResult:
        yield Static(self.render_application())

    def refresh_view(self) -> None:
        self.query_one(Static).update(self.render_application())

    def actions(self) -> list[Action]:
        return [Action("approve", "Approve", "a"), Action("deny", "Deny", "x")]

    async def do_approve(self) -> None:
        res = await self.app.api(
            self.app.client.approve_application(self.view["registration_application"]["id"], True)
        )
        if res:
            self.view = res["registration_application"]
            self.refresh_view()

    async def do_deny(self) -> None:
        reason = await self._ask("Reason for denial (optional)", allow_empty=True)
        if reason is None:
            return
        res = await self.app.api(
            self.app.client.approve_application(
                self.view["registration_application"]["id"], False, reason or None
            )
        )
        if res:
            self.view = res["registration_application"]
            self.refresh_view()


class ApplicationList(PagedList):
    BINDINGS = [
        Binding("a", "item('approve')", "Approve"),
        Binding("x", "item('deny')", "Deny"),
    ]


class ModerationScreen(BaseScreen):
    BINDINGS = [
        Binding("U", "toggle_unresolved", "Unresolved only/all"),
        Binding("R,f5", "refresh", "Refresh"),
        Binding("left", "tab(-1)", show=False),
        Binding("right", "tab(1)", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.unresolved_only = True

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="mod-bar", classes="bar")
        with TabbedContent(id="tabs"):
            with TabPane("Post reports", id="posts"):
                yield PagedList(self._loader("post"), id="list-posts", empty_text="No reports")
            with TabPane("Comment reports", id="comments"):
                yield PagedList(self._loader("comment"), id="list-comments", empty_text="No reports")
            if self.lapp.is_admin:
                with TabPane("Message reports", id="pms"):
                    yield PagedList(self._loader("pm"), id="list-pms", empty_text="No reports")
                with TabPane("Applications", id="applications"):
                    yield ApplicationList(
                        self._applications, id="list-applications", empty_text="No applications"
                    )
        yield Footer()

    def on_mount(self) -> None:
        self.update_bar()
        self._activate("posts")

    def update_bar(self) -> None:
        what = "unresolved only" if self.unresolved_only else "all"
        self.query_one("#mod-bar", Static).update(
            f"[b reverse] Moderation [/]  showing [b]{what}[/]   [dim]m resolve · . actions · U toggle · ←/→ tabs[/]"
        )

    def _loader(self, kind: str):
        async def load(page: int) -> list[ListItem]:
            client = self.lapp.client
            assert client is not None
            params = dict(page=page, limit=PAGE_SIZE, unresolved_only=self.unresolved_only)
            if kind == "post":
                res = await client.list_post_reports(**params)
                return [ReportItem("post", v) for v in res["post_reports"]]
            if kind == "comment":
                res = await client.list_comment_reports(**params)
                return [ReportItem("comment", v) for v in res["comment_reports"]]
            res = await client.list_pm_reports(**params)
            return [ReportItem("pm", v) for v in res["private_message_reports"]]

        return load

    async def _applications(self, page: int) -> list[ListItem]:
        client = self.lapp.client
        assert client is not None
        res = await client.list_applications(page=page, limit=PAGE_SIZE, unread_only=self.unresolved_only)
        return [ApplicationItem(v) for v in res["registration_applications"]]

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
        ids = [p.id for p in tabs.query(TabPane)]
        tabs.active = ids[(ids.index(tabs.active) + delta) % len(ids)]

    def action_refresh(self) -> None:
        for lst in self.query(PagedList):
            lst.page = 0
            lst.exhausted = False
        self._activate(self.query_one(TabbedContent).active)

    def action_toggle_unresolved(self) -> None:
        self.unresolved_only = not self.unresolved_only
        self.update_bar()
        self.action_refresh()
