# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Actions on posts and comments, shared by every widget that shows one.

A widget mixing in ``PostActions`` keeps the post view in ``self.pv`` and
re-renders in ``refresh_view()``; ``CommentActions`` does the same with
``self.cv``.  ``actions()`` lists what the current user may do with the
item and ``run_action(id)`` performs one, so screens, lists and menus can
all drive items the same way.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from .screens.modals import Action, ComposeModal, ConfirmModal, InputModal, PostFormModal
from .util import full_ref, post_link

if TYPE_CHECKING:
    from .app import LemmyApp

JSON = dict[str, Any]


class _Base:
    app: LemmyApp

    def refresh_view(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def actions(self) -> list[Action]:  # pragma: no cover - overridden
        return []

    async def run_action(self, action_id: str) -> None:
        handler = getattr(self, f"do_{action_id}", None)
        if handler is not None:
            await handler()

    async def _confirm(self, question: str, yes: str = "Yes") -> bool:
        return bool(await self.app.push_screen_wait(ConfirmModal(question, yes)))

    async def _ask(self, title: str, value: str = "", allow_empty: bool = False) -> str | None:
        return await self.app.push_screen_wait(InputModal(title, value, allow_empty=allow_empty))

    async def _ban_dialog(self, person: JSON, community: JSON | None) -> None:
        """Ban (or unban) a person from a community, or from the site if community is None."""
        app = self.app
        where = f"!{full_ref(community)}" if community else "this instance"
        if community:
            banned = bool(getattr(self, "creator_banned_from_community", lambda: False)())
        else:
            banned = bool(person.get("banned"))
        if banned:
            if not await self._confirm(f"Unban {full_ref(person)} from {where}?", "Unban"):
                return
            reason = await self._ask("Reason (optional)", allow_empty=True)
            if reason is None:
                return
            args: JSON = dict(ban=False, reason=reason or None)
        else:
            reason = await self._ask(f"Ban {full_ref(person)} from {where} — reason")
            if reason is None:
                return
            days = await self._ask("Duration in days (empty = permanent)", allow_empty=True)
            if days is None:
                return
            expires = None
            if days.strip():
                try:
                    expires = int(time.time() + float(days) * 86400)
                except ValueError:
                    app.notify("Invalid number of days", severity="error")
                    return
            remove = await self._confirm("Also remove their content?", "Remove content")
            args = dict(ban=True, reason=reason, expires=expires, remove_data=remove)
        if community:
            res = await app.api(app.client.ban_from_community(community["id"], person["id"], **args))
        else:
            res = await app.api(app.client.ban_person(person["id"], **args))
        if res is not None:
            app.notify("Banned" if args["ban"] else "Unbanned")

    async def _block_person(self, person: JSON) -> None:
        app = self.app
        if not app.require_login():
            return
        if await self._confirm(f"Block {full_ref(person)}? You will no longer see their content.", "Block"):
            if await app.api(app.client.block_person(person["id"], True)) is not None:
                app.notify(f"Blocked {full_ref(person)}")
                await app.refresh_site()

    async def _block_community(self, community: JSON) -> None:
        app = self.app
        if not app.require_login():
            return
        if await self._confirm(f"Block !{full_ref(community)}?", "Block"):
            if await app.api(app.client.block_community(community["id"], True)) is not None:
                app.notify(f"Blocked !{full_ref(community)}")
                await app.refresh_site()


class PostActions(_Base):
    pv: JSON

    # ------------------------------------------------------------- helpers

    @property
    def post(self) -> JSON:
        return self.pv["post"]

    def _set_view(self, data: JSON | None) -> None:
        if data and "post_view" in data:
            self.pv = data["post_view"]
            self._updated()

    def _updated(self) -> None:
        """Re-render, and update every other widget showing this post."""
        self.refresh_view()
        self.app.broadcast_post(self.pv, source=self)

    def creator_banned_from_community(self) -> bool:
        return bool(self.pv.get("creator_banned_from_community"))

    def actions(self) -> list[Action]:
        app = self.app
        post = self.post
        mine = app.me_id is not None and app.me_id == post["creator_id"]
        acts = [
            Action("open", "Open comments", "enter"),
        ]
        if post_link(post):
            acts.append(Action("link", "Open link in browser", "o"))
        acts += [
            Action("browser", "Open post in web browser", "b"),
            Action("copy", "Copy link to post", "y"),
            Action("community", f"Go to !{full_ref(self.pv['community'])}", "c"),
            Action("author", f"Go to @{full_ref(self.pv['creator'])}", "a"),
        ]
        if app.logged_in:
            vote = self.pv.get("my_vote") or 0
            acts += [
                Action("upvote", "Remove upvote" if vote == 1 else "Upvote", "u"),
            ]
            if app.downvotes_enabled:
                acts.append(Action("downvote", "Remove downvote" if vote == -1 else "Downvote", "d"))
            acts += [
                Action("save", "Unsave" if self.pv.get("saved") else "Save", "s"),
                Action("reply", "Comment", "r"),
                Action("read", "Mark unread" if self.pv.get("read") else "Mark read", "m"),
                Action("hide", "Unhide" if self.pv.get("hidden") else "Hide", "h"),
                Action("crosspost", "Cross-post", "X"),
            ]
            if mine:
                acts += [
                    Action("edit", "Edit", "e"),
                    Action("delete", "Restore" if post.get("deleted") else "Delete", "D"),
                ]
            else:
                acts += [
                    Action("report", "Report", "!"),
                    Action("message", "Message author"),
                    Action("block_user", "Block author"),
                ]
            acts.append(Action("block_community", "Block community"))
            if app.is_mod(post["community_id"]):
                acts += [
                    Action("lock", "Unlock" if post.get("locked") else "Lock"),
                    Action(
                        "feature",
                        "Unpin from community" if post.get("featured_community") else "Pin in community",
                    ),
                    Action("remove", "Restore (mod)" if post.get("removed") else "Remove (mod)"),
                ]
                if not mine:
                    acts.append(
                        Action(
                            "ban",
                            "Unban from community"
                            if self.creator_banned_from_community()
                            else "Ban from community",
                        )
                    )
            if app.is_admin:
                acts.append(
                    Action(
                        "feature_local",
                        "Unpin from instance" if post.get("featured_local") else "Pin on instance",
                    )
                )
                if not mine:
                    acts.append(
                        Action(
                            "ban_site",
                            "Unban from site" if self.pv["creator"].get("banned") else "Ban from site",
                        )
                    )
        return acts

    # ------------------------------------------------------------- actions

    async def do_open(self) -> None:
        self.app.open_post(self.post["id"], pv=self.pv)

    async def do_link(self) -> None:
        url = post_link(self.post)
        if url:
            self.app.open_url(url)
            if self.app.logged_in and self.app.config.mark_read_on_open and not self.pv.get("read"):
                await self.do_read()

    async def do_browser(self) -> None:
        self.app.open_url(self.app.web_url(f"post/{self.post['id']}"))

    async def do_copy(self) -> None:
        self.app.copy_to_clipboard(self.post["ap_id"])
        self.app.notify("Link copied to clipboard")

    async def do_community(self) -> None:
        self.app.open_community(self.pv["community"])

    async def do_author(self) -> None:
        self.app.open_user(self.pv["creator"])

    async def _vote(self, direction: int) -> None:
        app = self.app
        if not app.require_login():
            return
        current = self.pv.get("my_vote") or 0
        score = 0 if current == direction else direction
        self._set_view(await app.api(app.client.like_post(self.post["id"], score)))

    async def do_upvote(self) -> None:
        await self._vote(1)

    async def do_downvote(self) -> None:
        if not self.app.downvotes_enabled:
            self.app.notify("Downvotes are disabled on this instance", severity="warning")
            return
        await self._vote(-1)

    async def do_save(self) -> None:
        app = self.app
        if app.require_login():
            save = not self.pv.get("saved")
            self._set_view(await app.api(app.client.save_post(self.post["id"], save)))
            app.notify("Saved" if save else "Unsaved")

    async def do_read(self) -> None:
        app = self.app
        if app.require_login():
            read = not self.pv.get("read")
            if await app.api(app.client.mark_post_read(self.post["id"], read)) is not None:
                self.pv["read"] = read
                self._updated()

    async def do_hide(self) -> None:
        app = self.app
        if app.require_login():
            hide = not self.pv.get("hidden")
            if await app.api(app.client.hide_post(self.post["id"], hide)) is not None:
                self.pv["hidden"] = hide
                self._updated()
                app.notify("Post hidden" if hide else "Post unhidden")

    async def do_reply(self) -> None:
        app = self.app
        if not app.require_login():
            return
        if self.post.get("locked") and not app.is_mod(self.post["community_id"]):
            app.notify("This post is locked", severity="warning")
            return
        text = await app.push_screen_wait(
            ComposeModal(
                f"Comment on: {self.post['name']}",
                context=self.post.get("body") or post_link(self.post),
            )
        )
        if text:
            res = await app.api(app.client.create_comment(self.post["id"], text))
            if res:
                app.notify("Comment posted")
                self.on_comment_created(res["comment_view"])

    def on_comment_created(self, cv: JSON) -> None:
        """Hook for screens that want to show the new comment immediately."""
        self.pv.setdefault("counts", {})["comments"] = self.pv["counts"].get("comments", 0) + 1
        self._updated()

    async def do_edit(self) -> None:
        app = self.app
        post = self.post
        form = await app.push_screen_wait(
            PostFormModal(
                "Edit post",
                community=full_ref(self.pv["community"]),
                title=post["name"],
                url=post_link(post) or "",
                body=post.get("body") or "",
                nsfw=post.get("nsfw", False),
                alt_text=post.get("alt_text") or "",
                language_id=post.get("language_id"),
                community_editable=False,
            )
        )
        if form:
            form.pop("community", None)
            self._set_view(await app.api(app.client.edit_post(post_id=post["id"], **form)))

    async def do_delete(self) -> None:
        app = self.app
        deleted = not self.post.get("deleted")
        if deleted and not await self._confirm("Delete this post?", "Delete"):
            return
        self._set_view(await app.api(app.client.delete_post(self.post["id"], deleted)))

    async def do_report(self) -> None:
        reason = await self._ask("Report post — reason")
        if reason and await self.app.api(self.app.client.report_post(self.post["id"], reason)):
            self.app.notify("Report sent")

    async def do_crosspost(self) -> None:
        app = self.app
        if not app.require_login():
            return
        post = self.post
        body = f"cross-posted from: {post['ap_id']}"
        if post.get("body"):
            quoted = "\n".join(f"> {line}" for line in post["body"].splitlines())
            body += f"\n\n{quoted}"
        form = await app.push_screen_wait(
            PostFormModal(
                "Cross-post",
                title=post["name"],
                url=post_link(post) or "",
                body=body,
                nsfw=post.get("nsfw", False),
                language_id=post.get("language_id"),
            )
        )
        if form:
            await app.submit_new_post(form)

    async def do_message(self) -> None:
        await self.app.send_message_dialog(self.pv["creator"])

    async def do_block_user(self) -> None:
        await self._block_person(self.pv["creator"])

    async def do_block_community(self) -> None:
        await self._block_community(self.pv["community"])

    async def do_lock(self) -> None:
        app = self.app
        self._set_view(await app.api(app.client.lock_post(self.post["id"], not self.post.get("locked"))))

    async def do_feature(self) -> None:
        app = self.app
        featured = not self.post.get("featured_community")
        self._set_view(await app.api(app.client.feature_post(self.post["id"], featured, "Community")))

    async def do_feature_local(self) -> None:
        app = self.app
        featured = not self.post.get("featured_local")
        self._set_view(await app.api(app.client.feature_post(self.post["id"], featured, "Local")))

    async def do_remove(self) -> None:
        app = self.app
        removed = not self.post.get("removed")
        reason = await self._ask("Reason (optional)", allow_empty=True)
        if reason is not None:
            self._set_view(await app.api(app.client.remove_post(self.post["id"], removed, reason or None)))

    async def do_ban(self) -> None:
        await self._ban_dialog(self.pv["creator"], self.pv["community"])

    async def do_ban_site(self) -> None:
        await self._ban_dialog(self.pv["creator"], None)


class CommentActions(_Base):
    cv: JSON

    @property
    def comment(self) -> JSON:
        return self.cv["comment"]

    def _set_view(self, data: JSON | None) -> None:
        if data and "comment_view" in data:
            new = data["comment_view"]
            self.cv = new
            self.refresh_view()

    def creator_banned_from_community(self) -> bool:
        return bool(self.cv.get("creator_banned_from_community"))

    def actions(self) -> list[Action]:
        app = self.app
        c = self.comment
        mine = app.me_id is not None and app.me_id == c["creator_id"]
        acts = [Action("context", "View in context", "enter")]
        if app.logged_in:
            vote = self.cv.get("my_vote") or 0
            acts.append(Action("upvote", "Remove upvote" if vote == 1 else "Upvote", "u"))
            if app.downvotes_enabled:
                acts.append(Action("downvote", "Remove downvote" if vote == -1 else "Downvote", "d"))
            acts += [
                Action("reply", "Reply", "r"),
                Action("save", "Unsave" if self.cv.get("saved") else "Save", "s"),
            ]
            if mine:
                acts += [
                    Action("edit", "Edit", "e"),
                    Action("delete", "Restore" if c.get("deleted") else "Delete", "D"),
                ]
        acts += [
            Action("author", f"Go to @{full_ref(self.cv['creator'])}", "a"),
            Action("post", "Go to post", "p"),
            Action("browser", "Open in web browser", "b"),
            Action("copy", "Copy link", "y"),
            Action("source", "View source"),
        ]
        if app.logged_in and not mine:
            acts += [
                Action("report", "Report", "!"),
                Action("message", "Message author"),
                Action("block_user", "Block author"),
            ]
        if app.logged_in and app.is_mod(self.cv["community"]["id"]):
            acts.append(Action("remove", "Restore (mod)" if c.get("removed") else "Remove (mod)"))
            if mine:
                acts.append(
                    Action("distinguish", "Undistinguish" if c.get("distinguished") else "Distinguish")
                )
            else:
                acts.append(
                    Action(
                        "ban",
                        "Unban from community"
                        if self.creator_banned_from_community()
                        else "Ban from community",
                    )
                )
        if app.is_admin and not mine:
            acts.append(
                Action("ban_site", "Unban from site" if self.cv["creator"].get("banned") else "Ban from site")
            )
        return acts

    async def do_context(self) -> None:
        self.app.open_post(self.comment["post_id"], comment_id=self.comment["id"])

    async def do_post(self) -> None:
        self.app.open_post(self.comment["post_id"])

    async def do_author(self) -> None:
        self.app.open_user(self.cv["creator"])

    async def do_browser(self) -> None:
        self.app.open_url(self.app.web_url(f"comment/{self.comment['id']}"))

    async def do_copy(self) -> None:
        self.app.copy_to_clipboard(self.comment["ap_id"])
        self.app.notify("Link copied to clipboard")

    async def do_source(self) -> None:
        from .screens.modals import MarkdownModal

        await self.app.push_screen_wait(
            MarkdownModal("Comment source", f"```markdown\n{self.comment['content']}\n```")
        )

    async def _vote(self, direction: int) -> None:
        app = self.app
        if not app.require_login():
            return
        current = self.cv.get("my_vote") or 0
        score = 0 if current == direction else direction
        self._set_view(await app.api(app.client.like_comment(self.comment["id"], score)))

    async def do_upvote(self) -> None:
        await self._vote(1)

    async def do_downvote(self) -> None:
        if not self.app.downvotes_enabled:
            self.app.notify("Downvotes are disabled on this instance", severity="warning")
            return
        await self._vote(-1)

    async def do_save(self) -> None:
        app = self.app
        if app.require_login():
            save = not self.cv.get("saved")
            self._set_view(await app.api(app.client.save_comment(self.comment["id"], save)))
            app.notify("Saved" if save else "Unsaved")

    async def do_reply(self) -> None:
        app = self.app
        if not app.require_login():
            return
        if self.cv["post"].get("locked") and not app.is_mod(self.cv["community"]["id"]):
            app.notify("This post is locked", severity="warning")
            return
        text = await app.push_screen_wait(
            ComposeModal(
                f"Reply to @{full_ref(self.cv['creator'])}",
                context=self.comment["content"],
            )
        )
        if text:
            res = await app.api(
                app.client.create_comment(self.comment["post_id"], text, parent_id=self.comment["id"])
            )
            if res:
                app.notify("Reply posted")
                self.on_reply_created(res["comment_view"])

    def on_reply_created(self, cv: JSON) -> None:
        """Hook: the comment tree inserts the new reply below this comment."""

    async def do_edit(self) -> None:
        app = self.app
        text = await app.push_screen_wait(ComposeModal("Edit comment", self.comment["content"]))
        if text:
            self._set_view(await app.api(app.client.edit_comment(self.comment["id"], text)))

    async def do_delete(self) -> None:
        app = self.app
        deleted = not self.comment.get("deleted")
        if deleted and not await self._confirm("Delete this comment?", "Delete"):
            return
        self._set_view(await app.api(app.client.delete_comment(self.comment["id"], deleted)))

    async def do_report(self) -> None:
        reason = await self._ask("Report comment — reason")
        if reason and await self.app.api(self.app.client.report_comment(self.comment["id"], reason)):
            self.app.notify("Report sent")

    async def do_message(self) -> None:
        await self.app.send_message_dialog(self.cv["creator"])

    async def do_block_user(self) -> None:
        await self._block_person(self.cv["creator"])

    async def do_remove(self) -> None:
        app = self.app
        removed = not self.comment.get("removed")
        reason = await self._ask("Reason (optional)", allow_empty=True)
        if reason is not None:
            self._set_view(
                await app.api(app.client.remove_comment(self.comment["id"], removed, reason or None))
            )

    async def do_distinguish(self) -> None:
        app = self.app
        self._set_view(
            await app.api(
                app.client.distinguish_comment(self.comment["id"], not self.comment.get("distinguished"))
            )
        )

    async def do_ban(self) -> None:
        await self._ban_dialog(self.cv["creator"], self.cv["community"])

    async def do_ban_site(self) -> None:
        await self._ban_dialog(self.cv["creator"], None)
