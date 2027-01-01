# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""The ltui application: session state, navigation and global commands."""

from __future__ import annotations

import re
import shutil
import signal
import subprocess
from collections.abc import Awaitable, Iterable
from typing import Any, TypeVar
from urllib.parse import urlparse

from textual import work
from textual.app import App, SuspendNotSupported, SystemCommand
from textual.binding import Binding
from textual.screen import Screen

from . import __version__, browser, images
from .api import LemmyClient, LemmyError, normalize_instance
from .config import Account, Config
from .images import ImageCache
from .screens.modals import ComposeModal, InputModal, MarkdownModal, PostFormModal
from .util import full_ref, host_of

JSON = dict[str, Any]
T = TypeVar("T")

HELP = """\
# ltui — keyboard reference

Actions always apply to the **focused** item (a post in a list, the post
on its own page, or a comment). Press **.** on any item for the full menu of
what you can do with it.

## Everywhere
| key | action |
|---|---|
| `/` | search |
| `g` | go to a community, user, post or URL |
| `i` | inbox (replies, mentions, private messages) |
| `C` | browse communities |
| `P` | your profile |
| `w` | write a private message |
| `A` | accounts (switch, add, log out) |
| `,` | settings |
| `H` | back to the home feed |
| `L` | modlog |
| `F` | moderation (reports, applications) |
| `?` | this help |
| `ctrl+p` | command palette (also: change theme) |
| `escape` / `q` | back |
| `ctrl+q` | quit |

## Lists
| key | action |
|---|---|
| `j` / `k`, arrows | move |
| `enter` | open |
| `u` / `d` | upvote / downvote (again to undo) |
| `s` | save |
| `r` | reply / comment |
| `o` | open the post's link in a browser |
| `b` | open in web browser |
| `y` | copy link |
| `c` / `a` / `p` | go to community / author / post |
| `e` / `D` | edit / delete your own |
| `!` | report |
| `m` | mark read / unread |
| `h` | hide post |
| `X` | cross-post |
| `f` | subscribe / unsubscribe (communities) |

## Home feed and community pages
| key | action |
|---|---|
| `l`, `1`–`4` | listing: subscribed, local, all, moderated |
| `t` | sort |
| `n` | new post |
| `R` | refresh |
| `v` | instance / community info |

## Post page
| key | action |
|---|---|
| `j` / `k` | next / previous comment |
| `J` / `K` | next / previous sibling |
| `P` | parent comment |
| `space` | collapse thread |
| `t` | comment sort |
| `r` | reply to the focused post or comment |
| `T` | show all comments (when viewing a single thread) |
| `I` | view the post's image full screen (also reveals NSFW images) |

## Writing
`ctrl+s` sends, `ctrl+o` toggles the preview, `ctrl+g` uploads an image,
`escape` cancels.
"""


