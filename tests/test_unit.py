# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

import os
import stat
from datetime import UTC, datetime

import httpx
import pytest

from ltui.api import LemmyClient, LemmyError, normalize_instance
from ltui.config import Account, Config
from ltui.util import actor_ref, fmt_num, prepare_markdown, time_ago, unproxy
from ltui.widgets.comments import CommentTree


def test_normalize_instance():
    assert normalize_instance("lemmy.ml") == "https://lemmy.ml"
    assert normalize_instance(" https://lemmy.ml/ ") == "https://lemmy.ml"
    assert normalize_instance("http://localhost:8536") == "http://localhost:8536"
    with pytest.raises(ValueError):
        normalize_instance("  ")


def test_time_ago():
    now = datetime(2026, 1, 2, tzinfo=UTC)
    assert time_ago("2026-01-01T00:00:00Z", now) == "1d"
    assert time_ago("2026-01-01T23:59:30", now) == "now"
    assert time_ago("2025-01-01T00:00:00.123456Z", now) == "1y"
    assert time_ago(None, now) == "?"


def test_fmt_num():
    assert fmt_num(999) == "999"
    assert fmt_num(1234) == "1.2k"
    assert fmt_num(45_000) == "45k"
    assert fmt_num(2_500_000) == "2.5M"


def test_refs():
    local = {"name": "linux", "local": True, "actor_id": "https://a.test/c/linux"}
    remote = {"name": "linux", "local": False, "actor_id": "https://b.test/c/linux"}
    assert actor_ref(local) == "linux"
    assert actor_ref(remote) == "linux@b.test"


def test_unproxy():
    url = "https://lemmy.ml/api/v3/image_proxy?url=https%3A%2F%2Fx.test%2Fa.png"
    assert unproxy(url) == "https://x.test/a.png"
    assert unproxy("https://x.test/b") == "https://x.test/b"


def test_spoiler_markdown():
    text = "before\n::: spoiler Ending\nHe dies.\n:::\nafter"
    out = prepare_markdown(text)
    assert "**▸ Ending**" in out
    assert "> He dies." in out
    assert ":::" not in out


def test_config_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    cfg = Config(path=path)
    cfg.upsert_account(Account("https://a.test", "me", "tok"))
    cfg.upsert_account(Account("https://b.test", "me", "tok2"))
    cfg.upsert_account(Account("https://a.test", "me", "tok3"))  # replaces the first
    cfg.save()
    if os.name == "posix":  # Windows has no Unix modes; the profile dir is per-user
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    loaded = Config.load(path)
    assert [a.token for a in loaded.accounts] == ["tok3", "tok2"]
    assert loaded.active == 0
    loaded.remove_account(0)
    assert loaded.active == 0 and loaded.account.instance == "https://b.test"


async def test_client_errors_and_params():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        if request.url.path.endswith("/post"):
            return httpx.Response(400, json={"error": "couldnt_find_post"})
        return httpx.Response(200, json={"posts": []})

    client = LemmyClient("lemmy.test", "TOK", transport=httpx.MockTransport(handler))
    await client.get_posts(saved_only=True, community_id=None, page=2)
    assert "saved_only=true" in seen["url"] and "community_id" not in seen["url"]
    assert seen["auth"] == "Bearer TOK"
    with pytest.raises(LemmyError) as err:
        await client.get_post(1)
    assert err.value.message == "couldnt_find_post"
    assert str(err.value) == "couldnt find post"
    await client.close()


def test_comment_order():
    def cv(cid, path):
        return {"comment": {"id": cid, "path": path}}

    comments = [cv(1, "0.1"), cv(2, "0.2"), cv(3, "0.1.3"), cv(4, "0.1.3.4"), cv(5, "0.9.5")]
    ordered = [c["comment"]["id"] for c in CommentTree.order(comments)]
    # Depth-first, server order kept among siblings, orphans become roots.
    assert ordered == [1, 3, 4, 2, 5]


def test_browser_command(monkeypatch):
    from ltui import browser

    installed = {"w3m", "lynx"}
    monkeypatch.setattr(
        browser.shutil, "which", lambda name: f"/usr/bin/{name}" if name in installed else None
    )
    url = "https://example.com/a?b=c"
    # auto: the first known browser, with its image options for this terminal
    assert browser.browser_command("auto", url, "kitty") == [
        "w3m", "-o", "auto_image=TRUE", "-o", "inline_img_protocol=4", url,
    ]  # fmt: skip
    assert browser.browser_command("auto", url, "none") == ["w3m", url]
    # sixel needs img2sixel
    assert browser.browser_command("auto", url, "sixel") == ["w3m", url]
    installed.add("img2sixel")
    assert browser.browser_command("w3m", url, "sixel")[-2] == "inline_img_protocol=1"
    # commands, with or without {url}; options given by hand are kept as they are
    assert browser.browser_command("lynx -accept_all_cookies", url) == ["lynx", "-accept_all_cookies", url]
    assert browser.browser_command("my-browser --open {url} --new", url) == [
        "my-browser",
        "--open",
        url,
        "--new",
    ]
    assert browser.browser_command("system", url) is None
    installed.clear()
    assert browser.browser_command("auto", url) is None  # nothing installed: system browser


def test_browser_only_gets_web_urls():
    from ltui import browser

    # Links come from other people's posts: nothing that a browser could take as an option.
    for url in ["--renderer-cmd-prefix=sh", "-o x", "file:///etc/passwd", "javascript:alert(1)", "https://"]:
        assert browser.browser_command("w3m", url) is None, url
    assert browser.browser_command("w3m", "http://example.com") == ["w3m", "http://example.com"]


FAKE_BROWSER = r"""
import os, signal, tty
signal.signal(signal.SIGTERM, signal.SIG_IGN)  # make the relay insist
tty.setraw(0)
os.write(1, b"READY\r\n")
while True:
    os.write(1, b"GOT:" + os.read(0, 100) + b"\r\n")
"""


@pytest.mark.skipif(os.name != "posix", reason="the relay needs a Unix pseudo-terminal")
def test_relay_passes_keys_and_ctrl_q_closes():
    import pty
    import select
    import sys
    import time

    relay = (
        "import sys; from ltui.browser import run_relayed; "
        f"print('CLOSED', run_relayed(sys.executable, [sys.executable, '-c', {FAKE_BROWSER!r}]))"
    )
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(sys.executable, [sys.executable, "-c", relay])
    out = b""

    def expect(marker: bytes) -> None:
        nonlocal out
        deadline = time.monotonic() + 20
        while marker not in out:
            assert time.monotonic() < deadline, f"no {marker!r} in {out!r}"
            if select.select([fd], [], [], 0.2)[0]:
                try:
                    out += os.read(fd, 4096)
                except OSError:
                    break

    expect(b"READY")
    os.write(fd, b"q")  # an ordinary key: the browser gets it
    expect(b"GOT:q")
    os.write(fd, b"\x11")  # ctrl+q: closes the browser, even one ignoring SIGTERM
    expect(b"CLOSED True")
    os.waitpid(pid, 0)
    os.close(fd)
