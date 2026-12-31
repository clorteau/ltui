# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""List items for posts, comments, communities, people, messages..."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rich.console import Group, RenderableType
from rich.markdown import Markdown as RichMarkdown
from rich.table import Table
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import ListItem, Static

from .. import images
from ..actions import CommentActions, PostActions, _Base
from ..images import RemoteImage
from ..screens.modals import Action
from ..util import (
    actor_ref,
    display_name,
    fmt_num,
    full_ref,
    host_of,
    post_link,
    prepare_markdown,
    time_ago,
)

if TYPE_CHECKING:
    from ..app import LemmyApp

JSON = dict[str, Any]


def truncate(text: str, max_lines: int = 6, max_chars: int = 500) -> str:
    lines = text.strip().splitlines()
    out = "\n".join(lines[:max_lines])
    if len(out) > max_chars:
        out = out[:max_chars].rstrip() + "…"
    elif len(lines) > max_lines:
        out += "\n…"
    return out


def vote_column(score: int, my_vote: int | None, show_score: bool = True) -> Text:
    up = ("▲", "bold orange1" if my_vote == 1 else "dim")
    down = ("▼", "bold medium_purple1" if my_vote == -1 else "dim")
    style = "bold orange1" if my_vote == 1 else "bold medium_purple1" if my_vote == -1 else "bold"
    return Text.assemble(
        up, "\n", (fmt_num(score) if show_score else "•", style), "\n", down, justify="center"
    )


def person_text(
    person: JSON,
    app: LemmyApp | None = None,
    op_id: int | None = None,
    view: JSON | None = None,
) -> Text:
    """'@name' with badges; `view` is the post/comment view carrying creator flags."""
    view = view or {}
    text = Text(f"@{actor_ref(person)}", style="bold cyan")
    if view.get("creator_is_admin") or (app is not None and person.get("id") in app.admin_ids):
        text.append(" admin", style="bold red")
    if view.get("creator_is_moderator"):
        text.append(" mod", style="bold green")
    if op_id is not None and person.get("id") == op_id:
        text.append(" OP", style="bold blue")
    if person.get("bot_account"):
        text.append(" bot", style="bold magenta")
    if person.get("banned"):
        text.append(" banned", style="bold red")
    return text


def render_post_summary(pv: JSON, app: LemmyApp, show_community: bool = True) -> RenderableType:
    post = pv["post"]
    counts = pv.get("counts", {})
    title_style = "dim" if pv.get("read") else "bold"
    title = Text()
    if post.get("featured_local") or post.get("featured_community"):
        title.append("📌 ", style="green")
    title.append(post["name"], style=title_style)
    link = post_link(post)
    if link:
        kind = "🖼 " if (post.get("url_content_type") or "").startswith("image/") else ""
        title.append(f"  {kind}({host_of(link)})", style="dim italic")

    tags = Text()
    for cond, label, style in (
        (post.get("nsfw"), "NSFW", "bold white on red"),
        (post.get("locked"), "🔒 locked", "yellow"),
        (post.get("deleted"), "deleted", "bold red"),
        (post.get("removed"), "removed", "bold red"),
        (pv.get("saved"), "★ saved", "yellow"),
        (pv.get("hidden"), "hidden", "dim"),
    ):
        if cond:
            tags.append(f" {label} ", style=style)
            tags.append(" ")
    if tags:
        title.append("  ")
        title.append_text(tags)

    meta = Text(style="dim")
    if show_community:
        meta.append(f"!{actor_ref(pv['community'])}", style="green")
        meta.append(" · ")
    meta.append_text(person_text(pv["creator"], app, view=pv))
    meta.append(f" · {time_ago(post.get('published'))}")
    if post.get("updated"):
        meta.append("*")
    comments = counts.get("comments", 0)
    meta.append(f" · 💬 {fmt_num(comments)}")
    unread = pv.get("unread_comments")
    if pv.get("read") and unread and unread != comments:
        meta.append(f" (+{unread} new)", style="bold yellow")

    grid = Table.grid(padding=(0, 1), expand=True)
    grid.add_column(width=6, justify="center")
    grid.add_column(ratio=1)
    grid.add_row(
        vote_column(counts.get("score", 0), pv.get("my_vote"), app.show_scores),
        Group(title, meta),
    )
    return grid


