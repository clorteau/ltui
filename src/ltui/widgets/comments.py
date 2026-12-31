# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Threaded, collapsible comment tree for the post screen."""

from __future__ import annotations

from typing import Any

from rich.console import Group, RenderableType
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import ScrollableContainer, Vertical
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Static

from .. import images
from ..actions import CommentActions
from ..images import RemoteImage
from ..screens.modals import Action, MenuModal
from .items import comment_body, comment_header

JSON = dict[str, Any]

MAX_INDENT_DEPTH = 10
DEPTH_COLORS = ["#e06c75", "#e5c07b", "#98c379", "#56b6c2", "#61afef", "#c678dd"]


def comment_depth(comment: JSON) -> int:
    return comment["path"].count(".") - 1


def parent_id(comment: JSON) -> int | None:
    parts = comment["path"].split(".")
    return int(parts[-2]) if len(parts) > 2 else None


ITEM_BINDINGS = [
    Binding("u", "do('upvote')", "Up"),
    Binding("d", "do('downvote')", "Down"),
    Binding("r", "do('reply')", "Reply"),
    Binding("s", "do('save')", "Save"),
    Binding("e", "do('edit')", "Edit", show=False),
    Binding("D", "do('delete')", "Delete", show=False),
    Binding("exclamation_mark", "do('report')", "Report", show=False, key_display="!"),
    Binding("a", "do('author')", "Author", show=False),
    Binding("y", "do('copy')", "Copy link", show=False),
    Binding("b", "do('browser')", "Browser", show=False),
    Binding("full_stop", "menu", "Actions", key_display="."),
]


class CommentWidget(CommentActions, Vertical, can_focus=True):
    BINDINGS = [
        *ITEM_BINDINGS,
        Binding("space,enter", "collapse", "Collapse"),
        Binding("P", "parent", "Parent", show=False),
    ]

    collapsed: reactive[bool] = reactive(False)

    def __init__(self, cv: JSON, op_id: int | None, highlight: bool = False) -> None:
        super().__init__(classes="comment")
        self.cv = cv
        self.op_id = op_id
        self.depth = comment_depth(cv["comment"])
        self.hidden_count = 0
        indent = min(self.depth, MAX_INDENT_DEPTH)
        self.styles.margin = (1, 0, 0, indent * 2)
        self.styles.border_left = ("outer", DEPTH_COLORS[self.depth % len(DEPTH_COLORS)])
        if highlight:
            self.add_class("highlighted")

    @property
    def comment_id(self) -> int:
        return self.cv["comment"]["id"]

    @property
    def parent_id(self) -> int | None:
        return parent_id(self.cv["comment"])

    def render_comment(self) -> RenderableType:
        header = comment_header(self.cv, self.app, self.op_id)
        if self.collapsed:
            header = Text.assemble(("[+] ", "bold"), header)
            replies = self.cv.get("counts", {}).get("child_count", 0)
            if replies:
                header.append(
                    f"  ({replies} repl{'y' if replies == 1 else 'ies'} hidden)", style="dim italic"
                )
            return header
        return Group(header, comment_body(self.cv["comment"]))

    def compose(self) -> ComposeResult:
        yield Static(self.render_comment(), classes="comment-text")
        c = self.cv["comment"]
        if self.collapsed or c.get("removed") or c.get("deleted") or not images.support.enabled:
            return
        for url in images.markdown_images(c.get("content"), limit=3):
            yield RemoteImage(url, max_rows=min(16, self.app.config.image_rows), classes="comment-image")

    def refresh_view(self) -> None:
        self.refresh(recompose=True)

    def watch_collapsed(self) -> None:
        if self.is_mounted:
            self.refresh_view()

    def tree(self) -> CommentTree:
        return self.query_ancestor(CommentTree)

    # -------------------------------------------------------------- bindings

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "do":
            return parameters[0] in {a.id for a in self.actions()}
        return True

    def actions(self) -> list[Action]:
        acts = super().actions()
        acts = [a for a in acts if a.id not in {"context", "post"}]
        acts.insert(0, Action("collapse", "Expand" if self.collapsed else "Collapse", "space"))
        if self.parent_id is not None:
            acts.insert(1, Action("parent", "Go to parent", "P"))
        return acts

    @work
    async def action_do(self, action_id: str) -> None:
        await self.run_action(action_id)
        self.refresh_bindings()

    @work
    async def action_menu(self) -> None:
        choice = await self.app.push_screen_wait(MenuModal("Comment", self.actions()))
        if choice:
            await self.run_action(choice)
            self.refresh_bindings()

    async def do_collapse(self) -> None:
        self.action_collapse()

    async def do_parent(self) -> None:
        self.action_parent()

    def action_collapse(self) -> None:
        self.tree().toggle_collapse(self)

    def action_parent(self) -> None:
        self.tree().focus_parent(self)

    def on_reply_created(self, cv: JSON) -> None:
        self.tree().insert_reply(self, cv)


