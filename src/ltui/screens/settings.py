# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Account settings, security, blocks and application preferences."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, ListItem, ListView, Select, Static

from .. import browser, images
from ..api import COMMENT_SORTS, LISTING_TYPES, POST_SORTS
from ..util import full_ref
from .base import BaseScreen
from .modals import ConfirmModal, InputModal, MarkdownEditor, MarkdownModal

JSON = dict[str, Any]

USER_FLAGS = [
    ("show_nsfw", "Show NSFW content"),
    ("blur_nsfw", "Blur NSFW (web UI)"),
    ("show_bot_accounts", "Show bot accounts"),
    ("show_read_posts", "Show posts you already read"),
    ("show_scores", "Show scores"),
    ("send_notifications_to_email", "Send notifications to email"),
]


class BlockItem(ListItem):
    def __init__(self, kind: str, target: JSON) -> None:
        label = {"person": "@", "community": "!", "instance": "instance "}[kind]
        name = target.get("domain") if kind == "instance" else full_ref(target)
        super().__init__(Static(f"{label}{name}   [dim](enter to unblock)[/]"))
        self.kind = kind
        self.target = target


class SettingsScreen(BaseScreen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("ctrl+s", "save", "Save account settings", priority=True),
    ]

    def compose(self) -> ComposeResult:
        app = self.lapp
        yield Header()
        with VerticalScroll(id="settings", classes="form"):
            yield Label("Application", classes="section")
            yield Checkbox(
                "Mark posts read when opening their link", app.config.mark_read_on_open, id="app-mark-read"
            )
            with Horizontal(classes="row"):
                yield Label("Default comment sort ")
                yield Select(
                    [(s, s) for s in COMMENT_SORTS],
                    value=app.config.comment_sort,
                    allow_blank=False,
                    id="app-comment-sort",
                )
            with Horizontal(classes="row"):
                yield Label("Images ")
                yield Select(
                    [
                        ("auto: kitty / sixel terminals", "auto"),
                        ("always: also half-blocks", "always"),
                        ("off", "off"),
                    ],
                    value=app.config.images if app.config.images in images.MODES else "auto",
                    allow_blank=False,
                    id="app-images",
                )
            yield Label(
                f"Images are currently {images.support.description}. Changes apply at the next start.",
                classes="hint",
            )
            yield Checkbox("Show thumbnails in post lists", app.config.thumbnails, id="app-thumbnails")
            with Horizontal(classes="row"):
                yield Label("Open web links in ")
                yield Select(
                    self._browser_choices(),
                    value=app.config.link_browser,
                    allow_blank=False,
                    id="app-browser",
                )
            yield Label(
                "A terminal browser opens in place of ltui: ctrl+q closes it and brings you back. Carbonyl and w3m "
                "show images. Any other command can be set as link_browser in the configuration file.",
                classes="hint",
            )
            yield Label("Change the colour theme with ctrl+p → “Theme”.", classes="hint")
            if app.logged_in:
                yield from self._account_fields()
            else:
                yield Label("Log in to edit account settings (press A).", classes="hint")
        yield Footer()

    def _account_fields(self) -> ComposeResult:
        app = self.lapp
        me = app.me or {}
        lu = app.local_user
        yield Label(
            f"Account @{me.get('name')} on {app.client.host if app.client else ''}", classes="section"
        )
        yield Label("Display name")
        yield Input(me.get("display_name") or "", id="display_name")
        yield Label("Email")
        yield Input(lu.get("email") or "", id="email")
        yield Label("Matrix user")
        yield Input(me.get("matrix_user_id") or "", id="matrix_user_id", placeholder="@user:matrix.org")
        yield Label("Avatar URL")
        with Horizontal(classes="row"):
            yield Input(me.get("avatar") or "", id="avatar")
            yield Button("Upload…", id="upload-avatar")
        yield Label("Banner URL")
        with Horizontal(classes="row"):
            yield Input(me.get("banner") or "", id="banner")
            yield Button("Upload…", id="upload-banner")
        yield Label("Bio")
        yield MarkdownEditor(me.get("bio") or "", id="bio")
        with Horizontal(classes="row"):
            yield Label("Default listing ")
            yield Select(
                [(x, x) for x in LISTING_TYPES],
                value=lu.get("default_listing_type") or "Local",
                allow_blank=False,
                id="default_listing_type",
            )
            yield Label("  Default sort ")
            yield Select(
                [(x, x) for x in POST_SORTS],
                value=lu.get("default_sort_type") or "Active",
                allow_blank=False,
                id="default_sort_type",
            )
        for key, label in USER_FLAGS:
            yield Checkbox(label, bool(lu.get(key, False)), id=key)
        yield Checkbox("This is a bot account", bool(me.get("bot_account")), id="bot_account")
        yield Button("Save account settings (ctrl+s)", variant="primary", id="save")

        yield Label("Security", classes="section")
        with Horizontal(classes="buttons"):
            yield Button("Change password", id="password")
            if lu.get("totp_2fa_enabled"):
                yield Button("Disable 2FA", id="totp-off")
            else:
                yield Button("Enable 2FA", id="totp-on")
        with Horizontal(classes="buttons"):
            yield Button("Export settings", id="export")
            yield Button("Import settings", id="import")
            yield Button("Delete account", variant="error", id="delete")

        yield Label("Blocked users, communities and instances", classes="section")
        mu = app.my_user or {}
        blocks = (
            [BlockItem("person", b["target"]) for b in mu.get("person_blocks", [])]
            + [BlockItem("community", b["community"]) for b in mu.get("community_blocks", [])]
            + [BlockItem("instance", b["instance"]) for b in mu.get("instance_blocks", [])]
        )
        if blocks:
            yield ListView(*blocks, id="blocks")
        else:
            yield Label("Nothing blocked.", classes="hint")
        with Horizontal(classes="buttons"):
            yield Button("Block an instance…", id="block-instance")

    def action_back(self) -> None:
        self.app.pop_screen()

    # ---------------------------------------------------------- app prefs

    @on(Checkbox.Changed, "#app-mark-read")
    def _mark_read(self, event: Checkbox.Changed) -> None:
        self.lapp.config.mark_read_on_open = event.value
        self.lapp.config.save()

    @on(Select.Changed, "#app-images")
    def _images(self, event: Select.Changed) -> None:
        self.lapp.config.images = str(event.value)
        self.lapp.config.save()

    def _browser_choices(self) -> list[tuple[str, str]]:
        found = browser.find_browser()
        choices = [
            (f"auto: {found}" if found else "auto: no terminal browser found", "auto"),
            ("the system browser", "system"),
        ]
        choices += [(name, name) for name in browser.KNOWN if shutil.which(name)]
        current = self.lapp.config.link_browser
        if current not in {value for _, value in choices}:
            choices.append((current, current))  # a custom command from the config file
        return choices

    @on(Select.Changed, "#app-browser")
    def _browser(self, event: Select.Changed) -> None:
        self.lapp.config.link_browser = str(event.value)
        self.lapp.config.save()

    @on(Checkbox.Changed, "#app-thumbnails")
    def _thumbnails(self, event: Checkbox.Changed) -> None:
        self.lapp.config.thumbnails = event.value
        self.lapp.config.save()

    @on(Select.Changed, "#app-comment-sort")
    def _comment_sort(self, event: Select.Changed) -> None:
        self.lapp.config.comment_sort = str(event.value)
        self.lapp.config.save()

    # ------------------------------------------------------ account prefs

    @on(Button.Pressed, "#save")
    def _save_pressed(self) -> None:
        self.action_save()

    @work(exclusive=True)
    async def action_save(self) -> None:
        app = self.lapp
        if not app.logged_in or app.client is None:
            return

        def val(name: str) -> str:
            return self.query_one(f"#{name}", Input).value.strip()

        settings: JSON = dict(
            display_name=val("display_name"),
            email=val("email") or None,
            matrix_user_id=val("matrix_user_id"),
            avatar=val("avatar"),
            banner=val("banner"),
            bio=self.query_one("#bio", MarkdownEditor).text.strip(),
            default_listing_type=self.query_one("#default_listing_type", Select).value,
            default_sort_type=self.query_one("#default_sort_type", Select).value,
            bot_account=self.query_one("#bot_account", Checkbox).value,
        )
        for key, _ in USER_FLAGS:
            settings[key] = self.query_one(f"#{key}", Checkbox).value
        if await app.api(app.client.save_user_settings(**settings)) is not None:
            await app.refresh_site()
            app.notify("Settings saved")

    @on(Button.Pressed, "#upload-avatar")
    def _up_avatar(self) -> None:
        self._upload("avatar")

    @on(Button.Pressed, "#upload-banner")
    def _up_banner(self) -> None:
        self._upload("banner")

    @work
    async def _upload(self, field: str) -> None:
        url = await self.lapp.upload_image_dialog()
        if url:
            self.query_one(f"#{field}", Input).value = url

    # ----------------------------------------------------------- security

    @on(Button.Pressed, "#password")
    @work
    async def change_password(self) -> None:
        app = self.lapp
        assert app.client is not None
        old = await app.push_screen_wait(InputModal("Current password", password=True))
        if not old:
            return
        new = await app.push_screen_wait(InputModal("New password (10–60 characters)", password=True))
        if not new:
            return
        verify = await app.push_screen_wait(InputModal("Repeat new password", password=True))
        if verify != new:
            app.notify("Passwords do not match", severity="error")
            return
        if await app.api(app.client.change_password(old, new, verify)):
            account = app.config.account
            if account is not None and app.client.token:
                account.token = app.client.token
                app.config.save()
            app.notify("Password changed")

    @on(Button.Pressed, "#totp-on")
    @work
    async def enable_2fa(self) -> None:
        app = self.lapp
        assert app.client is not None
        res = await app.api(app.client.generate_totp_secret())
        if not res:
            return
        url = res.get("totp_secret_url", "")
        app.copy_to_clipboard(url)
        await app.push_screen_wait(
            MarkdownModal(
                "Two-factor authentication",
                "Add this secret to your authenticator app (it was also copied to the clipboard):\n\n"
                f"```\n{url}\n```\n\nPress escape when done, then enter the 6-digit code.",
            )
        )
        code = await app.push_screen_wait(InputModal("6-digit code from your authenticator"))
        if code and await app.api(app.client.update_totp(code, True)):
            app.notify("Two-factor authentication enabled")
            await app.refresh_site()
            await self.recompose()

    @on(Button.Pressed, "#totp-off")
    @work
    async def disable_2fa(self) -> None:
        app = self.lapp
        assert app.client is not None
        code = await app.push_screen_wait(InputModal("6-digit code to disable 2FA"))
        if code and await app.api(app.client.update_totp(code, False)):
            app.notify("Two-factor authentication disabled")
            await app.refresh_site()
            await self.recompose()

    @on(Button.Pressed, "#export")
    @work
    async def export(self) -> None:
        app = self.lapp
        assert app.client is not None
        default = str(Path.home() / f"lemmy-{app.me['name'] if app.me else 'user'}-{app.client.host}.json")
        path = await app.push_screen_wait(InputModal("Export settings to file", default))
        if not path:
            return
        data = await app.api(app.client.export_settings())
        if data is None:
            return
        try:
            Path(path).expanduser().write_text(json.dumps(data, indent=2))
        except OSError as exc:
            app.notify(f"Cannot write {path}: {exc.strerror}", severity="error")
            return
        app.notify(f"Settings exported to {path}")

    @on(Button.Pressed, "#import")
    @work
    async def import_(self) -> None:
        app = self.lapp
        assert app.client is not None
        path = await app.push_screen_wait(
            InputModal("Import settings from file", placeholder="~/lemmy-export.json")
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).expanduser().read_text())
        except (OSError, ValueError) as exc:
            app.notify(f"Cannot read {path}: {exc}", severity="error")
            return
        if await app.api(app.client.import_settings(data)) is not None:
            app.notify("Import started: subscriptions and blocks are applied in the background")

    @on(Button.Pressed, "#delete")
    @work
    async def delete_account(self) -> None:
        app = self.lapp
        assert app.client is not None
        if not await app.push_screen_wait(
            ConfirmModal("Permanently delete your account? This cannot be undone.", "Delete my account")
        ):
            return
        password = await app.push_screen_wait(InputModal("Enter your password to confirm", password=True))
        if not password:
            return
        delete_content = await app.push_screen_wait(
            ConfirmModal("Also delete all your posts and comments?", "Delete content")
        )
        if await app.api(app.client.delete_account(password, bool(delete_content))) is not None:
            app.notify("Account deleted")
            if app.config.active is not None:
                app.config.remove_account(app.config.active)
                app.config.save()
            from ..config import Account

            app.connect(Account(app.client.instance))

    # ------------------------------------------------------------- blocks

    @on(ListView.Selected, "#blocks")
    @work
    async def unblock(self, event: ListView.Selected) -> None:
        app = self.lapp
        assert app.client is not None
        item = event.item
        if not isinstance(item, BlockItem):
            return
        if not await app.push_screen_wait(ConfirmModal("Unblock?", "Unblock", danger=False)):
            return
        target = item.target
        call = {
            "person": lambda: app.client.block_person(target["id"], False),
            "community": lambda: app.client.block_community(target["id"], False),
            "instance": lambda: app.client.block_instance(target["id"], False),
        }[item.kind]
        if await app.api(call()) is not None:
            await item.remove()
            await app.refresh_site()
            app.notify("Unblocked")

    @on(Button.Pressed, "#block-instance")
    @work
    async def block_instance(self) -> None:
        app = self.lapp
        assert app.client is not None
        domain = await app.push_screen_wait(InputModal("Instance domain to block", placeholder="example.com"))
        if not domain:
            return
        domain = domain.strip().removeprefix("https://").removeprefix("http://").strip("/")
        # Find the instance id through any community or user known from it.
        res = await app.api(app.client.list_communities(type_="All", sort="Active", limit=50))
        instance_id = None
        for cv in (res or {}).get("communities", []):
            if cv["community"]["actor_id"].split("/")[2] == domain:
                instance_id = cv["community"]["instance_id"]
                break
        if instance_id is None:
            res = await app.api(
                app.client.search(domain, type_="Communities", listing_type="All", limit=50), quiet=True
            )
            for cv in (res or {}).get("communities", []):
                if cv["community"]["actor_id"].split("/")[2] == domain:
                    instance_id = cv["community"]["instance_id"]
                    break
        if instance_id is None:
            app.notify(f"No known community from {domain}: cannot find its instance id", severity="error")
            return
        if await app.api(app.client.block_instance(instance_id, True)) is not None:
            await app.refresh_site()
            app.notify(f"Blocked {domain}")
            await self.recompose()
