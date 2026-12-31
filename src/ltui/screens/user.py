# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""A user's profile: posts, comments and (for yourself) saved and voted content."""

from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, ListItem, Static, TabbedContent, TabPane

from ..util import display_name, fmt_num, full_ref, time_ago
from ..widgets.items import CommentItem, PostItem
from ..widgets.paged import PagedList
from .base import PAGE_SIZE, BaseScreen, PostSource
from .modals import ChoiceModal, ConfirmModal, MarkdownModal

JSON = dict[str, Any]
PROFILE_SORTS = ["New", "Old", "Hot", "TopAll", "TopYear", "TopMonth", "TopWeek", "TopDay", "Controversial"]


class UserScreen(BaseScreen):
    BINDINGS = [
        Binding("t", "sort", "Sort"),
        Binding("v", "info", "Bio"),
        Binding("w", "message", "Message"),
        Binding("B", "block", "Block", show=False),
        Binding("R,f5", "refresh", "Refresh"),
        Binding("left", "tab(-1)", "Prev tab", show=False),
        Binding("right", "tab(1)", "Next tab", show=False),
    ]

    def __init__(self, person: JSON | str | int) -> None:
        super().__init__()
        self.ref: str | int = person["id"] if isinstance(person, dict) else person
        self.data: JSON | None = None
        self.sort = "New"

    @property
    def person(self) -> JSON:
        assert self.data is not None
        return self.data["person_view"]["person"]

    @property
    def is_me(self) -> bool:
        return self.data is not None and self.person["id"] == self.lapp.me_id

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(Text("Loading…", style="dim"), id="user-header", classes="bar")
        yield TabbedContent(id="tabs")
        yield Footer()

    def on_mount(self) -> None:
        self.fetch()

    @work(exclusive=True)
    async def fetch(self) -> None:
        data = await self.lapp.resolve_person(self.ref, limit=1, sort=self.sort)
        if not data:
            self.query_one("#user-header", Static).update(Text("User not found", style="red"))
            return
        self.data = data
        self.ref = self.person["id"]
        self.update_header()
        tabs = self.query_one(TabbedContent)
        await tabs.clear_panes()
        panes = [
            ("Posts", "posts", self._loader("posts")),
            ("Comments", "comments", self._loader("comments")),
        ]
        if self.is_me:
            panes += [
                ("Saved", "saved", self._loader("saved")),
                ("Upvoted", "upvoted", self._voted(liked=True)),
            ]
            if self.lapp.downvotes_enabled:
                panes.append(("Downvoted", "downvoted", self._voted(liked=False)))
        for title, pane_id, loader in panes:
            await tabs.add_pane(
                TabPane(title, PagedList(loader, id=f"list-{pane_id}", empty_text="Nothing here"), id=pane_id)
            )
        tabs.active = "posts"
        self._activate("posts")
        self.refresh_bindings()

    def _loader(self, kind: str):
        async def load(page: int) -> list[ListItem]:
            app = self.lapp
            assert app.client is not None
            res = await app.client.get_person(
                person_id=self.person["id"],
                sort=self.sort,
                page=page,
                limit=PAGE_SIZE,
                saved_only=kind == "saved" or None,
            )
            if kind == "posts":
                return [PostItem(pv) for pv in res["posts"]]
            if kind == "comments":
                return [CommentItem(cv) for cv in res["comments"]]
            mixed: list[tuple[str, ListItem]] = [
                (pv["post"]["published"], PostItem(pv)) for pv in res["posts"]
            ] + [(cv["comment"]["published"], CommentItem(cv)) for cv in res["comments"]]
            mixed.sort(key=lambda x: x[0], reverse=True)
            return [item for _, item in mixed]

        return load

    def _voted(self, liked: bool):
        source = PostSource(
            self.lapp,
            type_="All",
            sort="New",
            **({"liked_only": True} if liked else {"disliked_only": True}),
        )
        return source

    def update_header(self) -> None:
        pv = self.data["person_view"] if self.data else {}
        p = self.person
        counts = pv.get("counts", {})
        t = Text()
        t.append(f" {display_name(p)} ", style="bold reverse")
        t.append(f"  @{full_ref(p)}", style="bold cyan")
        if pv.get("is_admin"):
            t.append("  admin", style="bold red")
        if p.get("bot_account"):
            t.append("  bot", style="bold magenta")
        if p.get("banned"):
            t.append("  banned", style="bold red")
        mu = self.lapp.my_user or {}
        if any(b["target"]["id"] == p["id"] for b in mu.get("person_blocks", [])):
            t.append("  ⊘ blocked", style="bold red")
        t.append(
            f"\n {fmt_num(counts.get('post_count'))} posts · "
            f"{fmt_num(counts.get('comment_count'))} comments · "
            f"joined {time_ago(p.get('published'))} ago",
            style="dim",
        )
        moderates = (self.data or {}).get("moderates", [])
        if moderates:
            t.append(f" · moderates {len(moderates)} communities", style="dim")
        t.append(" · sorted by ", style="dim")
        t.append(self.sort, style="bold")
        t.append("   v bio · w message · ←/→ tabs", style="dim")
        self.query_one("#user-header", Static).update(t)

    @on(TabbedContent.TabActivated)
    def _tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id:
            self._activate(event.pane.id)

    def _activate(self, pane_id: str) -> None:
        lst = self.query_one(f"#list-{pane_id}", PagedList)
        if lst.page == 0 and not lst.exhausted:
            lst.reload()
        lst.focus()

    def action_tab(self, delta: int) -> None:
        tabs = self.query_one(TabbedContent)
        ids = [pane.id for pane in tabs.query(TabPane)]
        if tabs.active in ids:
            tabs.active = ids[(ids.index(tabs.active) + delta) % len(ids)]

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in {"message", "block"}:
            return self.lapp.logged_in and self.data is not None and not self.is_me
        return True

    @work
    async def action_sort(self) -> None:
        choice = await self.app.push_screen_wait(ChoiceModal("Sort by", PROFILE_SORTS, self.sort))
        if choice:
            self.sort = choice
            self.update_header()
            for lst in self.query(PagedList):
                if lst.id not in {"list-upvoted", "list-downvoted"}:
                    lst.page = 0
                    lst.exhausted = False
            active = self.query_one(TabbedContent).active
            if active:
                self._activate(active)

    def action_refresh(self) -> None:
        self.fetch()

    def action_info(self) -> None:
        if not self.data:
            return
        p = self.person
        lines = [f"# {display_name(p)}", f"`@{full_ref(p)}`"]
        if p.get("matrix_user_id"):
            lines.append(f"Matrix: `{p['matrix_user_id']}`")
        lines.append(p.get("bio") or "*No bio.*")
        moderates = self.data.get("moderates", [])
        if moderates:
            lines.append("## Moderates")
            lines.extend(f"- !{full_ref(m['community'])}" for m in moderates)
        self.app.push_screen(MarkdownModal("Profile", "\n\n".join(lines)))

    @work
    async def action_message(self) -> None:
        if self.data:
            await self.lapp.send_message_dialog(self.person)

    @work
    async def action_block(self) -> None:
        app = self.lapp
        if not self.data or app.client is None:
            return
        mu = app.my_user or {}
        blocked = any(b["target"]["id"] == self.person["id"] for b in mu.get("person_blocks", []))
        verb = "Unblock" if blocked else "Block"
        if not await app.push_screen_wait(ConfirmModal(f"{verb} @{full_ref(self.person)}?", verb)):
            return
        if await app.api(app.client.block_person(self.person["id"], not blocked)):
            await app.refresh_site()
            self.update_header()
            app.notify(f"{verb}ed @{full_ref(self.person)}")
