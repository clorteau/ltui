# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""A community: its info and its posts."""

from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, Static

from ..api import POST_SORTS
from ..util import fmt_num, full_ref, time_ago
from ..widgets.paged import PagedList
from .base import BaseScreen, PostSource
from .modals import ChoiceModal, ConfirmModal, MarkdownModal

JSON = dict[str, Any]


class CommunityScreen(BaseScreen):
    BINDINGS = [
        Binding("t", "sort", "Sort"),
        Binding("f", "follow", "Subscribe"),
        Binding("n", "new_post", "New post"),
        Binding("v", "info", "Info"),
        Binding("R,f5", "refresh", "Refresh"),
        Binding("B", "block", "Block", show=False),
        Binding("M", "modlog", "Modlog", show=False),
        Binding("E", "edit", "Edit community", show=False),
    ]

    def __init__(self, community: JSON | str | int) -> None:
        super().__init__()
        if isinstance(community, dict):
            self.ref: str | int = community["id"]
        else:
            self.ref = community
        self.data: JSON | None = None
        self.sort = self.lapp.local_user.get("default_sort_type") or self.lapp.config.default_sort
        self.source: PostSource | None = None

    @property
    def cv(self) -> JSON:
        assert self.data is not None
        return self.data["community_view"]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="community-header", classes="bar")
        yield PagedList(self.load, id="posts", empty_text="No posts in this community yet")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#community-header", Static).update(Text("Loading…", style="dim"))
        self.fetch()

    @work(exclusive=True)
    async def fetch(self) -> None:
        data = await self.lapp.resolve_community(self.ref)
        if not data:
            self.query_one("#community-header", Static).update(Text("Community not found", style="red"))
            return
        self.data = data
        self.ref = data["community_view"]["community"]["id"]
        self.update_header()
        posts = self.query_one(PagedList)
        posts.reload()
        posts.focus()
        self.refresh_bindings()

    async def load(self, page: int):
        if self.data is None:
            return []
        cid = self.cv["community"]["id"]
        if self.source is None or self.source.params.get("sort") != self.sort:
            self.source = PostSource(self.lapp, show_community=False, community_id=cid, sort=self.sort)
        return await self.source(page)

    def update_header(self) -> None:
        cv = self.cv
        c = cv["community"]
        counts = cv.get("counts", {})
        t = Text()
        t.append(f" {c.get('title') or c['name']} ", style="bold reverse")
        t.append(f"  !{full_ref(c)}", style="bold green")
        if c.get("nsfw"):
            t.append("  NSFW ", style="bold white on red")
        if c.get("posting_restricted_to_mods"):
            t.append("  mods-only posting", style="yellow")
        if c.get("removed"):
            t.append("  removed", style="bold red")
        sub = cv.get("subscribed")
        if sub == "Subscribed":
            t.append("  ✓ subscribed", style="bold green")
        elif sub == "Pending":
            t.append("  … subscription pending", style="yellow")
        if cv.get("blocked"):
            t.append("  ⊘ blocked", style="bold red")
        if self.lapp.is_mod(c["id"]) and self.lapp.logged_in:
            t.append("  (you moderate this)", style="cyan")
        t.append(
            f"\n {fmt_num(counts.get('subscribers'))} subscribers · "
            f"{fmt_num(counts.get('users_active_day'))}/day · "
            f"{fmt_num(counts.get('users_active_month'))}/month active · "
            f"{fmt_num(counts.get('posts'))} posts · "
            f"created {time_ago(c.get('published'))} ago · sorted by ",
            style="dim",
        )
        t.append(self.sort, style="bold")
        t.append("   f subscribe · n post · v info", style="dim")
        self.query_one("#community-header", Static).update(t)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in {"follow", "block", "new_post"}:
            return self.lapp.logged_in and self.data is not None
        if action == "edit":
            return (
                self.data is not None and self.lapp.logged_in and self.lapp.is_mod(self.cv["community"]["id"])
            )
        return True

    @work
    async def action_sort(self) -> None:
        choice = await self.app.push_screen_wait(ChoiceModal("Sort posts by", POST_SORTS, self.sort))
        if choice:
            self.sort = choice
            self.update_header()
            self.query_one(PagedList).reload()

    def action_refresh(self) -> None:
        self.fetch()

    @work
    async def action_follow(self) -> None:
        app = self.lapp
        if self.data is None or not app.require_login() or app.client is None:
            return
        follow = self.cv.get("subscribed") == "NotSubscribed"
        if not follow and not await app.push_screen_wait(
            ConfirmModal(f"Unsubscribe from !{full_ref(self.cv['community'])}?", "Unsubscribe")
        ):
            return
        res = await app.api(app.client.follow_community(self.cv["community"]["id"], follow))
        if res:
            self.data["community_view"] = res["community_view"]
            self.update_header()
            await app.refresh_site()
            app.notify("Subscribed" if follow else "Unsubscribed")

    @work
    async def action_block(self) -> None:
        app = self.lapp
        if self.data is None or not app.require_login() or app.client is None:
            return
        block = not self.cv.get("blocked")
        name = full_ref(self.cv["community"])
        if block and not await app.push_screen_wait(ConfirmModal(f"Block !{name}?", "Block")):
            return
        res = await app.api(app.client.block_community(self.cv["community"]["id"], block))
        if res:
            self.data["community_view"] = res["community_view"]
            self.update_header()
            await app.refresh_site()

    @work
    async def action_new_post(self) -> None:
        if self.data:
            await self.lapp.new_post_dialog(self.cv["community"])

    def action_info(self) -> None:
        if not self.data:
            return
        c = self.cv["community"]
        mods = ", ".join(
            f"[@{full_ref(m['moderator'])}]({m['moderator']['actor_id']})"
            for m in self.data.get("moderators", [])
        )
        text = f"# {c.get('title') or c['name']}\n\n`!{full_ref(c)}`\n\n**Moderators:** {mods or '—'}\n\n---\n\n{c.get('description') or '*No description.*'}"
        self.app.push_screen(MarkdownModal("Community info", text))

    def action_modlog(self) -> None:
        from .modlog import ModlogScreen

        if self.data:
            self.app.push_screen(ModlogScreen(self.cv["community"]))

    @work
    async def action_edit(self) -> None:
        from .communities import CommunityFormModal

        app = self.lapp
        if not self.data or app.client is None:
            return
        c = self.cv["community"]
        form = await app.push_screen_wait(CommunityFormModal("Edit community", c))
        if form:
            form.pop("name", None)
            res = await app.api(app.client.edit_community(community_id=c["id"], **form))
            if res:
                self.data["community_view"] = res["community_view"]
                self.update_header()
                app.notify("Community updated")
