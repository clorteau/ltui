# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""A tiny in-memory imitation of the Lemmy v3 API, for tests."""

from __future__ import annotations

import copy
import json
from typing import Any

import httpx

JSON = dict[str, Any]


def _png() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (200, 100), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


PNG = _png()
NOW = "2026-12-17T10:00:00Z"
HOST = "https://lemmy.test"


def person(pid: int, name: str, local: bool = True) -> JSON:
    host = "lemmy.test" if local else "remote.test"
    return {
        "id": pid,
        "name": name,
        "display_name": None,
        "local": local,
        "actor_id": f"https://{host}/u/{name}",
        "published": NOW,
        "banned": False,
        "bot_account": False,
        "deleted": False,
    }


def community(cid: int, name: str) -> JSON:
    return {
        "id": cid,
        "name": name,
        "title": name.title(),
        "local": True,
        "actor_id": f"{HOST}/c/{name}",
        "published": NOW,
        "nsfw": False,
        "description": "A test community",
        "instance_id": 1,
    }


ME = person(1, "me")
ALICE = person(2, "alice")
BOB = person(3, "bob", local=False)
LINUX = community(10, "linux")


def post_view(pid: int, title: str, creator: JSON, comments: int = 0, **post: Any) -> JSON:
    return {
        "post": {
            "id": pid,
            "name": title,
            "creator_id": creator["id"],
            "community_id": LINUX["id"],
            "published": NOW,
            "ap_id": f"{HOST}/post/{pid}",
            "local": True,
            "body": "Post **body**",
            "url": None,
            "nsfw": False,
            "locked": False,
            "deleted": False,
            "removed": False,
            "featured_local": False,
            "featured_community": False,
            **post,
        },
        "creator": creator,
        "community": LINUX,
        "counts": {"score": 5, "upvotes": 5, "downvotes": 0, "comments": comments},
        "my_vote": 0,
        "saved": False,
        "read": False,
        "subscribed": "Subscribed",
    }


def comment_view(cid: int, path: str, creator: JSON, content: str, post: JSON, children: int = 0) -> JSON:
    return {
        "comment": {
            "id": cid,
            "creator_id": creator["id"],
            "post_id": post["post"]["id"],
            "content": content,
            "path": path,
            "published": NOW,
            "ap_id": f"{HOST}/comment/{cid}",
            "deleted": False,
            "removed": False,
            "distinguished": False,
        },
        "creator": creator,
        "post": post["post"],
        "community": LINUX,
        "counts": {"score": 1, "upvotes": 1, "downvotes": 0, "child_count": children},
        "my_vote": 0,
        "saved": False,
    }


