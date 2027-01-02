#!/usr/bin/env python3
# ltui - a terminal client for Lemmy
# Copyright (c) 2027 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

"""Wait for Launchpad to build and publish PPA versions, then download their .debs.

usage: launchpad_debs.py PPA DEST VERSION...   (PPA as ppa:owner/name)
Env: LP_TIMEOUT (seconds, default 10800), LP_POLL (seconds, default 60).
"""

import json
import os
import sys
import time
import urllib.parse
import urllib.request

ppa, dest, versions = sys.argv[1], sys.argv[2], sys.argv[3:]
owner, name = ppa.removeprefix("ppa:").split("/")
archive = f"https://api.launchpad.net/devel/~{owner}/+archive/ubuntu/{name}"
deadline = time.time() + int(os.environ.get("LP_TIMEOUT", 3 * 3600))
poll = int(os.environ.get("LP_POLL", 60))
FAILED = {
    "Failed to build",
    "Chroot problem",
    "Failed to upload",
    "Cancelled build",
    "Build for superseded Source",
}


def get(url, **params):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def debs_for(version):
    """The .deb URLs once every build is done, None while waiting; exits on failure."""
    sources = get(
        archive,
        **{"ws.op": "getPublishedSources", "source_name": "ltui", "exact_match": "true", "version": version},
    )["entries"]
    if not sources:
        return None, "not accepted yet"
    source = sources[0]["self_link"]
    builds = get(source, **{"ws.op": "getBuilds"})["entries"]
    states = sorted({b["buildstate"] for b in builds})
    if FAILED & set(states):
        sys.exit(f"::error::{version}: Launchpad build failed ({', '.join(states)})")
    if not builds or states != ["Successfully built"]:
        return None, ", ".join(states) or "no builds yet"
    urls = set()
    for binary in get(source, **{"ws.op": "getPublishedBinaries"})["entries"]:
        urls.update(get(binary["self_link"], **{"ws.op": "binaryFileUrls"}))
    debs = sorted(u for u in urls if u.endswith(".deb"))
    return (debs, "") if debs else (None, "built, not published yet")


os.makedirs(dest, exist_ok=True)
pending = list(versions)
while pending:
    for version in list(pending):
        try:
            debs, why = debs_for(version)
        except OSError as exc:  # a network hiccup: try again next time
            debs, why = None, f"Launchpad unreachable ({exc})"
        if debs is None:
            print(f"{version}: waiting ({why})", flush=True)
            continue
        for url in debs:
            path = os.path.join(dest, urllib.parse.unquote(url.rsplit("/", 1)[1]))
            urllib.request.urlretrieve(url, path)
            print(f"{version}: {os.path.basename(path)} ({os.path.getsize(path)} bytes)", flush=True)
        pending.remove(version)
    if pending:
        if time.time() > deadline:
            sys.exit(f"::error::Launchpad did not publish {' '.join(pending)} in time")
        time.sleep(poll)
