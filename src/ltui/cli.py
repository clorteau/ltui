# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Command-line entry point."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import __version__
from .config import Config, default_config_path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="ltui",
        description="A terminal client for Lemmy.",
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="open this on start: a Lemmy URL, !community@instance, @user@instance or a post id",
    )
    parser.add_argument(
        "-i",
        "--instance",
        help="instance to use (your saved account there, or anonymous browsing)",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        help=f"configuration file (default: {default_config_path()})",
    )
    parser.add_argument(
        "--images",
        choices=["auto", "always", "off"],
        help="inline images: auto (kitty/sixel terminals), always (also half-blocks), off",
    )
    parser.add_argument(
        "--browser",
        metavar="COMMAND",
        help="how to open web links for this run: auto (a terminal browser if one is installed), "
        "system, or a command such as 'w3m' or 'lynx {url}'",
    )
    parser.add_argument("-V", "--version", action="version", version=f"ltui {__version__}")
    args = parser.parse_args(argv)

    from .app import LemmyApp

    config = Config.load(args.config)
    # Must run before Textual starts: it queries the terminal for graphics support.
    from .images import init_images

    init_images(args.images or config.images)
    LemmyApp(config, target=args.target, instance=args.instance, browser=args.browser).run()


if __name__ == "__main__":
    main()
