# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Async client for the Lemmy HTTP API (v3, Lemmy 0.19.x)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from . import __version__

JSON = dict[str, Any]

LISTING_TYPES = ["Subscribed", "Local", "All", "ModeratorView"]
POST_SORTS = [
    "Active",
    "Hot",
    "New",
    "Old",
    "Scaled",
    "Controversial",
    "MostComments",
    "NewComments",
    "TopHour",
    "TopSixHour",
    "TopTwelveHour",
    "TopDay",
    "TopWeek",
    "TopMonth",
    "TopThreeMonths",
    "TopSixMonths",
    "TopNineMonths",
    "TopYear",
    "TopAll",
]
COMMENT_SORTS = ["Hot", "Top", "New", "Old", "Controversial"]
SEARCH_TYPES = ["All", "Posts", "Comments", "Communities", "Users", "Url"]


class LemmyError(Exception):
    """An error returned by the Lemmy server (or a transport failure)."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status

    def __str__(self) -> str:
        return self.message.replace("_", " ")


def normalize_instance(instance: str) -> str:
    """Turn 'lemmy.ml', 'https://lemmy.ml/' etc. into 'https://lemmy.ml'."""
    instance = instance.strip().rstrip("/")
    if not instance:
        raise ValueError("empty instance")
    if "://" not in instance:
        instance = "https://" + instance
    return instance


def _clean(params: JSON) -> JSON:
    """Drop None values; booleans become lowercase strings for GET queries."""
    out: JSON = {}
    for key, value in params.items():
        if value is None:
            continue
        out[key] = value
    return out


def _query(params: JSON) -> JSON:
    out: JSON = {}
    for key, value in _clean(params).items():
        out[key] = ("true" if value else "false") if isinstance(value, bool) else value
    return out


class LemmyClient:
    """Thin async wrapper around the Lemmy v3 REST API."""

    def __init__(
        self,
        instance: str,
        token: str | None = None,
        *,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.instance = normalize_instance(instance)
        self.token = token
        self._http = httpx.AsyncClient(
            base_url=self.instance,
            timeout=timeout,
            headers={"User-Agent": f"ltui/{__version__}"},
            follow_redirects=True,
            transport=transport,
        )

    # ------------------------------------------------------------------ core

    @property
    def host(self) -> str:
        return httpx.URL(self.instance).host

    @property
    def logged_in(self) -> bool:
        return bool(self.token)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def close(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, params: JSON | None = None) -> JSON:
        url = f"/api/v3/{path.lstrip('/')}"
        try:
            if method == "GET":
                response = await self._http.get(url, params=_query(params or {}), headers=self._headers())
            else:
                response = await self._http.request(
                    method, url, json=_clean(params or {}), headers=self._headers()
                )
        except httpx.HTTPError as exc:
            raise LemmyError(f"network error: {exc}") from exc
        return self._decode(response)

    @staticmethod
    def _decode(response: httpx.Response) -> JSON:
        try:
            data = response.json()
        except ValueError:
            data = None
        if response.is_error:
            if isinstance(data, dict) and "error" in data:
                raise LemmyError(str(data["error"]), response.status_code)
            raise LemmyError(
                f"HTTP {response.status_code}: {response.reason_phrase}",
                response.status_code,
            )
        if not isinstance(data, dict):
            raise LemmyError("unexpected response from server", response.status_code)
        return data

    async def get(self, path: str, **params: Any) -> JSON:
        return await self._request("GET", path, params)

    async def post(self, path: str, **params: Any) -> JSON:
        return await self._request("POST", path, params)

    async def put(self, path: str, **params: Any) -> JSON:
        return await self._request("PUT", path, params)

    # ------------------------------------------------------------ site/auth

    async def get_site(self) -> JSON:
        return await self.get("site")

    async def login(self, username: str, password: str, totp: str | None = None) -> JSON:
        data = await self.post(
            "user/login",
            username_or_email=username,
            password=password,
            totp_2fa_token=totp or None,
        )
        if data.get("jwt"):
            self.token = data["jwt"]
        return data

    async def logout(self) -> None:
        if self.token:
            try:
                await self.post("user/logout")
            except LemmyError:
                pass
        self.token = None

    async def get_captcha(self) -> JSON:
        return await self.get("user/get_captcha")

    async def register(self, **form: Any) -> JSON:
        data = await self.post("user/register", **form)
        if data.get("jwt"):
            self.token = data["jwt"]
        return data

    async def save_user_settings(self, **settings: Any) -> JSON:
        return await self.put("user/save_user_settings", **settings)

    async def change_password(self, old: str, new: str, verify: str) -> JSON:
        data = await self.put(
            "user/change_password",
            old_password=old,
            new_password=new,
            new_password_verify=verify,
        )
        if data.get("jwt"):
            self.token = data["jwt"]
        return data

    async def resolve_object(self, q: str) -> JSON:
        return await self.get("resolve_object", q=q)

    async def search(self, q: str, **params: Any) -> JSON:
        return await self.get("search", q=q, **params)

    async def get_modlog(self, **params: Any) -> JSON:
        return await self.get("modlog", **params)

    async def upload_image(self, path: str | Path) -> str:
        """Upload an image to the instance's pict-rs and return its URL."""
        path = Path(path).expanduser()
        try:
            with path.open("rb") as fh:
                response = await self._http.post(
                    "/pictrs/image",
                    files={"images[]": (path.name, fh)},
                    headers=self._headers(),
                    cookies={"jwt": self.token} if self.token else None,
                )
        except OSError as exc:
            raise LemmyError(f"cannot read {path}: {exc.strerror}") from exc
        except httpx.HTTPError as exc:
            raise LemmyError(f"network error: {exc}") from exc
        data = self._decode(response)
        files = data.get("files") or []
        if data.get("msg") != "ok" or not files:
            raise LemmyError(f"upload failed: {data.get('msg', 'unknown error')}")
        return f"{self.instance}/pictrs/image/{files[0]['file']}"

    # ----------------------------------------------------------------- posts

    async def get_posts(self, **params: Any) -> JSON:
        return await self.get("post/list", **params)

    async def get_post(self, post_id: int) -> JSON:
        return await self.get("post", id=post_id)

    async def create_post(self, **params: Any) -> JSON:
        return await self.post("post", **params)

    async def edit_post(self, **params: Any) -> JSON:
        return await self.put("post", **params)

    async def delete_post(self, post_id: int, deleted: bool) -> JSON:
        return await self.post("post/delete", post_id=post_id, deleted=deleted)

    async def like_post(self, post_id: int, score: int) -> JSON:
        return await self.post("post/like", post_id=post_id, score=score)

    async def save_post(self, post_id: int, save: bool) -> JSON:
        return await self.put("post/save", post_id=post_id, save=save)

    async def mark_post_read(self, post_id: int, read: bool = True) -> JSON:
        return await self.post("post/mark_as_read", post_ids=[post_id], read=read)

    async def hide_post(self, post_id: int, hide: bool = True) -> JSON:
        return await self.post("post/hide", post_ids=[post_id], hide=hide)

    async def report_post(self, post_id: int, reason: str) -> JSON:
        return await self.post("post/report", post_id=post_id, reason=reason)

    async def lock_post(self, post_id: int, locked: bool) -> JSON:
        return await self.post("post/lock", post_id=post_id, locked=locked)

    async def feature_post(self, post_id: int, featured: bool, feature_type: str) -> JSON:
        return await self.post("post/feature", post_id=post_id, featured=featured, feature_type=feature_type)

    async def remove_post(self, post_id: int, removed: bool, reason: str | None) -> JSON:
        return await self.post("post/remove", post_id=post_id, removed=removed, reason=reason)

    async def get_site_metadata(self, url: str) -> JSON:
        return await self.get("post/site_metadata", url=url)

    # -------------------------------------------------------------- comments

    async def get_comments(self, **params: Any) -> JSON:
        return await self.get("comment/list", **params)

    async def get_comment(self, comment_id: int) -> JSON:
        return await self.get("comment", id=comment_id)

    async def create_comment(self, post_id: int, content: str, parent_id: int | None = None) -> JSON:
        return await self.post("comment", post_id=post_id, content=content, parent_id=parent_id)

    async def edit_comment(self, comment_id: int, content: str) -> JSON:
        return await self.put("comment", comment_id=comment_id, content=content)

    async def delete_comment(self, comment_id: int, deleted: bool) -> JSON:
        return await self.post("comment/delete", comment_id=comment_id, deleted=deleted)

    async def like_comment(self, comment_id: int, score: int) -> JSON:
        return await self.post("comment/like", comment_id=comment_id, score=score)

    async def save_comment(self, comment_id: int, save: bool) -> JSON:
        return await self.put("comment/save", comment_id=comment_id, save=save)

    async def report_comment(self, comment_id: int, reason: str) -> JSON:
        return await self.post("comment/report", comment_id=comment_id, reason=reason)

    async def remove_comment(self, comment_id: int, removed: bool, reason: str | None) -> JSON:
        return await self.post("comment/remove", comment_id=comment_id, removed=removed, reason=reason)

    async def distinguish_comment(self, comment_id: int, distinguished: bool) -> JSON:
        return await self.post("comment/distinguish", comment_id=comment_id, distinguished=distinguished)

    # ----------------------------------------------------------- communities

    async def get_community(self, *, id: int | None = None, name: str | None = None) -> JSON:
        return await self.get("community", id=id, name=name)

    async def list_communities(self, **params: Any) -> JSON:
        return await self.get("community/list", **params)

    async def follow_community(self, community_id: int, follow: bool) -> JSON:
        return await self.post("community/follow", community_id=community_id, follow=follow)

    async def block_community(self, community_id: int, block: bool) -> JSON:
        return await self.post("community/block", community_id=community_id, block=block)

    async def create_community(self, **params: Any) -> JSON:
        return await self.post("community", **params)

    async def edit_community(self, **params: Any) -> JSON:
        return await self.put("community", **params)

    async def ban_from_community(
        self,
        community_id: int,
        person_id: int,
        ban: bool,
        reason: str | None = None,
        remove_data: bool = False,
        expires: int | None = None,
    ) -> JSON:
        return await self.post(
            "community/ban_user",
            community_id=community_id,
            person_id=person_id,
            ban=ban,
            reason=reason,
            remove_data=remove_data,
            expires=expires,
        )

    async def add_mod(self, community_id: int, person_id: int, added: bool) -> JSON:
        return await self.post("community/mod", community_id=community_id, person_id=person_id, added=added)

    # ----------------------------------------------------------------- users

    async def get_person(self, **params: Any) -> JSON:
        return await self.get("user", **params)

    async def block_person(self, person_id: int, block: bool) -> JSON:
        return await self.post("user/block", person_id=person_id, block=block)

    async def ban_person(
        self,
        person_id: int,
        ban: bool,
        reason: str | None = None,
        remove_data: bool = False,
        expires: int | None = None,
    ) -> JSON:
        return await self.post(
            "user/ban",
            person_id=person_id,
            ban=ban,
            reason=reason,
            remove_data=remove_data,
            expires=expires,
        )

    async def block_instance(self, instance_id: int, block: bool) -> JSON:
        return await self.post("site/block", instance_id=instance_id, block=block)

    async def generate_totp_secret(self) -> JSON:
        return await self.post("user/totp/generate")

    async def update_totp(self, totp_token: str, enabled: bool) -> JSON:
        return await self.post("user/totp/update", totp_token=totp_token, enabled=enabled)

    async def export_settings(self) -> JSON:
        return await self.get("user/export_settings")

    async def import_settings(self, data: JSON) -> JSON:
        return await self.post("user/import_settings", **data)

    async def delete_account(self, password: str, delete_content: bool) -> JSON:
        return await self.post("user/delete_account", password=password, delete_content=delete_content)

    async def report_count(self, community_id: int | None = None) -> JSON:
        return await self.get("user/report_count", community_id=community_id)

    async def list_post_reports(self, **params: Any) -> JSON:
        return await self.get("post/report/list", **params)

    async def list_comment_reports(self, **params: Any) -> JSON:
        return await self.get("comment/report/list", **params)

    async def list_pm_reports(self, **params: Any) -> JSON:
        return await self.get("private_message/report/list", **params)

    async def resolve_post_report(self, report_id: int, resolved: bool) -> JSON:
        return await self.put("post/report/resolve", report_id=report_id, resolved=resolved)

    async def resolve_comment_report(self, report_id: int, resolved: bool) -> JSON:
        return await self.put("comment/report/resolve", report_id=report_id, resolved=resolved)

    async def resolve_pm_report(self, report_id: int, resolved: bool) -> JSON:
        return await self.put("private_message/report/resolve", report_id=report_id, resolved=resolved)

    async def list_applications(self, **params: Any) -> JSON:
        return await self.get("admin/registration_application/list", **params)

    async def approve_application(
        self, application_id: int, approve: bool, deny_reason: str | None = None
    ) -> JSON:
        return await self.put(
            "admin/registration_application/approve",
            id=application_id,
            approve=approve,
            deny_reason=deny_reason,
        )

    async def unread_count(self) -> JSON:
        return await self.get("user/unread_count")

    async def get_replies(self, **params: Any) -> JSON:
        return await self.get("user/replies", **params)

    async def get_mentions(self, **params: Any) -> JSON:
        return await self.get("user/mention", **params)

    async def mark_all_read(self) -> JSON:
        return await self.post("user/mark_all_as_read")

    async def mark_reply_read(self, comment_reply_id: int, read: bool = True) -> JSON:
        return await self.post("comment/mark_as_read", comment_reply_id=comment_reply_id, read=read)

    async def mark_mention_read(self, person_mention_id: int, read: bool = True) -> JSON:
        return await self.post("user/mention/mark_as_read", person_mention_id=person_mention_id, read=read)

    # ------------------------------------------------------ private messages

    async def get_private_messages(self, **params: Any) -> JSON:
        return await self.get("private_message/list", **params)

    async def send_private_message(self, recipient_id: int, content: str) -> JSON:
        return await self.post("private_message", recipient_id=recipient_id, content=content)

    async def mark_private_message_read(self, private_message_id: int, read: bool = True) -> JSON:
        return await self.post(
            "private_message/mark_as_read", private_message_id=private_message_id, read=read
        )

    async def delete_private_message(self, private_message_id: int, deleted: bool = True) -> JSON:
        return await self.post(
            "private_message/delete", private_message_id=private_message_id, deleted=deleted
        )

    async def report_private_message(self, private_message_id: int, reason: str) -> JSON:
        return await self.post("private_message/report", private_message_id=private_message_id, reason=reason)
