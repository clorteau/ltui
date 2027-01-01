# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Drive the whole application against the fake server."""

from __future__ import annotations

import pytest

from ltui.app import LemmyApp
from ltui.config import Account, Config
from ltui.screens.feed import FeedScreen
from ltui.screens.inbox import InboxScreen
from ltui.screens.login import LoginScreen
from ltui.screens.modals import ComposeModal, MenuModal
from ltui.screens.post import PostHeader, PostScreen
from ltui.widgets.comments import CommentWidget
from ltui.widgets.items import InboxCommentItem, PostItem
from ltui.widgets.paged import PagedList

from .fake_lemmy import HOST, FakeLemmy


async def wait_for(pilot, cond, tries: int = 100) -> None:
    for _ in range(tries):
        await pilot.pause(0.02)
        if cond():
            return
    raise AssertionError("condition never became true")


def make_app(tmp_path, server: FakeLemmy, logged_in: bool = True) -> LemmyApp:
    cfg = Config(path=tmp_path / "config.json")
    if logged_in:
        cfg.upsert_account(Account(HOST, "me", "TOKEN"))
    return LemmyApp(cfg, transport=server.transport)


def feed_items(app) -> list[PostItem]:
    return list(app.screen.query(PostItem))


@pytest.fixture
def server():
    return FakeLemmy()


async def test_feed_vote_and_save(tmp_path, server):
    app = make_app(tmp_path, server)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: isinstance(app.screen, FeedScreen) and len(feed_items(app)) == 3)
        assert server.calls("post/list")[0]["type_"] == "Subscribed"
        await wait_for(pilot, lambda: "✉ 3 unread" in app.sub_title)

        await pilot.press("u")
        await wait_for(pilot, lambda: server.calls("post/like"))
        assert server.calls("post/like")[-1] == {"post_id": 100, "score": 1}
        await wait_for(pilot, lambda: feed_items(app)[0].pv["my_vote"] == 1)

        await pilot.press("u")  # pressing again removes the vote
        await wait_for(pilot, lambda: len(server.calls("post/like")) == 2)
        assert server.calls("post/like")[-1]["score"] == 0

        await pilot.press("d")
        await wait_for(pilot, lambda: len(server.calls("post/like")) == 3)
        assert server.calls("post/like")[-1]["score"] == -1

        await pilot.press("s")
        await wait_for(pilot, lambda: server.calls("post/save"))
        assert server.calls("post/save")[-1] == {"post_id": 100, "save": True}


async def test_open_post_reply_to_comment(tmp_path, server):
    app = make_app(tmp_path, server)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        await pilot.press("enter")
        await wait_for(
            pilot, lambda: isinstance(app.screen, PostScreen) and len(app.screen.query(CommentWidget)) == 3
        )
        widgets = list(app.screen.query(CommentWidget))
        assert [w.comment_id for w in widgets] == [1000, 1001, 1002]
        assert [w.depth for w in widgets] == [0, 1, 0]

        # Collapse the first thread: its reply disappears.
        await pilot.press("j")
        assert isinstance(app.focused, CommentWidget) and app.focused.comment_id == 1000
        await pilot.press("space")
        await pilot.pause()
        assert not widgets[1].display
        await pilot.press("j")  # skips the hidden reply
        assert app.focused.comment_id == 1002
        await pilot.press("k", "space")
        assert widgets[1].display

        # Reply to the first comment.
        await pilot.press("r")
        await wait_for(pilot, lambda: isinstance(app.screen, ComposeModal))
        await pilot.press(*"Nice!")
        await pilot.press("ctrl+s")
        await wait_for(pilot, lambda: any(b.get("parent_id") == 1000 for b in server.calls("comment")))
        await wait_for(pilot, lambda: len(app.screen.query(CommentWidget)) == 4)
        order = [w.comment_id for w in app.screen.query(CommentWidget)]
        new_id = server.comments[-1]["comment"]["id"]
        assert order == [1000, 1001, new_id, 1002]

        # Back on the post, vote on it; the feed item gets updated too.
        await pilot.press("ctrl+home")
        assert isinstance(app.focused, PostHeader)
        await pilot.press("u")
        await wait_for(pilot, lambda: server.calls("post/like"))
        await pilot.press("escape")
        await wait_for(pilot, lambda: isinstance(app.screen, FeedScreen))
        assert feed_items(app)[0].pv["my_vote"] == 1


async def test_action_menu_and_new_post(tmp_path, server):
    app = make_app(tmp_path, server)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        await pilot.press("end")
        await pilot.pause()
        await pilot.press("full_stop")
        await wait_for(pilot, lambda: isinstance(app.screen, MenuModal))
        ids = [a.id for a in app.screen.actions]
        assert "edit" in ids and "delete" in ids  # my own post
        assert "report" not in ids
        await pilot.press("escape")

        await pilot.press("n")
        await wait_for(pilot, lambda: type(app.screen).__name__ == "PostFormModal")
        await pilot.press(*"linux", "tab", *"Hello world")
        await pilot.press("ctrl+s")
        await wait_for(pilot, lambda: server.calls("post") and any("name" in b for b in server.calls("post")))
        created = [b for b in server.calls("post") if "name" in b][-1]
        assert created["name"] == "Hello world" and created["community_id"] == 10
        await wait_for(pilot, lambda: isinstance(app.screen, PostScreen))


