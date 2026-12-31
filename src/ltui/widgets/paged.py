# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""An infinitely scrolling ListView whose items can be acted upon."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from textual import on, work
from textual.binding import Binding
from textual.widgets import ListItem, ListView

from ..api import LemmyError
from ..screens.modals import MenuModal
from .items import InfoItem

Loader = Callable[[int], Awaitable[list[ListItem]]]


def _item(key: str, action: str, label: str, show: bool = True, display: str | None = None) -> Binding:
    return Binding(key, f"item('{action}')", label, show=show, key_display=display)


class PagedList(ListView):
    """A ListView that loads pages on demand and forwards actions to items.

    Items expose ``actions()`` and ``run_action(id)`` (see ``ltui.actions``);
    a binding only shows in the footer when the highlighted item supports it.
    """

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("home", "first", "First", show=False),
        Binding("end", "last", "Last", show=False),
        Binding("pagedown,ctrl+d", "page_down", "Page down", show=False),
        Binding("pageup", "page_up", "Page up", show=False),
        Binding("full_stop,space", "menu", "Actions", key_display="."),
        _item("u", "upvote", "Up"),
        _item("d", "downvote", "Down"),
        _item("r", "reply", "Reply"),
        _item("s", "save", "Save"),
        _item("o", "link", "Link"),
        _item("f", "follow", "Subscribe"),
        _item("m", "mark", "Read/unread"),
        _item("m", "read", "Read/unread", show=False),
        _item("c", "community", "Community", show=False),
        _item("a", "author", "Author", show=False),
        _item("p", "post", "Post", show=False),
        _item("e", "edit", "Edit", show=False),
        _item("D", "delete", "Delete", show=False),
        _item("exclamation_mark", "report", "Report", show=False, display="!"),
        _item("h", "hide", "Hide", show=False),
        _item("X", "crosspost", "Cross-post", show=False),
        _item("b", "browser", "Browser", show=False),
        _item("y", "copy", "Copy link", show=False),
    ]

    def __init__(self, loader: Loader, *, empty_text: str = "Nothing here", **kwargs) -> None:
        super().__init__(**kwargs)
        self.loader = loader
        self.empty_text = empty_text
        self.page = 0
        self.exhausted = False
        self._loading = False
        self._generation = 0

    # ------------------------------------------------------------- loading

    def reload(self) -> None:
        self._generation += 1
        self.page = 0
        self.exhausted = False
        self._loading = False
        self.clear()
        self.load_more()

    def load_more(self) -> None:
        if self.exhausted or self._loading:
            return
        self._loading = True
        self._load(self._generation)

    @work(group="paged-load")
    async def _load(self, generation: int) -> None:
        first = self.page == 0
        if first:
            self.loading = True
        try:
            items = await self.loader(self.page + 1)
        except LemmyError as exc:
            if generation == self._generation:
                self.notify(f"Loading failed: {exc}", severity="error")
                await self.append(InfoItem(f"error: {exc}"))
                self.exhausted = True
            return
        finally:
            if generation == self._generation:
                self._loading = False
                if self.is_attached:  # the list may be gone (screen closed mid-load)
                    self.loading = False
        if generation != self._generation:
            return  # a reload happened meanwhile; drop stale results
        self.page += 1
        if not items:
            self.exhausted = True
            await self.append(InfoItem(self.empty_text if first else "— end —"))
            return
        await self.extend(items)
        if first:
            self.index = 0
            self.refresh_bindings()
        elif self.index is not None and self.index >= len(self.children) - 3:
            self.load_more()  # short page: keep filling

    # ---------------------------------------------------------- navigation

    @on(ListView.Highlighted)
    def _highlighted(self, event: ListView.Highlighted) -> None:
        if event.list_view is not self:
            return
        self.refresh_bindings()
        if self.index is not None and self.index >= len(self.children) - 3:
            self.load_more()

    @on(ListView.Selected)
    def _selected(self, event: ListView.Selected) -> None:
        if event.list_view is not self:
            return
        event.stop()
        default = getattr(event.item, "DEFAULT_ACTION", None)
        if default:
            self._run(event.item, default)

    def action_first(self) -> None:
        if len(self.children):
            self.index = 0

    def action_last(self) -> None:
        for i in range(len(self.children) - 1, -1, -1):
            if not self.children[i].disabled:
                self.index = i
                return

    def action_page_down(self) -> None:
        self._jump(+1)

    def action_page_up(self) -> None:
        self._jump(-1)

    def _jump(self, direction: int) -> None:
        if self.index is None or not len(self.children):
            return
        step = max(1, self.scrollable_content_region.height // 3)
        self.index = max(0, min(len(self.children) - 1, self.index + direction * step))

    # ------------------------------------------------------------- actions

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "item":
            item = self.highlighted_child
            if item is None or not hasattr(item, "actions"):
                return False
            return parameters[0] in {a.id for a in item.actions()}
        if action == "menu":
            item = self.highlighted_child
            return item is not None and hasattr(item, "actions") and bool(item.actions())
        return True

    def action_item(self, action_id: str) -> None:
        item = self.highlighted_child
        if item is not None and hasattr(item, "run_action"):
            self._run(item, action_id)

    @work
    async def _run(self, item: ListItem, action_id: str) -> None:
        await item.run_action(action_id)  # type: ignore[attr-defined]
        self.refresh_bindings()

    @work
    async def action_menu(self) -> None:
        item = self.highlighted_child
        if item is None or not hasattr(item, "actions"):
            return
        choice = await self.app.push_screen_wait(MenuModal("Actions", item.actions()))
        if choice:
            await item.run_action(choice)
            self.refresh_bindings()
