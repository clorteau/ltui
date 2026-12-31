# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Reusable modal dialogs."""

from __future__ import annotations

from typing import Any, NamedTuple

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    Input,
    Label,
    Markdown,
    OptionList,
    Select,
    TabbedContent,
    TabPane,
    TextArea,
)
from textual.widgets.option_list import Option

from ..api import LemmyError
from ..util import prepare_markdown

# The Select value for "nothing chosen": Select.NULL since Textual 8, Select.BLANK before.
NO_SELECTION = getattr(Select, "NULL", None) or Select.BLANK


class Action(NamedTuple):
    id: str
    label: str
    key: str = ""


class ConfirmModal(ModalScreen[bool]):
    BINDINGS = [
        Binding("escape,n", "dismiss(False)", "No"),
        Binding("y", "dismiss(True)", "Yes"),
    ]

    def __init__(self, question: str, yes: str = "Yes", danger: bool = True) -> None:
        super().__init__()
        self.question = question
        self.yes = yes
        self.danger = danger

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog small"):
            yield Label(self.question, classes="dialog-title")
            with Horizontal(classes="buttons"):
                yield Button(f"{self.yes} (y)", id="yes", variant="error" if self.danger else "primary")
                yield Button("Cancel (n)", id="no")

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class InputModal(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(
        self,
        title: str,
        value: str = "",
        placeholder: str = "",
        password: bool = False,
        allow_empty: bool = False,
    ) -> None:
        super().__init__()
        self.title_text = title
        self.value = value
        self.placeholder = placeholder
        self.password = password
        self.allow_empty = allow_empty

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog small"):
            yield Label(self.title_text, classes="dialog-title")
            yield Input(self.value, placeholder=self.placeholder, password=self.password)
            yield Label("enter to confirm · esc to cancel", classes="hint")

    @on(Input.Submitted)
    def _submit(self, event: Input.Submitted) -> None:
        value = event.value.strip()
        if value or self.allow_empty:
            self.dismiss(value)


class MenuModal(ModalScreen[str | None]):
    """A pop-up list of actions; returns the chosen action id."""

    BINDINGS = [Binding("escape,q", "dismiss(None)", "Close")]

    def __init__(self, title: str, actions: list[Action]) -> None:
        super().__init__()
        self.title_text = title
        self.actions = actions

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog menu"):
            yield Label(self.title_text, classes="dialog-title")
            options = []
            for action in self.actions:
                key = f"  [dim]{action.key}[/]" if action.key else ""
                options.append(Option(f"{action.label}{key}", id=action.id))
            yield OptionList(*options)

    def on_key(self, event: Any) -> None:
        # Pressing an action's shortcut inside the menu runs it directly.
        for action in self.actions:
            if action.key and action.key == event.character and action.key not in "jkq":
                event.stop()
                self.dismiss(action.id)
                return

    @on(OptionList.OptionSelected)
    def _selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)


class ChoiceModal(ModalScreen[str | None]):
    """Pick one value among strings."""

    BINDINGS = [Binding("escape,q", "dismiss(None)", "Close")]

    def __init__(self, title: str, choices: list[str], current: str | None = None) -> None:
        super().__init__()
        self.title_text = title
        self.choices = choices
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog menu"):
            yield Label(self.title_text, classes="dialog-title")
            yield OptionList(
                *[Option(f"{'● ' if c == self.current else '  '}{c}", id=c) for c in self.choices]
            )

    def on_mount(self) -> None:
        if self.current in self.choices:
            self.query_one(OptionList).highlighted = self.choices.index(self.current)

    @on(OptionList.OptionSelected)
    def _selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)


