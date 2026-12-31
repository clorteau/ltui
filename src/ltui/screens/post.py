# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""A post with its comment tree."""

from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Footer, Header, LoadingIndicator, Markdown, Static

from .. import images
from ..actions import PostActions
from ..api import COMMENT_SORTS
from ..images import ImageModal, RemoteImage
from ..util import actor_ref, fmt_num, post_link, prepare_markdown, time_ago, unproxy
from ..widgets.comments import CommentTree
from ..widgets.items import person_text
from .base import BaseScreen
from .modals import ChoiceModal, MenuModal

JSON = dict[str, Any]


class PostHeader(PostActions, Vertical, can_focus=True):
    BINDINGS = [
        Binding("u", "do('upvote')", "Up"),
        Binding("d", "do('downvote')", "Down"),
        Binding("r", "do('reply')", "Comment"),
        Binding("s", "do('save')", "Save"),
        Binding("o", "do('link')", "Link"),
        Binding("e", "do('edit')", "Edit", show=False),
        Binding("D", "do('delete')", "Delete", show=False),
        Binding("exclamation_mark", "do('report')", "Report", show=False, key_display="!"),
        Binding("a", "do('author')", "Author", show=False),
        Binding("c", "do('community')", "Community", show=False),
        Binding("b", "do('browser')", "Browser", show=False),
        Binding("y", "do('copy')", "Copy link", show=False),
        Binding("X", "do('crosspost')", "Cross-post", show=False),
        Binding("h", "do('hide')", "Hide", show=False),
        Binding("full_stop", "menu", "Actions", key_display="."),
        Binding("j,down", "first_comment", "Comments", show=False),
        Binding("I", "view_image", "Image"),
    ]

    def __init__(self, pv: JSON, cross_posts: list[JSON] | None = None) -> None:
        super().__init__(id="post-header")
        self.pv = pv
        self.cross_posts = cross_posts or []
        self.reveal_nsfw = False

    def image_urls(self) -> list[str]:
        """The post's image (link or thumbnail) followed by images in its body."""
        post = self.pv["post"]
        urls = [u for u in [images.post_image(post)] if u]
        urls += [u for u in images.markdown_images(post.get("body")) if u not in urls]
        return urls

    @property
    def images_hidden(self) -> bool:
        return bool(self.pv["post"].get("nsfw") and self.app.blur_nsfw and not self.reveal_nsfw)

    def _image_widgets(self, urls: list[str]) -> ComposeResult:
        if not images.support.enabled or not urls:
            return
        if self.images_hidden:
            yield Static("🔞 NSFW image hidden — press I to show it", classes="image-hidden")
            return
        for url in urls:
            yield RemoteImage(url, max_rows=self.app.config.image_rows, classes="post-image")

    def compose(self) -> ComposeResult:
        pv = self.pv
        post = pv["post"]
        counts = pv.get("counts", {})
        app = self.app
        title = Text()
        if post.get("featured_local") or post.get("featured_community"):
            title.append("📌 ", style="green")
        title.append(post["name"], style="bold")
        for cond, label, style in (
            (post.get("nsfw"), "NSFW", "bold white on red"),
            (post.get("locked"), "🔒 locked", "yellow"),
            (post.get("deleted"), "deleted", "bold red"),
            (post.get("removed"), "removed", "bold red"),
            (pv.get("saved"), "★ saved", "yellow"),
        ):
            if cond:
                title.append(f"  {label} ", style=style)
        yield Static(title, classes="post-title")

        vote = pv.get("my_vote")
        meta = Text()
        meta.append(f"!{actor_ref(pv['community'])}", style="green")
        meta.append(" · ", style="dim")
        meta.append_text(person_text(pv["creator"], app, view=pv))
        meta.append(f" · {time_ago(post.get('published'))}", style="dim")
        if post.get("updated"):
            meta.append(f" (edited {time_ago(post['updated'])})", style="dim")
        meta.append("\n")
        style = "bold orange1" if vote == 1 else "bold medium_purple1" if vote == -1 else "bold"
        meta.append("▲ " if vote != -1 else "▼ ", style=style)
        if app.show_scores:
            meta.append(f"{fmt_num(counts.get('score'))} points", style=style)
            if app.downvotes_enabled:
                meta.append(f" (+{counts.get('upvotes', 0)}/-{counts.get('downvotes', 0)})", style="dim")
        meta.append(f" · 💬 {fmt_num(counts.get('comments'))} comments", style="dim")
        yield Static(meta, classes="post-meta")

        link = post_link(post)
        if link:
            yield Static(Text.assemble(("🔗 ", ""), (link, f"underline link {link}")), classes="post-link")
        urls = self.image_urls()
        main_image = images.post_image(post)
        yield from self._image_widgets(urls[:1] if main_image else [])
        if post.get("embed_title") and post.get("embed_title") != post["name"]:
            embed = f"**{post['embed_title']}**"
            if post.get("embed_description"):
                embed += f"\n\n{post['embed_description']}"
            yield Markdown(prepare_markdown(embed), classes="post-embed", open_links=False)
        if post.get("body"):
            yield Markdown(prepare_markdown(post["body"]), classes="post-body", open_links=False)
        if not self.images_hidden or not main_image:
            yield from self._image_widgets(urls[1:] if main_image else urls)
        if self.cross_posts:
            cp = Text("Cross-posted to: ", style="dim")
            for i, x in enumerate(self.cross_posts):
                if i:
                    cp.append(", ", style="dim")
                cp.append(f"!{actor_ref(x['community'])}", style="green")
                cp.append(f" ({fmt_num(x['counts'].get('comments'))} 💬)", style="dim")
            yield Static(cp, classes="post-meta")

    def refresh_view(self) -> None:
        self.refresh(recompose=True)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "do":
            return parameters[0] in {a.id for a in self.actions()}
        if action == "view_image":
            return bool(self.image_urls())
        return True

    def action_view_image(self) -> None:
        urls = self.image_urls()
        if not urls:
            return
        if self.images_hidden and images.support.enabled:
            self.reveal_nsfw = True
            self.refresh(recompose=True)
        elif images.support.enabled:
            self.app.push_screen(ImageModal(urls[0]))
        else:
            self.app.open_url(unproxy(urls[0]) or urls[0])

    @work
    async def action_do(self, action_id: str) -> None:
        await self.run_action(action_id)
        self.refresh_bindings()

    @work
    async def action_menu(self) -> None:
        acts = [a for a in self.actions() if a.id != "open"]
        choice = await self.app.push_screen_wait(MenuModal("Post", acts))
        if choice:
            await self.run_action(choice)
            self.refresh_bindings()

    def action_first_comment(self) -> None:
        self.screen.query_one(CommentTree).action_move(1)

    def on_comment_created(self, cv: JSON) -> None:
        super().on_comment_created(cv)
        self.screen.query_one(CommentTree).add_top_level(cv)

    def on_markdown_link_clicked(self, event: Markdown.LinkClicked) -> None:
        event.stop()
        self.app.handle_link(event.href)