class FakeLemmy:
    def __init__(self, logged_in: bool = True) -> None:
        self.requests: list[tuple[str, str, JSON]] = []
        self.image_requests: list[httpx.Request] = []
        self.logged_in = logged_in
        self.posts = [
            post_view(100, "First post", ALICE, comments=3),
            post_view(101, "Second post", BOB, url="https://example.com/article"),
            post_view(102, "My own post", ME),
        ]
        p = self.posts[0]
        self.comments = [
            comment_view(1000, "0.1000", ALICE, "Top comment", p, children=1),
            comment_view(1001, "0.1000.1001", BOB, "A reply", p),
            comment_view(1002, "0.1002", ME, "Another top comment", p),
        ]
        self.next_id = 5000

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def calls(self, path: str) -> list[JSON]:
        return [body for _, p, body in self.requests if p == path]

    def site(self) -> JSON:
        data: JSON = {
            "site_view": {
                "site": {"id": 1, "name": "Test Lemmy", "sidebar": "Rules", "actor_id": HOST},
                "local_site": {
                    "enable_downvotes": True,
                    "registration_mode": "Open",
                    "default_post_listing_type": "Local",
                    "default_sort_type": "Active",
                },
                "counts": {"users": 3, "posts": 3, "comments": 3, "communities": 1},
            },
            "admins": [],
            "version": "0.19.9",
            "all_languages": [{"id": 0, "code": "und", "name": "Undetermined"}],
            "discussion_languages": [],
            "taglines": [],
        }
        if self.logged_in:
            data["my_user"] = {
                "local_user_view": {
                    "person": ME,
                    "local_user": {
                        "admin": False,
                        "show_scores": True,
                        "default_listing_type": "Subscribed",
                        "default_sort_type": "Hot",
                    },
                },
                "follows": [{"community": LINUX, "follower": ME}],
                "moderates": [],
                "community_blocks": [],
                "person_blocks": [],
                "instance_blocks": [],
            }
        return data

    def _post(self, pid: int) -> JSON:
        return next(p for p in self.posts if p["post"]["id"] == pid)

    def _comment(self, cid: int) -> JSON:
        return next(c for c in self.comments if c["comment"]["id"] == cid)

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "img.test":
            self.image_requests.append(request)
            if request.url.path.endswith(".txt"):
                return httpx.Response(200, text="not an image", headers={"content-type": "text/plain"})
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        path = request.url.path.removeprefix("/api/v3/")
        if request.method == "GET":
            body: JSON = dict(request.url.params)
        elif request.headers.get("content-type", "").startswith("application/json"):
            body = json.loads(request.content or b"{}")
        else:
            body = {}
        self.requests.append((request.method, path, body))
        try:
            data = self.route(request.method, path, body)
        except LookupError as exc:
            return httpx.Response(404, json={"error": str(exc) or "not_found"})
        if isinstance(data, httpx.Response):
            return data
        return httpx.Response(200, json=copy.deepcopy(data))

    def route(self, method: str, path: str, b: JSON) -> JSON | httpx.Response:
        if path == "site":
            return self.site()
        if path == "user/login":
            if b.get("password") != "hunter22":
                return httpx.Response(400, json={"error": "incorrect_login"})
            self.logged_in = True
            return {"jwt": "TOKEN"}
        if path == "user/unread_count":
            return {"replies": 1, "mentions": 0, "private_messages": 2}
        if path == "post/list":
            page = int(b.get("page", 1))
            return {"posts": self.posts if page == 1 else []}
        if path == "post" and method == "GET":
            return {
                "post_view": self._post(int(b["id"])),
                "community_view": {"community": LINUX},
                "moderators": [],
                "cross_posts": [],
            }
        if path == "post/like":
            pv = self._post(b["post_id"])
            old = pv["my_vote"] or 0
            pv["my_vote"] = b["score"]
            pv["counts"]["score"] += b["score"] - old
            return {"post_view": pv}
        if path == "post/save":
            pv = self._post(b["post_id"])
            pv["saved"] = b["save"]
            return {"post_view": pv}
        if path == "post" and method == "POST":
            pv = post_view(self.next_id, b["name"], ME)
            self.next_id += 1
            self.posts.insert(0, pv)
            return {"post_view": pv}
        if path == "comment/list":
            return {
                "comments": [c for c in self.comments if c["post"]["id"] == int(b["post_id"])]
                if "post_id" in b
                else self.comments
            }
        if path == "comment" and method == "POST":
            post = self._post(b["post_id"])
            parent = self._comment(b["parent_id"]) if b.get("parent_id") else None
            cid = self.next_id
            self.next_id += 1
            path_ = f"{parent['comment']['path']}.{cid}" if parent else f"0.{cid}"
            cv = comment_view(cid, path_, ME, b["content"], post)
            self.comments.append(cv)
            return {"comment_view": cv}
        if path == "comment/like":
            cv = self._comment(b["comment_id"])
            cv["my_vote"] = b["score"]
            return {"comment_view": cv}
        if path == "community":
            return {
                "community_view": {
                    "community": LINUX,
                    "subscribed": "Subscribed",
                    "blocked": False,
                    "counts": {"subscribers": 42, "posts": 3, "comments": 3},
                },
                "moderators": [{"community": LINUX, "moderator": ALICE}],
            }
        if path == "community/follow":
            return {
                "community_view": {
                    "community": LINUX,
                    "subscribed": "Subscribed" if b["follow"] else "NotSubscribed",
                    "blocked": False,
                    "counts": {},
                }
            }
        if path == "user/replies":
            reply = copy.deepcopy(self.comments[1])
            reply["comment_reply"] = {"id": 7, "read": False}
            return {"replies": [reply] if int(b.get("page", 1)) == 1 else []}
        if path in ("user/mention", "private_message/list"):
            key = "mentions" if path == "user/mention" else "private_messages"
            return {key: []}
        if path == "comment/mark_as_read":
            return {"comment_reply_view": {}}
        if path == "user":
            return {
                "person_view": {"person": ALICE, "counts": {"post_count": 1, "comment_count": 1}},
                "posts": [self.posts[0]] if int(b.get("page", 1)) == 1 else [],
                "comments": [self.comments[0]] if int(b.get("page", 1)) == 1 else [],
                "moderates": [],
            }
        if path == "search":
            return {"posts": self.posts[:1], "comments": [], "communities": [], "users": []}
        raise LookupError(f"unhandled {method} {path}")
