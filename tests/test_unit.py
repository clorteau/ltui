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
