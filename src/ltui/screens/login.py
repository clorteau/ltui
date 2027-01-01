# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Log in, sign up, or browse an instance anonymously."""

from __future__ import annotations

import base64
import os
import tempfile
from pathlib import Path

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Center, Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, Markdown, TextArea

from ..api import LemmyError, normalize_instance
from ..config import Account


class LoginScreen(Screen[None]):
    BINDINGS = [Binding("escape", "back", "Back")]

    def __init__(self, instance: str = "", username: str = "") -> None:
        super().__init__()
        self.instance = instance
        self.username = username

    def compose(self) -> ComposeResult:
        yield Header()
        with Center():
            with Vertical(id="login-box", classes="panel"):
                yield Label("Welcome to ltui", classes="dialog-title")
                yield Label("A terminal client for Lemmy, the federated link aggregator.", classes="hint")
                yield Label("Instance")
                yield Input(self.instance, placeholder="lemmy.today", id="instance")
                yield Label("Username or email")
                yield Input(self.username, id="username")
                yield Label("Password")
                yield Input(password=True, id="password")
                yield Label("2FA code (if enabled)")
                yield Input(id="totp", max_length=6, restrict=r"[0-9]*")
                with Horizontal(classes="buttons"):
                    yield Button("Log in", variant="primary", id="login")
                    yield Button("Sign up", id="signup")
                    yield Button("Browse anonymously", id="anon")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#username" if self.instance else "#instance", Input).focus()

    def action_back(self) -> None:
        if len(self.app.screen_stack) > 2:
            self.app.pop_screen()

    def _instance(self) -> str | None:
        raw = self.query_one("#instance", Input).value
        try:
            return normalize_instance(raw)
        except ValueError:
            self.notify("Enter an instance, e.g. lemmy.today", severity="error")
            self.query_one("#instance", Input).focus()
            return None

    @on(Input.Submitted)
    def _submitted(self, event: Input.Submitted) -> None:
        order = ["instance", "username", "password", "totp"]
        if event.input.id == "password" or event.input.id == "totp":
            self.login()
        elif event.input.id in order:
            self.query_one(f"#{order[order.index(event.input.id) + 1]}", Input).focus()

    @on(Button.Pressed, "#login")
    def _login(self) -> None:
        self.login()

    @on(Button.Pressed, "#anon")
    def _anon(self) -> None:
        instance = self._instance()
        if instance:
            self.app.connect(Account(instance))  # type: ignore[attr-defined]

    @on(Button.Pressed, "#signup")
    def _signup(self) -> None:
        instance = self._instance()
        if instance:
            self.app.push_screen(RegisterScreen(instance))

    @work(exclusive=True)
    async def login(self) -> None:
        instance = self._instance()
        username = self.query_one("#username", Input).value.strip()
        password = self.query_one("#password", Input).value
        totp = self.query_one("#totp", Input).value.strip()
        if not instance:
            return
        if not username or not password:
            self.notify("Username and password are required", severity="error")
            return
        client = self.app.make_client(instance)  # type: ignore[attr-defined]
        button = self.query_one("#login", Button)
        button.disabled = True
        try:
            data = await client.login(username, password, totp or None)
        except LemmyError as exc:
            if exc.message == "missing_totp_token":
                self.notify("This account uses two-factor authentication: enter your code")
                self.query_one("#totp", Input).focus()
            elif exc.message == "incorrect_login":
                self.notify("Wrong username or password", severity="error")
            else:
                self.notify(str(exc).capitalize(), title="Login failed", severity="error")
            return
        finally:
            button.disabled = False
            await client.close()
        token = data.get("jwt")
        if not token:
            if data.get("verify_email_sent"):
                self.notify("Verify your email address first", severity="warning")
            elif data.get("registration_created"):
                self.notify("Your registration application is still pending", severity="warning")
            else:
                self.notify("Login failed", severity="error")
            return
        name = username.split("@")[0] if "@" in username else username
        self.app.connect(Account(instance, name, token), save=True)  # type: ignore[attr-defined]


