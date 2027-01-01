# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Open web links in a terminal browser, in ltui's own terminal.

The `link_browser` setting is "auto" (the first known terminal browser
found, else the system browser), "system", or a command such as
"w3m -o auto_image=TRUE" or "lynx {url}" (the URL is appended when the
command has no {url}).
"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import sys
import time
from urllib.parse import urlparse

# Tried in this order by "auto": the first two can show images.
KNOWN = ("carbonyl", "w3m", "elinks", "lynx", "links")

# w3m's inline_img_protocol numbers.
_W3M_PROTOCOLS = {"kitty": "4", "sixel": "1"}


def is_web_url(url: str) -> bool:
    """Only http(s) URLs go to a terminal browser.

    This also keeps a link from passing itself off as a command-line option:
    a URL that starts with http can't start with a dash.
    """
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def image_flags(name: str, protocol: str) -> list[str]:
    """Options that turn on inline images for a known browser, if it needs any."""
    if name == "w3m":
        proto = _W3M_PROTOCOLS.get(protocol)
        if proto == "1" and not shutil.which("img2sixel"):
            proto = None  # w3m draws sixel through libsixel's img2sixel
        if proto:
            return ["-o", "auto_image=TRUE", "-o", f"inline_img_protocol={proto}"]
    return []


def find_browser() -> str | None:
    """The first known terminal browser on PATH."""
    return next((name for name in KNOWN if shutil.which(name)), None)


def browser_command(setting: str, url: str, image_protocol: str = "none") -> list[str] | None:
    """The command that opens url, or None for the system browser."""
    setting = (setting or "auto").strip()
    if setting == "system" or not is_web_url(url):
        return None
    if setting == "auto":
        name = find_browser()
        if name is None:
            return None
        args = [name]
    else:
        args = shlex.split(setting, posix=os.name != "nt")
        if not args:
            return None
    if any("{url}" in a for a in args):
        return [a.replace("{url}", url) for a in args]
    if len(args) == 1:  # a bare browser name: add its image options
        args += image_flags(os.path.basename(args[0]).removesuffix(".exe"), image_protocol)
    return [*args, url]


# ---------------------------------------------------------------- relay

# ctrl+q, as a plain control byte or in the kitty keyboard protocol (which a
# browser may turn on): it closes the browser, whichever one it is.
CLOSE_KEYS = (b"\x11", b"\x1b[113;5u")

# What a browser that was closed, not quit, may leave on: mouse reporting,
# bracketed paste, kitty keyboard flags, a hidden cursor, the alternate screen.
_RESET = (
    b"\x1b[0m\x1b[?25h\x1b[?2004l\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?1015l\x1b[<99u\x1b[?1049l"
)
_KITTY_CLEAR = b"\x1b_Ga=d\x1b\\"  # delete kitty images left on screen


def can_relay() -> bool:
    """Whether run_relayed can work here: a Unix terminal on stdin and stdout."""
    if os.name != "posix":
        return False
    stdin, stdout = sys.__stdin__, sys.__stdout__
    return bool(stdin and stdout and stdin.isatty() and stdout.isatty())


def run_relayed(path: str, args: list[str], *, clear_kitty_images: bool = False) -> bool:
    """Run a program in a pseudo-terminal, relaying it to ours until it ends or ctrl+q.

    Returns True when ctrl+q closed it. Call it with the terminal free, e.g.
    inside App.suspend().
    """
    import fcntl  # Unix only, like the rest of this function
    import pty
    import select
    import termios
    import tty
    import warnings

    stdin, stdout = sys.__stdin__.fileno(), sys.__stdout__.fileno()
    saved = termios.tcgetattr(stdin)
    with warnings.catch_warnings():
        # The child only calls exec; the warning is about a child that keeps running Python.
        warnings.simplefilter("ignore", DeprecationWarning)
        pid, master = pty.fork()
    if pid == 0:  # the child: becomes the browser
        try:
            os.execv(path, args)
        finally:
            os._exit(127)

    def resize(*_: object) -> None:
        try:
            size = fcntl.ioctl(stdout, termios.TIOCGWINSZ, b"\0" * 8)
            fcntl.ioctl(master, termios.TIOCSWINSZ, size)
        except OSError:
            pass

    def write_all(fd: int, data: bytes) -> None:
        while data:
            data = data[os.write(fd, data) :]

    resize()
    try:
        previous_winch = signal.signal(signal.SIGWINCH, resize)
    except ValueError:  # not in the main thread: no resizing, but it still works
        previous_winch = None
    closed = False
    tty.setraw(stdin)  # every key goes to the browser, ctrl+c included
    try:
        while True:
            ready, _, _ = select.select([stdin, master], [], [])
            if master in ready:
                try:
                    data = os.read(master, 65536)
                except OSError:  # EIO: the browser has ended
                    break
                if not data:
                    break
                write_all(stdout, data)
            if stdin in ready:
                data = os.read(stdin, 4096)
                if any(key in data for key in CLOSE_KEYS):
                    closed = True
                    break
                write_all(master, data)
    finally:
        termios.tcsetattr(stdin, termios.TCSADRAIN, saved)
        if previous_winch is not None:
            signal.signal(signal.SIGWINCH, previous_winch)
        if closed:
            _stop(pid)
        else:
            os.waitpid(pid, 0)
        os.close(master)
        write_all(stdout, _RESET + (_KITTY_CLEAR if clear_kitty_images else b""))
    return closed


def _stop(pid: int) -> None:
    """End the browser and everything it started: it leads its own session."""
    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            if os.waitpid(pid, os.WNOHANG) != (0, 0):
                return
            time.sleep(0.05)
