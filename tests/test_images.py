# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Inline images, with the half-block renderer forced on."""

from __future__ import annotations

import asyncio

import pytest
from textual_image.widget import HalfcellImage

from ltui import images
from ltui.images import ImageCache, ImageModal, ImageSupport, RemoteImage
from ltui.screens.post import PostHeader, PostScreen
from ltui.widgets.comments import CommentWidget
from ltui.widgets.items import PostItem

from .fake_lemmy import ME, FakeLemmy, post_view
from .test_app import feed_items, make_app, wait_for

CAT = "https://img.test/cat.png"


@pytest.fixture
def images_on():
    old = images.support
    images.set_support(ImageSupport(True, "halfcell", HalfcellImage))
    yield
    images.set_support(old)


def loaded(widget: RemoteImage) -> bool:
    return bool(widget.query(HalfcellImage))


def test_url_helpers():
    assert images.is_image_url("https://x.test/a/b.JPG")
    assert not images.is_image_url("https://x.test/article")
    proxied = "https://l.test/api/v3/image_proxy?url=https%3A%2F%2Fx.test%2Fa.webp"
    assert images.is_image_url(proxied)
    assert (
        images.post_image({"url": "https://x.test/page", "url_content_type": "image/png"})
        == "https://x.test/page"
    )
    assert images.post_image({"url": "https://x.test/page", "thumbnail_url": CAT}) == CAT
    assert images.post_image({"url": None}) is None
    md = 'hi ![cat](https://a.test/c.png) and ![x](<https://b.test/d.gif> "t") ![cat](https://a.test/c.png)'
    assert images.markdown_images(md) == ["https://a.test/c.png", "https://b.test/d.gif"]
    assert images.sized_url("https://l.test/pictrs/image/a.png", 256).endswith("?thumbnail=256&format=jpg")
    assert images.sized_url(CAT, 256) == CAT


def test_fit(monkeypatch):
    monkeypatch.setattr(images, "cell_size", lambda: (10, 20))
    assert images.fit((200, 100), 100, 100) == (20, 5)  # never upscaled
    assert images.fit((2000, 1000), 50, 100) == (50, 12)  # limited by width
    assert images.fit((1000, 4000), 100, 10) == (5, 10)  # limited by height


async def test_cache_shares_downloads_and_rejects_non_images():
    server = FakeLemmy()
    cache = ImageCache(server.transport)
    a, b = await asyncio.gather(cache.get(CAT), cache.get(CAT))
    assert a is b and a.size == (200, 100)
    assert len(server.image_requests) == 1
    assert await cache.get("https://img.test/readme.txt") is None
    # Images may live anywhere: the Lemmy token must never be sent along.
    assert "authorization" not in server.image_requests[0].headers
    await cache.aclose()


async def test_cache_survives_cancelled_waiter():
    server = FakeLemmy()
    cache = ImageCache(server.transport)
    first = asyncio.ensure_future(cache.get(CAT))
    await asyncio.sleep(0)
    first.cancel()
    assert (await cache.get(CAT)) is not None
    await cache.aclose()


async def test_images_in_feed_post_and_comments(tmp_path, images_on):
    server = FakeLemmy()
    pv = server.posts[0]
    pv["post"].update(url=CAT, url_content_type="image/png", thumbnail_url=CAT)
    pv["post"]["body"] = "Look: ![second](https://img.test/second.png)"
    server.comments[0]["comment"]["content"] = "reply with ![pic](https://img.test/reply.png)"
    app = make_app(tmp_path, server)
    async with app.run_test(size=(120, 50)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        thumbs = list(feed_items(app)[0].query(RemoteImage))
        assert len(thumbs) == 1 and not feed_items(app)[1].query(RemoteImage)
        await wait_for(pilot, lambda: loaded(thumbs[0]))

        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(app.screen, PostScreen) and app.screen.query(CommentWidget))
        header = app.screen.query_one(PostHeader)
        urls = [w.url for w in header.query(RemoteImage)]
        assert urls == [CAT, "https://img.test/second.png"]
        await wait_for(pilot, lambda: all(loaded(w) for w in header.query(RemoteImage)))
        comment = app.screen.query(CommentWidget).first()
        await wait_for(pilot, lambda: comment.query(RemoteImage) and loaded(comment.query_one(RemoteImage)))

        # Collapsing a comment hides its images.
        await pilot.press("j", "space")
        await wait_for(pilot, lambda: not comment.query(RemoteImage))

        await pilot.press("ctrl+home", "I")
        await wait_for(pilot, lambda: isinstance(app.screen, ImageModal))
        await wait_for(pilot, lambda: loaded(app.screen.query_one(RemoteImage)))
        await pilot.press("escape")
        await wait_for(pilot, lambda: isinstance(app.screen, PostScreen))


async def test_nsfw_images_hidden_until_asked(tmp_path, images_on):
    server = FakeLemmy()
    nsfw = post_view(200, "Spicy", ME, url=CAT, url_content_type="image/png", thumbnail_url=CAT, nsfw=True)
    server.posts.insert(0, nsfw)
    app = make_app(tmp_path, server)
    async with app.run_test(size=(120, 50)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 4)
        assert not feed_items(app)[0].query(RemoteImage)  # no NSFW thumbnail
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(app.screen, PostScreen) and app.screen.query(PostHeader))
        header = app.screen.query_one(PostHeader)
        assert header.query(".image-hidden") and not header.query(RemoteImage)
        await pilot.press("I")
        await wait_for(pilot, lambda: header.query(RemoteImage))
        await wait_for(pilot, lambda: loaded(header.query_one(RemoteImage)))


async def test_thumbnails_can_be_turned_off(tmp_path, images_on):
    server = FakeLemmy()
    server.posts[0]["post"]["thumbnail_url"] = CAT
    app = make_app(tmp_path, server)
    app.config.thumbnails = False
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: len(feed_items(app)) == 3)
        assert not any(item.query(RemoteImage) for item in app.screen.query(PostItem))