def comment_header(cv: JSON, app: LemmyApp, op_id: int | None = None, context: bool = False) -> Text:
    c = cv["comment"]
    counts = cv.get("counts", {})
    vote = cv.get("my_vote")
    header = person_text(cv["creator"], app, op_id, view=cv)
    if c.get("distinguished"):
        header.append(" ◆ distinguished", style="bold green")
    score_style = "bold orange1" if vote == 1 else "bold medium_purple1" if vote == -1 else "bold"
    if app.show_scores:
        header.append(" · ")
        header.append(f"{fmt_num(counts.get('score', 0))} pts", style=score_style)
        if app.downvotes_enabled and counts.get("downvotes"):
            header.append(f" (+{counts.get('upvotes', 0)}/-{counts.get('downvotes', 0)})", style="dim")
    elif vote:
        header.append(" ▲" if vote == 1 else " ▼", style=score_style)
    header.append(f" · {time_ago(c.get('published'))}", style="dim")
    if c.get("updated"):
        header.append("*", style="dim")
    if cv.get("saved"):
        header.append(" ★", style="yellow")
    if context:
        header.append(" on ", style="dim")
        header.append(cv["post"]["name"], style="italic")
        header.append(f" in !{actor_ref(cv['community'])}", style="green")
    return header


def comment_body(c: JSON) -> RenderableType:
    if c.get("removed"):
        return Text("[removed by moderator]", style="italic red")
    if c.get("deleted"):
        return Text("[deleted by creator]", style="italic dim")
    return RichMarkdown(prepare_markdown(c.get("content")), hyperlinks=True)


# ---------------------------------------------------------------- list items


class InfoItem(ListItem):
    """A non-selectable line (end of list, errors...)."""

    def __init__(self, text: str) -> None:
        super().__init__(Static(Text(text, style="dim italic", justify="center")), disabled=True)


class PostItem(PostActions, ListItem):
    DEFAULT_ACTION = "open"

    def __init__(self, pv: JSON, show_community: bool = True) -> None:
        super().__init__()
        self.pv = pv
        self.show_community = show_community

    def compose(self) -> ComposeResult:
        summary = Static(render_post_summary(self.pv, self.app, self.show_community), classes="post-summary")
        thumb = self.thumbnail_url()
        if thumb is None:
            yield summary
            return
        with Horizontal(classes="post-row"):
            yield summary
            yield RemoteImage(thumb, max_rows=3, max_cols=10, max_px=256, quiet=True, classes="thumb")

    def thumbnail_url(self) -> str | None:
        app = self.app
        if not (images.support.enabled and app.config.thumbnails):
            return None
        post = self.pv["post"]
        if post.get("nsfw") and app.blur_nsfw:
            return None
        return post.get("thumbnail_url") or (
            post.get("url") if images.is_image_url(post.get("url")) else None
        )

    def refresh_view(self) -> None:
        self.query_one(".post-summary", Static).update(
            render_post_summary(self.pv, self.app, self.show_community)
        )


class CommentItem(CommentActions, ListItem):
    """A comment shown out of its thread (profiles, search, saved...)."""

    DEFAULT_ACTION = "context"

    def __init__(self, cv: JSON) -> None:
        super().__init__()
        self.cv = cv

    def render_comment(self) -> RenderableType:
        c = dict(self.cv["comment"])
        c["content"] = truncate(c.get("content") or "")
        return Group(comment_header(self.cv, self.app, context=True), comment_body(c))

    def compose(self) -> ComposeResult:
        yield Static(self.render_comment())

    def refresh_view(self) -> None:
        self.query_one(Static).update(self.render_comment())


