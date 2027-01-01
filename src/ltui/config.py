# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Persistent configuration: accounts and preferences."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from platformdirs import user_config_dir


def default_config_path() -> Path:
    env = os.environ.get("LTUI_CONFIG")
    if env:
        return Path(env).expanduser()
    return Path(user_config_dir("ltui", appauthor=False)) / "config.json"


@dataclass
class Account:
    instance: str
    username: str | None = None
    token: str | None = None

    @property
    def key(self) -> str:
        host = self.instance.split("://", 1)[-1]
        return f"{self.username}@{host}" if self.username else f"(anonymous)@{host}"


@dataclass
class Config:
    accounts: list[Account] = field(default_factory=list)
    active: int | None = None
    theme: str = "textual-dark"
    default_listing: str = "Local"
    default_sort: str = "Hot"
    comment_sort: str = "Hot"
    show_nsfw: bool = False
    mark_read_on_open: bool = True
    images: str = "auto"  # auto | always | off
    thumbnails: bool = True
    image_rows: int = 24
    link_browser: str = "auto"  # auto | system | a command (see browser.py)
    path: Path = field(default_factory=default_config_path, repr=False)

    # ---------------------------------------------------------------- I/O

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        path = path or default_config_path()
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            return cls(path=path)
        accounts = [Account(**a) for a in raw.pop("accounts", []) if isinstance(a, dict)]
        known = {f for f in cls.__dataclass_fields__ if f not in {"accounts", "path"}}
        cfg = cls(accounts=accounts, path=path, **{k: v for k, v in raw.items() if k in known})
        if cfg.active is not None and not 0 <= cfg.active < len(cfg.accounts):
            cfg.active = None
        return cfg

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(self)
        data.pop("path")
        tmp = self.path.with_suffix(".tmp")
        # The file holds login tokens: keep it private to the user.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, self.path)

    # ------------------------------------------------------------ accounts

    @property
    def account(self) -> Account | None:
        if self.active is None:
            return None
        return self.accounts[self.active]

    def upsert_account(self, account: Account) -> int:
        """Add or replace an account (same user on same instance); make it active."""
        for i, existing in enumerate(self.accounts):
            if existing.key == account.key:
                self.accounts[i] = account
                self.active = i
                return i
        self.accounts.append(account)
        self.active = len(self.accounts) - 1
        return self.active

    def remove_account(self, index: int) -> None:
        del self.accounts[index]
        if self.active == index:
            self.active = 0 if self.accounts else None
        elif self.active is not None and self.active > index:
            self.active -= 1