class LemmyApp(App[None]):
    CSS_PATH = "ltui.tcss"
    TITLE = "ltui"
    ENABLE_COMMAND_PALETTE = True

    BINDINGS = [
        Binding("slash", "search", "Search", key_display="/"),
        Binding("i", "inbox", "Inbox"),
        Binding("g", "goto", "Go to"),
        Binding("C", "communities", "Communities", show=False),
        Binding("P", "profile", "Profile", show=False),
        Binding("w", "write_message", "Message", show=False),
        Binding("A", "accounts", "Accounts", show=False),
        Binding("comma", "settings", "Settings", show=False, key_display=","),
        Binding("H", "home", "Home", show=False),
        Binding("L", "modlog", "Modlog", show=False),
        Binding("F", "moderation", "Moderation", show=False),
        Binding("question_mark", "help", "Help", key_display="?"),
        Binding("ctrl+q", "quit", "Quit", show=False),
    ]

    def __init__(
        self,
        config: Config,
        target: str | None = None,
        instance: str | None = None,
        transport: Any = None,
        browser: str | None = None,
    ) -> None:
        super().__init__()
        self.config = config
        self.transport = transport  # an httpx transport, for tests
        self.images = ImageCache(transport)
        self.target = target
        self.instance_override = instance
        self.browser_override = browser  # --browser: this run only
        self.client: LemmyClient | None = None
        self.site: JSON = {}
        self.unread = 0
        self.reports = 0

    # ------------------------------------------------------------ lifecycle

    def on_mount(self) -> None:
        if self.config.theme in self.available_themes:
            self.theme = self.config.theme
        self.set_interval(90, self.refresh_unread)
        account = self.config.account
        if self.instance_override:
            instance = normalize_instance(self.instance_override)
            match = next(
                (a for a in self.config.accounts if normalize_instance(a.instance) == instance and a.token),
                None,
            )
            account = match or Account(instance)
        if account is None:
            from .screens.login import LoginScreen

            self.push_screen(LoginScreen())
        else:
            self.connect(account)

    def watch_theme(self, theme: str) -> None:
        if theme != self.config.theme:
            self.config.theme = theme
            self.config.save()

    async def on_unmount(self) -> None:
        if self.client is not None:
            await self.client.close()
        await self.images.aclose()

    @work(exclusive=True, group="connect")
    async def connect(self, account: Account, *, save: bool = False) -> None:
        """Switch to `account` (or anonymous browsing) and show its home feed."""
        from .screens.feed import FeedScreen
        from .screens.login import LoginScreen

        client = self.make_client(account.instance, account.token)
        self.notify(f"Connecting to {client.host}…", timeout=2)
        try:
            site = await client.get_site()
        except LemmyError as exc:
            await client.close()
            self.notify(f"Cannot reach {account.instance}: {exc}", severity="error", timeout=8)
            if not isinstance(self.screen, LoginScreen):
                self.push_screen(LoginScreen(account.instance, account.username or ""))
            return
        if account.token and not site.get("my_user"):
            await client.close()
            self.notify("Your session expired: please log in again", severity="warning")
            self.push_screen(LoginScreen(account.instance, account.username or ""))
            return

        if self.client is not None:
            await self.client.close()
        self.client = client
        self.site = site
        self.unread = 0
        self.reports = 0
        if save and account.token:
            self.config.upsert_account(account)
            self.config.save()
        self._update_subtitle()

        while len(self.screen_stack) > 1:
            await self.pop_screen()
        await self.push_screen(FeedScreen())
        self.refresh_unread()
        if self.target:
            target, self.target = self.target, None
            self.handle_link(target) if "://" in target else self.goto(target)

    def make_client(self, instance: str, token: str | None = None) -> LemmyClient:
        return LemmyClient(instance, token, transport=self.transport)

    # --------------------------------------------------------------- state

    @property
    def my_user(self) -> JSON | None:
        return self.site.get("my_user")

    @property
    def logged_in(self) -> bool:
        return bool(self.client and self.client.logged_in and self.my_user)

    @property
    def me(self) -> JSON | None:
        mu = self.my_user
        return mu["local_user_view"]["person"] if mu else None

    @property
    def me_id(self) -> int | None:
        me = self.me
        return me["id"] if me else None

    @property
    def local_user(self) -> JSON:
        mu = self.my_user
        return mu["local_user_view"]["local_user"] if mu else {}

    @property
    def is_admin(self) -> bool:
        return bool(self.local_user.get("admin"))

    @property
    def admin_ids(self) -> set[int]:
        return {a["person"]["id"] for a in self.site.get("admins", [])}

    def is_mod(self, community_id: int) -> bool:
        if self.is_admin:
            return True
        mu = self.my_user or {}
        return any(m["community"]["id"] == community_id for m in mu.get("moderates", []))

    @property
    def moderates_any(self) -> bool:
        return self.is_admin or bool((self.my_user or {}).get("moderates"))

    @property
    def local_site(self) -> JSON:
        return self.site.get("site_view", {}).get("local_site", {})

    @property
    def blur_nsfw(self) -> bool:
        """Keep NSFW images hidden until asked for (the web UI's blur setting)."""
        return bool(self.local_user.get("blur_nsfw", True))

    @property
    def downvotes_enabled(self) -> bool:
        return bool(self.local_site.get("enable_downvotes", True))

    @property
    def show_scores(self) -> bool:
        return bool(self.local_user.get("show_scores", True))

    def languages(self) -> list[tuple[int, str]]:
        allowed = set(self.site.get("discussion_languages") or [])
        langs = self.site.get("all_languages", [])
        return [(lang["id"], lang["name"]) for lang in langs if not allowed or lang["id"] in allowed]

    def is_subscribed(self, community_id: int) -> bool:
        return any(f["community"]["id"] == community_id for f in (self.my_user or {}).get("follows", []))

    # ---------------------------------------------------------------- links

    def open_url(self, url: str, *, new_tab: bool = True) -> None:
        """Open a web link in the terminal browser, if there is one, else the system's."""
        setting = self.browser_override or self.config.link_browser
        command = browser.browser_command(setting, url, images.support.protocol)
        if command is None or not self._run_in_terminal(command):
            self.open_external(url, new_tab=new_tab)

    def open_external(self, url: str, *, new_tab: bool = True) -> None:
        """Open a URL with the system's browser or viewer."""
        super().open_url(url, new_tab=new_tab)

    def _run_in_terminal(self, command: list[str]) -> bool:
        """Run a program full screen in ltui's terminal; False if it could not start.

        On Unix it runs behind a relay, so that ctrl+q closes any browser.
        """
        if browser.can_relay():
            path = shutil.which(command[0])
            if path is None:
                self.notify(f"Could not start {command[0]}: not found", severity="error")
                return False
            failure: OSError | None = None
            try:
                with self.suspend():
                    try:  # an exception here would leave the app suspended
                        browser.run_relayed(
                            path, command, clear_kitty_images=images.support.protocol == "kitty"
                        )
                    except OSError as exc:
                        failure = exc
            except SuspendNotSupported:
                return False
            if failure is not None:
                self.notify(f"Could not run {command[0]}: {failure.strerror or failure}", severity="error")
                return False
            return True
        error: OSError | None = None
        try:
            with self.suspend():
                try:
                    process = subprocess.Popen(command)
                except OSError as exc:
                    error = exc
                else:
                    # ctrl+c belongs to the browser now: don't let it kill ltui too.
                    try:
                        previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
                    except ValueError:  # not in the main thread
                        previous = None
                    try:
                        process.wait()
                    finally:
                        if previous is not None:
                            signal.signal(signal.SIGINT, previous)
        except SuspendNotSupported:
            return False
        if error is not None:
            self.notify(f"Could not start {command[0]}: {error.strerror or error}", severity="error")
            return False
        return True

    def web_url(self, path: str) -> str:
        assert self.client is not None
        return f"{self.client.instance}/{path.lstrip('/')}"

    def _update_subtitle(self) -> None:
        if not self.client:
            self.sub_title = ""
            return
        who = f"@{self.me['name']}" if self.me else "anonymous"
        parts = [f"{who} on {self.client.host}"]
        if self.unread:
            parts.append(f"✉ {self.unread} unread")
        if self.reports:
            parts.append(f"⚑ {self.reports} reports")
        self.sub_title = " · ".join(parts)

    # ---------------------------------------------------------------- calls

    async def api(self, awaitable: Awaitable[T], *, quiet: bool = False) -> T | None:
        """Await an API call, reporting errors as notifications."""
        try:
            return await awaitable
        except LemmyError as exc:
            if not quiet:
                self.notify(str(exc).capitalize(), title="Lemmy error", severity="error", timeout=6)
            return None

    def require_login(self) -> bool:
        if self.logged_in:
            return True
        self.notify("You need to log in for that (press A)", severity="warning")
        return False

    async def refresh_site(self) -> None:
        if self.client is None:
            return
        site = await self.api(self.client.get_site(), quiet=True)
        if site:
            self.site = site

    @work(exclusive=True, group="unread")
    async def refresh_unread(self) -> None:
        if not self.logged_in or self.client is None:
            return
        try:
            counts = await self.client.unread_count()
            self.unread = sum(counts.get(k, 0) for k in ("replies", "mentions", "private_messages"))
            if self.moderates_any:
                rc = await self.client.report_count()
                self.reports = sum(
                    rc.get(k) or 0 for k in ("post_reports", "comment_reports", "private_message_reports")
                )
        except LemmyError:
            return
        self._update_subtitle()

    # ----------------------------------------------------------- navigation

    def open_post(self, post_id: int, comment_id: int | None = None, pv: JSON | None = None) -> None:
        from .screens.post import PostScreen

        self.push_screen(PostScreen(post_id, comment_id=comment_id, pv=pv))

    def open_community(self, community: JSON | str | int) -> None:
        from .screens.community import CommunityScreen

        self.push_screen(CommunityScreen(community))

    def open_user(self, person: JSON | str | int) -> None:
        from .screens.user import UserScreen

        self.push_screen(UserScreen(person))

    def broadcast_post(self, pv: JSON, source: object = None) -> None:
        """Propagate an updated post view to every widget showing that post."""
        from .actions import PostActions

        post_id = pv["post"]["id"]
        for screen in self.screen_stack:
            for widget in screen.query("*"):
                if (
                    widget is not source
                    and isinstance(widget, PostActions)
                    and widget.pv["post"]["id"] == post_id
                ):
                    widget.pv = pv
                    widget.refresh_view()

    @work
    async def goto(self, ref: str) -> None:
        """Open a community (!name@host), a user (@name@host), a post id or a URL."""
        ref = ref.strip()
        if not ref:
            return
        if ref.startswith(("http://", "https://")):
            self.handle_link(ref)
        elif ref.isdigit():
            self.open_post(int(ref))
        elif ref.startswith("@") or ref.startswith("u/") or ref.startswith("/u/"):
            self.open_user(re.sub(r"^(/?u/|@)", "", ref))
        else:
            self.open_community(re.sub(r"^(/?[cm]/|!)", "", ref))

    def handle_link(self, href: str) -> None:
        """Open Lemmy links inside the app, everything else in a browser."""
        if self.client is None:
            self.open_url(href)
            return
        own = self.client.host
        parsed = urlparse(href)
        host = parsed.netloc or own
        path = parsed.path.rstrip("/")
        if href.startswith("!") or (href.startswith("@") and "@" in href[1:]):
            self.goto(href)
            return
        m = re.fullmatch(r"/(c|m|u)/([^/@]+)(?:@([^/]+))?", path)
        if m and (host == own or parsed.netloc):
            name = m.group(2)
            name_host = m.group(3) or host
            ref = name if name_host == own else f"{name}@{name_host}"
            if m.group(1) == "u":
                self.open_user(ref)
            else:
                self.open_community(ref)
            return
        m = re.fullmatch(r"/(post|comment)/(\d+)", path)
        if m:
            if host == own:
                if m.group(1) == "post":
                    self.open_post(int(m.group(2)))
                else:
                    self._open_comment(int(m.group(2)))
            else:
                self._resolve_and_open(href)
            return
        if href.startswith("/"):
            href = self.web_url(href)
        self.open_url(href)

    @work
    async def _open_comment(self, comment_id: int) -> None:
        assert self.client is not None
        res = await self.api(self.client.get_comment(comment_id))
        if res:
            self.open_post(res["comment_view"]["comment"]["post_id"], comment_id=comment_id)

    @work
    async def _resolve_and_open(self, url: str) -> None:
        """Fetch a remote object through our instance (federation lookup)."""
        assert self.client is not None
        self.notify("Resolving remote link…", timeout=2)
        try:
            res = await self.client.resolve_object(url)
        except LemmyError:
            self.notify("Could not resolve it on your instance; opening in a browser")
            self.open_url(url)
            return
        if res.get("post"):
            self.open_post(res["post"]["post"]["id"], pv=res["post"])
        elif res.get("comment"):
            c = res["comment"]["comment"]
            self.open_post(c["post_id"], comment_id=c["id"])
        elif res.get("community"):
            self.open_community(res["community"]["community"])
        elif res.get("person"):
            self.open_user(res["person"]["person"])
        else:
            self.open_url(url)

    async def resolve_community(self, ref: str | int) -> JSON | None:
        """Fetch a community by id or by name/name@host, federating it if needed."""
        assert self.client is not None
        if isinstance(ref, int):
            return await self.api(self.client.get_community(id=ref))
        ref = ref.lstrip("!")
        try:
            return await self.client.get_community(name=ref)
        except LemmyError as exc:
            if "@" in ref:
                try:
                    res = await self.client.resolve_object(f"!{ref}")
                    if res.get("community"):
                        cid = res["community"]["community"]["id"]
                        return await self.api(self.client.get_community(id=cid))
                except LemmyError:
                    pass
            self.notify(f"Community !{ref}: {exc}", severity="error")
            return None

    async def resolve_person(self, ref: str | int, **params: Any) -> JSON | None:
        assert self.client is not None
        if isinstance(ref, int):
            return await self.api(self.client.get_person(person_id=ref, **params))
        ref = ref.lstrip("@")
        try:
            return await self.client.get_person(username=ref, **params)
        except LemmyError as exc:
            if "@" in ref:
                try:
                    res = await self.client.resolve_object(f"@{ref}")
                    if res.get("person"):
                        pid = res["person"]["person"]["id"]
                        return await self.api(self.client.get_person(person_id=pid, **params))
                except LemmyError:
                    pass
            self.notify(f"User @{ref}: {exc}", severity="error")
            return None

    # -------------------------------------------------------------- dialogs

    async def upload_image_dialog(self) -> str | None:
        if not self.require_login():
            return None
        assert self.client is not None
        path = await self.push_screen_wait(
            InputModal("Image file to upload", placeholder="~/Pictures/cat.png")
        )
        if not path:
            return None
        self.notify("Uploading…", timeout=2)
        url = await self.api(self.client.upload_image(path))
        if url:
            self.notify("Image uploaded")
        return url

    async def send_message_dialog(self, person: JSON | None = None, context: str | None = None) -> None:
        if not self.require_login():
            return
        assert self.client is not None
        if person is None:
            ref = await self.push_screen_wait(
                InputModal("Send a message to", placeholder="user or user@instance")
            )
            if not ref:
                return
            res = await self.resolve_person(ref, limit=1)
            if not res:
                return
            person = res["person_view"]["person"]
        text = await self.push_screen_wait(
            ComposeModal(f"Private message to @{full_ref(person)}", context=context)
        )
        if text and await self.api(self.client.send_private_message(person["id"], text)):
            self.notify("Message sent")

    async def new_post_dialog(self, community: JSON | None = None) -> None:
        if not self.require_login():
            return
        form = await self.push_screen_wait(
            PostFormModal("New post", community=full_ref(community) if community else "")
        )
        if form:
            await self.submit_new_post(form)

    async def submit_new_post(self, form: JSON) -> None:
        assert self.client is not None
        cv = await self.resolve_community(form.pop("community"))
        if not cv:
            return
        res = await self.api(
            self.client.create_post(community_id=cv["community_view"]["community"]["id"], **form)
        )
        if res:
            self.notify("Post created")
            pv = res["post_view"]
            self.open_post(pv["post"]["id"], pv=pv)

    # -------------------------------------------------------------- actions

    def _needs_client(self) -> bool:
        return self.client is not None

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in {"search", "inbox", "goto", "communities", "profile", "home", "modlog", "write_message"}:
            return self._needs_client()
        if action == "moderation":
            return self.moderates_any
        return True

    def action_search(self) -> None:
        from .screens.search import SearchScreen

        self.push_screen(SearchScreen())

    def action_inbox(self) -> None:
        from .screens.inbox import InboxScreen

        if self.require_login():
            self.push_screen(InboxScreen())

    @work
    async def action_goto(self) -> None:
        ref = await self.push_screen_wait(
            InputModal(
                "Go to",
                placeholder="!community@host, @user@host, post id or URL",
            )
        )
        if ref:
            self.goto(ref)

    def action_communities(self) -> None:
        from .screens.communities import CommunitiesScreen

        self.push_screen(CommunitiesScreen())

    def action_profile(self) -> None:
        if self.require_login() and self.me:
            self.open_user(self.me)

    @work
    async def action_write_message(self) -> None:
        await self.send_message_dialog()

    def action_accounts(self) -> None:
        from .screens.accounts import AccountsScreen

        self.push_screen(AccountsScreen())

    def action_settings(self) -> None:
        from .screens.settings import SettingsScreen

        self.push_screen(SettingsScreen())

    async def action_home(self) -> None:
        while len(self.screen_stack) > 2:
            await self.pop_screen()

    def action_modlog(self) -> None:
        from .screens.modlog import ModlogScreen

        self.push_screen(ModlogScreen())

    def action_moderation(self) -> None:
        from .screens.moderation import ModerationScreen

        if self.moderates_any:
            self.push_screen(ModerationScreen())

    def action_help(self) -> None:
        self.push_screen(MarkdownModal(f"Help — ltui {__version__}", HELP))

    def get_system_commands(self, screen: Screen) -> Iterable[SystemCommand]:
        yield from super().get_system_commands(screen)
        if self.client is None:
            return
        yield SystemCommand("Home", "Back to the home feed", self.action_home)
        yield SystemCommand("Search", "Search posts, comments, communities and users", self.action_search)
        yield SystemCommand("Go to…", "Open a community, user, post or URL", self.action_goto)
        yield SystemCommand("Communities", "Browse and subscribe to communities", self.action_communities)
        yield SystemCommand("Accounts", "Switch account, log in, log out", self.action_accounts)
        yield SystemCommand("Settings", "Account and application settings", self.action_settings)
        yield SystemCommand("Modlog", "Moderation log of the instance", self.action_modlog)
        yield SystemCommand("Help", "Keyboard reference", self.action_help)
        if self.logged_in:
            yield SystemCommand("Inbox", "Replies, mentions and private messages", self.action_inbox)
            yield SystemCommand("Profile", "Your profile, saved and voted content", self.action_profile)
            yield SystemCommand("New post", "Submit a new post", self._new_post_command)
            yield SystemCommand("Send message", "Write a private message", self.action_write_message)
            if not self.local_site.get("community_creation_admin_only") or self.is_admin:
                yield SystemCommand(
                    "Create community", "Start a new community", self._create_community_command
                )
        if self.moderates_any:
            yield SystemCommand("Moderation", "Reports and registration applications", self.action_moderation)

    @work
    async def _new_post_command(self) -> None:
        await self.new_post_dialog()

    @work
    async def _create_community_command(self) -> None:
        from .screens.communities import create_community_dialog

        await create_community_dialog(self)


def instance_host(instance: str) -> str:
    return host_of(normalize_instance(instance))