async def test_inbox_marks_read(tmp_path, server):
    app = make_app(tmp_path, server)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        await pilot.press("i")
        await wait_for(pilot, lambda: isinstance(app.screen, InboxScreen))
        lst = app.screen.query_one("#list-replies", PagedList)
        await wait_for(pilot, lambda: len(lst.query(InboxCommentItem)) == 1)
        await pilot.press("m")
        await wait_for(pilot, lambda: server.calls("comment/mark_as_read"))
        assert server.calls("comment/mark_as_read")[-1] == {"comment_reply_id": 7, "read": True}


async def test_login_flow(tmp_path):
    server = FakeLemmy(logged_in=False)
    app = make_app(tmp_path, server, logged_in=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: isinstance(app.screen, LoginScreen))
        await pilot.press(*"lemmy.test", "enter", *"me", "enter", *"wrongpass", "enter")
        await wait_for(pilot, lambda: server.calls("user/login"))
        assert isinstance(app.screen, LoginScreen)

        app.screen.query_one("#password").value = "hunter22"
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(app.screen, FeedScreen))
        assert app.logged_in
        assert app.config.account.token == "TOKEN"
        assert Config.load(app.config.path).account.username == "me"


async def test_anonymous_cannot_vote(tmp_path):
    server = FakeLemmy(logged_in=False)
    cfg = Config(path=tmp_path / "c.json")
    app = LemmyApp(cfg, instance="lemmy.test", transport=server.transport)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        assert server.calls("post/list")[0]["type_"] == "Local"
        await pilot.press("u")
        await pilot.pause()
        assert not server.calls("post/like")


async def test_links_open_in_app(tmp_path, server):
    app = make_app(tmp_path, server)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        app.handle_link(f"{HOST}/c/linux")
        await wait_for(pilot, lambda: type(app.screen).__name__ == "CommunityScreen")
        await wait_for(pilot, lambda: len(app.screen.query(PostItem)) == 3)
        app.handle_link("/u/alice")
        await wait_for(pilot, lambda: type(app.screen).__name__ == "UserScreen")
        await wait_for(pilot, lambda: server.calls("user"))
        assert server.calls("user")[0]["username"] == "alice"


async def test_escape_discards_draft(tmp_path, server):
    app = make_app(tmp_path, server)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        await pilot.press("r")
        await wait_for(pilot, lambda: isinstance(app.screen, ComposeModal))
        await pilot.press(*"draft", "escape")
        await wait_for(pilot, lambda: type(app.screen).__name__ == "ConfirmModal")
        await pilot.press("y")
        await wait_for(pilot, lambda: isinstance(app.screen, FeedScreen))
        assert not server.calls("comment")


async def test_closing_screen_mid_load_does_not_crash():
    """Leaving a list while its page is loading used to raise NoScreen."""
    import asyncio

    from textual.app import App
    from textual.screen import Screen

    async def slow(page):
        await asyncio.sleep(1)
        return []

    class ListScreen(Screen):
        def compose(self):
            yield PagedList(slow)

        def on_mount(self):
            self.query_one(PagedList).load_more()

    class Host(App):
        def on_mount(self):
            self.push_screen(ListScreen())

    app = Host()
    async with app.run_test() as pilot:
        await wait_for(pilot, lambda: app.screen.query(PagedList) and app.screen.query_one(PagedList).loading)
        app.pop_screen()
        await pilot.pause(0.2)
    assert app.return_code in (None, 0)


async def test_links_open_in_terminal_browser(tmp_path, server, monkeypatch):
    app = make_app(tmp_path, server)
    app.config.link_browser = "w3m"
    ran, external = [], []
    monkeypatch.setattr(app, "_run_in_terminal", lambda command: ran.append(command) or True)
    monkeypatch.setattr(app, "open_external", lambda url, new_tab=True: external.append(url))
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        app.open_url("https://example.com/article")
        assert ran == [["w3m", "https://example.com/article"]] and not external
        app.open_url("mailto:someone@example.com")  # not for a web browser
        assert external == ["mailto:someone@example.com"]
        app.config.link_browser = "system"
        app.open_url("https://example.com/other")
        assert external[-1] == "https://example.com/other" and len(ran) == 1


async def test_terminal_browser_falls_back_when_it_cannot_run(tmp_path, server, monkeypatch):
    app = make_app(tmp_path, server)
    app.config.link_browser = "/nonexistent/browser"
    external = []
    monkeypatch.setattr(app, "open_external", lambda url, new_tab=True: external.append(url))
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        app.open_url("https://example.com/")  # the test driver can't suspend
        assert external == ["https://example.com/"]