class MarkdownEditor(Vertical):
    """A TextArea with a live-ish markdown preview tab and image upload."""

    BINDINGS = [
        Binding("ctrl+g", "upload", "Upload image"),
        Binding("ctrl+o", "toggle_preview", "Preview"),
    ]

    def __init__(self, text: str = "", id: str | None = None) -> None:
        super().__init__(id=id, classes="md-editor")
        self.initial = text

    def compose(self) -> ComposeResult:
        with TabbedContent(initial="write"):
            with TabPane("Write", id="write"):
                yield TextArea(self.initial, language="markdown", soft_wrap=True, tab_behavior="indent")
            with TabPane("Preview", id="preview"):
                with VerticalScroll():
                    yield Markdown("", open_links=False)

    @property
    def text(self) -> str:
        return self.query_one(TextArea).text

    def focus_editor(self) -> None:
        self.query_one(TextArea).focus()

    @on(TabbedContent.TabActivated)
    def _tab(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id == "preview":
            self.query_one(Markdown).update(prepare_markdown(self.text) or "*nothing yet*")

    def action_toggle_preview(self) -> None:
        tabs = self.query_one(TabbedContent)
        tabs.active = "preview" if tabs.active == "write" else "write"
        if tabs.active == "write":
            self.focus_editor()

    @work
    async def action_upload(self) -> None:
        url = await self.app.upload_image_dialog()  # type: ignore[attr-defined]
        if url:
            area = self.query_one(TextArea)
            area.insert(f"![]({url})")
            area.focus()


class ComposeModal(ModalScreen[str | None]):
    """Write a markdown text (comment, reply, private message, edit)."""

    BINDINGS = [
        Binding("ctrl+s", "submit", "Send", priority=True),
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(self, title: str, text: str = "", context: str | None = None) -> None:
        super().__init__()
        self.title_text = title
        self.text = text
        self.context = context

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog large"):
            yield Label(self.title_text, classes="dialog-title")
            if self.context:
                with VerticalScroll(classes="compose-context"):
                    yield Markdown(prepare_markdown(self.context), open_links=False)
            yield MarkdownEditor(self.text)
            yield Label(
                "ctrl+s send · ctrl+o preview · ctrl+g upload image · esc cancel",
                classes="hint",
            )

    def on_mount(self) -> None:
        self.query_one(MarkdownEditor).focus_editor()

    def action_submit(self) -> None:
        text = self.query_one(MarkdownEditor).text.strip()
        if not text:
            self.notify("Nothing to send", severity="warning")
            return
        self.dismiss(text)

    @work
    async def action_cancel(self) -> None:
        text = self.query_one(MarkdownEditor).text.strip()
        if text and text != self.text.strip():
            if not await self.app.push_screen_wait(ConfirmModal("Discard your text?", "Discard")):
                return
        self.dismiss(None)


class PostFormModal(ModalScreen[dict | None]):
    """Create, edit or cross-post a post."""

    BINDINGS = [
        Binding("ctrl+s", "submit", "Submit", priority=True),
        Binding("ctrl+g", "upload_url", "Upload image"),
        Binding("ctrl+t", "fetch_title", "Fetch title"),
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(
        self,
        heading: str,
        *,
        community: str = "",
        title: str = "",
        url: str = "",
        body: str = "",
        nsfw: bool = False,
        alt_text: str = "",
        language_id: int | None = None,
        community_editable: bool = True,
    ) -> None:
        super().__init__()
        self.heading = heading
        self.values = dict(
            community=community,
            title=title,
            url=url,
            body=body,
            nsfw=nsfw,
            alt_text=alt_text,
            language_id=language_id,
        )
        self.community_editable = community_editable

    def compose(self) -> ComposeResult:
        v = self.values
        languages = self.app.languages()  # type: ignore[attr-defined]
        with Vertical(classes="dialog large"):
            yield Label(self.heading, classes="dialog-title")
            with VerticalScroll(classes="form"):
                yield Label("Community (name or name@instance)")
                yield Input(
                    v["community"],
                    id="community",
                    disabled=not self.community_editable,
                    placeholder="e.g. linux@lemmy.ml",
                )
                yield Label("Title")
                yield Input(v["title"], id="title", max_length=200)
                yield Label("URL  (ctrl+g uploads an image, ctrl+t fetches the page title)")
                yield Input(v["url"], id="url", placeholder="https://…")
                yield Label("Alt text (for image links)")
                yield Input(v["alt_text"], id="alt_text")
                with Horizontal(classes="row"):
                    yield Checkbox("NSFW", v["nsfw"], id="nsfw")
                    yield Select(
                        [(name, lid) for lid, name in languages],
                        value=v["language_id"] if v["language_id"] is not None else NO_SELECTION,
                        prompt="Language",
                        id="language",
                    )
                yield Label("Body")
                yield MarkdownEditor(v["body"], id="body")
            yield Label(
                "ctrl+s submit · ctrl+o preview body · ctrl+g upload image · esc cancel", classes="hint"
            )

    def on_mount(self) -> None:
        target = "#community" if self.community_editable and not self.values["community"] else "#title"
        self.query_one(target, Input).focus()

    @work
    async def action_upload_url(self) -> None:
        url = await self.app.upload_image_dialog()  # type: ignore[attr-defined]
        if url:
            self.query_one("#url", Input).value = url

    @work
    async def action_fetch_title(self) -> None:
        url = self.query_one("#url", Input).value.strip()
        if not url:
            return
        try:
            data = await self.app.client.get_site_metadata(url)  # type: ignore[attr-defined]
        except LemmyError as exc:
            self.notify(f"Could not fetch metadata: {exc}", severity="error")
            return
        title = (data.get("metadata") or {}).get("title")
        if title:
            self.query_one("#title", Input).value = title[:200]
        else:
            self.notify("No title found", severity="warning")

    def action_submit(self) -> None:
        def val(name: str) -> str:
            return self.query_one(f"#{name}", Input).value.strip()

        language = self.query_one("#language", Select).value
        result = dict(
            community=val("community"),
            name=val("title"),
            url=val("url") or None,
            alt_text=val("alt_text") or None,
            body=self.query_one("#body", MarkdownEditor).text.strip() or None,
            nsfw=self.query_one("#nsfw", Checkbox).value,
            language_id=None if language is NO_SELECTION else language,
        )
        if not result["name"]:
            self.notify("A title is required", severity="error")
            return
        if self.community_editable and not result["community"]:
            self.notify("Choose a community", severity="error")
            return
        self.dismiss(result)

    @work
    async def action_cancel(self) -> None:
        if await self.app.push_screen_wait(ConfirmModal("Discard this post?", "Discard")):
            self.dismiss(None)


class MarkdownModal(ModalScreen[None]):
    """Show a markdown document (sidebar, help, about...)."""

    BINDINGS = [Binding("escape,q", "dismiss(None)", "Close")]

    def __init__(self, title: str, text: str) -> None:
        super().__init__()
        self.title_text = title
        self.text = text

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog large"):
            yield Label(self.title_text, classes="dialog-title")
            with VerticalScroll():
                yield Markdown(prepare_markdown(self.text), open_links=False)

    def on_mount(self) -> None:
        self.query_one(VerticalScroll).focus()

    def on_markdown_link_clicked(self, event: Markdown.LinkClicked) -> None:
        self.app.handle_link(event.href)  # type: ignore[attr-defined]
