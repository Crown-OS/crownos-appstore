#!/usr/bin/env python3
"""Checks that every package an app lists still exists upstream.

Prints one line per missing package and exits non-zero when any is missing.
"""

import json
import pathlib
import re
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

APPS = pathlib.Path(__file__).resolve().parent.parent / "apps"

TIMEOUT_SECONDS = 20
ATTEMPTS = 3
RETRY_DELAY_SECONDS = 5


class Unavailable(Exception):
    """The registry did not give a usable answer, so existence is unknown."""


def fetch(url, headers=None, sleep=time.sleep):
    """Returns (status, body). A 4xx other than 429 is an answer; timeouts,
    connection errors, 429 and 5xx are retried, then raise Unavailable."""
    request = urllib.request.Request(url, headers={"User-Agent": "crownos-appstore", **(headers or {})})
    reason = ""
    for attempt in range(ATTEMPTS):
        if attempt:
            sleep(RETRY_DELAY_SECONDS * attempt)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                return error.code, b""
            reason = f"HTTP {error.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            reason = str(error)
    raise Unavailable(f"{url}: {reason}")


CACHYOS_REPOSITORY = "https://mirror.cachyos.org/repo/x86_64/cachyos/"


def cachyos_exists(name, fetch=fetch):
    """Package files in the repository listing are `name-version-release-arch.pkg.tar.*`."""
    _, body = fetch(CACHYOS_REPOSITORY)
    return re.search(rf'href="{re.escape(name)}-[0-9][^"/]*\.pkg\.tar\.', body.decode(errors="replace")) is not None


def pacman_exists(name):
    """Arch's repositories first, then CachyOS's own."""
    _, body = fetch("https://archlinux.org/packages/search/json/?name=" + urllib.parse.quote(name))
    return bool(json.loads(body or b"{}").get("results")) or cachyos_exists(name)


def aur_exists(name):
    _, body = fetch("https://aur.archlinux.org/rpc/v5/info?arg[]=" + urllib.parse.quote(name))
    return json.loads(body or b"{}").get("resultcount") == 1


def flatpak_exists(name):
    return fetch("https://flathub.org/api/v2/appstream/" + urllib.parse.quote(name))[0] == 200


def snap_exists(name):
    url = "https://api.snapcraft.io/v2/snaps/info/" + urllib.parse.quote(name)
    return fetch(url, {"Snap-Device-Series": "16"})[0] == 200


CHECKS = {"pacman": pacman_exists, "aur": aur_exists, "flatpak": flatpak_exists, "snap": snap_exists}


def verify(checks=CHECKS, apps=APPS):
    """Returns (missing, unchecked): packages confirmed absent, and packages
    whose registry could not be reached."""
    missing, unchecked = [], []
    for manifest in sorted(apps.glob("*/app.toml")):
        app = tomllib.loads(manifest.read_text())
        for source in app["sources"]:
            line = f"{app['id']}: {source['kind']} package {source['package']}"
            try:
                if not checks[source["kind"]](source["package"]):
                    missing.append(f"{line} not found")
            except (Unavailable, ValueError) as error:
                unchecked.append(f"{line} could not be checked ({error})")
    return missing, unchecked


def main():
    missing, unchecked = verify()
    # Only confirmed misses fail the run; an unreachable registry must not
    # open a "missing upstream" issue for a package that is fine.
    print("\n".join(unchecked), file=sys.stderr)
    print("\n".join(missing) or "every source exists")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
