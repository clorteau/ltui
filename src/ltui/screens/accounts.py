# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Switch between saved accounts, add one, log out."""

from __future__ import annotations

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, Label, ListItem, ListView, Static

from ..config import Account
from .base import BaseScreen
from .modals import ConfirmModal, InputModal


class AccountItem(ListItem):
    def __init__(self, index: int, account: Account, active: bool) -> None:
        mark = "[b green]●[/] " if active else "  "
        super().__init__(Static(f"{mark}{account.key}"))
        self.account_index = index
        self.account = account


class AccountsScreen(BaseScreen):
    BINDINGS = [
        Binding("n", "add", "Add account"),
        Binding("o", "anonymous", "Browse instance anonymously"),
        Binding("D,delete", "remove", "Log out / remove"),
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Label(" Accounts — enter to switch ", classes="bar")
        config = self.lapp.config
        yield ListView(
            *[AccountItem(i, a, i == config.active) for i, a in enumerate(config.accounts)],
            id="accounts",
        )
        if not config.accounts:
            yield Label("No saved account yet: press n to log in.", classes="hint")
        yield Footer()

    def on_mount(self) -> None:
        lst = self.query_one(ListView)
        lst.focus()
        if self.lapp.config.active is not None:
            lst.index = self.lapp.config.active

    @on(ListView.Selected)
    def _selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, AccountItem):
            self.lapp.config.active = event.item.account_index
            self.lapp.config.save()
            self.lapp.connect(event.item.account)

    def action_add(self) -> None:
        from .login import LoginScreen

        client = self.lapp.client
        self.app.push_screen(LoginScreen(client.instance if client else ""))

    @work
    async def action_anonymous(self) -> None:
        instance = await self.app.push_screen_wait(
            InputModal("Instance to browse", placeholder="lemmy.world")
        )
        if instance:
            self.lapp.connect(Account(instance))

    @work
    async def action_remove(self) -> None:
        app = self.lapp
        lst = self.query_one(ListView)
        item = lst.highlighted_child
        if not isinstance(item, AccountItem):
            return
        if not await app.push_screen_wait(ConfirmModal(f"Log out and forget {item.account.key}?", "Log out")):
            return
        client = app.make_client(item.account.instance, item.account.token)
        await client.logout()
        await client.close()
        was_active = app.config.active == item.account_index
        app.config.remove_account(item.account_index)
        app.config.save()
        app.notify(f"Logged out of {item.account.key}")
        if was_active:
            account = app.config.account or Account(item.account.instance)
            app.connect(account)
        else:
            await self.recompose()