class InboxCommentItem(CommentItem):
    """A reply or a mention in the inbox."""

    def __init__(self, view: JSON, kind: str) -> None:
        super().__init__(view)
        self.kind = kind  # "reply" or "mention"

    @property
    def record(self) -> JSON:
        return self.cv["comment_reply" if self.kind == "reply" else "person_mention"]

    def render_comment(self) -> RenderableType:
        badge = Text(" NEW " if not self.record.get("read") else "", style="bold black on yellow")
        what = Text(" replied" if self.kind == "reply" else " mentioned you", style="dim")
        head = Text.assemble(badge, " " if badge else "", comment_header(self.cv, self.app), what)
        head.append(f" — {self.cv['post']['name']}", style="italic dim")
        return Group(head, comment_body(self.cv["comment"]))

    def actions(self) -> list[Action]:
        read = self.record.get("read")
        return [Action("mark", "Mark unread" if read else "Mark read", "m"), *super().actions()]

    async def do_mark(self) -> None:
        app = self.app
        read = not self.record.get("read")
        if self.kind == "reply":
            res = await app.api(app.client.mark_reply_read(self.record["id"], read))
        else:
            res = await app.api(app.client.mark_mention_read(self.record["id"], read))
        if res is not None:
            self.record["read"] = read
            self.refresh_view()
            app.refresh_unread()

    async def run_action(self, action_id: str) -> None:
        if action_id in {"context", "reply"} and not self.record.get("read"):
            await self.do_mark()
        await super().run_action(action_id)


class MessageItem(_Base, ListItem):
    DEFAULT_ACTION = "read"

    def __init__(self, view: JSON) -> None:
        super().__init__()
        self.view = view

    @property
    def pm(self) -> JSON:
        return self.view["private_message"]

    @property
    def outgoing(self) -> bool:
        return self.pm["creator_id"] == self.app.me_id

    def render_message(self) -> RenderableType:
        pm = self.pm
        head = Text()
        if not pm.get("read") and not self.outgoing:
            head.append(" NEW ", style="bold black on yellow")
            head.append(" ")
        if self.outgoing:
            head.append("to ", style="dim")
            head.append_text(person_text(self.view["recipient"]))
        else:
            head.append("from ", style="dim")
            head.append_text(person_text(self.view["creator"]))
        head.append(f" · {time_ago(pm.get('published'))}", style="dim")
        body: RenderableType
        if pm.get("deleted"):
            body = Text("[deleted]", style="italic dim")
        else:
            body = RichMarkdown(prepare_markdown(pm.get("content")))
        return Group(head, body)

    def compose(self) -> ComposeResult:
        yield Static(self.render_message())

    def refresh_view(self) -> None:
        self.query_one(Static).update(self.render_message())

    def actions(self) -> list[Action]:
        other = self.view["recipient"] if self.outgoing else self.view["creator"]
        acts = [Action("reply", "Reply", "r")]
        if not self.outgoing:
            acts.append(Action("mark", "Mark unread" if self.pm.get("read") else "Mark read", "m"))
            acts.append(Action("report", "Report", "!"))
        else:
            acts.append(Action("delete", "Restore" if self.pm.get("deleted") else "Delete", "D"))
        acts.append(Action("author", f"Go to @{full_ref(other)}", "a"))
        return acts

    async def do_read(self) -> None:
        if not self.outgoing and not self.pm.get("read"):
            await self.do_mark()

    async def do_mark(self) -> None:
        app = self.app
        read = not self.pm.get("read")
        res = await app.api(app.client.mark_private_message_read(self.pm["id"], read))
        if res and "private_message_view" in res:
            self.view = res["private_message_view"]
            self.refresh_view()
            app.refresh_unread()

    async def do_reply(self) -> None:
        other = self.view["recipient"] if self.outgoing else self.view["creator"]
        await self.do_read()
        await self.app.send_message_dialog(other, context=self.pm.get("content"))

    async def do_delete(self) -> None:
        app = self.app
        deleted = not self.pm.get("deleted")
        if deleted and not await self._confirm("Delete this message?", "Delete"):
            return
        res = await app.api(app.client.delete_private_message(self.pm["id"], deleted))
        if res and "private_message_view" in res:
            self.view = res["private_message_view"]
            self.refresh_view()

    async def do_report(self) -> None:
        reason = await self._ask("Report message — reason")
        if reason and await self.app.api(self.app.client.report_private_message(self.pm["id"], reason)):
            self.app.notify("Report sent")

    async def do_author(self) -> None:
        self.app.open_user(self.view["recipient"] if self.outgoing else self.view["creator"])


