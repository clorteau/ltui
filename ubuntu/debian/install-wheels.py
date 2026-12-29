#!/usr/bin/python3
"""Install wheels into one private directory, keeping their metadata.

usage: install-wheels.py TARGET WHEEL...

Scripts are not installed: debian/ltui.launcher replaces ltui's entry point.
"""

import sys
import tempfile

from installer import install
from installer.destinations import SchemeDictionaryDestination
from installer.sources import WheelFile

target, wheels = sys.argv[1], sys.argv[2:]
with tempfile.TemporaryDirectory() as unused:
    scheme = {"purelib": target, "platlib": target, "scripts": unused, "data": unused, "headers": unused}
    for path in wheels:
        destination = SchemeDictionaryDestination(
            scheme, interpreter="/usr/bin/python3", script_kind="posix", bytecode_optimization_levels=()
        )
        with WheelFile.open(path) as source:
            install(source, destination, additional_metadata={"INSTALLER": b"dpkg\n"})
        print("installed", path)