class PostScreen(BaseScreen):
    BINDINGS = [
        Binding("t", "sort", "Sort"),
        Binding("R,f5", "refresh", "Refresh"),
        Binding("T", "all_comments", "All comments", show=False),
        Binding("v", "community_info", "Community", show=False),
        Binding("ctrl+home", "top", "Top", show=False),
    ]

    def __init__(self, post_id: int, comment_id: int | None = None, pv: JSON | None = None) -> None:
        super().__init__()
        self.post_id = post_id
        self.comment_id = comment_id
        self.initial_pv = pv
        self.comment_sort = self.lapp.config.comment_sort
        self.data: JSON | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll(id="post-scroll"):
            yield Vertical(id="post-slot")
            yield Static(id="comments-bar", classes="bar")
            yield LoadingIndicator(id="comments-loading")
            yield CommentTree(self.post_id, id="comments")
        yield Footer()

    def on_mount(self) -> None:
        if self.initial_pv:
            self.query_one("#post-slot").mount(PostHeader(self.initial_pv))
            self.query_one(PostHeader).focus()
        self.load_post()
        self.load_comments()

    def update_bar(self) -> None:
        bar = Text()
        bar.append(" Comments ", style="bold reverse")
        bar.append(f"  sorted by {self.comment_sort}", style="bold")
        if self.comment_id:
            bar.append("   viewing a single thread — T shows all comments", style="bold yellow")
        bar.append("   j/k move · space collapse · r reply · . actions", style="dim")
        self.query_one("#comments-bar", Static).update(bar)

    @work(group="post")
    async def load_post(self) -> None:
        app = self.lapp
        assert app.client is not None
        res = await app.api(app.client.get_post(self.post_id))
        if not res:
            return
        self.data = res
        pv = res["post_view"]
        existing = self.query(PostHeader)
        if existing:
            # Update in place: replacing the widget would lose keyboard focus.
            header = existing.first()
            header.pv = pv
            header.cross_posts = res.get("cross_posts") or []
            await header.recompose()
        else:
            header = PostHeader(pv, res.get("cross_posts"))
            await self.query_one("#post-slot").mount(header)
            if self.focused is None and not self.comment_id:
                header.focus()
        if app.logged_in:
            pv["read"] = True
        app.broadcast_post(pv, source=header)

    @work(group="comments", exclusive=True)
    async def load_comments(self) -> None:
        app = self.lapp
        assert app.client is not None
        self.update_bar()
        tree = self.query_one(CommentTree)
        loading = self.query_one("#comments-loading")
        loading.display = True
        try:
            params: JSON = dict(post_id=self.post_id, max_depth=8, sort=self.comment_sort, type_="All")
            if self.comment_id:
                res = await app.api(app.client.get_comment(self.comment_id))
                if res:
                    path = res["comment_view"]["comment"]["path"].split(".")
                    # Show the whole thread from its top-level ancestor.
                    params["parent_id"] = int(path[1]) if len(path) > 1 else self.comment_id
                tree.highlight_id = self.comment_id
            res = await app.api(app.client.get_comments(**params))
        finally:
            loading.display = False
        if res is None:
            return
        op_id = self.initial_pv["post"]["creator_id"] if self.initial_pv else None
        if self.data:
            op_id = self.data["post_view"]["post"]["creator_id"]
        elif res["comments"]:
            op_id = res["comments"][0]["post"]["creator_id"]
        await tree.set_comments(res["comments"], op_id)
        if self.comment_id:
            self.call_after_refresh(tree.focus_first)

    @work
    async def action_sort(self) -> None:
        choice = await self.app.push_screen_wait(
            ChoiceModal("Sort comments by", COMMENT_SORTS, self.comment_sort)
        )
        if choice:
            self.comment_sort = choice
            self.load_comments()

    def action_refresh(self) -> None:
        self.load_post()
        self.load_comments()

    def action_all_comments(self) -> None:
        if self.comment_id:
            self.comment_id = None
            self.query_one(CommentTree).highlight_id = None
            self.load_comments()

    def action_top(self) -> None:
        self.query_one("#post-scroll").scroll_home(animate=False)
        if headers := self.query(PostHeader):
            headers.first().focus()

    def action_community_info(self) -> None:
        if self.data:
            self.app.open_community(self.data["community_view"]["community"])

    def focus_post(self) -> None:
        self.action_top()