def render_community(cv: JSON) -> RenderableType:
    c = cv["community"]
    counts = cv.get("counts", {})
    title = Text(c.get("title") or c["name"], style="bold")
    title.append(f"  !{full_ref(c)}", style="green")
    if c.get("nsfw"):
        title.append(" NSFW ", style="bold white on red")
    sub = cv.get("subscribed")
    if sub == "Subscribed":
        title.append("  ✓ subscribed", style="bold green")
    elif sub == "Pending":
        title.append("  … pending", style="yellow")
    if cv.get("blocked"):
        title.append("  ⊘ blocked", style="bold red")
    meta = Text(
        f"{fmt_num(counts.get('subscribers'))} subscribers · "
        f"{fmt_num(counts.get('users_active_month'))} active/month · "
        f"{fmt_num(counts.get('posts'))} posts · {fmt_num(counts.get('comments'))} comments",
        style="dim",
    )
    return Group(title, meta)


class CommunityItem(_Base, ListItem):
    DEFAULT_ACTION = "open"

    def __init__(self, cv: JSON) -> None:
        super().__init__()
        self.cv = cv

    def compose(self) -> ComposeResult:
        yield Static(render_community(self.cv))

    def refresh_view(self) -> None:
        self.query_one(Static).update(render_community(self.cv))

    def actions(self) -> list[Action]:
        acts = [Action("open", "Open", "enter")]
        if self.app.logged_in:
            subscribed = self.cv.get("subscribed") != "NotSubscribed"
            acts.append(Action("follow", "Unsubscribe" if subscribed else "Subscribe", "f"))
            acts.append(Action("block", "Unblock" if self.cv.get("blocked") else "Block"))
        acts.append(Action("browser", "Open in web browser", "b"))
        return acts

    async def do_open(self) -> None:
        self.app.open_community(self.cv["community"])

    async def do_follow(self) -> None:
        app = self.app
        follow = self.cv.get("subscribed") == "NotSubscribed"
        res = await app.api(app.client.follow_community(self.cv["community"]["id"], follow))
        if res and "community_view" in res:
            self.cv = res["community_view"]
            self.refresh_view()
            await app.refresh_site()

    async def do_block(self) -> None:
        app = self.app
        block = not self.cv.get("blocked")
        res = await app.api(app.client.block_community(self.cv["community"]["id"], block))
        if res and "community_view" in res:
            self.cv = res["community_view"]
            self.refresh_view()
            await app.refresh_site()

    async def do_browser(self) -> None:
        self.app.open_url(self.cv["community"]["actor_id"])


class PersonItem(_Base, ListItem):
    DEFAULT_ACTION = "open"

    def __init__(self, pv: JSON) -> None:
        super().__init__()
        self.pv = pv

    def compose(self) -> ComposeResult:
        person = self.pv["person"]
        counts = self.pv.get("counts", {})
        title = Text(display_name(person), style="bold")
        title.append(f"  @{full_ref(person)}", style="cyan")
        if self.pv.get("is_admin"):
            title.append(" admin", style="bold red")
        meta = Text(
            f"{fmt_num(counts.get('post_count'))} posts · "
            f"{fmt_num(counts.get('comment_count'))} comments · "
            f"joined {time_ago(person.get('published'))} ago",
            style="dim",
        )
        yield Static(Group(title, meta))

    def actions(self) -> list[Action]:
        acts = [Action("open", "Open profile", "enter")]
        if self.app.logged_in:
            acts.append(Action("message", "Send message"))
        return acts

    async def do_open(self) -> None:
        self.app.open_user(self.pv["person"])

    async def do_message(self) -> None:
        await self.app.send_message_dialog(self.pv["person"])


class TextItem(_Base, ListItem):
    """A plain, read-only entry (modlog lines...)."""

    def __init__(self, renderable: RenderableType) -> None:
        super().__init__(Static(renderable))


__all__ = [
    "CommentItem",
    "CommunityItem",
    "InboxCommentItem",
    "InfoItem",
    "MessageItem",
    "PersonItem",
    "PostItem",
    "TextItem",
    "comment_body",
    "comment_header",
    "person_text",
    "render_community",
    "render_post_summary",
    "vote_column",
]
