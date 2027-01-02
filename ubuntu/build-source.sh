#!/bin/sh
# ltui - a terminal client for Lemmy
# Copyright (c) 2026 Clem Lorteau <ltui@lorteau.fr>
# SPDX-License-Identifier: MIT

# Build ltui source packages for a Launchpad PPA, one per Ubuntu release.
#
# usage: ubuntu/build-source.sh [SERIES...]     (default: resolute stonking tenacious)
#
# Needs curl, sha256sum, dpkg-source and dpkg-genchanges (the dpkg package on
# Ubuntu, Debian and Arch). Writes to build/ubuntu/; then sign and upload:
#
#   debsign -k <your key> build/ubuntu/ltui_*_source.changes
#   dput ppa:northern-lights/ltui build/ubuntu/ltui_*_source.changes
#
# The version comes from debian/changelog; ltui's tarball is the GitHub release
# of that version (without any +bundleN suffix). Its SHA-256 is pinned below
# for 1.1.0; for other versions pass it as LTUI_SHA256=... (the CI workflow
# does).
#
# Textual, Rich and textual-image are bundled as extra source tarballs
# (ltui_<version>.orig-<component>.tar.gz). When changing any of them, update
# their URLs and SHA-256 sums below. A PPA keeps the orig tarballs of a version
# forever: to change a bundled library without a new ltui release, use a new
# upstream version such as 1.0.0+bundle2.

set -eu

TEXTUAL_URL=https://files.pythonhosted.org/packages/00/21/39a76b01bd5eea82a04baaca7580e105d8c59450df03998345bb2cfb307b/textual-8.2.8.tar.gz
TEXTUAL_SHA256=3f106a9fbc73e39dd266c9712432087de78a6d644084c7c241d6a25c3169115b
RICH_URL=https://files.pythonhosted.org/packages/c0/8f/0722ca900cc807c13a6a0c696dacf35430f72e0ec571c4275d2371fca3e9/rich-15.0.0.tar.gz
RICH_SHA256=edd07a4824c6b40189fb7ac9bc4c52536e9780fbbfbddf6f1e2502c31b068c36
TEXTUAL_IMAGE_URL=https://files.pythonhosted.org/packages/f9/78/ce1683a3a9c5afd9bb9440adf518ec67d1e3e71d6c1c8ead4e9f84a5aeea/textual_image-0.14.4.tar.gz
TEXTUAL_IMAGE_SHA256=b410e6a3af16b0d6a125ea18a57105a1f1dbde48420355c0e2e3b9a06f6cc575

HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(cd "$HERE/.." && pwd)/build/ubuntu
VERSION=$(dpkg-parsechangelog -l "$HERE/debian/changelog" -S Version)
UPSTREAM=${VERSION%-*}
LTUI_VERSION=${UPSTREAM%%+*}
LTUI_URL=https://github.com/clorteau/ltui/releases/download/$LTUI_VERSION/ltui-$LTUI_VERSION.tar.gz
if [ "$LTUI_VERSION" = 1.1.0 ]; then
    LTUI_SHA256=${LTUI_SHA256:-579190870013927ca7bef1a20c3457057534f7d1ff94c18a3e602bdb648de948}
fi
: "${LTUI_SHA256:?set LTUI_SHA256 to the SHA-256 of ltui-$LTUI_VERSION.tar.gz}"

ubuntu_version() {
    case "$1" in
        resolute) echo 26.04 ;;
        stonking) echo 26.10 ;;
        tenacious) echo 27.04 ;;
        *) echo "unknown series: $1 (add it to ubuntu_version in $0)" >&2; exit 1 ;;
    esac
}

fetch() { # fetch FILE URL SHA256
    if [ ! -f "$OUT/$1" ] || ! echo "$3  $OUT/$1" | sha256sum -c --status; then
        curl -fsSL -o "$OUT/$1" "$2"
    fi
    echo "$3  $OUT/$1" | sha256sum -c --quiet || { echo "checksum mismatch: $1" >&2; exit 1; }
}

mkdir -p "$OUT"
fetch "ltui_$UPSTREAM.orig.tar.gz" "$LTUI_URL" "$LTUI_SHA256"
fetch "ltui_$UPSTREAM.orig-textual.tar.gz" "$TEXTUAL_URL" "$TEXTUAL_SHA256"
fetch "ltui_$UPSTREAM.orig-rich.tar.gz" "$RICH_URL" "$RICH_SHA256"
fetch "ltui_$UPSTREAM.orig-textual-image.tar.gz" "$TEXTUAL_IMAGE_URL" "$TEXTUAL_IMAGE_SHA256"

for series in ${*:-resolute stonking tenacious}; do
    release=$(ubuntu_version "$series")
    tree="$OUT/ltui-$UPSTREAM"
    rm -rf "$tree"
    mkdir -p "$tree"
    tar -xzf "$OUT/ltui_$UPSTREAM.orig.tar.gz" -C "$tree" --strip-components=1
    for component in textual rich textual-image; do
        mkdir "$tree/$component"
        tar -xzf "$OUT/ltui_$UPSTREAM.orig-$component.tar.gz" -C "$tree/$component" --strip-components=1
    done
    cp -a "$HERE/debian" "$tree/debian"
    # One version per release, e.g. 1.0.0-0ppa1~26.04, so each can be
    # uploaded to the same PPA and upgrades between releases go forward.
    sed -i "1s/^ltui ([^)]*) [a-z-]*;/ltui ($VERSION~$release) $series;/" "$tree/debian/changelog"
    (cd "$OUT" && dpkg-source -b "ltui-$UPSTREAM" >/dev/null)
    (cd "$tree" && dpkg-genchanges -S -sa >"$OUT/ltui_${VERSION}~${release}_source.changes")
    rm -rf "$tree"
    echo "$OUT/ltui_${VERSION}~${release}_source.changes"
done
