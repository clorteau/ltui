# ltui

A terminal client for [Lemmy](https://join-lemmy.org), the federated link
aggregator, built with [Textual](https://textual.textualize.io).

ltui talks to the Lemmy HTTP API (v3, Lemmy 0.19.x) and aims to cover what
the web interface offers, driven entirely from the keyboard (the mouse works too).

## Features

- **Accounts:** log in (with 2FA), sign up (applications, captcha and email
  verification included), browse any instance anonymously, keep several
  accounts and switch between them.
- **Feeds:** Subscribed / Local / All / Moderated listings, all 19 sort
  orders, infinite scrolling, read-post dimming, and counts of new comments.
- **Posts:** link, image and text posts; markdown rendering (spoilers included);
  create, edit, delete, cross-post, upload images, fetch titles from URLs,
  NSFW flag and language choice.
- **Comments:** threaded tree with collapsible threads, sorting, "load more
  replies" for deep threads, single-thread context view, reply, edit, delete,
  distinguish, view source.
- **Interactions:** upvote and downvote, save, hide, mark read or unread,
  report, block users, communities and instances, copy links, open in a browser.
- **Communities:** browse, search, subscribe, block, sidebar and moderator
  list, create and edit (title, description, NSFW, mod-only posting, visibility).
- **Profiles:** posts, comments, bio and moderated communities; for your own
  profile, saved, upvoted and downvoted items too.
- **Inbox:** replies, mentions and private messages; mark read, mark all read,
  reply, report and delete messages. The header shows your unread count.
- **Search:** everything, posts, comments, communities, users or URLs, with sort and
  listing filters. Remote `!community@instance`, `@user@instance` and URLs
  are federated in through your instance.
- **Links:** Lemmy links in posts open inside ltui (even links to other
  instances, resolved through yours). Web links open in a terminal browser right
  where you are, images included with Carbonyl or w3m, and `ctrl+q` brings you
  back. Without one installed, they open in your system browser.
- **Moderation:** remove and restore, lock, pin to a community or the instance, ban from a
  community or the site (with duration and content removal), report queues for
  posts, comments and messages, registration applications (admins), and the modlog.
- **Settings:** display name, bio, avatar and banner (with upload), email,
  Matrix ID, NSFW, bots, read posts, scores, default listing and sort,
  email notifications, bot account, change password, enable or disable 2FA,
  export and import settings, delete account, manage blocks.
- **Images:** thumbnails in post lists, post images, and images embedded in posts and comments,
  drawn right in the terminal with the kitty graphics protocol or sixel (kitty, WezTerm,
  Konsole, foot, iTerm2, xterm with sixel…). `I` shows a post's image full screen. NSFW
  images stay hidden until you press `I`, following your blur setting.
- **Interface:** the command palette (`ctrl+p`), every Textual theme, and context menus on
  every item (`.`).

## Screenshots

<img width="698" height="655" alt="ltui login" src="https://github.com/user-attachments/assets/3da39508-fa2f-4f57-882e-fe6a588c540f" />

<img width="680" height="670" alt="ltui main page" src="https://github.com/user-attachments/assets/18b60d99-f00f-4b40-8295-bdd9cd33e5d1" />

<img width="674" height="668" alt="ltui thread" src="https://github.com/user-attachments/assets/d958e983-1166-44f0-8dec-542ede7e85fe" />

## Install

Each [release](https://github.com/clorteau/ltui/releases) also carries its
packages as files: the Arch package, the Fedora RPMs, the Ubuntu `.deb`s, the
snaps, the Windows installer, the wheel and the source tarball. Installing
through the repositories below keeps ltui up to date.

### Arch Linux

Use your favorite AUR package manager. For instance, with `yay`:
```sh
yay ltui
```

### Fedora

Packages for Fedora 45 and later (x86_64 and aarch64) are in the
[northernlights/ltui](https://copr.fedorainfracloud.org/coprs/northernlights/ltui/)
COPR repository, which also provides the `python3-textual-image` dependency:

```sh
sudo dnf copr enable northernlights/ltui
sudo dnf install ltui
```

If `dnf copr` is not available, install it with `sudo dnf install dnf5-plugins`.
Fedora 44 is not supported: its Textual 4.0 crashes on links when paired with
its Rich 14.

### Ubuntu and Debian

Packages for Ubuntu 26.04 LTS and later are in the
[northern-lights/ltui](https://launchpad.net/~northern-lights/+archive/ubuntu/ltui)
PPA:

```sh
sudo add-apt-repository ppa:northern-lights/ltui
sudo apt update
sudo apt install ltui
```

The package carries its own copies of Textual, Rich and textual-image, which
are newer than Ubuntu's; they are used by ltui only, and leave the system's
versions untouched.

On Debian testing, download `ltui_<version>-ubuntu26.04_all.deb` from the
[latest release](https://github.com/clorteau/ltui/releases/latest) and install
it with `sudo apt install ./ltui_*_all.deb`. It is not updated automatically:
repeat this for new versions. Debian 13 (trixie) is not
supported: its Pygments is too old for Textual.

### Snap

On any Linux distribution with [snapd](https://snapcraft.io/docs/installing-snapd),
install ltui from the [Snap Store](https://snapcraft.io/ltui):

```sh
sudo snap install ltui
```

The snap is confined: it can reach the network, open links in your browser
and read files in your home folder (to upload images), but not hidden ones. It
keeps its settings in `~/snap/ltui/current/.config/ltui/config.json` instead of
`~/.config/ltui/`; to reuse accounts saved by another install of ltui, copy
that file there.

To build the snap yourself, run `snapcraft pack` at the root of the
repository, then install the result with
`sudo snap install --dangerous ltui_*.snap`.

### Windows

Download `ltui-<version>-setup.exe` from the
[releases page](https://github.com/clorteau/ltui/releases) and run it. It needs
no administrator rights: it installs for your user by default (or for all users
if you choose so), adds a Start menu entry and, optionally, puts `ltui` on your
PATH. Python does not need to be installed. The installer is not code-signed,
so SmartScreen may warn on first run: choose *More info → Run anyway*.

Use [Windows Terminal](https://aka.ms/terminal) (1.22 or later) to see images,
which it draws with sixel; the legacy console shows none.

To build the installer yourself, on Windows with Python 3.11+ and
[Inno Setup](https://jrsoftware.org/isinfo.php) 6 or later:

```bat
python -m pip install . pyinstaller
python windows\build.py
```

This writes `dist\ltui-<version>-setup.exe`. The
[Windows workflow](.github/workflows/windows.yml) does the same on every push,
and attaches the installer to each published release.

### From source

```sh
pipx install .          # or: uv tool install .
ltui
```

For development:

```sh
uv venv && uv pip install -e ".[dev]"
.venv/bin/pytest
```

## Usage

```sh
ltui                                   # saved account, or the login screen
ltui -i lemmy.world                    # a given instance (your account there, or anonymous)
ltui '!linux@lemmy.ml'                 # open a community
ltui https://lemmy.world/post/123      # open any Lemmy link
ltui --images always                   # images even without kitty/sixel (half-blocks)
ltui --images off                      # no images
```

By default (`auto`), images are drawn only when the terminal supports the kitty
graphics protocol or sixel. The setting is also in the settings screen (`,`),
along with an option to turn off thumbnails in lists. Inside tmux, enable
passthrough (`set -g allow-passthrough on`).

Web links open in a terminal browser when one is installed: ltui steps aside
and the browser takes over the terminal. `ctrl+q` closes it, whichever browser
it is, and brings you back where you were; every other key goes
to the browser. (On Windows, quit the browser the usual way instead.)
It looks for [Carbonyl](https://github.com/fathyb/carbonyl) (Chromium in the
terminal, images included), then w3m (shown with kitty or sixel images when the
terminal has them), elinks, lynx and links, and otherwise uses your system
browser. Pick one in the settings screen, or set `link_browser` in the
configuration file to `system` or to any command (`{url}` marks where the link
goes, otherwise it is added at the end). `ltui --browser system` does the same
for one run.

Press `?` in the app for the full keyboard reference. In short:

| key | action |
|---|---|
| `j` `k` / arrows | move |
| `enter` | open |
| `u` `d` | upvote / downvote |
| `r` | reply / comment |
| `s` | save |
| `o` | open the post's link |
| `.` | all actions for the focused item |
| `l` `t` | listing / sort |
| `n` | new post |
| `/` `g` `i` | search, go to, inbox |
| `C` `P` `A` `,` | communities, profile, accounts, settings |
| `space` | collapse comment thread |
| `escape` `q` | back |

When writing: `ctrl+s` sends, `ctrl+o` toggles the preview, `ctrl+g` uploads an image.

## Configuration

Accounts and preferences are stored in `~/.config/ltui/config.json`
(`%LOCALAPPDATA%\ltui\config.json` on Windows,
`~/snap/ltui/current/.config/ltui/config.json` for the snap, the platform
equivalent elsewhere, or `$LTUI_CONFIG`). The file holds your login tokens,
so it is created readable only by you; on Windows your profile folder already
is.

## License

MIT, see [LICENSE](LICENSE).

## Backup repo

https://forge.lorteau.fr/northernlights/ltui
