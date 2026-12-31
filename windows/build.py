# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Build the Windows installer: a PyInstaller bundle wrapped by Inno Setup.

Run on Windows from the repository root, in a virtual environment:

    python -m pip install . pyinstaller
    python windows/build.py

Needs Inno Setup 6 or later (ISCC.exe on PATH, in its default location, or
given with --iscc). The result is dist/ltui-<version>-setup.exe.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "windows"
WORK = ROOT / "build" / "windows"


def version() -> str:
    text = (ROOT / "src" / "ltui" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def find_iscc(given: str | None) -> str:
    candidates = [given] if given else []
    candidates.append(shutil.which("iscc") or "")
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            for sub in ("Inno Setup 7", "Inno Setup 6", r"Programs\Inno Setup 7", r"Programs\Inno Setup 6"):
                candidates.append(str(Path(base) / sub / "ISCC.exe"))
    for c in candidates:
        if c and Path(c).is_file():
            return c
    sys.exit("ISCC.exe not found: install Inno Setup or pass --iscc")


def bundle() -> Path:
    import PyInstaller.__main__

    PyInstaller.__main__.run(
        [
            str(HERE / "ltui_entry.py"),
            "--name=ltui",
            "--console",
            "--onedir",
            "--noconfirm",
            "--clean",
            f"--distpath={WORK / 'dist'}",
            f"--workpath={WORK / 'work'}",
            f"--specpath={WORK}",
            # ltui.tcss, and modules Textual, Rich and Pygments import by name.
            "--collect-data=ltui",
            "--collect-submodules=ltui",
            "--collect-submodules=textual",
            "--collect-submodules=rich",
            "--collect-submodules=pygments",
            "--exclude-module=tkinter",
        ]
    )
    return WORK / "dist" / "ltui"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--iscc", help="path to ISCC.exe")
    parser.add_argument("--no-installer", action="store_true", help="only build the PyInstaller bundle")
    args = parser.parse_args()

    app_dir = bundle()
    if args.no_installer:
        print(f"bundle: {app_dir}")
        return
    ver = version()
    subprocess.run(
        [
            find_iscc(args.iscc),
            f"/DAppVersion={ver}",
            f"/DSourceDir={app_dir}",
            f"/O{ROOT / 'dist'}",
            str(HERE / "ltui.iss"),
        ],
        check=True,
    )
    print(f"installer: {ROOT / 'dist' / f'ltui-{ver}-setup.exe'}")


if __name__ == "__main__":
    main()