class RegisterScreen(Screen[None]):
    BINDINGS = [Binding("escape", "app.pop_screen", "Back")]

    def __init__(self, instance: str) -> None:
        super().__init__()
        self.instance = instance
        self.client = self.app.make_client(instance)  # type: ignore[attr-defined]
        self.local_site: dict = {}
        self.captcha_uuid: str | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll(id="register-box", classes="panel"):
            yield Label(f"Sign up on {self.client.host}", classes="dialog-title")
            yield Markdown("", id="register-info")
            yield Label("Username")
            yield Input(id="username", restrict=r"[A-Za-z0-9_]*")
            yield Label("Email", id="email-label")
            yield Input(id="email")
            yield Label("Password (10–60 characters)")
            yield Input(password=True, id="password")
            yield Label("Repeat password")
            yield Input(password=True, id="password2")
            yield Checkbox("Show NSFW content", id="nsfw")
            with Vertical(id="application"):
                yield Markdown("", id="question")
                yield TextArea(id="answer")
            with Vertical(id="captcha"):
                yield Label("Captcha")
                with Horizontal(classes="row"):
                    yield Button("Show captcha image", id="show-captcha")
                    yield Input(placeholder="captcha answer", id="captcha-answer")
            with Horizontal(classes="buttons"):
                yield Button("Create account", variant="primary", id="register")
        yield Footer()

    async def on_unmount(self) -> None:
        await self.client.close()

    def on_mount(self) -> None:
        self.load_site()

    @work
    async def load_site(self) -> None:
        self.query_one("#application").display = False
        self.query_one("#captcha").display = False
        try:
            site = await self.client.get_site()
        except LemmyError as exc:
            self.notify(f"Cannot reach instance: {exc}", severity="error")
            return
        local = site["site_view"]["local_site"]
        self.local_site = local
        mode = local.get("registration_mode", "Open")
        info = [f"Registration mode: **{mode}**"]
        if mode == "Closed":
            info.append("\nThis instance does not accept new accounts.")
            self.query_one("#register", Button).disabled = True
        if local.get("require_email_verification"):
            info.append("\nYou will need to verify your email address.")
            self.query_one("#email-label", Label).update("Email (required)")
        self.query_one("#register-info", Markdown).update("\n".join(info))
        if mode == "RequireApplication":
            self.query_one("#application").display = True
            self.query_one("#question", Markdown).update(
                local.get("application_question") or "Why do you want to join?"
            )
        if local.get("captcha_enabled"):
            self.query_one("#captcha").display = True
        self.query_one("#username", Input).focus()

    @on(Button.Pressed, "#show-captcha")
    def _captcha_pressed(self) -> None:
        self.show_captcha()

    @work
    async def show_captcha(self) -> None:
        try:
            data = await self.client.get_captcha()
        except LemmyError as exc:
            self.notify(f"Captcha: {exc}", severity="error")
            return
        ok = data.get("ok")
        if not ok:
            self.notify("This instance did not send a captcha", severity="warning")
            return
        self.captcha_uuid = ok["uuid"]
        # In a snap, /tmp is private to the snap: use a folder the viewer can read.
        folder = os.environ.get("SNAP_USER_COMMON") or tempfile.gettempdir()
        path = Path(folder) / f"ltui-captcha-{ok['uuid']}.png"
        path.write_bytes(base64.b64decode(ok["png"]))
        self.app.open_external(path.as_uri())  # type: ignore[attr-defined]
        self.notify(f"Captcha opened in your viewer ({path})")
        self.query_one("#captcha-answer", Input).focus()

    @on(Button.Pressed, "#register")
    def _register_pressed(self) -> None:
        self.register()

    @work(exclusive=True)
    async def register(self) -> None:
        def val(name: str) -> str:
            return self.query_one(f"#{name}", Input).value.strip()

        form = dict(
            username=val("username"),
            password=self.query_one("#password", Input).value,
            password_verify=self.query_one("#password2", Input).value,
            show_nsfw=self.query_one("#nsfw", Checkbox).value,
            email=val("email") or None,
        )
        if not form["username"] or not form["password"]:
            self.notify("Username and password are required", severity="error")
            return
        if form["password"] != form["password_verify"]:
            self.notify("Passwords do not match", severity="error")
            return
        if self.local_site.get("registration_mode") == "RequireApplication":
            form["answer"] = self.query_one("#answer", TextArea).text.strip()
            if not form["answer"]:
                self.notify("Please answer the application question", severity="error")
                return
        if self.local_site.get("captcha_enabled"):
            if not self.captcha_uuid:
                self.notify("Show and solve the captcha first", severity="error")
                return
            form["captcha_uuid"] = self.captcha_uuid
            form["captcha_answer"] = val("captcha-answer")
        try:
            data = await self.client.register(**form)
        except LemmyError as exc:
            self.notify(str(exc).capitalize(), title="Sign-up failed", severity="error")
            if exc.message == "captcha_incorrect":
                self.captcha_uuid = None
            return
        if data.get("jwt"):
            self.notify("Welcome! Your account is ready.")
            self.app.connect(  # type: ignore[attr-defined]
                Account(self.instance, form["username"], data["jwt"]), save=True
            )
            return
        if data.get("verify_email_sent"):
            self.notify("Account created: check your email to verify it, then log in.", timeout=10)
        elif data.get("registration_created"):
            self.notify("Application sent: you can log in once an admin approves it.", timeout=10)
        self.app.pop_screen()