class MoreReplies(Static, can_focus=True):
    """Placeholder for replies that were not loaded (deep threads)."""

    BINDINGS = [Binding("enter,space", "load", "Load replies")]

    def __init__(self, parent_comment: JSON, missing: int, depth: int) -> None:
        super().__init__(
            Text(f"↳ load {missing} more repl{'y' if missing == 1 else 'ies'}", style="bold underline"),
            classes="more-replies",
        )
        self.parent_comment = parent_comment
        self.styles.margin = (1, 0, 0, min(depth, MAX_INDENT_DEPTH) * 2 + 2)

    def on_click(self) -> None:
        self.action_load()

    def action_load(self) -> None:
        self.query_ancestor(CommentTree).load_replies(self)


class CommentTree(Vertical):
    """Holds CommentWidgets in display (depth-first) order."""

    BINDINGS = [
        Binding("j,down", "move(1)", "Next", show=False),
        Binding("k,up", "move(-1)", "Prev", show=False),
        Binding("J", "sibling(1)", "Next sibling", show=False),
        Binding("K", "sibling(-1)", "Prev sibling", show=False),
    ]

    def __init__(self, post_id: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.post_id = post_id
        self.op_id: int | None = None
        self.highlight_id: int | None = None

    # ------------------------------------------------------------- building

    @staticmethod
    def order(comments: list[JSON]) -> list[JSON]:
        """Depth-first order, preserving the server's sort among siblings."""
        ids = {cv["comment"]["id"] for cv in comments}
        children: dict[int | None, list[JSON]] = {}
        for cv in comments:
            pid = parent_id(cv["comment"])
            if pid not in ids:
                pid = None  # orphan (parent not loaded): treat as a root
            children.setdefault(pid, []).append(cv)
        out: list[JSON] = []

        def walk(pid: int | None) -> None:
            for cv in children.get(pid, []):
                out.append(cv)
                walk(cv["comment"]["id"])

        walk(None)
        return out

    def build_widgets(self, comments: list[JSON]) -> list[Widget]:
        ordered = self.order(comments)
        loaded_children: dict[int, int] = {}
        for cv in ordered:
            pid = parent_id(cv["comment"])
            if pid is not None:
                loaded_children[pid] = loaded_children.get(pid, 0) + 1
        widgets: list[Widget] = []
        # Insert "load more" placeholders after the last loaded descendant.
        stack: list[tuple[JSON, int]] = []

        def close_until(depth: int) -> None:
            while stack and stack[-1][1] >= depth:
                cv, d = stack.pop()
                missing = cv["counts"].get("child_count", 0) - loaded_children.get(cv["comment"]["id"], 0)
                if missing > 0 and loaded_children.get(cv["comment"]["id"], 0) == 0:
                    widgets.append(MoreReplies(cv["comment"], missing, d))

        for cv in ordered:
            depth = comment_depth(cv["comment"])
            close_until(depth)
            widgets.append(CommentWidget(cv, self.op_id, highlight=cv["comment"]["id"] == self.highlight_id))
            stack.append((cv, depth))
        close_until(0)
        return widgets

    async def set_comments(self, comments: list[JSON], op_id: int | None) -> None:
        self.op_id = op_id
        await self.remove_children()
        widgets = self.build_widgets(comments)
        if not widgets:
            widgets = [Static(Text("No comments yet.", style="dim italic"), classes="empty")]
        await self.mount_all(widgets)

    @property
    def comment_widgets(self) -> list[CommentWidget]:
        return list(self.query_children(CommentWidget))

    def visible_widgets(self) -> list[Widget]:
        return [w for w in self.children if w.display and w.can_focus]

    def find(self, comment_id: int) -> CommentWidget | None:
        for w in self.comment_widgets:
            if w.comment_id == comment_id:
                return w
        return None

    def descendants_of(self, widget: CommentWidget) -> list[Widget]:
        """Widgets after `widget` that belong to its subtree."""
        children = list(self.children)
        out: list[Widget] = []
        for w in children[children.index(widget) + 1 :]:
            if isinstance(w, CommentWidget) and w.depth <= widget.depth:
                break
            if isinstance(w, MoreReplies) and w.styles.margin.left <= widget.styles.margin.left:
                break
            out.append(w)
        return out

    # --------------------------------------------------------------- collapse

    def toggle_collapse(self, widget: CommentWidget) -> None:
        widget.collapsed = not widget.collapsed
        self._apply_visibility()

    def _apply_visibility(self) -> None:
        hide_below: int | None = None
        for w in self.children:
            if isinstance(w, CommentWidget):
                if hide_below is not None and w.depth > hide_below:
                    w.display = False
                    continue
                hide_below = w.depth if w.collapsed else None
                w.display = True
            elif isinstance(w, MoreReplies):
                w.display = hide_below is None

    # ------------------------------------------------------------- navigation

    def _current(self) -> Widget | None:
        focused = self.screen.focused
        if focused is not None and focused.parent is self:
            return focused
        return None

    def action_move(self, delta: int) -> None:
        widgets = self.visible_widgets()
        if not widgets:
            return
        current = self._current()
        if current is None or current not in widgets:
            target = widgets[0] if delta > 0 else widgets[-1]
        else:
            i = widgets.index(current) + delta
            if i < 0:
                # Moving up from the first comment goes back to the post.
                focus_post = getattr(self.screen, "focus_post", None)
                if focus_post is not None:
                    focus_post()
                return
            target = widgets[min(i, len(widgets) - 1)]
        self.focus_widget(target)

    def action_sibling(self, delta: int) -> None:
        current = self._current()
        if not isinstance(current, CommentWidget):
            self.action_move(delta)
            return
        widgets = [w for w in self.visible_widgets() if isinstance(w, CommentWidget)]
        i = widgets.index(current)
        rng = range(i + 1, len(widgets)) if delta > 0 else range(i - 1, -1, -1)
        for j in rng:
            if widgets[j].depth <= current.depth:
                self.focus_widget(widgets[j])
                return

    def focus_widget(self, widget: Widget) -> None:
        widget.focus(scroll_visible=False)
        scroller = next((a for a in widget.ancestors if isinstance(a, ScrollableContainer)), None)
        if scroller is not None:
            tall = widget.outer_size.height > scroller.size.height // 2
            scroller.scroll_to_widget(widget, animate=False, top=tall)

    def focus_parent(self, widget: CommentWidget) -> None:
        pid = widget.parent_id
        if pid is not None and (parent := self.find(pid)):
            self.focus_widget(parent)

    def focus_first(self) -> None:
        target = None
        if self.highlight_id is not None:
            target = self.find(self.highlight_id)
        if target is None:
            widgets = self.visible_widgets()
            target = widgets[0] if widgets else None
        if target is not None:
            self.focus_widget(target)

    # ---------------------------------------------------------------- updates

    def insert_reply(self, parent: CommentWidget, cv: JSON) -> None:
        if parent.collapsed:
            self.toggle_collapse(parent)
        subtree = self.descendants_of(parent)
        anchor = parent
        for w in subtree:
            if isinstance(w, CommentWidget):
                anchor = w
        widget = CommentWidget(cv, self.op_id)
        self.mount(widget, after=anchor)
        self.call_after_refresh(self.focus_widget, widget)

    def add_top_level(self, cv: JSON) -> None:
        for empty in self.query(".empty"):
            empty.remove()
        widget = CommentWidget(cv, self.op_id)
        self.mount(widget, before=0)
        self.call_after_refresh(self.focus_widget, widget)

    @work
    async def load_replies(self, placeholder: MoreReplies) -> None:
        app = self.app
        res = await app.api(  # type: ignore[attr-defined]
            app.client.get_comments(  # type: ignore[attr-defined]
                parent_id=placeholder.parent_comment["id"],
                max_depth=8,
                type_="All",
                sort=getattr(self.screen, "comment_sort", "Hot"),
            )
        )
        if not res:
            return
        known = {w.comment_id for w in self.comment_widgets}
        new = [cv for cv in res["comments"] if cv["comment"]["id"] not in known]
        widgets = self.build_widgets(new)
        if widgets:
            await self.mount_all(widgets, after=placeholder)
        await placeholder.remove()
        if widgets:
            self.focus_widget(widgets[0])
